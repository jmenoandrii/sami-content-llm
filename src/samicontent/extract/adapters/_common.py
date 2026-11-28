"""Спільні помічники адаптерів."""

import re

from selectolax.lexbor import LexborNode

from ..generic import _clean

_TOOLTIP_TAIL = re.compile(r"\s+i$")


def clean_key(text: str) -> str:
    """Назва характеристики без двокрапки в кінці й без маркера підказки «i»."""
    return _TOOLTIP_TAIL.sub("", _clean(text).rstrip(":").strip())


def node_lines(node: LexborNode, drop_first: tuple[str, ...] = ()) -> list[str]:
    """Текст блоку рядками; порожні рядки прибрано, службові заголовки на початку й у кінці відкинуто."""
    lines = [_clean(line) for line in node.text(separator="\n").splitlines()]
    lines = [line for line in lines if line]
    while lines and lines[0] in drop_first:
        lines = lines[1:]
    while lines and lines[-1] in drop_first:
        lines = lines[:-1]
    return lines


def pairs_from_items(items: list[LexborNode]) -> dict[str, str]:
    """Пари «назва — значення» з елементів, що мають рівно два дочірні елементи."""
    specs: dict[str, str] = {}
    for item in items:
        kids = [k for k in item.iter() if k.tag != "-text"]
        if len(kids) == 2:
            key, value = clean_key(kids[0].text()), _clean(kids[1].text())
            if key and value and key not in specs:
                specs[key] = value
    return specs
