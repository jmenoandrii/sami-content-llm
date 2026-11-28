from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.clean import model_key
from samicontent.dataset.split import leakage_report, split


def _catalog() -> list[CatalogProduct]:
    out, pid = [], 1
    for m in range(40):  # 40 моделей по 3 варіанти
        for mat in ("шеніл", "букле", "велюр"):
            out.append(CatalogProduct(id_product=pid, name=f"Диван М{m:02d}X, {mat}", brand="Б"))
            pid += 1
    return out


PRODUCTS = _catalog()
KEY = {p.id_product: model_key(p) for p in PRODUCTS}
REF_IDS = [1, 4, 7, 10, 13, 16, 19, 22, 25, 28, 31, 34]  # перші варіанти моделей 0..11
STYLE_IDS = [37, 40]  # моделі 12 і 13


def test_split_puts_whole_reference_families_into_eval_and_style_families_into_train():
    s = split(PRODUCTS, REF_IDS, STYLE_IDS, val_refs=4)
    ref_keys = {KEY[i] for i in REF_IDS}
    eval_ids = set(s["val"]) | set(s["test"])
    for p in PRODUCTS:
        if KEY[p.id_product] in ref_keys:
            assert p.id_product in eval_ids
        if KEY[p.id_product] in {KEY[i] for i in STYLE_IDS}:
            assert p.id_product in s["train"]
    assert len(s["ref_val"]) == 4 and len(s["ref_test"]) == 8
    assert set(s["ref_val"]) <= set(s["val"]) and set(s["ref_test"]) <= set(s["test"])
    assert s["style"] == STYLE_IDS


def test_split_has_no_shared_model_key_and_covers_all_products():
    s = split(PRODUCTS, REF_IDS, STYLE_IDS, val_refs=4)
    keys = {name: {KEY[i] for i in s[name]} for name in ("train", "val", "test")}
    assert not keys["train"] & keys["val"] and not keys["train"] & keys["test"] and not keys["val"] & keys["test"]
    assert sorted(s["train"] + s["val"] + s["test"]) == [p.id_product for p in PRODUCTS]


def test_split_is_deterministic_by_seed_and_close_to_ratios():
    a = split(PRODUCTS, [], [], seed=71)
    assert a == split(PRODUCTS, [], [], seed=71)
    assert a != split(PRODUCTS, [], [], seed=72)
    assert abs(len(a["train"]) - 96) <= 3 and abs(len(a["val"]) - 12) <= 3


def test_style_example_that_is_also_reference_stays_out_of_eval():
    s = split(PRODUCTS, REF_IDS + STYLE_IDS, STYLE_IDS, val_refs=4)
    assert not set(STYLE_IDS) & (set(s["val"]) | set(s["test"]))
    assert not set(STYLE_IDS) & (set(s["ref_val"]) | set(s["ref_test"]))


def test_leakage_report_finds_shared_keys_and_copied_text():
    s = {"train": [1, 2], "val": [], "test": [3, 4]}
    keys = {1: "a", 2: "b", 3: "b", 4: "c"}
    common = "це дуже зручний диван з механізмом єврокнижка і нішею для білизни у вітальню"
    texts = {1: common + " перший", 2: "зовсім інший текст про стілець", 3: "інший початок " + common, 4: "унікальний опис матраца"}
    r = leakage_report(s, texts, keys)
    assert r.shared_keys == {"train/test": ["b"]}
    assert [(p.test_id, p.train_id) for p in r.ngram_pairs] == [(3, 1)]
    assert r.ngram_pairs[0].overlap > 0.5


def test_split_command_writes_splits_and_reports(tmp_path):
    import json

    from typer.testing import CliRunner

    from samicontent import cli

    catalog = tmp_path / "catalog.jsonl"
    rows = [p.model_copy(update={"description": f"<p style='x'>Опис {p.name}, ціна 9 990 грн</p>"}) for p in PRODUCTS]
    catalog.write_text("".join(p.model_dump_json() + "\n" for p in rows), encoding="utf-8")
    ref = tmp_path / "reference.jsonl"
    ref.write_text("".join(json.dumps({"group": "g", "name": "n", "full": "т", "short": "", "id_product": i}) + "\n"
                           for i in REF_IDS), encoding="utf-8")
    out = tmp_path / "splits.json"
    result = CliRunner().invoke(cli.app, ["dataset", "split", "--catalog", str(catalog), "--reference", str(ref),
                                          "--style-ids", "37,40", "--val-refs", "4", "--out", str(out)])
    assert result.exit_code == 0, result.output
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["seed"] == 71 and len(data["ref_test"]) == 8 and data["style"] == [37, 40]
    assert "спільних model_key: 0" in result.stdout
    assert "ціни/контакти прибрано в 120 товарах" in result.stdout


def test_split_command_uses_reference_text_for_reference_products(tmp_path, monkeypatch):
    import json

    from typer.testing import CliRunner

    from samicontent import cli
    from samicontent.dataset import split as split_mod

    seen = {}
    real = split_mod.split

    def spy(*a, **kw):
        seen.update(kw["texts"])
        return real(*a, **kw)

    monkeypatch.setattr(split_mod, "split", spy)
    catalog = tmp_path / "catalog.jsonl"
    catalog.write_text("".join(p.model_dump_json() + "\n" for p in PRODUCTS), encoding="utf-8")
    ref = tmp_path / "reference.jsonl"
    ref.write_text(json.dumps({"group": "g", "name": "n", "full": "еталонний текст", "short": "коротко", "id_product": 1}) + "\n",
                   encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["dataset", "split", "--catalog", str(catalog), "--reference", str(ref),
                                          "--style-ids", "", "--val-refs", "0", "--out", str(tmp_path / "s.json")])
    assert result.exit_code == 0, result.output
    assert seen[1] == "коротко еталонний текст"


COMMON = "це дуже зручний диван з механізмом єврокнижка і нішею для білизни у вітальню"


def _texts(**override) -> dict[int, str]:
    t = {p.id_product: f"унікальний текст номер {p.id_product} про модель {p.name} без повторів" for p in PRODUCTS}
    t.update({int(k[1:]): v for k, v in override.items()})
    return t


def test_families_with_near_duplicate_texts_land_in_one_split():
    texts = _texts(p1=COMMON, p61="шаблон: " + COMMON)  # М00X і М20X — різні сімейства, один шаблон
    for seed in range(71, 81):
        s = split(PRODUCTS, [], [], seed=seed, texts=texts)
        assert [n for n in ("train", "val", "test") if 1 in s[n]] == [n for n in ("train", "val", "test") if 61 in s[n]]
        assert leakage_report(s, texts, KEY).ngram_pairs == []


def test_reference_and_style_families_are_not_merged_by_text():
    # шаблон старого опису варіанта не тягне еталонне сімейство в train разом зі зразком стилю
    texts = _texts(p2=COMMON, p38="шаблон: " + COMMON)  # 2 — варіант еталона 1, 38 — варіант зразка стилю 37
    s = split(PRODUCTS, [1], [37], val_refs=0, texts=texts)
    assert s["ref_test"] == [1] and 2 in s["test"] and 38 in s["train"]


def test_big_groups_do_not_break_ratios():
    texts = _texts(**{f"p{p.id_product}": COMMON + f" {p.id_product}" for p in PRODUCTS[:30]})  # одна група з 30
    for seed in range(71, 81):
        s = split(PRODUCTS, [], [], seed=seed, texts=texts)
        assert 1 in s["train"] and abs(len(s["val"]) - 12) <= 3 and abs(len(s["test"]) - 12) <= 3, seed


def test_flagged_eval_ids_excludes_reference_products():
    from samicontent.dataset.split import LeakageReport, NgramPair, flagged_eval_ids

    r = LeakageReport(shared_keys={}, ngram_pairs=[NgramPair(test_id=5, train_id=1, overlap=0.9),
                                                    NgramPair(test_id=5, train_id=2, overlap=0.6),
                                                    NgramPair(test_id=7, train_id=1, overlap=0.7)])
    assert flagged_eval_ids(r, ref_ids=[7]) == [5]


def test_val_references_are_spread_over_groups():
    groups = {i: ("a" if i < 19 else "b") for i in REF_IDS}  # 1..16 → a (6 шт), 19..34 → b (6 шт)
    for seed in range(71, 81):
        s = split(PRODUCTS, REF_IDS, [], seed=seed, val_refs=4, ref_groups=groups)
        assert sorted(groups[i] for i in s["ref_val"]) == ["a", "a", "b", "b"], seed


def test_groups_larger_than_quarter_of_eval_target_go_to_train():
    other = "зовсім інший шаблон опису стільця з металевим каркасом і м'яким сидінням для кухні"
    texts = _texts(**{f"p{p.id_product}": COMMON + f" {p.id_product}" for p in PRODUCTS[:30]},  # група з 30
                   **{f"p{p.id_product}": other + f" {p.id_product}" for p in PRODUCTS[60:66]})  # група з 6 > 12 / 4
    for seed in range(71, 81):
        assert 61 in split(PRODUCTS, [], [], seed=seed, texts=texts)["train"], seed
