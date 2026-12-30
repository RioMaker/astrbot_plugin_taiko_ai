"""Small, public metadata queries for the two OurTaikoNET chart sources."""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
import time
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlencode

from .chart import COURSES, LABELS, Problem, course_name, text_line
from .library import REMOTE_ERRORS, SITE, SOURCES, read_http

AXES = (
    ("stamina", "体力"),
    ("handspeed", "手速"),
    ("burst", "爆发"),
    ("rhythm", "节奏"),
    ("complex", "复杂度"),
)
ROUTES = {
    "unbranched": "",
    "normal": "普通",
    "professional": "玄人",
    "expert": "玄人",
    "master": "达人",
    "N": "普通",
    "E": "玄人",
    "M": "达人",
}
CATEGORIES = {
    "vocaloid": "VOCALOID",
    "pop": "流行音乐",
    "anime": "动漫音乐",
    "game": "游戏音乐",
    "kids": "儿童音乐",
    "classics": "古典音乐",
    "variety": "综合",
    "namco": "南梦宫原创",
    "rhythm-game": "音游曲",
}


def clean(value):
    return text_line(value[:300]) if isinstance(value, str) else ""


def metric(value):
    if type(value) in (float, int) and 0 <= value <= 1e6 and math.isfinite(value):
        return float(value)
    return None


@dataclass(frozen=True)
class Rating:
    route: str
    constant: float | None
    values: tuple[float, ...] | None

    @classmethod
    def parse(cls, raw):
        values = tuple(metric(raw.get(key)) for key, _ in AXES)
        route = clean(raw.get("route"))
        return cls(
            ROUTES.get(route, route),
            metric(raw.get("mainConstant")),
            None if None in values else values,
        )


@dataclass(frozen=True)
class Difficulty:
    course: str
    level: int
    side: str
    ratings: tuple[Rating, ...]

    @property
    def label(self):
        return LABELS[self.course] + ((" " + self.side) if self.side else "")

    @property
    def rating(self):
        # A radar always describes one real route, never the maxima of five different routes.
        return max(
            self.ratings,
            key=lambda r: r.constant if r.constant is not None else -1,
            default=Rating("", None, None),
        )


@dataclass(frozen=True)
class Track:
    source: str
    number: int
    title: str
    subtitle: str
    original: str
    bpm: str
    duration: str
    category: str
    difficulties: tuple[Difficulty, ...]
    maker: str
    playable: bool

    @property
    def code(self):
        return f"{SOURCES[self.source]}{self.number}"

    @property
    def url(self):
        return f"https://net.ourtaiko.org/{self.source}/charts/{self.number}"

    @property
    def origin(self):
        return "官方曲库" if self.source == "official" else "自制曲库"

    def select(self, course="auto"):
        order = (
            ("Oni", "Edit", "Hard", "Normal", "Easy") if course == "auto" else (course,)
        )
        for name in order:
            for item in self.difficulties:
                if item.course == name:
                    return item
        raise Problem(
            f"{self.code} 没有这个难度，可选 "
            + "、".join(d.label for d in self.difficulties)
        )

    @classmethod
    def parse(cls, source, raw):
        number = raw["numberId"]
        if source not in SOURCES or type(number) is not int or not 0 < number < 10**12:
            raise ValueError("invalid chart number")
        title = clean((raw.get("titleTranslations") or {}).get("zh")) or clean(
            raw.get("title")
        )
        subtitle = clean((raw.get("subtitleTranslations") or {}).get("zh")) or clean(
            raw.get("subtitle")
        )
        subtitle = re.sub(r"^(?:--|\+\+)", "", subtitle).strip()
        bpm = metric(raw.get("bpm"))
        length = metric(raw.get("duration"))
        seconds = round(length or 0)
        categories = [clean(c) for c in (raw.get("categoryIds") or []) if clean(c)]
        choices = []
        for d in raw["difficulties"]:
            course = d.get("course")
            level = d.get("level")
            if course not in COURSES or type(level) is not int or not 0 <= level <= 99:
                continue
            side = clean(d.get("side")).upper()
            ratings = tuple(
                Rating.parse(r)
                for r in (d.get("constants") or [])
                if isinstance(r, dict)
            )
            choices.append(
                Difficulty(course, level, side if side in ("P1", "P2") else "", ratings)
            )
        if not title or not choices:
            raise ValueError("missing title or difficulties")
        choices.sort(key=lambda d: (COURSES.index(d.course), d.side))
        return cls(
            source,
            number,
            title,
            subtitle,
            clean(raw.get("title")),
            f"{bpm:.3f}".rstrip("0").rstrip(".") if bpm else "—",
            f"{seconds // 60:02d}:{seconds % 60:02d}" if length else "—",
            CATEGORIES.get(categories[0], categories[0]) if categories else "—",
            tuple(choices),
            clean(raw.get("maker")) or clean(raw.get("author")),
            raw.get("hasFiles") is not False,
        )

    def summary(self):
        levels = " ".join(f"{d.label}{d.level}" for d in self.difficulties)
        return f"{self.code}  {self.title}  {levels}"

    def caption(self, selected):
        label = f"{self.code}  {self.title} · {selected.label} ★{selected.level}"
        rating = selected.rating
        if rating.route:
            label += f" · {rating.route}分支"
        if rating.constant is not None:
            label += f" · 定数 {rating.constant:.2f}"
        lines = [label]
        if self.source == "fanmade" and self.maker:
            lines.append(f"谱面来源  {self.maker}")
        lines.append(self.url)
        if self.playable:
            cmd = f"/太鼓演奏 {self.code} {LABELS[selected.course]}"
            branch = {"普通": "N", "玄人": "E", "达人": "M"}.get(rating.route)
            if branch:
                cmd += f" 分支={branch}"
            if selected.side:
                cmd += " " + selected.side
            lines.append(cmd)
        else:
            lines.append("原站暂无可演奏文件。")
        return "\n".join(lines)


@dataclass(frozen=True)
class Result:
    message: str
    track: Track | None = None
    selected: Difficulty | None = None


@dataclass(frozen=True)
class Page:
    total: int
    items: tuple[Track, ...]


def _number(query):
    match = re.fullmatch(
        r"#?([OF]?)([0-9]{1,12})", unicodedata.normalize("NFKC", query).upper()
    )
    if not match:
        return "", None
    return match[1], int(match[2])


def _query(raw, details):
    if not raw.strip() or len(raw) > 160:
        raise Problem("请输入歌名或曲库编号，例如 /太鼓查 O1748 里 或 /太鼓搜 千本樱。")
    course = "auto"
    page = 1
    tokens = raw.split()
    if tokens and tokens[-1].startswith(("页=", "页＝")):
        value = tokens.pop()[2:]
        if not re.fullmatch("[0-9]{1,4}", value) or int(value) < 1:
            raise Problem("页码应为 1 到 9999。")
        page = int(value)
    if details and len(tokens) > 1 and not tokens[-1].isdecimal():
        try:
            course = course_name(tokens[-1])
        except Problem:
            pass
        else:
            tokens.pop()
    query = " ".join(tokens)
    if not query or len(query) > 128:
        raise Problem("请输入 1 到 128 字的曲名或编号。")
    return query, course, page


class SongBook:
    """The public site provides ratings only in chart details. Never cache audio or PNGs."""

    def __init__(self):
        self.cache = {}
        self.lock = {source: asyncio.Lock() for source in SOURCES}
        self.render_lock = asyncio.Lock()

    @staticmethod
    async def _read(url, allow_missing):
        for timeout in (6, 10):
            try:
                return await asyncio.wait_for(
                    read_http(url, 1 << 20, missing_ok=allow_missing), timeout=timeout
                )
            except (TimeoutError, OSError):
                if timeout == 10:
                    raise Problem("曲库响应超时，请稍后再试。") from None

    async def _request(self, source, number=None, **params):
        suffix = f"/{number}" if number is not None else "?" + urlencode(params)
        url = f"{SITE}/sources/{source}/charts{suffix}"
        async with self.lock[source]:
            hit = self.cache.get(url)
            if hit and hit[0] > time.monotonic():
                return hit[1]
            try:
                data = await self._read(url, number is not None)
                if data is None:
                    result = Page(0, ())
                elif number is not None:
                    item = Track.parse(source, json.loads(data))
                    if item.number != number:
                        raise ValueError("wrong number")
                    result = Page(1, (item,))
                else:
                    obj = json.loads(data)
                    total = obj["total"]
                    if (
                        type(total) is not int
                        or not 0 <= total <= 10**7
                        or len(obj["items"]) > params["pageSize"]
                    ):
                        raise ValueError("invalid page")
                    result = Page(
                        total, tuple(Track.parse(source, item) for item in obj["items"])
                    )
            except REMOTE_ERRORS as exc:
                raise Problem("OurTaikoNET 暂时无法提供曲目信息，请稍后再试。") from exc
            if len(self.cache) >= 96:
                self.cache.pop(next(iter(self.cache)))
            self.cache[url] = (time.monotonic() + 600, result)
            return result

    async def _both(self, sources, **params):
        replies = await asyncio.gather(
            *(self._request(s, **params) for s in sources), return_exceptions=True
        )
        pages = {}
        failed = []
        for source, result in zip(sources, replies):
            if isinstance(result, Problem):
                failed.append("官方" if source == "official" else "自制")
            elif isinstance(result, BaseException):
                raise result
            else:
                pages[source] = result
        if not pages:
            raise Problem("OurTaikoNET 暂时无法提供曲目信息，请稍后再试。")
        notice = (
            "、".join(failed) + "曲库暂不可用，仅显示已查到的结果。\n" if failed else ""
        )
        return pages, notice

    async def _card(self, track, course, notice="", *, detail=False):
        if not detail:
            data = await self._request(track.source, track.number)
            if not data.items:
                raise Problem("该曲目已不可用，请重新搜索。")
            track = data.items[0]
        selected = track.select(course)
        return Result(notice + track.caption(selected), track, selected)

    async def lookup(self, raw, *, details=True):
        query, course, page = _query(raw, details)
        prefix, number = _number(query)
        sources = [src for src, id_ in SOURCES.items() if not prefix or prefix == id_]
        if number is not None:
            pages, notice = await self._both(sources, number=number)
        else:
            name = query.removeprefix("曲名=")
            if not name.strip():
                raise Problem("请输入曲名。")
            pages, notice = await self._both(sources, q=name, page=page, pageSize=5)
        items = [item for p in pages.values() for item in p.items]
        total = sum(p.total for p in pages.values())
        if not items:
            return Result(
                notice
                + (
                    "本页没有曲目，请检查页码。"
                    if total
                    else "没有找到匹配曲目，请换个关键词或检查曲号。"
                )
            )
        if (
            details
            and total == 1
            and len(items) == 1
            and not (notice and len(sources) > 1)
        ):
            return await self._card(items[0], course, notice, detail=number is not None)
        lines = [notice + f"共 {total} 首 · O 官方 / F 自制"]
        lines.extend(item.summary() for item in items)
        if number is None and any(p.total > page * 5 for p in pages.values()):
            lines.append(f"下一页 /太鼓搜 {query} 页={page + 1}")
        hint = (" " + LABELS[course]) if course in LABELS else ""
        lines.append(f"/太鼓查 {items[0].code}{hint}")
        if not details and items[0].playable:
            lines.append(f"/太鼓演奏 {items[0].code} 段位=8")
        return Result("\n".join(lines))

    async def pick(self, raw):
        args = raw.split()
        if len(args) > 2:
            raise Problem("用法 /太鼓随机 鬼 10，可省略星级或全部参数。")
        course = course_name(args[0]) if args else "Oni"
        if course == "auto":
            course = "Oni"
        params = {"course": course, "pageSize": 1}
        if len(args) == 2:
            if not re.fullmatch("10|[1-9]", args[1]):
                raise Problem("随机星级应为 1 到 10。")
            params["level"] = int(args[1])
        pages, notice = await self._both(SOURCES, page=1, **params)
        count = sum(p.total for p in pages.values())
        if not count:
            return Result(notice + "没有找到这个难度和星级的谱面。")
        # Draw one index over both sources so a small library isn't overweighted.
        index = random.randrange(count)
        for source, page in pages.items():
            if index < page.total:
                chosen = (
                    page
                    if not index
                    else await self._request(source, page=index + 1, **params)
                )
                if not chosen.items:
                    break
                card = await self._card(chosen.items[0], course, notice)
                if "level" in params and card.selected.level != params["level"]:
                    break
                return card
            index -= page.total
        raise Problem("曲库已更新，请重新随机一次。")
