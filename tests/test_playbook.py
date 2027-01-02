"""The playbook stays one short page, and each of its signs shows where it was learned.

The page says why this is a test: notes do not last here.
"""

from __future__ import annotations

import re
from pathlib import Path

PAGE = Path(__file__).parents[1] / "docs/PLAYBOOK.md"
WORDS = 1250
SOURCE = re.compile(r"\]\(https://github\.com/sushiHex/constructicon/(?:issues|pull)/\d+")


def test_the_playbook_stays_short() -> None:
    shown = re.sub(r"\]\([^)]*\)", "]", PAGE.read_text(encoding="utf-8"))

    assert len(shown.split()) <= WORDS, "a new line takes the place of the weakest one"


def test_each_sign_shows_where_it_was_learned() -> None:
    _, _, rest = PAGE.read_text(encoding="utf-8").partition("\n## When you notice this\n")
    signs, _, _ = rest.partition("\n## ")

    for sign in signs.strip().split("\n\n"):
        assert sign.startswith("**"), sign
        assert SOURCE.search(sign), sign
