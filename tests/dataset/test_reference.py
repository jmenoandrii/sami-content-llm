from pathlib import Path

from samicontent.dataset.reference import RefText, match_reference, parse_reference

FIX = Path(__file__).parent.parent / "fixtures" / "reference"


def by_group(refs, group):
    return [r for r in refs if r.group == group]


def test_colon_format_pairs_full_and_short_by_name():
    sofas = by_group(parse_reference(FIX), "xx-sofas")
    assert [r.name for r in sofas] == ["ТЕСТО, 1 боковина, букле", "ТЕСТО, 2 боковини, букле"]
    assert sofas[0].full.startswith("Повний опис дивана ТЕСТО з однією") and sofas[0].short == "Короткий опис ТЕСТО з однією."


def test_numbered_format_ignores_preface_and_joins_lines():
    chairs = by_group(parse_reference(FIX), "yy-chairs")
    assert [r.name for r in chairs] == ["Офісний стілець КЕТ", "Офісний стілець ПРИЗМА з підлокітниками, рогожка"]
    assert chairs[0].full == "Повний опис стільця КЕТ, продовження в наступному рядку."
    assert chairs[1].short == "Короткий опис ПРИЗМИ."  # назви різні → пара за порядком


def test_paragraphs_take_names_from_short_file():
    stools = by_group(parse_reference(FIX), "counter-stools")
    assert [r.name for r in stools] == ["Напівбарний стілець MARK, велюр", "Напівбарний стілець MARK, рогожка"]
    assert stools[1].full.startswith("Напівбарний стілець МАРК – другий") and stools[1].short == "Короткий опис MARK рогожка."


PRODUCTS = [
    (10, "Прямий диван ТЕСТО із однією боковиною, букле"),
    (11, "Прямий диван ТЕСТО із двома боковинами, букле"),
    (12, "М'яке крісло ТЕСТО, букле"),
    (13, "Прямий диван ТЕСТО, букле"),
    (20, "Офісний стілець КЕТ, тканина"),
    (30, "Стілець офісний CAМБА, екошкіра"),
    (31, "Офісний стілець ПРИЗМА, рогошка"),
    (32, "Офісний стілець ПРИЗМА, рогошка"),
]


def ref(name, group="yy-chairs"):
    return RefText(group=group, name=name, full="x", short=None)


def test_match_exact_token_set_and_homoglyphs():
    m = match_reference([ref("Офісний стілець САМБА, екошкіра")], PRODUCTS, {})
    assert m[0].id_product == 30


def test_match_superset_with_one_extra_token():
    assert match_reference([ref("Офісний стілець КЕТ")], PRODUCTS, {})[0].id_product == 20


def test_group_type_resolves_sofa_vs_armchair():
    m = match_reference([ref("ТЕСТО, букле", group="xx-sofas")], PRODUCTS, {})
    assert m[0].id_product == 13


def test_ambiguous_returns_none_with_candidates():
    m = match_reference([ref("Офісний стілець ПРИЗМА, рогожка")], PRODUCTS, {})
    assert m[0].id_product is None and sorted(m[0].candidates) == [31, 32]


def test_manual_map_wins():
    m = match_reference([ref("Офісний стілець ПРИЗМА, рогожка")], PRODUCTS, {"Офісний стілець ПРИЗМА, рогожка": 32})
    assert m[0].id_product == 32 and m[0].candidates == [32]
