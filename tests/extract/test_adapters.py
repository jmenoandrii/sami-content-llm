from pathlib import Path

import pytest

from samicontent.extract import extract_generic, extract_page

FIX = Path(__file__).parent.parent / "fixtures" / "html"
PRIVATE = FIX / "private"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def private(name: str) -> str:
    path = PRIVATE / name
    if not path.is_file():
        pytest.skip(f"приватна фікстура {name} відсутня (не публікується)")
    return path.read_text(encoding="utf-8")


# --- Віка ---------------------------------------------------------------

VIKA = "https://fabrica-vika.com.ua/divani/divan-test-2/"


def test_vika_title_and_specs_from_attributes_and_passport():
    page = extract_page(read("vika_synthetic.html"), VIKA)
    assert page.title == "Диван Тест 2"
    assert page.specs["Ширина дивана (см)"] == "170"
    assert page.specs["Габаритна ширина"] == "170 см"
    assert page.specs["Каркас"] == "Сосна"  # таблиця атрибутів має пріоритет над паспортом


def test_vika_spec_keys_without_tooltip_marker_and_colon():
    specs = extract_page(read("vika_synthetic.html"), VIKA).specs
    assert specs["Наповнення"] == "пінополіуретан"
    assert "Габаритна ширина" in specs and not any(k.endswith((":", " i")) for k in specs), specs


def test_vika_drops_variation_form_and_comparison_tables():
    page = extract_page(read("vika_synthetic.html"), VIKA)
    assert "Тканина" not in page.specs and "Параметр" not in page.specs
    assert all("Виберіть" not in v for v in page.specs.values())


def test_vika_keeps_product_sections_and_drops_noise():
    text = extract_page(read("vika_synthetic.html"), VIKA).text
    for kept in ("створений для кабінетів", "Для кабінету", "Строгі лінії", "без формальдегідних смол"):
        assert kept in text, kept
    for dropped in ("Конкуренти економлять", "Занесення на поверх", "Як обрати тканину", "Тест 3 ширший",
                    "Велюр м'який", "Крісло з тієї ж серії", "padding", "Кошик"):
        assert dropped not in text, dropped


def test_vika_real_page():
    page = extract_page(private("vika_baron_2.html"), "https://fabrica-vika.com.ua/divani/divan-baron-2/")
    assert page.title == "Диван Барон 2"
    assert page.specs["Ширина дивана (см)"] == "170"
    assert "Конкурент" not in page.text and "Часті запитання" not in page.text
    assert "Наповнення" in page.specs and not any(k.endswith((":", " i")) for k in page.specs)
    assert 1000 < len(page.text) < 12000


# --- Come-for / Intarsio (OpenCart) -----------------------------------------


def test_comefor_pairs_and_description():
    page = extract_page(read("opencart_synthetic.html"), "https://come-for.com/matrats-test/")
    assert page.title == "Матрац Тест Kids"
    assert page.specs == {"Тип": "безпружинний", "Висота": "14"}
    assert "для дітей до 10 років" in page.text and "еко-трикотажу" in page.text
    assert not page.text.startswith("Опис") and "Кошик" not in page.text


def test_opencart_description_without_inline_scripts():
    text = extract_page(read("opencart_synthetic.html"), "https://come-for.com/matrats-test/").text
    assert "$parent" not in text and "ex_rc_title{" not in text


def test_node_lines_drops_service_heading_at_both_ends():
    from selectolax.lexbor import LexborHTMLParser

    from samicontent.extract.adapters._common import node_lines

    node = LexborHTMLParser("<div><span>Опис</span><p>Текст</p><span>Опис</span></div>").css_first("div")
    assert node_lines(node, drop_first=("Опис",)) == ["Текст"]


def test_intarsio_pairs_and_description():
    page = extract_page(read("opencart_synthetic.html"), "https://www.intarsio.com.ua/stoli/stol-test")
    assert page.specs == {"Висота": "78.6", "Матеріал": "ЛДСП"}
    assert "висота - 78,6 см" in page.text and not page.text.startswith("Опис")


def test_comefor_real_page():
    page = extract_page(private("comefor_smart_kids_banana.html"), "https://come-for.com/matrats-smart-kids-banana/")
    assert page.title == "Матрац Smart Kids Banana"
    assert page.specs["Тип"] == "безпружинний" and page.specs["Висота"] == "14"
    assert "90 кг" in page.text
    assert "$parent" not in page.text and "function" not in page.text
    assert not page.text.endswith("Опис")


def test_intarsio_real_page():
    page = extract_page(private("intarsio_titan.html"), "https://www.intarsio.com.ua/stoli/kuhonn-stoli/stol-titan")
    assert page.title.startswith("Стіл обідній Intarsio Titan")
    assert page.specs["Висота"] == "78.6"
    assert "ЛДСП" in page.text


# --- Загальний: таблиці з рядком-заголовком (DLS) ---------------------------


def test_generic_header_table_rows_become_pairs_without_prices():
    specs = extract_generic(read("header_table_synthetic.html"), None).specs
    assert specs["ТЕСТ-1 КРІСЛО — Довжина, мм"] == "900"
    assert specs["ТЕСТ-2 ДИВАН — Довжина, мм"] == "1800"
    assert specs["ТЕСТ-2 ДИВАН — Висота, мм"] == "880"
    assert not any("ЦІНА" in k or k.endswith(" — B") or k.endswith(" — EL") for k in specs), specs


def test_generic_skips_tables_with_links():
    specs = extract_generic(read("header_table_synthetic.html"), None).specs
    assert not any("Формат" in k or "Найменування" in k for k in specs), specs


def test_generic_dls_real_page():
    specs = extract_generic(private("dls_oksford.html"), None).specs
    assert any(k.endswith("— Довжина, мм") for k in specs)
    assert not any("ЦІНА" in k for k in specs)
