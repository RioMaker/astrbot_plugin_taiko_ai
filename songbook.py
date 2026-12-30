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

from .chart import COURSES, LABELS, STAR_LIMITS, Problem, course_name, text_line
from .library import (
    LOCAL_CODE,
    REMOTE_ERRORS,
    SITE,
    SOURCES,
    key,
    read_http,
    search_terms,
    song_names,
)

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
            cmd = f"/aiplay {self.code} {LABELS[selected.course]}"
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


def is_number(token):
    return _number(token)[1] is not None or bool(
        LOCAL_CODE.fullmatch(key(token).lstrip("#").upper())
    )


def _query(raw, details):
    if not raw.strip() or len(raw) > 160:
        raise Problem("请输入歌名或曲库编号，例如 /ai O1748 里 或 /ai 千本樱。")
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


def random_filter(raw):
    """A bare star count and 魔王 both draw from the two Oni courses."""
    text = unicodedata.normalize("NFKC", raw).strip().casefold()
    usage = "随机格式为 /airandom 10 或 /ai random 松8。"
    if len(text) > 64:
        raise Problem(usage)
    match = re.fullmatch(r"([^0-9\s★☆*+.-]*)(?:\s*[★☆*]?\s*([+-]?[0-9]+)\s*星?)?", text)
    if not match:
        raise Problem(usage)
    label, amount = match.groups()
    if label in ("", "魔王", "自动", "auto"):
        courses = ("Oni", "Edit")
    else:
        courses = (course_name(label),)
    level = int(amount) if amount is not None else None
    maximum = STAR_LIMITS[courses[0]]
    if level is not None and not 1 <= level <= maximum:
        name = label or "魔王（表／里）"
        raise Problem(f"参数超限，{name}的星级范围为 1–{maximum}，收到 {level}。")
    return courses, level


class SongBook:
    """The public site provides ratings only in chart details. Never cache audio or PNGs."""

    def __init__(self, library=None):
        self.library = library
        self.cache = {}
        # Independent course counts can load in parallel. Identical requests
        # still share the first response, with a bounded set of locks.
        self.lock = {
            (source, c): asyncio.Lock() for source in SOURCES for c in (None, *COURSES)
        }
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
        async with self.lock[source, params.get("course")]:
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

    async def _both(self, sources, *, courses=(None,), fallback=None, **params):
        keys = [(s, c) for c in courses for s in sources]

        async def fetch(source, course):
            page = await self._request(
                source, **params, **({"course": course} if course else {})
            )
            if fallback and not page.total:
                # A fan chart may only have the player's Chinese spelling.
                return await self._request(source, **dict(params, q=fallback))
            return page

        replies = await asyncio.gather(
            *(fetch(s, c) for s, c in keys),
            return_exceptions=True,
        )
        pages = {}
        failed = []
        for (source, course), result in zip(keys, replies):
            if isinstance(result, Problem):
                origin = "官方" if source == "official" else "自制"
                failed.append(origin + (LABELS[course] + "谱" if course else "曲库"))
            elif isinstance(result, BaseException):
                raise result
            else:
                pages[source, course] = result
        if not pages:
            raise Problem("OurTaikoNET 暂时无法提供曲目信息，请稍后再试。")
        notice = (
            "、".join(failed) + "暂不可用，仅显示已查到的结果。\n" if failed else ""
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
        name = query.removeprefix("曲名=")
        if self.library and number is None:
            local = name == "本地" or name.startswith("本地 ")
            term = name.removeprefix("本地").strip() if local else name
            songs = await self.library.search(term, "local")
            if (
                local
                or LOCAL_CODE.fullmatch(key(term).lstrip("#").upper())
                or any(key(term) in s.names for s in songs)
            ):
                if not songs:
                    return Result("本地曲库没有匹配曲目。")
                items = songs[(page - 1) * 8 : page * 8]
                if not items:
                    return Result("本页没有曲目，请检查页码。")
                lines = [
                    f"本地曲库 · 共 {len(songs)} 首",
                    *(s.summary() for s in items),
                ]
                if len(songs) > page * 8:
                    lines.append(f"下一页 /ai {query} 页={page + 1}")
                first = items[0]
                if course not in first.courses:
                    course = (
                        "Oni" if "Oni" in first.courses else next(iter(first.courses))
                    )
                lines.append(f"/aiplay {first.code} {LABELS[course]}")
                return Result("\n".join(lines))
        sources = [src for src, id_ in SOURCES.items() if not prefix or prefix == id_]
        if number is not None:
            pages, notice = await self._both(sources, number=number)
        else:
            if not name.strip():
                raise Problem("请输入曲名。")
            title, fallback = search_terms(name)
            pages, notice = await self._both(
                sources, q=title, page=page, pageSize=5, fallback=fallback
            )
        items = [item for p in pages.values() for item in p.items]
        if number is None:
            term = key(name)
            items.sort(
                key=lambda item: term not in song_names(item.title, item.original)
            )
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
            lines.append(f"下一页 /ai {query} 页={page + 1}")
        hint = (" " + LABELS[course]) if course in LABELS else ""
        lines.append(f"/ai {items[0].code}{hint}")
        if not details and items[0].playable:
            lines.append(f"/aiplay {items[0].code} {LABELS[items[0].select().course]}")
        return Result("\n".join(lines))

    async def pick(self, raw):
        courses, level = random_filter(raw)
        params = {"pageSize": 1}
        if level is not None:
            params["level"] = level
        pages, notice = await self._both(SOURCES, courses=courses, page=1, **params)
        count = sum(p.total for p in pages.values())
        if not count:
            return Result(notice + "没有找到这个难度和星级的谱面。")
        # The draw is uniform over matching (source, chart, course) entries.
        # A song with both Oni and Edit counts once for each matching chart.
        index = random.randrange(count)
        for (source, course), page in pages.items():
            if index < page.total:
                chosen = (
                    page
                    if not index
                    else await self._request(
                        source, course=course, page=index + 1, **params
                    )
                )
                if not chosen.items:
                    break
                card = await self._card(chosen.items[0], course, notice)
                if not 1 <= card.selected.level <= STAR_LIMITS[course] or (
                    level is not None and card.selected.level != level
                ):
                    break
                return card
            index -= page.total
        raise Problem("曲库已更新，请重新随机一次。")
