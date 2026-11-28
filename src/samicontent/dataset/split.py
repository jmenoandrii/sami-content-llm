"""Розбиття train / val / test за сімействами моделей і звіт про витік."""

import random
from collections import Counter, defaultdict

from pydantic import BaseModel

from .catalog import CatalogProduct
from .clean import model_key

SPLITS = ("train", "val", "test")


def split(
    products: list[CatalogProduct],
    ref_ids: list[int],
    style_ids: list[int],
    seed: int = 71,
    ratios: tuple[float, float, float] = (0.8, 0.1, 0.1),
    val_refs: int = 8,
    texts: dict[int, str] | None = None,
    dup_threshold: float = 0.5,
    ref_groups: dict[int, str] | None = None,
    max_eval_group_share: float = 0.25,
) -> dict[str, list[int]]:
    """Сімейство (model_key) потрапляє лише в одну вибірку.

    - сімейства зразків стилю → train (вони вже є в запиті вчителя);
    - решта сімейств з еталонними текстами → val (≈ val_refs еталонів) або test;
    - інші сімейства — детерміновано за seed, жадібно до найбільшого дефіциту за ratios.
    Якщо передано texts, решта сімейств з майже однаковими текстами (частка спільних 8-грамів
    ≥ dup_threshold хоча б в один бік) об'єднуються в одну групу — шаблонні описи не розходяться між вибірками.
    val-еталони розподіляються між групами еталону (ref_groups) пропорційно; групи, більші за
    max_eval_group_share від цільового розміру val/test, ідуть у train, щоб eval не складався з одного шаблону.
    Повертає train/val/test, а також ref_val, ref_test, style (id еталонів).
    """
    family_of = {p.id_product: model_key(p) for p in products}
    # еталонні сімейства та сімейства зразків стилю групуються лише за model_key: їхня ціль — еталонний текст
    pinned = {family_of[i] for i in [*ref_ids, *style_ids] if i in family_of}
    group_of = _groups(family_of, texts or {}, dup_threshold, pinned)
    families: dict[str, list[int]] = defaultdict(list)
    key_of: dict[int, str] = {}
    for p in products:
        key_of[p.id_product] = k = group_of[family_of[p.id_product]]
        families[k].append(p.id_product)

    style_keys = {key_of[i] for i in style_ids if i in key_of}
    refs_by_key: dict[str, list[int]] = defaultdict(list)
    for i in ref_ids:
        if i in key_of and key_of[i] not in style_keys:
            refs_by_key[key_of[i]].append(i)

    assigned: dict[str, str] = {k: "train" for k in style_keys}
    rng = random.Random(seed)
    ref_keys = sorted(refs_by_key)
    rng.shuffle(ref_keys)
    group_of_key = {k: (ref_groups or {}).get(refs_by_key[k][0], "") for k in ref_keys}
    quota = _quotas(Counter(group_of_key[k] for k in ref_keys for _ in refs_by_key[k]), val_refs)
    for k in ref_keys:
        g, n = group_of_key[k], len(refs_by_key[k])
        if n <= quota[g]:
            assigned[k] = "val"
            quota[g] -= n
        else:
            assigned[k] = "test"

    total = len(products)
    target = dict(zip(SPLITS, (r * total for r in ratios)))
    size = {s: 0 for s in SPLITS}
    for k, s in assigned.items():
        size[s] += len(families[k])
    rest = sorted(k for k in families if k not in assigned)
    rng.shuffle(rest)
    rest.sort(key=lambda k: -len(families[k]))  # великі групи першими, порядок рівних — за seed
    cap = max_eval_group_share * min(target["val"], target["test"])
    for k in rest:
        if len(families[k]) > cap:
            assigned[k] = "train"
            size["train"] += len(families[k])
            continue
        s = max(SPLITS, key=lambda name: (target[name] - size[name]) / max(target[name], 1e-9))
        assigned[k] = s
        size[s] += len(families[k])

    out: dict[str, list[int]] = {s: [] for s in SPLITS}
    for p in products:
        out[assigned[key_of[p.id_product]]].append(p.id_product)
    out["ref_val"] = sorted(i for k in refs_by_key if assigned[k] == "val" for i in refs_by_key[k])
    out["ref_test"] = sorted(i for k in refs_by_key if assigned[k] == "test" for i in refs_by_key[k])
    out["style"] = list(style_ids)
    return out


def _quotas(counts: Counter, total: int) -> dict[str, int]:
    """Розподіл total пропорційно counts (метод найбільших залишків, рівні — за назвою групи)."""
    n = sum(counts.values())
    if not n:
        return defaultdict(int)
    raw = {g: total * c / n for g, c in counts.items()}
    out = {g: int(v) for g, v in raw.items()}
    for g in sorted(raw, key=lambda g: (-(raw[g] - out[g]), g))[: total - sum(out.values())]:
        out[g] += 1
    return defaultdict(int, out)


def _groups(family_of: dict[int, str], texts: dict[int, str], threshold: float, pinned: set[str]) -> dict[str, str]:
    """model_key → представник групи (union-find за парами з близькими текстами)."""
    parent = {k: k for k in family_of.values()}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    if texts:
        free = [i for i, k in family_of.items() if k not in pinned]
        for i, j in _similar_pairs(texts, free, threshold):
            a, b = find(family_of[i]), find(family_of[j])
            if a != b:
                parent[max(a, b)] = min(a, b)
    return {k: find(k) for k in parent}


def _similar_pairs(texts: dict[int, str], ids: list[int], threshold: float, n: int = 8) -> list[tuple[int, int]]:
    shingles = {i: _shingles(texts.get(i, ""), n) for i in ids}
    index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for i, sh in shingles.items():
        for g in sh:
            index[g].append(i)
    pairs = []
    for i, sh in shingles.items():
        if not sh:
            continue
        hits: dict[int, int] = defaultdict(int)
        for g in sh:
            for j in index[g]:
                if j != i:
                    hits[j] += 1
        pairs += [(i, j) for j, c in hits.items() if c / len(sh) >= threshold]
    return pairs


class NgramPair(BaseModel):
    test_id: int
    train_id: int
    overlap: float  # частка 8-грамів тексту з eval, що є в тексті з train


class LeakageReport(BaseModel):
    shared_keys: dict[str, list[str]]
    ngram_pairs: list[NgramPair]


def _shingles(text: str, n: int) -> set[tuple[str, ...]]:
    words = text.casefold().split()
    return {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}


def leakage_report(
    splits: dict[str, list[int]],
    texts: dict[int, str],
    keys: dict[int, str],
    n: int = 8,
    threshold: float = 0.5,
) -> LeakageReport:
    """Спільні model_key між вибірками і пари текстів (val/test ↔ train) зі збігом n-грамів ≥ threshold."""
    shared: dict[str, list[str]] = {}
    sets = {s: {keys[i] for i in splits.get(s, [])} for s in SPLITS}
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        common = sorted(sets[a] & sets[b])
        if common:
            shared[f"{a}/{b}"] = common

    train = [(i, _shingles(texts.get(i, ""), n)) for i in splits.get("train", [])]
    train = [(i, sh) for i, sh in train if sh]
    index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for i, sh in train:
        for g in sh:
            index[g].append(i)
    pairs: list[NgramPair] = []
    for i in splits.get("val", []) + splits.get("test", []):
        sh = _shingles(texts.get(i, ""), n)
        if not sh:
            continue
        hits: dict[int, int] = defaultdict(int)
        for g in sh:
            for j in index.get(g, ()):
                hits[j] += 1
        for j, c in sorted(hits.items()):
            if c / len(sh) >= threshold:
                pairs.append(NgramPair(test_id=i, train_id=j, overlap=round(c / len(sh), 3)))
    return LeakageReport(shared_keys=shared, ngram_pairs=pairs)


def flagged_eval_ids(report: LeakageReport, ref_ids: list[int]) -> list[int]:
    """Товари val/test (не еталон), чий текст близький до train: їх не беруть в автоматичну оцінку."""
    refs = set(ref_ids)
    return sorted({p.test_id for p in report.ngram_pairs} - refs)
