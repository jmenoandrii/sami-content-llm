import asyncio
import re
import json

from samicontent.backends import BackendConfig
from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.teacher import (
    TeacherRecord,
    build_case,
    estimate_cost,
    load_records,
    run_teacher,
    style_block,
)

ALLOWED = {"features": {"Дивани": []}, "tags": {"Дивани": ["диван"]}}
CFG = BackendConfig(name="gemini-teacher", base_url="http://x/v1", model="gemini-test")


def _p(i: int, name: str, desc: str = "<p>Опис</p>") -> CatalogProduct:
    return CatalogProduct(id_product=i, name=name, brand="Віка", category="Дивани",
                          description=desc, description_short="<p>Коротко</p>", feature_values={"Ширина, см": "210"})


class Scripted:
    """Відповідь за назвою товару в запиті; `fail` — назви, на яких падає бекенд."""

    def __init__(self, reply: str, invalid: set[str] = frozenset(), fail: set[str] = frozenset()):
        self.reply, self.invalid, self.fail = reply, invalid, fail
        self.calls: list[list[dict]] = []

    async def complete(self, messages, schema):
        self.calls.append(messages)
        user = next(m["content"] for m in messages if m["role"] == "user")  # запит товару, не фідбек
        if any(f"Товар: {n}\n" in user for n in self.fail):
            raise RuntimeError("429 quota")
        if any(f"Товар: {n}\n" in user for n in self.invalid):
            return "не json"
        return self.reply


def _reply(valid_content) -> str:
    return valid_content.model_copy(update={"features": [], "tags": ["диван"]}).model_dump_json()


def test_build_case_rewrites_cleaned_description_with_catalog_specs():
    p = _p(1, "Диван ОКСФОРД, Р/I", desc='<p style="color:red">Дзвоніть 067 123 45 67. <span>Каркас бук.</span></p>')
    req, page = build_case(p, ALLOWED, siblings=["Сусід."])
    assert req.mode == "rewrite" and req.siblings == ["Сусід."]
    assert req.product.current.description == "<p>Дзвоніть. Каркас бук.</p>"
    assert req.product.current.description_short == "<p>Коротко</p>"
    assert page.specs == {"Ширина, см": "210"} and req.allowed_tags == ["диван"]


def test_style_block_quotes_reference_texts():
    text = style_block([{"name": "Диван МОДЕРН", "short": "Коротко М.", "full": "Повно М."}])
    assert "Диван МОДЕРН" in text and "Коротко М." in text and "Повно М." in text


def test_estimate_cost_from_prompt_length_and_average_reply():
    # 3 000 символів запиту ≈ 1 000 токенів; відповідь 3 000 символів ≈ 1 000 токенів
    cost = estimate_cost(["x" * 3000, "x" * 3000], price_in=1.0, price_out=10.0, reply_chars=3000)
    assert round(cost, 6) == round(2 * (1000 * 1.0 + 1000 * 10.0) / 1_000_000, 6)


def test_resume_skips_products_already_generated(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    products = [_p(1, "Диван A"), _p(2, "Крісло B")]
    b = Scripted(_reply(valid_content))
    asyncio.run(run_teacher(products[:1], ALLOWED, out, b, CFG, skill="S"))
    report = asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S"))
    assert len(b.calls) == 2 and report.skipped == 1 and report.generated == 1
    assert sorted(r.id_product for r in load_records(out).values()) == [1, 2]


def test_family_variants_get_previous_siblings_in_order(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    family = [_p(3, "Диван ОКСФОРД, Р/I"), _p(1, "Диван ОКСФОРД, Н/II"), _p(2, "Диван ОКСФОРД, Р/III")]
    b = Scripted(_reply(valid_content))
    asyncio.run(run_teacher(family, ALLOWED, out, b, CFG, skill="S"))
    recs = load_records(out)
    assert [len(recs[i].request.siblings) for i in (3, 1, 2)] == [0, 1, 2]
    assert "Сусідні варіанти" in b.calls[2][-1]["content"]


def test_budget_stops_before_overspending(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    products = [_p(i, f"Товар{i} X{i}") for i in range(1, 6)]
    b = Scripted(_reply(valid_content))
    report = asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S", budget_usd=0.02,  # оцінка одного товару ≈ 0.017 $
                                     price_in=1.0, price_out=10.0))
    assert report.stopped == "budget" and 0 < report.generated < 5
    assert report.cost_usd <= 0.02


def test_failed_generation_is_recorded_not_ready_and_retried(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    b = Scripted(_reply(valid_content), invalid={"Диван A"})
    report = asyncio.run(run_teacher([_p(1, "Диван A")], ALLOWED, out, b, CFG, skill="S"))
    rec = load_records(out)[1]
    assert rec.result.content is None and rec.result.error == "invalid_json" and not rec.ready
    assert report.failed == 1 and report.ready == 0
    b.invalid = set()
    asyncio.run(run_teacher([_p(1, "Диван A")], ALLOWED, out, b, CFG, skill="S"))
    assert load_records(out)[1].ready


def test_backend_exception_stops_run_and_keeps_written_records(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    b = Scripted(_reply(valid_content), fail={"Крісло B"})
    report = asyncio.run(run_teacher([_p(1, "Диван A"), _p(2, "Крісло B"), _p(3, "Стіл C")], ALLOWED, out, b, CFG, skill="S",
                                     backoff_s=0))
    assert report.stopped.startswith("backend_error") and "429" in report.stopped
    assert list(load_records(out)) == [1]


def test_record_keeps_model_and_timestamp(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    asyncio.run(run_teacher([_p(1, "Диван A")], ALLOWED, out, Scripted(_reply(valid_content)), CFG, skill="S"))
    raw = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert raw["model"] == "gemini-test" and raw["created_at"] and raw["model_key"]
    assert TeacherRecord.model_validate(raw).ready


def _cli_data(tmp_path):
    products = [_p(1, "Диван ОКСФОРД, Р/I"), _p(2, "Диван ОКСФОРД, Н/II"), _p(3, "Крісло ЛОРД"),
                _p(4, "Диван МОДЕРН, шеніл"), _p(5, "Стілець KEN"), _p(6, "Стіл ВЕГА")]
    (tmp_path / "catalog.jsonl").write_text("".join(p.model_dump_json() + "\n" for p in products), encoding="utf-8")
    (tmp_path / "allowed.json").write_text(json.dumps(ALLOWED), encoding="utf-8")
    (tmp_path / "splits.json").write_text(json.dumps({
        "train": [1, 2, 3, 4], "val": [5], "test": [6], "ref_val": [5], "ref_test": [6], "style": [4],
        "eval_exclude": [3]}), encoding="utf-8")
    ref = tmp_path / "reference"
    ref.mkdir()
    (ref / "reference.jsonl").write_text(json.dumps(
        {"group": "sofas", "name": "Диван МОДЕРН, шеніл", "short": "ЗРАЗОК-КОРОТКО", "full": "ЗРАЗОК-ПОВНО", "id_product": 4},
        ensure_ascii=False) + "\n", encoding="utf-8")
    skill = tmp_path / "SKILL.md"
    skill.write_text("---\nname: x\n---\nПРАВИЛА-СКІЛУ", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("backends:\n  - {name: gemini-teacher, base_url: 'http://x/v1', model: g}\n", encoding="utf-8")
    return skill


def test_teacher_command_uses_train_val_without_refs_style_and_excluded(tmp_path, monkeypatch, valid_content):
    from typer.testing import CliRunner

    from samicontent import cli

    skill = _cli_data(tmp_path)
    b = Scripted(_reply(valid_content))
    monkeypatch.setattr(cli, "backend_factory", lambda cfg: b)
    out = tmp_path / "teacher" / "t.jsonl"
    args = ["dataset", "teacher", "--backends", str(tmp_path / "b.yaml"), "--data-dir", str(tmp_path),
            "--skill", str(skill), "--out", str(out), "--price-in", "1", "--price-out", "10"]
    est = CliRunner().invoke(cli.app, [*args, "--estimate-only"])
    assert est.exit_code == 0, est.output
    assert "товарів: 2" in est.stdout and not b.calls
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert sorted(load_records(out)) == [1, 2]
    system = b.calls[0][0]["content"]
    assert "ПРАВИЛА-СКІЛУ" in system and "ЗРАЗОК-ПОВНО" in system
    assert "готових: 2" in result.stdout


class Flaky(Scripted):
    """Перші `failures` викликів падають (503 / розрив з'єднання), далі відповідає."""

    def __init__(self, reply: str, failures: int):
        super().__init__(reply)
        self.failures = failures

    async def complete(self, messages, schema):
        if self.failures:
            self.failures -= 1
            raise RuntimeError("Error code: 503")
        return await super().complete(messages, schema)


def test_transient_errors_are_retried_before_stopping(tmp_path, valid_content):
    out = tmp_path / "teacher.jsonl"
    b = Flaky(_reply(valid_content), failures=2)
    report = asyncio.run(run_teacher([_p(1, "Диван A")], ALLOWED, out, b, CFG, skill="S", retries=2, backoff_s=0))
    assert report.stopped is None and report.ready == 1
    b = Flaky(_reply(valid_content), failures=3)
    report = asyncio.run(run_teacher([_p(2, "Крісло B")], ALLOWED, tmp_path / "t2.jsonl", b, CFG, skill="S",
                                     retries=2, backoff_s=0))
    assert report.stopped.startswith("backend_error") and report.generated == 0


# --- пакетна генерація: кілька товарів в одному запиті ---

class BatchScripted:
    """Відповідає пакетом: для кожного товару із запиту — валідна картка; `invalid`/`missing` — id для зіпсованих."""

    def __init__(self, item: dict, invalid: set[int] = frozenset(), missing: set[int] = frozenset()):
        self.item, self.invalid, self.missing = item, invalid, missing
        self.calls: list[tuple[list[dict], dict | None]] = []

    async def complete(self, messages, schema):
        import re

        self.calls.append((messages, schema))
        ids = [int(i) for i in re.findall(r"=== Товар id (\d+) ===", messages[-1]["content"])]
        items = []
        for i in ids:
            if i in self.missing:
                continue
            item = {**self.item, "id_product": i}
            if i in self.invalid:
                item["meta_title"] = "x" * 300  # порушення довжини
            items.append(item)
        return json.dumps({"items": items}, ensure_ascii=False)


def _item(valid_content) -> dict:
    return json.loads(_reply(valid_content))


def test_batch_mode_packs_products_into_one_request(tmp_path, valid_content):
    out = tmp_path / "t.jsonl"
    products = [_p(i, f"Товар{i} M{i}") for i in range(1, 6)]
    b = BatchScripted(_item(valid_content))
    report = asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S", batch_size=3, backoff_s=0))
    assert len(b.calls) == 2 and report.generated == 5 and report.ready == 5
    first_user = b.calls[0][0][-1]["content"]
    assert first_user.count("=== Товар id") == 3 and "Товар: Товар1 M1" in first_user
    assert "S" in b.calls[0][0][0]["content"] and b.calls[0][1] is None  # CFG без json_schema
    recs = load_records(out)
    assert sorted(recs) == [1, 2, 3, 4, 5] and recs[2].request.product.name == "Товар2 M2"


def test_batch_keeps_a_family_together(tmp_path, valid_content):
    out = tmp_path / "t.jsonl"
    products = [_p(1, "Стіл ВЕГА"), _p(2, "Диван ОКСФОРД, Р/I"), _p(3, "Диван ОКСФОРД, Н/II")]
    b = BatchScripted(_item(valid_content))
    asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S", batch_size=2, backoff_s=0))
    batches = [sorted(int(x) for x in __import__("re").findall(r"=== Товар id (\d+)", c[0][-1]["content"])) for c in b.calls]
    assert batches == [[1], [2, 3]]


def test_batch_records_invalid_and_missing_items_and_retries_them_later(tmp_path, valid_content):
    out = tmp_path / "t.jsonl"
    products = [_p(i, f"Товар{i} M{i}") for i in range(1, 4)]
    b = BatchScripted(_item(valid_content), invalid={2}, missing={3})
    report = asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S", batch_size=3, backoff_s=0))
    recs = load_records(out)
    assert recs[1].ready and not recs[2].ready and recs[2].result.violations
    assert recs[3].result.content is None and recs[3].result.error == "missing_in_batch"
    assert report.ready == 1 and report.with_violations == 1 and report.failed == 1
    b.invalid, b.missing = set(), set()
    asyncio.run(run_teacher(products, ALLOWED, out, b, CFG, skill="S", batch_size=3, backoff_s=0))
    assert [i for i in re.findall(r"=== Товар id (\d+)", b.calls[-1][0][-1]["content"])] == ["3"]
    assert load_records(out)[3].ready


def test_batch_unparseable_reply_marks_every_item_failed(tmp_path, valid_content):
    out = tmp_path / "t.jsonl"
    b = Scripted("не json")
    report = asyncio.run(run_teacher([_p(1, "Диван A"), _p(2, "Крісло B")], ALLOWED, out, b, CFG, skill="S",
                                     batch_size=5, backoff_s=0))
    assert report.failed == 2 and all(r.result.error == "invalid_json" for r in load_records(out).values())


def test_teacher_command_batch_estimate_counts_requests(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from samicontent import cli

    skill = _cli_data(tmp_path)
    result = CliRunner().invoke(cli.app, ["dataset", "teacher", "--backends", str(tmp_path / "b.yaml"), "--data-dir",
                                          str(tmp_path), "--skill", str(skill), "--out", str(tmp_path / "t.jsonl"),
                                          "--batch-size", "10", "--estimate-only"])
    assert result.exit_code == 0, result.output
    assert "товарів: 2" in result.stdout and "запитів: 1" in result.stdout


def test_teacher_command_filters_inactive_and_data_poor_products(tmp_path, monkeypatch, valid_content):
    from typer.testing import CliRunner

    from samicontent import cli

    skill = _cli_data(tmp_path)
    specs = {"Ширина, см": "210", "Каркас": "бук"}
    products = [
        _p(1, "Диван A").model_copy(update={"feature_values": specs}),
        _p(2, "Крісло B"),  # лише одна характеристика
        _p(7, "Стіл C").model_copy(update={"feature_values": specs, "active": False}),
    ]
    (tmp_path / "catalog.jsonl").write_text("".join(p.model_dump_json() + "\n" for p in products), encoding="utf-8")
    (tmp_path / "splits.json").write_text(json.dumps({"train": [1, 2, 7], "val": []}), encoding="utf-8")
    b = Scripted(_reply(valid_content))
    monkeypatch.setattr(cli, "backend_factory", lambda cfg: b)
    out = tmp_path / "t.jsonl"
    result = CliRunner().invoke(cli.app, ["dataset", "teacher", "--backends", str(tmp_path / "b.yaml"), "--data-dir",
                                          str(tmp_path), "--skill", str(skill), "--out", str(out),
                                          "--active-only", "--min-features", "2"])
    assert result.exit_code == 0, result.output
    assert sorted(load_records(out)) == [1]
