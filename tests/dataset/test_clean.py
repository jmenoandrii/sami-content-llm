from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.clean import clean_html, model_key, scrub_contacts_prices


def test_clean_html_strips_attributes_unwraps_span_font_and_drops_empty_paragraphs():
    html = ('<p style="font-size:11px" class="x" id="a" dir="ltr" lang="uk">Диван <span style="color:red">МОДЕРН</span> '
            '<font face="Arial">зручний</font></p><p>&nbsp;</p><p> </p><ul><li class="y">Бук</li></ul>')
    assert clean_html(html) == "<p>Диван МОДЕРН зручний</p><ul><li>Бук</li></ul>"


def test_clean_html_keeps_paragraph_with_image_and_empty_input():
    assert clean_html('<p><img src="a.jpg"></p>') == '<p><img src="a.jpg"></p>'
    assert clean_html("  ") == "  "


def test_scrub_removes_phones_emails_urls_and_prices():
    text = ("Дзвоніть +38 (067) 123-45-67 або 050 123 45 67, пишіть shop@example.com, "
            "дивіться https://example.com/x чи www.example.com. Ціна 12 500 грн, акція 99 UAH, $120 і 80 €.")
    clean, removed = scrub_contacts_prices(text)
    for item in ["+38 (067) 123-45-67", "050 123 45 67", "shop@example.com", "https://example.com/x",
                 "www.example.com", "12 500 грн", "99 UAH", "$120", "80 €"]:
        assert item in removed and item not in clean
    assert clean.startswith("Дзвоніть")


def test_scrub_keeps_dimensions_and_plain_numbers():
    text = "Розміри 210×95 см, висота 76 см, навантаження до 120 кг, гарантія 18 місяців."
    assert scrub_contacts_prices(text) == (text, [])


def _p(name: str, brand: str | None = "Дизайн Сервіс") -> CatalogProduct:
    return CatalogProduct(id_product=1, name=name, brand=brand)


def test_model_key_same_for_variants_of_one_model():
    assert model_key(_p("Диван МОДЕРН, 1 боковина, шеніл")) == model_key(_p("Диван МОДЕРН, 2 боковини, букле"))
    assert model_key(_p("Офісний стілець ПРИЗМА з підлокітниками, рогожка", "AMF")) == model_key(_p("Офісний стілець ПРИЗМА, пластик", "AMF"))
    assert model_key(_p("Офісний стілець САМБА Софт", "AMF")) == model_key(_p("Офісний стілець CAМБА, екошкіра", "AMF"))  # латинські C, A


def test_model_key_differs_between_models_and_brands():
    assert model_key(_p("Диван МОДЕРН, шеніл")) != model_key(_p("Диван АСТОН, шеніл"))
    assert model_key(_p("Диван МОДЕРН, шеніл")) != model_key(_p("Диван МОДЕРН, шеніл", "Інший бренд"))


def test_model_key_skips_brand_tokens_in_name():
    a = _p("Крісло керівника NOWY STYL MORFEO Anyfix, екошкіра", "Nowy Styl")
    b = _p("Крісло керівника NOWY STYL MORFEO, тканина", "Nowy Styl")
    c = _p("Крісло керівника NOWY STYL ATLANT BX Anyfix, екошкіра", "Nowy Styl")
    assert model_key(a) == model_key(b) != model_key(c)
    assert model_key(a).endswith("morfeo")


def test_model_key_falls_back_to_capitalised_word():
    assert model_key(_p("Барний стілець Mark, рогошка", "X")) == model_key(_p("Напівбарний стілець MARK, велюр", "X"))
    assert model_key(_p("Комод Мілвокі", "Y")) == model_key(_p("Приліжкова тумба Мілвокі", "Y"))
