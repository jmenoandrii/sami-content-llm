from samicontent.dataset.catalog import (
    CatalogProduct,
    allowed_features_by_category,
    allowed_tags_by_category,
    prompt_features_by_category,
    rows_to_products,
)
from samicontent.schemas import FeatureAssignment

PRODUCTS = [
    {"id_product": 1, "name": "Диван МОДЕРН, букле", "brand": "Дизайн Сервіс", "supplier": "ДС", "category": "Дивани",
     "active": 1, "description": "<p>Опис</p>", "description_short": "<p>Коротко</p>", "meta_title": None, "meta_description": ""},
    {"id_product": 2, "name": "Диван АСТОН, екошкіра", "brand": None, "supplier": None, "category": "Дивани",
     "active": 0, "description": None, "description_short": None, "meta_title": "", "meta_description": None},
    {"id_product": 3, "name": "Стілець KEN", "brand": "AMF", "supplier": None, "category": "Офісні стільці",
     "active": 1, "description": "", "description_short": "", "meta_title": "", "meta_description": ""},
]
FEATURES = [
    {"id_product": 1, "id_feature": 7, "feature": "Матеріал оббивки", "id_feature_value": 70, "value": "Букле"},
    {"id_product": 1, "id_feature": 8, "feature": "Колір каркаса", "id_feature_value": 80, "value": "Чорний"},
    {"id_product": 1, "id_feature": 8, "feature": "Колір каркаса", "id_feature_value": 81, "value": "Білий"},
    {"id_product": 2, "id_feature": 7, "feature": "Матеріал оббивки", "id_feature_value": 71, "value": "Екошкіра"},
    {"id_product": 3, "id_feature": 9, "feature": "Механізм", "id_feature_value": 90, "value": "Гойдання"},
]
TAGS = [{"id_product": 1, "name": "диван"}, {"id_product": 1, "name": "букле"}, {"id_product": 2, "name": "диван"}]


def products() -> list[CatalogProduct]:
    return rows_to_products(PRODUCTS, FEATURES, TAGS)


def test_rows_to_products_fields_and_nulls():
    p1, p2, _ = products()
    assert p1.brand == "Дизайн Сервіс" and p1.active is True and p1.meta_title == ""
    assert p2.brand is None and p2.active is False and p2.description == "" and p2.meta_description == ""


def test_features_keep_all_values_and_readable_map():
    p1 = products()[0]
    assert p1.features == [
        FeatureAssignment(id_feature=7, id_feature_value=70),
        FeatureAssignment(id_feature=8, id_feature_value=80),
        FeatureAssignment(id_feature=8, id_feature_value=81),
    ]
    assert p1.feature_values == {"Матеріал оббивки": "Букле", "Колір каркаса": "Чорний; Білий"}


def test_tags_and_product_without_features():
    p1, p2, p3 = products()
    assert p1.tags == ["диван", "букле"] and p3.tags == []
    assert p3.features == [FeatureAssignment(id_feature=9, id_feature_value=90)]


def test_allowed_features_by_category_collects_used_values_sorted():
    allowed = allowed_features_by_category(products())
    sofa = {f.id_feature: [v.value for v in f.values] for f in allowed["Дивани"]}
    assert sofa == {7: ["Букле", "Екошкіра"], 8: ["Білий", "Чорний"]}
    assert [f.name for f in allowed["Офісні стільці"]] == ["Механізм"]


def test_allowed_tags_by_category_dedupes_sorted():
    assert allowed_tags_by_category(products()) == {"Дивани": ["букле", "диван"], "Офісні стільці": []}


def test_jsonl_roundtrip_keeps_allowed_dictionaries():
    restored = [CatalogProduct.model_validate_json(p.model_dump_json()) for p in products()]
    assert allowed_features_by_category(restored) == allowed_features_by_category(products())


def test_export_command_writes_catalog_and_allowed(monkeypatch, tmp_path):
    import json

    from typer.testing import CliRunner

    from samicontent import cli

    monkeypatch.setattr(cli, "load_catalog", lambda dsn: products())
    result = CliRunner().invoke(cli.app, ["dataset", "export", "--dsn", "mysql://u:p@h/db", "--out-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    lines = (tmp_path / "catalog.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    allowed = json.loads((tmp_path / "allowed.json").read_text(encoding="utf-8"))
    assert set(allowed["features"]) == {"Дивани", "Офісні стільці"} and allowed["tags"]["Дивани"] == ["букле", "диван"]
    assert allowed["features"]["Дивани"][0]["kind"] in {"closed", "open"}
    assert set(allowed["features_all"]) == {"Дивани", "Офісні стільці"}
    assert "Дивани: 2 товарів" in result.stdout


def _cat_products(rows: list[tuple[int, int, str, int, str]], n_products: int) -> list[CatalogProduct]:
    """rows: (id_product, id_feature, feature, id_feature_value, value); усі товари в категорії «Стільці»."""
    prods = [{**PRODUCTS[2], "id_product": i, "category": "Стільці"} for i in range(1, n_products + 1)]
    feats = [{"id_product": p, "id_feature": f, "feature": fn, "id_feature_value": v, "value": vn} for p, f, fn, v, vn in rows]
    return rows_to_products(prods, feats, [])


def _base_rows(n: int) -> list[tuple]:
    # «Каркас» є в усіх товарах, два значення, кожне повторюється — закрита характеристика
    return [(i, 1, "Каркас", 10 + i % 2, "Метал" if i % 2 else "Дерево") for i in range(1, n + 1)]


def test_prompt_features_drop_rare_features_below_coverage():
    rows = _base_rows(40) + [(1, 2, "Колір пластику", 20, "Білий")]  # 1 з 40 = 2.5 %
    feats = prompt_features_by_category(_cat_products(rows, 40))["Стільці"]
    assert [f.name for f in feats] == ["Каркас"] and feats[0].kind == "closed"


def test_prompt_features_drop_fabric_colour_features():
    rows = _base_rows(10) + [(i, 3, "Колір тканини ECO", 30 + i % 2, f"ECO-{i % 2}") for i in range(1, 11)]
    assert [f.name for f in prompt_features_by_category(_cat_products(rows, 10))["Стільці"]] == ["Каркас"]


def test_numeric_feature_is_open_even_with_few_values():
    rows = _base_rows(10) + [(i, 4, "Висота спинки, см", 40 + i % 2, "45" if i % 2 else "47,5") for i in range(1, 11)]
    feats = {f.name: f for f in prompt_features_by_category(_cat_products(rows, 10))["Стільці"]}
    assert feats["Висота спинки, см"].kind == "open"
    assert {v.value for v in feats["Висота спинки, см"].values} == {"45", "47,5"}  # значення лишаються для зіставлення


def test_feature_with_many_or_unique_values_is_open():
    many = [(i, 5, "Колір ДСП", 100 + i, f"Колір {i}") for i in range(1, 21)]  # 20 значень > 15
    unique = [(i, 6, "Матеріали", 200 + i, f"Склад {i}") for i in range(1, 11)] + [(j, 6, "Матеріали", 201, "Склад 1") for j in range(11, 21)]
    feats = {f.name: f.kind for f in prompt_features_by_category(_cat_products(_base_rows(20) + many + unique[:10], 20))["Стільці"]}
    assert feats["Колір ДСП"] == "open"
    assert feats["Матеріали"] == "open"  # 10 значень на 10 товарів — не повторюються


def test_coverage_counts_only_products_with_features():
    # 10 товарів, з них лише 2 мають характеристики — «Каркас» покриває 100 %, не 20 %
    rows = [(1, 1, "Каркас", 11, "Метал"), (2, 1, "Каркас", 11, "Метал")]
    feats = prompt_features_by_category(_cat_products(rows, 10), min_coverage=0.5)["Стільці"]
    assert [f.name for f in feats] == ["Каркас"]


def test_thresholds_are_parameters():
    many = [(i, 5, "Колір ДСП", 100 + i % 4, f"Колір {i % 4}") for i in range(1, 21)]
    prods = _cat_products(_base_rows(20) + many, 20)
    assert {f.name: f.kind for f in prompt_features_by_category(prods, max_closed_values=3)["Стільці"]}["Колір ДСП"] == "open"
    assert {f.name: f.kind for f in prompt_features_by_category(prods)["Стільці"]}["Колір ДСП"] == "closed"
