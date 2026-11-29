"""Швидке порівняння базових моделей на val-еталонних товарах (до навчання).

Вхід — лише дані каталогу (назва, бренд, категорія, характеристики); поточний опис еталонного товару —
це сам еталон, тому в запит він не потрапляє. Лише val, ніколи не test.
"""

import statistics

from pydantic import BaseModel

from ..backends import BackendConfig, ChatBackend
from ..generate import generate
from ..schemas import ExtractedPage, FeatureOption, GeneratedContent, GenerateRequest, ProductContext, Source
from .catalog import CatalogProduct

SOURCE_NOTE = "Дані з каталогу магазину: назва, бренд, категорія та характеристики (тексту постачальника немає)."


class SmokeRow(BaseModel):
    backend: str
    model: str
    id_product: int
    valid: bool
    violations: int
    latency_ms: int
    chars: int  # довжина повного опису (HTML), 0 — відповіді немає
    error: str | None = None
    content: GeneratedContent | None = None


class SmokeSummary(BaseModel):
    backend: str
    model: str
    n: int
    valid_share: float
    violations_mean: float
    latency_median_ms: float
    chars_median: float


Case = tuple[GenerateRequest, ExtractedPage]


def build_case(product: CatalogProduct, allowed: dict) -> Case:
    cat = product.category or ""
    req = GenerateRequest(
        product=ProductContext(id_product=product.id_product, name=product.name, brand=product.brand, category=product.category),
        source=Source(text=SOURCE_NOTE),
        allowed_features=[FeatureOption.model_validate(o) for o in allowed.get("features", {}).get(cat, [])],
        allowed_tags=list(allowed.get("tags", {}).get(cat, [])),
        mode="new",
    )
    page = ExtractedPage(title=product.name, text=SOURCE_NOTE, specs=dict(product.feature_values))
    return req, page


async def smoke_eval(
    cases: list[Case],
    backends: dict[str, tuple[BackendConfig, ChatBackend]],
    limit: int | None = None,
) -> list[SmokeRow]:
    rows: list[SmokeRow] = []
    for name, (cfg, backend) in backends.items():
        failure: str | None = None  # бекенд упав (напр. 501 від Ollama) — решту кейсів не викликаємо
        for req, page in cases[:limit]:
            if failure is None:
                try:
                    r = await generate(req, page, backend, cfg, [])
                except Exception as e:  # noqa: BLE001 — один зламаний кандидат не зупиняє порівняння
                    failure = f"backend_error: {str(e)[:200]}"
            if failure is not None:
                rows.append(SmokeRow(backend=name, model=cfg.model, id_product=req.product.id_product or 0,
                                     valid=False, violations=0, latency_ms=0, chars=0, error=failure))
                continue
            rows.append(
                SmokeRow(
                    backend=name,
                    model=cfg.model,
                    id_product=req.product.id_product or 0,
                    valid=r.content is not None and not r.violations,
                    violations=len(r.violations),
                    latency_ms=r.latency_ms,
                    chars=len(r.content.description) if r.content else 0,
                    error=r.error,
                    content=r.content,
                )
            )
    return rows


def summarize(rows: list[SmokeRow]) -> list[SmokeSummary]:
    by: dict[str, list[SmokeRow]] = {}
    for r in rows:
        by.setdefault(r.backend, []).append(r)
    return [
        SmokeSummary(
            backend=name,
            model=rs[0].model,
            n=len(rs),
            valid_share=sum(r.valid for r in rs) / len(rs),
            violations_mean=sum(r.violations for r in rs) / len(rs),
            latency_median_ms=statistics.median(r.latency_ms for r in rs),
            chars_median=statistics.median(r.chars for r in rs),
        )
        for name, rs in by.items()
    ]
