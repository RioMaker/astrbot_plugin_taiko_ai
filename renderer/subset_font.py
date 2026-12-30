"""Build the optional UI font once with FontTools, outside the runtime."""

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]


def build(source):
    chars = set(range(32, 256)) | set(range(0x3000, 0x3100))
    for filename in (
        "stage.py",
        "playback.py",
        "hud.py",
        "result.py",
        "assets/open_ui/single.json",
        "festival.py",
        "chart.py",
        "credits.py",
        "songbook.py",
        "songcard.py",
        "ourtaiko.py",
        "performance.py",
        "assets/demo.tja",
    ):
        chars.update(map(ord, (ROOT / filename).read_text("utf-8")))
    font = TTFont(source, recalcTimestamp=False)
    options = subset.Options()
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    options.hinting = False
    options.layout_features = ["kern"]
    keep = subset.Subsetter(options=options)
    keep.populate(unicodes=chars)
    keep.subset(font)
    # Retain the copyright, authors and OFL, give the derivative its own family.
    names = font["name"]
    for key, value in {
        1: "Taiko AI Compact",
        2: "Regular",
        3: "Taiko AI Compact 1.0",
        4: "Taiko AI Compact",
        5: "Version 1.0",
        6: "TaikoAICompact",
        16: "Taiko AI Compact",
        17: "Regular",
    }.items():
        names.removeNames(nameID=key)
        names.setName(value, key, 3, 1, 1033)
    font.save(ROOT / "assets/TaikoAICompact.ttf")
    coverage = "".join(chr(i) for i in sorted(font.getBestCmap()) if i >= 127)
    (ROOT / "assets/glyphs.txt").write_text(coverage + "\n", encoding="utf-8")


if __name__ == "__main__":
    build(sys.argv[1])
