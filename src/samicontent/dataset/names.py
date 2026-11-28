"""Нормалізація назв товарів: літери-двійники, опечатки, формулювання боковин, загальні прикметники."""

import re

_LAT2CYR = str.maketrans("ABCEHIKMOPTXaceiopxy", "АВСЕНІКМОРТХасеіорху")
_CYR = re.compile(r"[а-яіїєґА-ЯІЇЄҐ]")
_WORD = re.compile(r"[\w'-]+")

_PHRASES = [
    (re.compile(r"\b(?:із|з)\s+(?:однією|одною)\s+боковиною\b"), "1 боковина"),
    (re.compile(r"\b(?:із|з)\s+двома\s+боковинами\b"), "2 боковини"),
]
_TYPOS = {"рогошка": "рогожка"}
# Загальні прикметники не відрізняють товари; іменники типу (диван, крісло, стілець) і висота
# (барний / напівбарний / обідній) — відрізняють, їх не прибираємо.
_DROP = {"прямий", "офісний", "м'яке", "мяке"}


def _fix_word(word: str) -> str:
    return word.translate(_LAT2CYR) if _CYR.search(word) else word


def normalize_name(name: str) -> str:
    s = name.replace("’", "'").replace("ʼ", "'")
    s = " ".join(_fix_word(w) for w in s.split())
    s = s.lower()
    for pattern, repl in _PHRASES:
        s = pattern.sub(repl, s)
    words = [_TYPOS.get(w, w) for w in _WORD.findall(s)]
    return " ".join(w for w in words if w not in _DROP)


def tokens(name: str) -> set[str]:
    return set(normalize_name(name).split())
