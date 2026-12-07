"""Build the README's "How it works" images from how-it-works.html.

The page is wrapped in an SVG <foreignObject>, so each image is a few kilobytes of
text rather than a raster: the repository's history budget (issue #423) has no room
for megabyte PNGs. One SVG is written per theme and layout, and README.md selects
among them with <picture>.

    python docs/assets/build_how_it_works.py

The heights are the rendered height of <main> in each layout. After changing the
page's content, open it in a browser, read the new heights and update SIZES.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "how-it-works.html"
# layout -> (file suffix, width, height) of the rendered <main>
SIZES = {"wide": ("", 1280, 1082), "stack": ("-narrow", 440, 3123)}
# Room for a platform whose fallback font wraps one line more than the measured one.
SLACK = 24
# The wrapper replaces <body>; the page chrome around <main> is dropped.
OVERRIDES = (
    ".hiw { padding:0 !important; background:none !important }\n"
    "  main { margin:0 !important; box-shadow:none !important }"
)


def build(theme: str, layout: str) -> str:
    page = SOURCE.read_text(encoding="utf-8")
    style = re.search(r"<style>\n(.*?)</style>", page, re.DOTALL)
    main = re.search(r"<main>.*?</main>", page, re.DOTALL)
    if style is None or main is None:
        raise SystemExit(f"{SOURCE.name}: expected one <style> and one <main>")
    css = re.sub(r"(?m)^(\s*(?:\[[^\]]+\] )?)body \{", r"\1.hiw {", style.group(1))
    body = main.group(0).replace("<br>", "<br/>")
    body = body.replace("<svg viewBox", '<svg xmlns="http://www.w3.org/2000/svg" viewBox')
    _, width, height = SIZES[layout]
    height += SLACK
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="How Constructicon works">\n'
        '<foreignObject width="100%" height="100%">\n'
        f'<div xmlns="http://www.w3.org/1999/xhtml" class="hiw" data-theme="{theme}" '
        f'data-layout="{layout}">\n'
        f"<style>\n{css}  {OVERRIDES}\n</style>\n{body}\n</div>\n</foreignObject>\n</svg>\n"
    )


def main() -> None:
    for layout, (suffix, _, _) in SIZES.items():
        for theme in ("dark", "light"):
            svg = build(theme, layout)
            ET.fromstring(svg)  # an <img> renders nothing if the SVG is not well-formed XML
            target = HERE / f"how-it-works{suffix}-{theme}.svg"
            target.write_text(svg, encoding="utf-8", newline="\n")
            print(f"{target.name}: {len(svg.encode('utf-8'))} bytes")


if __name__ == "__main__":
    main()
