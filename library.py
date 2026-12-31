"""OurTaikoPlay guest catalog, chart manifests and verified playback resources."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import aiohttp
from yarl import URL

from .chart import LABELS, MAX_TJA, Problem, blocks, chart_titles, number, text_line

SITE = "https://net.ourtaiko.org/api/v2"
CDN = "https://distrib.ourtaiko.org/"
SOURCES = {"official": "O", "fanmade": "F"}
RESOURCE_DIRS = {"official": "database", "fanmade": "fanmade"}
LOCAL_CODE = re.compile(r"L[1-9][0-9]{0,11}")
AUDIO = {
    ".ogg": "ogg",
    ".opus": "ogg",
    ".mp3": "mp3",
    ".wav": "wav",
    ".flac": "flac",
    ".m4a": "mov",
    ".aac": "aac",
}
MAX_AUDIO = 64 * 1024**2
TTL = 6 * 3600
CHART_CACHE = 16 << 20


def audio_format(path: Path):
    """The game's content-addressed OGG and MP3 files have no extension."""
    ext = path.suffix.lower()
    if ext in AUDIO:
        return AUDIO[ext]
    if re.fullmatch("[0-9a-f]{64}", path.name):
        with path.open("rb") as stream:
            magic = stream.read(4)
        if magic == b"OggS":
            return "ogg"
        if magic.startswith(b"ID3") or (
            len(magic) >= 2 and magic[0] == 255 and magic[1] & 224 == 224
        ):
            return "mp3"
    return None


def exact_file(root, path, song):
    # Only read the selected song. A mount may recall a file on first open.
    try:
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != song.size
            or not path.resolve().is_relative_to(root.resolve())
        ):
            return False
        with path.open("rb") as stream:
            expect_ogg = song.ogg_path or song.source == "fanmade"
            if expect_ogg and path.suffix.lower() == ".ogg":
                if stream.read(4) != b"OggS":
                    return False
                stream.seek(0)
            return hashlib.file_digest(stream, "sha256").hexdigest() == song.sha
    except (OSError, RuntimeError):
        return False


def key(text):
    return "".join(unicodedata.normalize("NFKC", str(text)).casefold().split())


def _alias_index() -> dict[str, tuple[str, tuple[str, ...]]]:
    path = Path(__file__).parent / "assets" / "song_aliases.json"
    index = {}
    for title, aliases in json.loads(path.read_text(encoding="utf-8")).items():
        group = tuple(key(t) for t in (title, *aliases))
        index.update(dict.fromkeys(group, (title, group)))
    return index


_ALIASES = _alias_index()


def search_terms(query: str) -> tuple[str, str | None]:
    """Use the original spelling as a fallback for charts titled only in Chinese."""
    group = _ALIASES.get(key(query))
    if not group:
        return query, None
    title, _ = group
    # Never use short Latin aliases such as IR for substring matches.
    if title != query and re.search(r"[\u4e00-\u9fff]", query):
        return title, query
    return title, None


def song_names(*titles: str) -> tuple[str, ...]:
    """Index aliases only for whole names, never for a subtitle or a partial match."""
    names = dict.fromkeys(key(t) for t in titles if t)
    for name in tuple(names):
        if group := _ALIASES.get(name):
            _, variants = group
            names.update(dict.fromkeys(variants))
    return tuple(names)


@dataclass(frozen=True)
class Song:
    source: str
    uid: str
    code: str
    title: str
    subtitle: str
    courses: dict
    names: tuple[str, ...]
    sha: str
    size: int
    offset: float | None = None
    ogg_path: str = ""

    @property
    def has_recording(self):
        return (
            self.source in SOURCES
            and re.fullmatch("[a-f0-9]{32}", self.uid) is not None
            and type(self.size) is int
            and 0 < self.size <= MAX_AUDIO
            and isinstance(self.sha, str)
            and re.fullmatch("[0-9a-f]{64}", self.sha) is not None
        )

    def public(self):
        return {
            "code": self.code,
            "title": self.title,
            "subtitle": self.subtitle,
            "courses": self.courses,
        }

    def summary(self):
        return f"{self.code}  {self.title}  " + " ".join(
            f"{LABELS[c]}{level}" for c, level in self.courses.items()
        )

    def with_details(self, row):
        if row.get("id") != self.uid:
            raise Problem("云端曲目详情与所选曲目不符，请重新选曲。")
        if row.get("hasFiles") is False:
            raise Problem("所选曲目暂无可用谱面。")
        title = text_line(row.get("title") or self.title)
        names = self.names
        if title != self.title or "titleTranslations" in row:
            names = song_names(title, *(row.get("titleTranslations") or {}).values())
        sha = row.get("audioHash") or self.sha
        size = row.get("audioSize") or 0
        offset = song_offset(row)
        if sha == self.sha:
            size = size or self.size
            if "offset" not in row:
                offset = self.offset
        return replace(
            self,
            title=title,
            names=names,
            subtitle=text_line(row.get("subtitle", self.subtitle) or "").lstrip("-"),
            sha=sha,
            size=size,
            offset=offset,
            ogg_path="",
        )


def song_offset(row):
    value = row.get("offset")
    if type(value) in (int, float) and -120 <= value <= 120:
        return value
    return None


def decode_catalog(data: bytes):
    entries = []
    seen = set()
    doc = json.loads(data)
    for section in doc["sources"]:
        source = section["id"]
        if source not in SOURCES:
            continue
        for row in section["catalog"]["charts"]:
            if (
                row.get("hasFiles") is False
                or row.get("status", "published") != "published"
            ):
                continue
            uid = row["id"]
            code = SOURCES[source] + str(row["numberId"])
            title = text_line(row["title"])
            if (
                not re.fullmatch(r"[a-f0-9]{32}", uid)
                or not re.fullmatch("[OF][0-9]{1,12}", code)
                or code in seen
                or not title
            ):
                continue
            courses = {
                d["course"]: int(d["level"])
                for d in row["difficulties"]
                if d["course"] in LABELS
            }
            if not courses:
                continue
            names = song_names(title, *(row.get("titleTranslations") or {}).values())
            entries.append(
                Song(
                    source,
                    uid,
                    code,
                    title,
                    text_line(row.get("subtitle") or "").lstrip("-"),
                    courses,
                    names,
                    row.get("audioHash") or "",
                    int(row.get("audioSize") or 0),
                    song_offset(row),
                )
            )
            seen.add(code)
    if not entries:
        raise ValueError("empty catalog")
    return sorted(entries, key=lambda x: (x.source != "official", -int(x.code[1:])))


def regular_file(path, limit):
    return not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= limit


def paired_audio(chart):
    """Find one adjacent, same-stem file for an explicitly managed local chart."""
    if chart.is_symlink() or chart.parent.is_symlink():
        return None
    pairs = [
        path
        for path in chart.parent.iterdir()
        if path.stem == chart.stem and path.suffix.lower() in AUDIO
    ]
    if len(pairs) == 1 and regular_file(pairs[0], MAX_AUDIO):
        return pairs[0]
    return None


@lru_cache(maxsize=512)
def local_metadata(path, revision):
    """Cache only the parsed metadata. Recheck the chart itself before playing."""
    data = path.read_bytes()
    parts = blocks(data)
    meta, _ = next(iter(parts.values()))
    titles = chart_titles(meta)
    if not titles:
        raise Problem("本地曲目缺少曲名。")
    levels = {}
    for (course, _), (fields, _) in parts.items():
        stars = number(fields.get("LEVEL") or 0, "星级", 0, 999)
        levels.setdefault(course, int(stars) if stars.is_integer() else stars)
    return Song(
        "local",
        hashlib.sha256(data).hexdigest(),
        path.stem,
        titles[0],
        text_line(meta.get("SUBTITLE", "")).lstrip("+-"),
        levels,
        song_names(*titles),
        "",
        0,
    )


def local_catalog(folder):
    if folder.is_symlink() or not folder.is_dir():
        return []
    songs = []
    for path in folder.glob("L*.tja"):
        if not LOCAL_CODE.fullmatch(path.stem):
            continue
        try:
            if regular_file(path, MAX_TJA):
                stat = path.stat()
                revision = (
                    stat.st_ino,
                    stat.st_size,
                    stat.st_mtime_ns,
                    stat.st_ctime_ns,
                )
                songs.append(local_metadata(path, revision))
        except (OSError, Problem):
            # A partially copied or invalid pair must not hide the other songs.
            continue
    return sorted(songs, key=lambda s: int(s.code[1:]))


async def read_http(url, limit, *, missing_ok=False):
    timeout = aiohttp.ClientTimeout(total=35, sock_connect=8)
    async with (
        aiohttp.ClientSession(
            timeout=timeout,
            headers={"User-Agent": "AstrBot-Taiko-AI/1 (guest chart data)"},
        ) as session,
        session.get(url, allow_redirects=False) as response,
    ):
        if response.status == 404 and missing_ok:
            return None
        if response.status != 200:
            raise Problem(
                f"OurTaiko 请求失败（HTTP {response.status}），请稍后重试或导入 TJA。"
            )
        data = bytearray()
        async for part in response.content.iter_chunked(65536):
            if len(data) + len(part) > limit:
                raise Problem("下载内容超出大小限制。")
            data.extend(part)
        return bytes(data)


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(data)
    temp.replace(path)


def verify(data, sha, size):
    return len(data) == size and hashlib.sha256(data).hexdigest() == sha


def verified_chart(path, sha, size):
    try:
        if regular_file(path, MAX_TJA):
            data = path.read_bytes()
            if verify(data, sha, size):
                return data
    except OSError:
        pass
    return None


def resource(song, data):
    chart, _ = manifest_resources(song, data)
    return chart


class RecordingChanged(Problem):
    """The catalog and resource manifest refer to different recordings."""


def manifest_resources(song, data):
    """Resolve both descriptors from the same chart revision."""
    obj = json.loads(data)
    item = obj["resources"]["tja"]
    sha, size, path = item["sha256"], item["size"], item["path"]
    if (
        obj["chartId"] != song.uid
        or not re.fullmatch("[a-f0-9]{64}", sha)
        or not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)+" + sha + r"\.tja", path)
        or type(size) is not int
        or not 0 < size <= MAX_TJA
    ):
        raise Problem("云端谱面清单异常，已停止读取。")
    audio = obj["resources"].get("audio")
    if not isinstance(audio, dict):
        audio = {}
    if ("sha256" in audio or "size" in audio) and (
        (song.sha and audio.get("sha256") != song.sha)
        or (song.size and audio.get("size") != song.size)
    ):
        raise RecordingChanged("云端曲目与资源清单版本不一致，请更新曲库后重试。")
    return (sha, size, path), audio


def ogg_recording(song, audio):
    """Bind a complete OGG to a validated chart manifest, never its preview."""
    if not audio or audio.get("contentType", "audio/ogg") not in (
        "audio/ogg",
        "application/ogg",
        "application/octet-stream",
    ):
        return song
    recording = replace(song, sha=audio.get("sha256"), size=audio.get("size"))
    if not recording.has_recording:
        return song
    path = f"{RESOURCE_DIRS[song.source]}/{recording.sha}.ogg"
    if audio.get("path") != path:
        return song
    return replace(recording, ogg_path=path)


def distribution_root(value):
    """Accept HTTPS roots from the site, or loopback roots at a local test site."""
    if (
        not isinstance(value, str)
        or not value.endswith("/")
        or any(char in value for char in "?#\\")
    ):
        return None
    try:
        url = URL(value)
        if not url.host or url.user is not None or url.password is not None:
            return None
        if url.scheme == "https":
            return str(url)
        loopback = ("localhost", "127.0.0.1", "::1")
        if url.scheme == "http" and url.host in loopback and URL(SITE).host in loopback:
            return str(url)
    except ValueError:
        return None
    return None


REMOTE_ERRORS = (
    OSError,
    TimeoutError,
    aiohttp.ClientError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def trim_charts(base):
    used = 0
    charts = sorted(
        (p for p in base.glob("*.tja") if re.fullmatch("[a-f0-9]{32}", p.stem)),
        key=lambda p: p.stat().st_mtime_ns,
        reverse=True,
    )
    for index, chart in enumerate(charts):
        info = chart.with_suffix(".json")
        used += chart.stat().st_size + (info.stat().st_size if info.is_file() else 0)
        if index >= 128 or used > CHART_CACHE:
            chart.unlink(missing_ok=True)
            info.unlink(missing_ok=True)


def object_paths(base, song):
    yield base / "objects" / song.sha[:2] / song.sha
    yield base / RESOURCE_DIRS[song.source] / (song.sha + ".ogg")
    yield base / (song.sha + ".ogg")


def cached_object(base, song):
    if not base or not base.is_absolute():
        return None
    try:
        # Check known layouts immediately, even if the index predates this file.
        for path in object_paths(base, song):
            if exact_file(base, path, song) and audio_format(path):
                return path
    except OSError:
        pass
    return None


def mounted_recording(base, song):
    # The mount is supplied by the administrator. No paths from the public
    # manifest, the TJA or the browser are opened.
    if obj := cached_object(base, song):
        return obj
    for ext in AUDIO:
        path = base / (song.sha + ext)
        if exact_file(base, path, song):
            return path
    return None


class Library:
    def __init__(self, root: Path, audio_dir="", ourtaiko_audio_dir=""):
        self.root = root
        self.local = root / "songs"
        self.music = Path(audio_dir).expanduser() if audio_dir else root / "audio"
        mount = Path(ourtaiko_audio_dir).expanduser() if ourtaiko_audio_dir else None
        self.shared = mount if mount and mount.is_absolute() else None
        self._roots = None
        self._roots_lock = asyncio.Lock()
        self.songs = []
        self.expires = 0
        self.stale = False
        self.lock = asyncio.Lock()
        self.index = {}
        self.index_until = 0
        self.audio_lock = asyncio.Lock()

    async def catalog(self):
        async with self.lock:
            if time.monotonic() < self.expires:
                if not self.songs:
                    raise Problem("云端曲库暂时不可用，可直接导入 TJA 或演奏示例。")
                return self.songs
            path = self.root / "catalog.json"
            try:
                if (
                    not self.songs
                    and path.is_file()
                    and path.stat().st_size <= 32 << 20
                ):
                    try:
                        self.songs = await asyncio.to_thread(
                            lambda: decode_catalog(path.read_bytes())
                        )
                        age = time.time() - path.stat().st_mtime
                        if 0 <= age < TTL:
                            self.expires = time.monotonic() + TTL - age
                            return self.songs
                    except REMOTE_ERRORS:
                        pass
                data = await read_http(SITE + "/game/sources?parts=catalog", 32 << 20)
                self.songs = await asyncio.to_thread(decode_catalog, data)
                await asyncio.to_thread(save, path, data)
                self.expires = time.monotonic() + TTL
                self.stale = False
            except REMOTE_ERRORS as exc:
                self.expires = time.monotonic() + 60
                self.stale = True
                if not self.songs:
                    raise Problem(
                        "暂时无法获取 OurTaiko 曲库，可导入 TJA 或稍后重试。"
                    ) from exc
            return self.songs

    async def search(self, query="", source="all"):
        if (
            source not in (*SOURCES, "local", "all")
            or not isinstance(query, str)
            or len(query) > 128
        ):
            raise Problem("曲库或搜索词无效。")
        title, fallback = search_terms(query)
        q = key(title).lstrip("#")
        terms = (q, key(fallback)) if fallback else (q,)
        matches = []
        songs = []
        if source in ("all", "local") and not re.fullmatch(r"[of][0-9]{1,12}", q):
            songs = await asyncio.to_thread(local_catalog, self.local)
            if LOCAL_CODE.fullmatch(q.upper()):
                return [s for s in songs if s.code.casefold() == q]
            if q and (exact := [s for s in songs if q in s.names]):
                return exact
        if source != "local":
            try:
                songs.extend(await self.catalog())
            except Problem:
                if not songs:
                    raise
        for s in songs:
            if source != "all" and source != s.source:
                continue
            if q == s.code.casefold():
                return [s]
            if not q or any(
                t in name for name in (*s.names, key(s.subtitle)) for t in terms
            ):
                matches.append(s)
        if q:
            matches.sort(
                key=lambda s: (
                    0
                    if q in s.names
                    else 1
                    if any(n.startswith(q) for n in s.names)
                    else 2
                )
            )
        return matches

    def match_upload(self, data):
        """Only byte-identical charts can reuse a local recording. Never follow WAVE."""
        digest = hashlib.sha256(data).hexdigest()
        local = [s for s in local_catalog(self.local) if s.uid == digest]
        if local:
            return local[0] if len(local) == 1 else None
        # Use only already cached, catalog-bound chart manifests. Uploads never
        # trigger requests to the online catalog or distribution service.
        charts = self.root / "charts"
        if charts.is_symlink() or not charts.is_dir():
            return None
        catalog = self.songs
        path = self.root / "catalog.json"
        if not catalog:
            try:
                if not regular_file(path, 32 << 20):
                    return None
                catalog = decode_catalog(path.read_bytes())
            except REMOTE_ERRORS:
                return None
        by_id = {s.uid: s for s in catalog}
        matches = {}
        for info in charts.glob("*.json"):
            song = by_id.get(info.stem)
            if not song:
                continue
            try:
                if not regular_file(info, 262144):
                    continue
                (sha, size, _), audio = manifest_resources(song, info.read_bytes())
                if sha == digest and size == len(data):
                    recording = ogg_recording(song, audio)
                    if recording.has_recording:
                        matches[recording.sha] = recording
            except REMOTE_ERRORS:
                continue
        return next(iter(matches.values())) if len(matches) == 1 else None

    async def choose(self, query):
        if not query.strip():
            raise Problem("请指定歌名、曲库编号，或附带 TJA。")
        # Numeric IDs are scoped to each source. Do not mistake a duplicate
        # number for a unique song or choose the first library silently.
        number = key(query).lstrip("#")
        if re.fullmatch("[0-9]{1,12}", number):
            matches = [
                s for s in await self.catalog() if s.code[1:] == str(int(number))
            ]
        else:
            matches = await self.search(query)
            exact = [s for s in matches if key(query) in s.names]
            if exact:
                matches = exact
        if not matches:
            raise Problem("未找到曲目，请用 /ai 关键词 查找，或直接导入谱面。")
        if len(matches) > 1:
            raise Problem(
                "找到多首曲目，请用 /aiplay 编号 点歌。\n"
                + "\n".join(s.summary() for s in matches[:8])
            )
        return matches[0]

    async def fetch_resources(self, song, *, prepare=False):
        """Refresh the selected chart before playback, retrying one version race."""
        url = f"{SITE}/sources/{song.source}/charts/{song.uid}"
        for attempt in range(2):
            if prepare or attempt:
                current = json.loads(await read_http(url + "?by=id", 262144))
                song = song.with_details(current)
            manifest = await read_http(url + "/resources", 262144)
            try:
                chart, audio = manifest_resources(song, manifest)
                return song, manifest, chart, audio
            except RecordingChanged:
                if attempt:
                    raise

    async def distribution(self):
        """Resolve the player's mirror once and keep the canonical fallback."""
        async with self._roots_lock:
            if self._roots is None:
                try:
                    data = await asyncio.wait_for(
                        read_http(SITE + "/distribution/source", 16384), timeout=10
                    )
                    info = json.loads(data)
                    primary = distribution_root(info.get("baseUrl"))
                    fallback = distribution_root(info.get("canonicalBaseUrl")) or CDN
                    self._roots = (
                        tuple(dict.fromkeys((primary, fallback))) if primary else (CDN,)
                    )
                except REMOTE_ERRORS:
                    self._roots = (CDN,)
            return self._roots

    async def download_chart(self, name, sha, size):
        roots = await self.distribution()
        for root in roots:
            try:
                data = await read_http(root + name, size)
                if not verify(data, sha, size):
                    raise Problem("谱面校验失败，请稍后重试。")
                return data
            except REMOTE_ERRORS:
                if root == roots[-1]:
                    raise

    def cached_resources(self, song, *, offline=False):
        info = self.root / "charts" / (song.uid + ".json")
        try:
            if regular_file(info, 262144) and (
                offline or 0 <= time.time() - info.stat().st_mtime < TTL
            ):
                return manifest_resources(song, info.read_bytes())
        except REMOTE_ERRORS:
            # The catalog can advance while a previous manifest is still fresh.
            pass
        return None

    async def chart(self, song):
        data, _ = await self.playable(song, refresh=False)
        return data

    async def playable(self, song, *, refresh=True):
        """Pair verified TJA bytes with the recording named by that same manifest."""
        if song.source == "local":
            return await asyncio.to_thread(self.local_chart, song), song
        base = self.root / "charts"
        path = base / f"{song.uid}.tja"
        info = base / f"{song.uid}.json"
        try:
            if not refresh or self.stale:
                cached = await self.cached_playable(song, path, offline=self.stale)
                if cached:
                    return cached
            try:
                song, manifest, (sha, size, name), audio = await self.fetch_resources(
                    song, prepare=refresh
                )
            except (aiohttp.ClientError, OSError, TimeoutError):
                cached = await self.cached_playable(song, path, offline=True)
                if cached:
                    return cached
                raise
            data = await asyncio.to_thread(verified_chart, path, sha, size)
            if data is None:
                data = await self.download_chart(name, sha, size)
                await asyncio.to_thread(save, path, data)
            save(info, manifest)
            await asyncio.to_thread(trim_charts, base)
            if refresh:
                for index, entry in enumerate(self.songs):
                    if entry.uid == song.uid and entry.source == song.source:
                        self.songs[index] = song
                        break
            return data, ogg_recording(song, audio)
        except Problem:
            raise
        except REMOTE_ERRORS as exc:
            raise Problem("未能取得云端谱面，请稍后重试或导入 TJA。") from exc

    async def cached_playable(self, song, path, *, offline):
        cached = self.cached_resources(song, offline=offline)
        if cached:
            (sha, size, _), audio = cached
            data = await asyncio.to_thread(verified_chart, path, sha, size)
            if data is not None:
                return data, ogg_recording(song, audio)
        return None

    def local_chart(self, song):
        if LOCAL_CODE.fullmatch(song.code) and not self.local.is_symlink():
            path = self.local / (song.code + ".tja")
            try:
                if regular_file(path, MAX_TJA):
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() == song.uid:
                        return data
            except OSError:
                pass
        raise Problem("本地谱面已变更或不可用，请重新选曲。")

    async def soundtrack(self, song, game_cache=None, *, refresh=False):
        # The panel and the render worker share a single metadata index.
        async with self.audio_lock:
            if refresh:
                self.index_until = 0
            return await asyncio.to_thread(self.audio, song, game_cache)

    def audio(self, song, game_cache=None):
        """Use a trusted pair or the catalog recording's identity, never a title or WAVE."""
        if song.source == "local":
            try:
                self.local_chart(song)
                return paired_audio(self.local / (song.code + ".tja"))
            except (OSError, Problem):
                return None
        if not song.has_recording:
            return None
        if obj := cached_object(self.music, song):
            return obj
        default = self.root / "audio"
        if (
            self.music != default
            and not default.is_symlink()
            and (obj := cached_object(default, song))
        ):
            return obj
        if time.monotonic() >= self.index_until:
            index = {}
            for base in dict.fromkeys((self.music, self.root / "audio", self.local)):
                if not base.is_absolute() or not base.is_dir():
                    continue
                # Preserve existing administrator-selected library aliases.
                if base != self.music and base.is_symlink():
                    continue
                for root, dirs, names in os.walk(base, followlinks=False):
                    dirs[:] = [d for d in dirs if not d.startswith(".")]
                    for name in names:
                        file = Path(root) / name
                        if file.suffix.lower() not in AUDIO or file.is_symlink():
                            continue
                        try:
                            index.setdefault(file.stat().st_size, []).append(
                                (base, file)
                            )
                        except OSError:
                            pass
            self.index = index
            self.index_until = time.monotonic() + 300
        for base, path in self.index.get(song.size, []):
            if exact_file(base, path, song):
                return path
        caches = game_cache if isinstance(game_cache, tuple) else (game_cache,)
        for base in caches:
            if obj := cached_object(base, song):
                return obj
        return None

    async def with_recording(self, song, *, refresh=False, offline=False):
        """Complete partial catalog metadata and resolve the selected OGG."""
        if song.source not in SOURCES:
            return song
        audio = await self._audio_resource(song, refresh=refresh, offline=offline)
        return ogg_recording(song, audio)

    async def _audio_resource(self, song, *, refresh=False, offline=False):
        """Read only the full recording's metadata from a chart-bound manifest."""
        if song.source not in SOURCES or not re.fullmatch("[0-9a-f]{32}", song.uid):
            return None
        if not refresh and (cached := self.cached_resources(song, offline=offline)):
            return cached[1]
        if offline:
            return None
        try:
            _, _, _, audio = await asyncio.wait_for(
                self.fetch_resources(song), timeout=8
            )
            return audio
        except REMOTE_ERRORS:
            # A secondary music source must not prevent a drum-only render.
            return None

    async def shared_audio(self, song, *, refresh=False, offline=False):
        """Read a verified recording from the administrator's local mount."""
        if not self.shared or not self.shared.is_absolute() or not song.has_recording:
            return None
        if not song.ogg_path:
            audio = await self._audio_resource(song, refresh=refresh, offline=offline)
            if (
                not audio
                or audio.get("sha256") != song.sha
                or type(audio.get("size")) is not int
                or audio["size"] != song.size
            ):
                return None
        return await asyncio.to_thread(mounted_recording, self.shared, song)
