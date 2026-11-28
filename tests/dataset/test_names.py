from samicontent.dataset.names import normalize_name, tokens


def test_latin_homoglyphs_inside_cyrillic_words():
    assert normalize_name("Стілець офісний  CAМБА, екошкіра") == normalize_name("Офісний стілець САМБА, екошкіра")
    assert normalize_name("CІЛЬВІЯ") == "сільвія"


def test_pure_latin_names_kept():
    assert normalize_name("Стілець KEN") == "стілець ken"
    assert "roni-d" in normalize_name("Стілець офісний RONI-D, сітка")


def test_typos_and_side_phrases():
    assert normalize_name("ПРИЗМА, рогошка") == "призма рогожка"
    assert normalize_name("Прямий диван МОДЕРН із однією боковиною, шеніл") == "диван модерн 1 боковина шеніл"
    assert normalize_name("АСТОН з одною боковиною") == normalize_name("АСТОН, 1 боковина")
    assert normalize_name("МОДЕРН із двома боковинами") == "модерн 2 боковини"


def test_generic_adjectives_dropped_type_nouns_kept():
    assert tokens("Прямий диван ОСТІН, букле") == {"диван", "остін", "букле"}
    assert tokens("М'яке крісло ОСТІН, букле") == {"крісло", "остін", "букле"}
    assert tokens("Напівбарний стілець MIRO, велюр") == {"напівбарний", "стілець", "miro", "велюр"}


def test_bar_height_qualifiers_distinguish_products():
    names = ["Напівбарний стілець MILANO, велюр", "Барний стілець MILANO, велюр", "Обідній стілець MILANO, велюр"]
    assert len({frozenset(tokens(n)) for n in names}) == 3
