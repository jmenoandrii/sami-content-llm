"""Скіл (SKILL.md) як додаткові правила в системному запиті — лише для моделі-вчителя."""

import re
from pathlib import Path

_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
SKILL_HEADING = "## Правила SEO-тексту"


def load_skill(path: Path) -> str:
    text = Path(path).read_text(encoding="utf-8")
    return _FRONTMATTER.sub("", text, count=1).strip()
