"""Генерація цільових текстів моделлю-вчителем: відновлювано, з урахуванням сусідніх варіантів і бюджету.

Вчитель переписує поточний (очищений) опис товару за SEO-скілом. Варіанти однієї моделі (`model_key`)
генеруються послідовно, і кожен наступний бачить короткі описи попередніх, щоб тексти не повторювались.
Результат — JSONL по рядку на спробу; для товару береться останній запис.

Пакетний режим (`batch_size` > 1) кладе кілька товарів в один запит: безкоштовний рівень Gemini рахує
запити, а не товари, а SEO-скіл і зразки стилю надсилаються раз на пакет. Учня це не стосується:
у навчальні приклади йде окремий запит кожного товару (`record.request`) і його картка з пакета.
"""

import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ValidationError
from selectolax.lexbor import LexborHTMLParser

from ..backends import BackendConfig, ChatBackend
from ..generate import GenerationResult, generate, parse_json_reply
from ..prompt import StyleExample, build_messages, user_prompt
from ..schemas import (
    CurrentFields,
    ExtractedPage,
    FeatureOption,
    GeneratedContent,
    GenerateRequest,
    ProductContext,
    Source,
)
from ..validate import normalize, validate
from .catalog import CatalogProduct
from .clean import clean_html, model_key, scrub_contacts_prices

SOURCE_NOTE = "Дані з каталогу магазину: поточний опис і характеристики (сторінки постачальника немає)."
CHARS_PER_TOKEN = 3
REPLY_CHARS = 4500  # середня відповідь вчителя в символах JSON; уточнюється після пробного прогону
MAX_SIBLINGS = 3

BATCH_NOTE = """## Пакетний режим

У запиті кілька товарів, кожен починається рядком «=== Товар id N ===». Опрацюй кожен окремо, лише за його
власними даними: не переноси факти, розміри й матеріали з одного товару в інший. Поверни один JSON-об'єкт
`{"items": [...]}` — по одному об'єкту на товар, у тому ж порядку, з полем `id_product` і всіма полями картки.
Товари однієї моделі в пакеті пиши по-різному: інший зачин, інший кут подачі, інші речення."""


class BatchItem(GeneratedContent):
    id_product: int


class BatchReply(BaseModel):
    items: list[BatchItem]


class TeacherRecord(BaseModel):
    id_product: int
    model_key: str
    model: str
    created_at: str
    request: GenerateRequest
    result: GenerationResult

    @property
    def ready(self) -> bool:
        """Придатний для навчання: є контент і немає порушень валідатора."""
        return self.result.content is not None and not self.result.violations


class TeacherReport(BaseModel):
    generated: int = 0
    ready: int = 0
    with_violations: int = 0
    failed: int = 0
    skipped: int = 0
    cost_usd: float = 0.0
    stopped: str | None = None  # "budget" або "backend_error: …"


def _clean(html: str) -> str:
    return scrub_contacts_prices(clean_html(html))[0]


def _plain(html: str) -> str:
    return " ".join((LexborHTMLParser(html).text(separator=" ") or "").split())


def build_case(
    product: CatalogProduct, allowed: dict, siblings: list[str] | None = None
) -> tuple[GenerateRequest, ExtractedPage]:
    cat = product.category or ""
    req = GenerateRequest(
        product=ProductContext(
            id_product=product.id_product,
            name=product.name,
            brand=product.brand,
            category=product.category,
            current=CurrentFields(
                description=_clean(product.description), description_short=_clean(product.description_short)
            ),
        ),
        source=Source(text=SOURCE_NOTE),
        allowed_features=[FeatureOption.model_validate(o) for o in allowed.get("features", {}).get(cat, [])],
        allowed_tags=list(allowed.get("tags", {}).get(cat, [])),
        mode="rewrite",
        siblings=list(siblings or []),
    )
    page = ExtractedPage(title=product.name, text=SOURCE_NOTE, specs=dict(product.feature_values))
    return req, page


def style_block(references: list[dict]) -> str:
    """Зразки стилю з еталону — текстом у системний запит вчителя (meta й теги в еталоні немає)."""
    lines = ["## Зразки стилю магазину", "", "Тексти власника магазину. Наслідуй тон і будову, не копіюй речення."]
    for ref in references:
        lines += ["", f"### {ref['name']}", "", "Короткий опис:", ref.get("short") or "—", "", "Повний опис:", ref.get("full") or "—"]
    return "\n".join(lines)


def _tokens(chars: int) -> float:
    return chars / CHARS_PER_TOKEN


def estimate_cost(prompts: list[str], price_in: float, price_out: float, reply_chars: int = REPLY_CHARS) -> float:
    """Оцінка в USD; ціни — за 1 млн токенів (вхід / вихід), токен ≈ 3 символи."""
    tokens_in = sum(_tokens(len(p)) for p in prompts)
    tokens_out = len(prompts) * _tokens(reply_chars)
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def _prompt_text(messages: list[dict]) -> str:
    return "".join(m["content"] for m in messages)


def load_records(path: Path) -> dict[int, TeacherRecord]:
    """Останній запис на товар (повторна спроба після помилки дописується в кінець)."""
    records: dict[int, TeacherRecord] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = TeacherRecord.model_validate_json(line)
                records[rec.id_product] = rec
    return records


def _families(products: list[CatalogProduct]) -> list[list[CatalogProduct]]:
    by: dict[str, list[CatalogProduct]] = {}
    for p in products:
        by.setdefault(model_key(p), []).append(p)
    return list(by.values())


Case = tuple[GenerateRequest, ExtractedPage]


def batch_messages(cases: list[Case], skill: str | None) -> list[dict[str, str]]:
    system = build_messages(*cases[0], [], skill)[0]["content"] + "\n\n" + BATCH_NOTE
    user = "\n\n".join(f"=== Товар id {req.product.id_product} ===\n{user_prompt(req, page)}" for req, page in cases)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def generate_batch(
    cases: list[Case], backend: ChatBackend, cfg: BackendConfig, skill: str | None
) -> tuple[dict[int, GenerationResult], str, str]:
    """Один запит на пакет → результат на кожен товар (без повторної спроби: невдалі підуть у наступний пакет).

    Повертає також текст запиту й відповіді — для обліку вартості.
    """
    messages = batch_messages(cases, skill)
    schema = BatchReply.model_json_schema() if cfg.json_schema else None
    started = time.monotonic()
    reply = await backend.complete(messages, schema)
    latency = int((time.monotonic() - started) * 1000)

    def result(content, violations, error, raw) -> GenerationResult:
        return GenerationResult(content=content, violations=violations, attempts=1, backend=cfg.name, model=cfg.model,
                                latency_ms=latency, raw_replies=raw, error=error)

    prompt = "".join(m["content"] for m in messages)
    try:
        parsed = BatchReply.model_validate(parse_json_reply(reply))
    except ValueError as e:
        error = "invalid_schema" if isinstance(e, ValidationError) else "invalid_json"
        return {req.product.id_product: result(None, [], error, [reply]) for req, _ in cases}, prompt, reply
    by_id = {item.id_product: item for item in parsed.items}
    results: dict[int, GenerationResult] = {}
    for req, _ in cases:
        item = by_id.get(req.product.id_product)
        if item is None:
            results[req.product.id_product] = result(None, [], "missing_in_batch", [])
            continue
        content = normalize(GeneratedContent.model_validate(item.model_dump(exclude={"id_product"})), req)
        results[req.product.id_product] = result(content, validate(content, req), None, [item.model_dump_json()])
    return results, prompt, reply


def _batches(families: list[list[CatalogProduct]], size: int) -> list[list[CatalogProduct]]:
    """Сімейство не розривається між пакетами, якщо вміщується в один."""
    batches: list[list[CatalogProduct]] = []
    current: list[CatalogProduct] = []
    for family in families:
        for chunk in (family[i : i + size] for i in range(0, len(family), size)):
            if current and len(current) + len(chunk) > size:
                batches.append(current)
                current = []
            current = current + chunk
    if current:
        batches.append(current)
    return batches


async def _call_with_retries(call, retries: int, backoff_s: float):
    """None + текст помилки, якщо бекенд так і не відповів (503, ліміт, мережа)."""
    for attempt in range(retries + 1):
        try:
            return await call(), None
        except Exception as e:  # noqa: BLE001 — почекати й повторити; перезапуск продовжить
            if attempt == retries:
                return None, f"backend_error: {str(e)[:200]}"
            await asyncio.sleep(backoff_s * (attempt + 1))
    return None, "backend_error"


def _chars_cost(prompt_chars: int, reply_chars: int, price_in: float, price_out: float) -> float:
    return (_tokens(prompt_chars) * price_in + _tokens(reply_chars) * price_out) / 1_000_000


async def run_teacher(
    products: list[CatalogProduct],
    allowed: dict,
    out: Path,
    backend: ChatBackend,
    cfg: BackendConfig,
    skill: str,
    examples: list[StyleExample] | None = None,
    budget_usd: float | None = None,
    price_in: float = 0.0,
    price_out: float = 0.0,
    retries: int = 3,
    backoff_s: float = 30.0,
    batch_size: int = 1,
) -> TeacherReport:
    examples = examples or []
    out.parent.mkdir(parents=True, exist_ok=True)
    done = load_records(out)
    report = TeacherReport()
    siblings: dict[str, list[str]] = {}
    pending: list[list[CatalogProduct]] = []
    for family in _families(products):
        key = model_key(family[0])
        siblings[key] = [_plain(r.result.content.description_short) for p in family
                         if (r := done.get(p.id_product)) and r.result.content]
        todo = [p for p in family if not ((r := done.get(p.id_product)) and r.result.content)]
        report.skipped += len(family) - len(todo)
        if todo:
            pending.append(todo)

    with out.open("a", encoding="utf-8") as f:

        def record(product: CatalogProduct, req: GenerateRequest, result: GenerationResult) -> None:
            rec = TeacherRecord(id_product=product.id_product, model_key=model_key(product), model=cfg.model,
                                created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                request=req, result=result)
            f.write(rec.model_dump_json() + "\n")
            f.flush()
            done[product.id_product] = rec
            report.generated += 1
            if rec.ready:
                report.ready += 1
            elif result.content is None:
                report.failed += 1
            else:
                report.with_violations += 1

        groups = _batches(pending, batch_size) if batch_size > 1 else [[p] for fam in pending for p in fam]
        for group in groups:
            cases = [build_case(p, allowed, siblings[model_key(p)][-MAX_SIBLINGS:]) for p in group]
            if batch_size > 1:
                prompt = "".join(m["content"] for m in batch_messages(cases, skill))
                estimate = _chars_cost(len(prompt), REPLY_CHARS * len(group), price_in, price_out)
            else:
                prompt = "".join(m["content"] for m in build_messages(*cases[0], examples, skill))
                estimate = estimate_cost([prompt], price_in, price_out)
            if budget_usd is not None and report.cost_usd + estimate > budget_usd:
                report.stopped = "budget"
                return report

            if batch_size > 1:
                answer, error = await _call_with_retries(lambda: generate_batch(cases, backend, cfg, skill), retries, backoff_s)
                if answer is None:
                    report.stopped = error
                    return report
                results, sent, reply = answer
                report.cost_usd += _chars_cost(len(sent), len(reply), price_in, price_out)
            else:
                single, error = await _call_with_retries(lambda: generate(*cases[0], backend, cfg, examples, skill),
                                                         retries, backoff_s)
                if single is None:
                    report.stopped = error
                    return report
                results = {group[0].id_product: single}
                report.cost_usd += _chars_cost(len(prompt) * single.attempts, sum(len(r) for r in single.raw_replies),
                                               price_in, price_out)

            for product, (req, _) in zip(group, cases):
                result = results[product.id_product]
                record(product, req, result)
                if result.content is not None:
                    siblings[model_key(product)].append(_plain(result.content.description_short))
    return report
