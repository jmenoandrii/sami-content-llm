import asyncio
import json
import re

from samicontent.dataset.fix import load_issues, run_fix
from samicontent.dataset.teacher import load_records, run_teacher

from .test_teacher import ALLOWED, CFG, BatchScripted, _item, _p


def _teacher(tmp_path, valid_content, ids):
    out = tmp_path / "teacher.jsonl"
    products = [_p(i, f"Товар{i} M{i}") for i in ids]
    asyncio.run(run_teacher(products, ALLOWED, out, BatchScripted(_item(valid_content)), CFG, skill="S", batch_size=10))
    return out


def _issues(tmp_path, rows):
    path = tmp_path / "issues.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return load_issues(path)


def _issue(i, severity, quote):
    return {"id_product": i, "type": "t", "severity": severity, "field": "description", "quote": quote,
            "suggestion": "прибрати"}


def _ids(call):
    return [int(x) for x in re.findall(r"=== Товар id (\d+)", call[0][-1]["content"])]


def test_fix_sends_current_card_and_issues_serious_first(tmp_path, valid_content):
    src = _teacher(tmp_path, valid_content, [1, 2, 3])
    issues = _issues(tmp_path, [_issue(1, "low", "ШТАМП"), _issue(3, "high", "ВИГАДКА")])
    out = tmp_path / "fixed.jsonl"
    before = src.read_text(encoding="utf-8")
    b = BatchScripted(_item(valid_content))
    report = asyncio.run(run_fix(load_records(src), issues, out, b, CFG, skill="ПРАВИЛА", batch_size=1))
    assert [_ids(c) for c in b.calls] == [[3], [1]]  # товар 2 без зауважень не чіпаємо
    system, user = b.calls[0][0][0]["content"], b.calls[0][0][-1]["content"]
    assert "ПРАВИЛА" in system and "ВИГАДКА" in user and "Поточна картка" in user
    assert report.ready == 2 and sorted(load_records(out)) == [1, 3]
    assert src.read_text(encoding="utf-8") == before


def test_fix_resumes_and_retries_only_cards_without_valid_fix(tmp_path, valid_content):
    src = _teacher(tmp_path, valid_content, [1, 2])
    issues = _issues(tmp_path, [_issue(1, "medium", "a"), _issue(2, "medium", "b")])
    out = tmp_path / "fixed.jsonl"
    asyncio.run(run_fix(load_records(src), issues, out, BatchScripted(_item(valid_content), invalid={2}), CFG,
                        skill="S", batch_size=5))
    b = BatchScripted(_item(valid_content))
    report = asyncio.run(run_fix(load_records(src), issues, out, b, CFG, skill="S", batch_size=5))
    assert [_ids(c) for c in b.calls] == [[2]] and report.skipped == 1 and load_records(out)[2].ready


def test_fix_stops_on_backend_error_and_budget(tmp_path, valid_content):
    src = _teacher(tmp_path, valid_content, [1])
    issues = _issues(tmp_path, [_issue(1, "high", "a")])

    class Down:
        async def complete(self, messages, schema):
            raise RuntimeError("Error code: 429")

    report = asyncio.run(run_fix(load_records(src), issues, tmp_path / "f.jsonl", Down(), CFG, skill="S",
                                 retries=0, backoff_s=0))
    assert "429" in report.stopped and report.generated == 0
    report = asyncio.run(run_fix(load_records(src), issues, tmp_path / "g.jsonl", Down(), CFG, skill="S",
                                 budget_usd=0.0, price_in=1, price_out=1))
    assert report.stopped == "budget"
