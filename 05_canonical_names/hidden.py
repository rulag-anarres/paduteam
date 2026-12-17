"""Names that must never appear in what is computed or published, replaced by the name to show.

They are listed in .hidden-names.txt at the root of the project, which is not published (.gitignore):

    Name to show = name to hide | other name to hide

A civil name read in a video description is a typical case: the site keeps the pseudonym. Without
the file nothing is replaced. Names are matched without case, whatever separates their words.
"""
from __future__ import annotations

import re
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / ".hidden-names.txt"
_rules: list[tuple[re.Pattern, str]] | None = None


def rules() -> list[tuple[re.Pattern, str]]:
    global _rules
    if _rules is None:
        found = []
        if FILE.exists():
            for line in FILE.read_text(encoding="utf-8").splitlines():
                line = line.split("#")[0].strip()
                if "=" in line:
                    show, hide = line.split("=", 1)
                    found += [(name.strip(), show.strip()) for name in hide.split("|") if name.strip()]
        found.sort(key=lambda r: -len(r[0]))  # a full name before its surname alone
        _rules = [(re.compile(r"(?<!\w)" + r"[\s\-_.]+".join(map(re.escape, name.split())) + r"(?!\w)", re.I), show) for name, show in found]
    return _rules


def scrub(text: str) -> str:
    """The text with every hidden name replaced by the name to show."""
    for pattern, show in rules():
        text = pattern.sub(show, text)
    return text
