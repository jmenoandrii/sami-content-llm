"""Еталонні тексти магазину: розбір трьох форматів файлів і зіставлення з товарами каталогу."""

import re
from pathlib import Path

from pydantic import BaseModel

from .names import tokens


class RefText(BaseModel):
    group: str
    name: str
    full: str
    short: str | None = None


class RefMatch(BaseModel):
    ref: RefText
    id_product: int | None
    candidates: list[int]


_NUMBERED = re.compile(r"^\s*\d+\.\s+(.+?)\s*$")
_GROUP_TYPES = {"sofa": "диван", "chair": "стілець", "stool": "стілець"}


def _entries(text: str) -> list[tuple[str | None, str]]:
    """(назва | None, текст) у порядку файлу для одного з трьох форматів."""
    lines = text.splitlines()
    if any(_NUMBERED.match(l) for l in lines):
        out: list[tuple[str | None, str]] = []
        for line in lines:
            m = _NUMBERED.match(line)
            if m:
                out.append((m.group(1), ""))
            elif out and line.strip():
                name, body = out[-1]
                out[-1] = (name, f"{body} {line.strip()}".strip())
        return out
    rows = [l.strip() for l in lines if l.strip()]
    if rows[:2] == ["Назва", "Короткий опис"]:
        rows = rows[2:]
        return [(rows[i], rows[i + 1]) for i in range(0, len(rows) - 1, 2)]
    if rows and all(":" in r and len(r.split(":", 1)[0]) <= 80 for r in rows):
        return [(r.split(":", 1)[0].strip(), r.split(":", 1)[1].strip()) for r in rows]
    return [(None, p.strip()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def _group(stem: str, kind: str) -> str:
    parts = [p for p in stem.split("-") if p != kind]
    return "-".join(parts)


def _pair(full: list[tuple[str | None, str]], short: list[tuple[str | None, str]], group: str) -> list[RefText]:
    short_by_name = {tuple(sorted(tokens(n))): t for n, t in short if n}
    by_name = [short_by_name.get(tuple(sorted(tokens(n)))) if n else None for n, _ in full]
    if None in by_name and len(full) == len(short):
        by_name = [t for _, t in short]  # назви не збігаються — пара за порядком
    refs = []
    for i, (name, body) in enumerate(full):
        if name is None:
            name = short[i][0] if i < len(short) and short[i][0] else f"{group}#{i + 1}"
        refs.append(RefText(group=group, name=name, full=body, short=by_name[i] if i < len(by_name) else None))
    return refs


def parse_reference(directory: Path) -> list[RefText]:
    files = {p.stem: p for p in sorted(Path(directory).glob("*.md"))}
    refs: list[RefText] = []
    for stem, path in files.items():
        if "full" not in stem.split("-"):
            continue
        group = _group(stem, "full")
        short_path = next((p for s, p in files.items() if "short" in s.split("-") and _group(s, "short") == group), None)
        full = _entries(path.read_text(encoding="utf-8"))
        short = _entries(short_path.read_text(encoding="utf-8")) if short_path else []
        refs += _pair(full, short, group)
    return refs


def _group_type(group: str) -> str | None:
    return next((t for key, t in _GROUP_TYPES.items() if key in group), None)


def match_reference(refs: list[RefText], products: list[tuple[int, str]], manual: dict[str, int]) -> list[RefMatch]:
    product_tokens = [(pid, tokens(name)) for pid, name in products]
    out = []
    for ref in refs:
        if ref.name in manual:
            out.append(RefMatch(ref=ref, id_product=manual[ref.name], candidates=[manual[ref.name]]))
            continue
        want = tokens(ref.name)
        found = [pid for pid, t in product_tokens if t == want]
        if not found:
            found = [pid for pid, t in product_tokens if want <= t and len(t - want) <= 1]
        if len(found) > 1 and (kind := _group_type(ref.group)):
            typed = [pid for pid in found if kind in dict(product_tokens)[pid]]
            found = typed or found
        out.append(RefMatch(ref=ref, id_product=found[0] if len(found) == 1 else None, candidates=found))
    return out
