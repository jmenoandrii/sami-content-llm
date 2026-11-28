"""Експорт каталогу з копії БД магазину: товари, характеристики, теги; довідники дозволених значень."""

import re
from collections import Counter, defaultdict

from pydantic import BaseModel, Field

from ..schemas import FeatureAssignment, FeatureOption, FeatureValueOption
from .db import TABLE_PREFIX as P


class CatalogProduct(BaseModel):
    id_product: int
    name: str
    brand: str | None = None
    supplier: str | None = None
    category: str | None = None
    active: bool = True
    description: str = ""
    description_short: str = ""
    meta_title: str = ""
    meta_description: str = ""
    tags: list[str] = Field(default_factory=list)
    features: list[FeatureAssignment] = Field(default_factory=list)
    feature_values: dict[str, str] = Field(default_factory=dict)
    # для довідника дозволених значень (зберігаються в JSONL, щоб його можна було відновити)
    feature_names: dict[int, str] = Field(default_factory=dict)
    value_names: dict[int, str] = Field(default_factory=dict)


PRODUCTS_SQL = f"""
SELECT p.id_product, pl.name, m.name AS brand, s.name AS supplier, cl.name AS category, p.active,
       pl.description, pl.description_short, pl.meta_title, pl.meta_description
FROM {P}product p
JOIN {P}product_lang pl ON pl.id_product = p.id_product AND pl.id_lang = %(lang)s AND pl.id_shop = %(shop)s
LEFT JOIN {P}manufacturer m ON m.id_manufacturer = p.id_manufacturer
LEFT JOIN {P}supplier s ON s.id_supplier = p.id_supplier
LEFT JOIN {P}category_lang cl ON cl.id_category = p.id_category_default AND cl.id_lang = %(lang)s AND cl.id_shop = %(shop)s
ORDER BY p.id_product
"""

FEATURES_SQL = f"""
SELECT fp.id_product, fp.id_feature, fl.name AS feature, fp.id_feature_value, fvl.value
FROM {P}feature_product fp
JOIN {P}feature_lang fl ON fl.id_feature = fp.id_feature AND fl.id_lang = %(lang)s
JOIN {P}feature_value_lang fvl ON fvl.id_feature_value = fp.id_feature_value AND fvl.id_lang = %(lang)s
ORDER BY fp.id_product, fp.id_feature, fp.id_feature_value
"""

TAGS_SQL = f"""
SELECT pt.id_product, t.name
FROM {P}product_tag pt
JOIN {P}tag t ON t.id_tag = pt.id_tag
WHERE pt.id_lang = %(lang)s
ORDER BY pt.id_product, t.id_tag
"""


def _s(value) -> str:
    return value or ""


def rows_to_products(products: list[dict], features: list[dict], tags: list[dict]) -> list[CatalogProduct]:
    feats: dict[int, list[dict]] = defaultdict(list)
    for row in features:
        feats[int(row["id_product"])].append(row)
    tag_map: dict[int, list[str]] = defaultdict(list)
    for row in tags:
        tag_map[int(row["id_product"])].append(row["name"])

    out = []
    for row in products:
        pid = int(row["id_product"])
        readable: dict[str, list[str]] = {}
        for f in feats[pid]:
            readable.setdefault(f["feature"], []).append(f["value"])
        out.append(
            CatalogProduct(
                id_product=pid,
                name=row["name"],
                brand=row["brand"] or None,
                supplier=row["supplier"] or None,
                category=row["category"] or None,
                active=bool(row["active"]),
                description=_s(row["description"]),
                description_short=_s(row["description_short"]),
                meta_title=_s(row["meta_title"]),
                meta_description=_s(row["meta_description"]),
                tags=tag_map[pid],
                features=[FeatureAssignment(id_feature=int(f["id_feature"]), id_feature_value=int(f["id_feature_value"])) for f in feats[pid]],
                feature_values={k: "; ".join(v) for k, v in readable.items()},
                feature_names={int(f["id_feature"]): f["feature"] for f in feats[pid]},
                value_names={int(f["id_feature_value"]): f["value"] for f in feats[pid]},
            )
        )
    return out


def allowed_features_by_category(products: list[CatalogProduct]) -> dict[str, list[FeatureOption]]:
    values: dict[str, dict[int, dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
    names: dict[int, str] = {}
    for p in products:
        cat = p.category or ""
        for f in p.features:
            values[cat][f.id_feature][f.id_feature_value] = p.value_names[f.id_feature_value]
            names[f.id_feature] = p.feature_names[f.id_feature]
    result: dict[str, list[FeatureOption]] = {}
    for p in products:
        cat = p.category or ""
        result.setdefault(cat, [])
    for cat, by_feature in values.items():
        result[cat] = [
            FeatureOption(
                id_feature=fid,
                name=names[fid],
                values=[FeatureValueOption(id_feature_value=vid, value=v) for vid, v in sorted(vals.items(), key=lambda x: x[1])],
            )
            for fid, vals in sorted(by_feature.items())
        ]
    return result


MIN_COVERAGE = 0.05
MAX_CLOSED_VALUES = 15
MIN_VALUE_REUSE = 2.0
# колір тканини задається комбінаціями та палітрою, не текстом опису
EXCLUDED_FEATURE_PREFIXES = ("колір ткан",)
_NUMERIC = re.compile(r"^\d+([.,]\d+)?(\s*[×x\-]\s*\d+([.,]\d+)?)*(\s*(см|мм|кг|м)\.?)?$", re.IGNORECASE)
_NUMERIC_SHARE = 0.8


def _is_numeric(values: list[str]) -> bool:
    return sum(1 for v in values if _NUMERIC.match(v.strip())) / len(values) >= _NUMERIC_SHARE


def prompt_features_by_category(
    products: list[CatalogProduct],
    min_coverage: float = MIN_COVERAGE,
    max_closed_values: int = MAX_CLOSED_VALUES,
    min_value_reuse: float = MIN_VALUE_REUSE,
) -> dict[str, list[FeatureOption]]:
    """Словник характеристик для запиту моделі: без рідкісних і тканинних, з поділом на закриті/відкриті.

    Покриття рахується серед товарів категорії, що мають хоч одну характеристику.
    Відкрита — числова або з багатьма/неповторюваними значеннями; її значення лишаються для зіставлення.
    """
    full = allowed_features_by_category(products)
    with_features: Counter = Counter()
    coverage: dict[str, Counter] = defaultdict(Counter)
    uses: dict[str, Counter] = defaultdict(Counter)
    for p in products:
        cat = p.category or ""
        if p.features:
            with_features[cat] += 1
        coverage[cat].update({f.id_feature for f in p.features})
        uses[cat].update(f.id_feature for f in p.features)

    result: dict[str, list[FeatureOption]] = {}
    for cat, options in full.items():
        kept = []
        for opt in options:
            if opt.name.casefold().startswith(EXCLUDED_FEATURE_PREFIXES):
                continue
            if coverage[cat][opt.id_feature] / max(with_features[cat], 1) < min_coverage:
                continue
            values = [v.value for v in opt.values]
            reuse = uses[cat][opt.id_feature] / len(values)
            closed = not _is_numeric(values) and len(values) <= max_closed_values and reuse >= min_value_reuse
            kept.append(opt.model_copy(update={"kind": "closed" if closed else "open"}))
        result[cat] = kept
    return result


def allowed_tags_by_category(products: list[CatalogProduct]) -> dict[str, list[str]]:
    tags: dict[str, set[str]] = defaultdict(set)
    for p in products:
        tags[p.category or ""].update(p.tags)
    return {cat: sorted(t) for cat, t in tags.items()}


def export_catalog(conn, id_lang: int = 1, id_shop: int = 1) -> list[CatalogProduct]:
    params = {"lang": id_lang, "shop": id_shop}
    with conn.cursor() as cur:
        cur.execute(PRODUCTS_SQL, params)
        products = cur.fetchall()
        cur.execute(FEATURES_SQL, params)
        features = cur.fetchall()
        cur.execute(TAGS_SQL, params)
        tags = cur.fetchall()
    return rows_to_products(products, features, tags)
