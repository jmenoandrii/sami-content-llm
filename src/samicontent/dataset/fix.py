"""Виправлення карток вчителя за зауваженнями рецензента.

Вчитель отримує вхідні дані товару, свою поточну картку й перелік зауважень і повертає виправлену картку.
Результат пишеться в окремий JSONL того ж формату; оригінальні записи не змінюються. Повторний запуск
продовжує: товар із виправленою карткою без порушень вдруге не надсилається.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from ..backends import BackendConfig, ChatBackend
from ..generate import GenerationResult, parse_json_reply
from ..prompt import build_messages, user_prompt
from ..schemas import ExtractedPage, GeneratedContent
from ..validate import normalize, validate
from .teacher import (
    REPLY_CHARS,
    BatchReply,
    TeacherRecord,
    TeacherReport,
    _call_with_retries,
    _chars_cost,
    load_records,
)

FIX_NOTE = """## Режим виправлення

У запиті кілька товарів, кожен починається рядком «=== Товар id N ===»: вхідні дані, «Поточна картка» і
«Зауваження рецензента». Виправ усі зауваження за правилами вище. Решту тексту, де зауважень немає, лиши
по суті такою самою. Твердження без підстави у вхідних даних прибери або заміни фактом із входу — нових не
вигадуй. Якщо вхідні дані суперечать одні одним, спірний факт не згадуй. Поверни один JSON-об'єкт
`{"items": [...]}` — по одному об'єкту на товар з полем `id_product` і всіма полями картки."""

RANK = {"high": 0, "medium": 1, "low": 2}


def load_issues(path: Path) -> dict[int, list[dict]]:
    issues: dict[int, list[dict]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            issues.setdefault(row["id_product"], []).append(row)
    return issues


def _block(rec: TeacherRecord, issues: list[dict], specs: dict[str, str]) -> str:
    req = rec.request
    page = ExtractedPage(title=req.product.name, text=req.source.text or "", specs=specs)
    notes = "\n".join(
        f"- [{i['severity']}] {i['type']}, поле {i['field']}: «{i['quote']}» → {i['suggestion']}"
        for i in sorted(issues, key=lambda i: RANK.get(i["severity"], 9))
    )
    return (f"=== Товар id {rec.id_product} ===\n{user_prompt(req, page)}\n\n"
            f"Поточна картка:\n{rec.result.content.model_dump_json()}\n\nЗауваження рецензента:\n{notes}")


def fix_messages(records: list[TeacherRecord], issues: dict[int, list[dict]], skill: str,
                 specs: dict[int, dict[str, str]]) -> list[dict[str, str]]:
    first = records[0].request
    page = ExtractedPage(title=first.product.name, text=first.source.text or "")
    system = build_messages(first, page, [], skill)[0]["content"] + "\n\n" + FIX_NOTE
    user = "\n\n".join(_block(r, issues[r.id_product], specs.get(r.id_product, {})) for r in records)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def pending_fixes(teacher: dict[int, TeacherRecord], issues: dict[int, list[dict]], done: dict[int, TeacherRecord]):
    """Картки із зауваженнями без придатного виправлення; найсерйозніші — першими."""
    todo = [r for i, r in teacher.items()
            if i in issues and r.result.content is not None and not (i in done and done[i].ready)]
    return sorted(todo, key=lambda r: (min(RANK.get(x["severity"], 9) for x in issues[r.id_product]), r.model_key,
                                       r.id_product))


async def run_fix(
    teacher: dict[int, TeacherRecord],
    issues: dict[int, list[dict]],
    out: Path,
    backend: ChatBackend,
    cfg: BackendConfig,
    skill: str,
    specs: dict[int, dict[str, str]] | None = None,
    batch_size: int = 20,
    budget_usd: float | None = None,
    price_in: float = 0.0,
    price_out: float = 0.0,
    retries: int = 3,
    backoff_s: float = 30.0,
) -> TeacherReport:
    specs = specs or {}
    out.parent.mkdir(parents=True, exist_ok=True)
    done = load_records(out)
    todo = pending_fixes(teacher, issues, done)
    report = TeacherReport(skipped=sum(1 for i in issues if i in done and done[i].ready))
    with out.open("a", encoding="utf-8") as f:
        for start in range(0, len(todo), batch_size):
            group = todo[start : start + batch_size]
            messages = fix_messages(group, issues, skill, specs)
            prompt = "".join(m["content"] for m in messages)
            estimate = _chars_cost(len(prompt), REPLY_CHARS * len(group), price_in, price_out)
            if budget_usd is not None and report.cost_usd + estimate > budget_usd:
                report.stopped = "budget"
                return report
            schema = BatchReply.model_json_schema() if cfg.json_schema else None
            reply, error = await _call_with_retries(lambda: backend.complete(messages, schema), retries, backoff_s)
            if reply is None:
                report.stopped = error
                return report
            report.cost_usd += _chars_cost(len(prompt), len(reply), price_in, price_out)
            try:
                items = {i.id_product: i for i in BatchReply.model_validate(parse_json_reply(reply)).items}
                failure = "missing_in_batch"
            except ValueError:
                items, failure = {}, "invalid_reply"
            for rec in group:
                item = items.get(rec.id_product)
                content, violations = None, []
                if item is not None:
                    content = normalize(GeneratedContent.model_validate(item.model_dump(exclude={"id_product"})),
                                        rec.request)
                    violations = validate(content, rec.request)
                fixed = TeacherRecord(
                    id_product=rec.id_product, model_key=rec.model_key, model=cfg.model,
                    created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), request=rec.request,
                    result=GenerationResult(content=content, violations=violations, attempts=1, backend=cfg.name,
                                            model=cfg.model, latency_ms=0, raw_replies=[],
                                            error=None if item is not None else failure),
                )
                f.write(fixed.model_dump_json() + "\n")
                report.generated += 1
                if fixed.ready:
                    report.ready += 1
                elif content is None:
                    report.failed += 1
                else:
                    report.with_violations += 1
            f.flush()
    return report
