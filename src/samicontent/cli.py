"""Командний рядок: одна генерація (generate) і запуск HTTP-сервісу (serve)."""

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from .backends import BackendConfig, ChatBackend, OpenAICompatBackend, default_backend_name, load_backends
from .extract import MIN_TEXT_CHARS, ExtractionError, extract_generic, extract_source, make_client, merge_parts
from .generate import GenerationResult, generate
from .prompt import load_style_examples
from .schemas import ExtractedPage, GenerateRequest, PagePart, Source
from .settings import Settings

app = typer.Typer(add_completion=False, no_args_is_help=True)
dataset_app = typer.Typer(no_args_is_help=True, help="Побудова датасету")
app.add_typer(dataset_app, name="dataset")

# Точка підміни бекенда (тести підставляють сюди дублер).
backend_factory: Callable[[BackendConfig], ChatBackend] = OpenAICompatBackend

EXIT_OK, EXIT_ERROR, EXIT_VIOLATIONS = 0, 1, 2


def _fail(message: str) -> None:
    typer.echo(message, err=True)
    raise typer.Exit(EXIT_ERROR)


async def _page(req: GenerateRequest, url: list[str], text_file: Path | None, html_file: Path | None) -> ExtractedPage:
    if html_file is not None:
        page = extract_generic(html_file.read_text(encoding="utf-8"), None)
        found = len(page.text) + sum(len(k) + len(v) for k, v in page.specs.items())
        if found < MIN_TEXT_CHARS:
            raise ExtractionError("too_little_text", f"{found} < {MIN_TEXT_CHARS} символів — вставте текст вручну")
        part = PagePart(url=str(html_file), title=page.title, text=page.text, specs=page.specs)
        return merge_parts([part]).model_copy(update={"url": None})
    if text_file is not None:
        source = Source(text=text_file.read_text(encoding="utf-8"))
    elif url:
        source = Source(urls=url)
    else:
        source = req.source
    async with make_client() as http:
        return await extract_source(source, http)


async def _run(req: GenerateRequest, cfg: BackendConfig, page_args, examples_path: Path | None) -> GenerationResult:
    page = await _page(req, *page_args)
    return await generate(req, page, backend_factory(cfg), cfg, load_style_examples(examples_path))


@app.command("generate")
def generate_cmd(
    request: Annotated[Path, typer.Option(help="JSON із GenerateRequest")],
    url: Annotated[list[str] | None, typer.Option(help="Сторінка постачальника (можна кілька разів)")] = None,
    text_file: Annotated[Path | None, typer.Option(help="Файл із вставленим текстом")] = None,
    html_file: Annotated[Path | None, typer.Option(help="Збережена HTML-сторінка (без мережі)")] = None,
    backend: Annotated[str | None, typer.Option(help="Назва бекенда з конфігу")] = None,
    backends: Annotated[Path | None, typer.Option(help="YAML із бекендами")] = None,
    examples: Annotated[Path | None, typer.Option(help="JSONL зі зразками стилю")] = None,
    out: Annotated[Path | None, typer.Option(help="Записати результат у файл")] = None,
) -> None:
    """Згенерувати поля одного товару й надрукувати GenerationResult у JSON.

    Код виходу: 0 — без порушень, 2 — є порушення, 1 — помилка.
    """
    settings = Settings()
    if not request.is_file():
        _fail(f"файл запиту не знайдено: {request}")
    try:
        req = GenerateRequest.model_validate_json(request.read_text(encoding="utf-8"))
    except ValidationError as e:
        _fail(f"некоректний запит {request}: {e}")
    configs = load_backends(backends or settings.backends_path)
    name = backend or req.backend or default_backend_name(configs)
    if name not in configs:
        _fail(f"невідомий бекенд: {name} (є: {', '.join(configs)})")

    try:
        result = asyncio.run(_run(req, configs[name], (url or [], text_file, html_file), examples or settings.style_examples_path))
    except ExtractionError as e:
        _fail(f"не вдалося отримати сторінку: {e.code} {e.detail}")

    payload = result.model_dump_json(indent=2)
    if out is not None:
        out.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload + "\n")
    if result.content is None:
        raise typer.Exit(EXIT_ERROR)
    raise typer.Exit(EXIT_VIOLATIONS if result.violations else EXIT_OK)


def load_product_names(dsn: str) -> list[tuple[int, str]]:
    from .dataset.db import product_names

    return product_names(dsn)


@dataset_app.command("reference")
def dataset_reference_cmd(
    dir: Annotated[Path, typer.Option(help="Тека з еталонними *.md")] = Path("data/reference/host-texts"),
    manual: Annotated[Path, typer.Option(help="YAML «назва: id_product»")] = Path("data/reference/manual_map.yaml"),
    out: Annotated[Path, typer.Option(help="Вихідний JSONL")] = Path("data/reference/reference.jsonl"),
    dsn: Annotated[str | None, typer.Option(help="mysql://… (типово SAMICONTENT_CATALOG_DSN)")] = None,
) -> None:
    """Розібрати еталонні тексти й зіставити їх із товарами каталогу."""
    import json

    import yaml

    from .dataset.reference import match_reference, parse_reference

    dsn = dsn or Settings().catalog_dsn
    if not dsn:
        _fail("не задано DSN: --dsn або SAMICONTENT_CATALOG_DSN")
    mapping = yaml.safe_load(manual.read_text(encoding="utf-8")) if manual.is_file() else {}
    matches = match_reference(parse_reference(dir), load_product_names(dsn), mapping or {})
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for m in matches:
            f.write(json.dumps({**m.ref.model_dump(), "id_product": m.id_product, "candidates": m.candidates}, ensure_ascii=False) + "\n")
    ok = sum(1 for m in matches if m.id_product)
    typer.echo(f"зіставлено {ok}/{len(matches)} → {out}")
    for m in matches:
        if not m.id_product:
            typer.echo(f"  ? {m.ref.group}: {m.ref.name} — кандидати {m.candidates or 'немає'}")


def load_catalog(dsn: str):
    from .dataset.catalog import export_catalog
    from .dataset.db import connect

    with connect(dsn) as conn:
        return export_catalog(conn)


@dataset_app.command("export")
def dataset_export_cmd(
    out_dir: Annotated[Path, typer.Option(help="Куди писати catalog.jsonl і allowed.json")] = Path("data"),
    dsn: Annotated[str | None, typer.Option(help="mysql://… (типово SAMICONTENT_CATALOG_DSN)")] = None,
) -> None:
    """Експортувати каталог і довідники дозволених характеристик/тегів за категоріями."""
    import json
    from collections import Counter

    from .dataset.catalog import allowed_features_by_category, allowed_tags_by_category, prompt_features_by_category

    dsn = dsn or Settings().catalog_dsn
    if not dsn:
        _fail("не задано DSN: --dsn або SAMICONTENT_CATALOG_DSN")
    products = load_catalog(dsn)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "catalog.jsonl").open("w", encoding="utf-8") as f:
        for p in products:
            f.write(p.model_dump_json() + "\n")
    full = allowed_features_by_category(products)
    features = prompt_features_by_category(products)
    allowed = {
        # для запиту моделі: відібрані, з поділом closed/open
        "features": {cat: [o.model_dump() for o in opts] for cat, opts in features.items()},
        # повний довідник — для аналізу й еталонних характеристик
        "features_all": {cat: [o.model_dump() for o in opts] for cat, opts in full.items()},
        "tags": allowed_tags_by_category(products),
    }
    (out_dir / "allowed.json").write_text(json.dumps(allowed, ensure_ascii=False, indent=1), encoding="utf-8")
    with_features = sum(1 for p in products if p.features)
    typer.echo(f"товарів {len(products)}, з характеристиками {with_features}, активних {sum(p.active for p in products)}")
    for cat, n in Counter(p.category or "—" for p in products).most_common():
        key = cat if cat != "—" else ""
        opts = features.get(key, [])
        closed = sum(1 for o in opts if o.kind == "closed")
        typer.echo(f"  {cat}: {n} товарів, характеристик {len(opts)} з {len(full.get(key, []))} (закритих {closed})")


# Зразки стилю (по 2 з групи): МОДЕРН шеніл і екошкіра — ті, що цитує SKILL.md; KEN і ГРАС; MATIS і MARK велюр
DEFAULT_STYLE_IDS = "983,946,956,948,906,918"


@dataset_app.command("split")
def dataset_split_cmd(
    catalog: Annotated[Path, typer.Option(help="catalog.jsonl з dataset export")] = Path("data/catalog.jsonl"),
    reference: Annotated[Path, typer.Option(help="reference.jsonl з dataset reference")] = Path("data/reference/reference.jsonl"),
    style_ids: Annotated[str, typer.Option(help="id товарів-зразків стилю через кому")] = DEFAULT_STYLE_IDS,
    seed: Annotated[int, typer.Option()] = 71,
    val_refs: Annotated[int, typer.Option(help="Скільки еталонів у val")] = 8,
    out: Annotated[Path, typer.Option(help="Вихідний JSON")] = Path("data/splits.json"),
) -> None:
    """Розбити каталог на train/val/test за сімействами моделей і перевірити витік."""
    import json

    from selectolax.lexbor import LexborHTMLParser

    from .dataset.catalog import CatalogProduct
    from .dataset.clean import clean_html, model_key, scrub_contacts_prices
    from .dataset.split import flagged_eval_ids, leakage_report, split

    products = [CatalogProduct.model_validate_json(line) for line in catalog.read_text(encoding="utf-8").splitlines() if line]
    refs = [json.loads(line) for line in reference.read_text(encoding="utf-8").splitlines() if line]
    ref_ids = [r["id_product"] for r in refs if r.get("id_product")]
    styles = [int(x) for x in style_ids.split(",") if x.strip()]

    texts, scrubbed = {}, 0
    for p in products:
        html = clean_html(p.description_short + p.description)
        plain = LexborHTMLParser(f"<html><body>{html}</body></html>").body.text(separator=" ")
        plain, removed = scrub_contacts_prices(plain)
        scrubbed += bool(removed)
        texts[p.id_product] = plain
    # для еталонних товарів справжня ціль — еталонний текст, а не старий опис у каталозі
    for r in refs:
        if r.get("id_product") in texts:
            texts[r["id_product"]] = f"{r.get('short', '')} {r.get('full', '')}".strip()
    keys = {p.id_product: model_key(p) for p in products}
    groups = {r["id_product"]: r.get("group", "") for r in refs if r.get("id_product")}
    result = split(products, ref_ids, styles, seed=seed, val_refs=val_refs, texts=texts, ref_groups=groups)
    report = leakage_report(result, texts, keys)

    out.parent.mkdir(parents=True, exist_ok=True)
    excluded = flagged_eval_ids(report, ref_ids)
    payload = {"seed": seed, **result, "eval_exclude": excluded, "keys": {str(k): v for k, v in keys.items()}, "leakage": report.model_dump()}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    fam = {s: len({keys[i] for i in result[s]}) for s in ("train", "val", "test")}
    for s in ("train", "val", "test"):
        typer.echo(f"{s}: {len(result[s])} товарів, {fam[s]} сімейств")
    typer.echo(f"еталон: val {len(result['ref_val'])}, test {len(result['ref_test'])}, зразки стилю {len(result['style'])}")
    typer.echo(f"ціни/контакти прибрано в {scrubbed} товарах")
    typer.echo(f"спільних model_key: {sum(len(v) for v in report.shared_keys.values())}")
    typer.echo(f"не в автоматичній оцінці (текст близький до train): {len(excluded)}")
    typer.echo(f"пар eval↔train зі збігом 8-грамів ≥50 %: {len(report.ngram_pairs)} → {out}")


@dataset_app.command("smoke")
def dataset_smoke_cmd(
    candidates: Annotated[Path, typer.Option(help="YAML кандидатів у форматі backends")] = Path("config/candidates.yaml"),
    data_dir: Annotated[Path, typer.Option(help="Тека з catalog.jsonl, splits.json, allowed.json")] = Path("data"),
    limit: Annotated[int | None, typer.Option(help="Скільки val-еталонів брати")] = None,
    only: Annotated[list[str] | None, typer.Option(help="Лише ці кандидати (можна кілька)")] = None,
    out: Annotated[Path, typer.Option(help="JSONL з відповідями")] = Path("data/smoke/smoke.jsonl"),
) -> None:
    """Порівняти базові моделі на val-еталонних товарах (test не використовується)."""
    import json

    from .dataset.catalog import CatalogProduct
    from .dataset.smoke import build_case, smoke_eval, summarize

    splits = json.loads((data_dir / "splits.json").read_text(encoding="utf-8"))
    allowed = json.loads((data_dir / "allowed.json").read_text(encoding="utf-8"))
    val_refs = set(splits["ref_val"])
    products = [CatalogProduct.model_validate_json(line)
                for line in (data_dir / "catalog.jsonl").read_text(encoding="utf-8").splitlines() if line]
    cases = [build_case(p, allowed) for p in products if p.id_product in val_refs]
    cfgs = load_backends(candidates)
    if only:
        cfgs = {k: v for k, v in cfgs.items() if k in only}
    backends = {name: (cfg, backend_factory(cfg)) for name, cfg in cfgs.items()}
    rows = asyncio.run(smoke_eval(cases, backends, limit))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a" if only else "w", encoding="utf-8") as f:
        for r in rows:
            f.write(r.model_dump_json() + "\n")
    typer.echo("кандидат | модель | n | валідних | порушень (сер.) | латентність, мед. мс | символів опису, мед.")
    for s in summarize(rows):
        typer.echo(f"{s.backend} | {s.model} | {s.n} | {s.valid_share:.0%} | {s.violations_mean:.1f} | "
                   f"{s.latency_median_ms:.0f} | {s.chars_median:.0f}".replace("%", " %"))


@app.command("serve")
def serve_cmd(
    host: Annotated[str, typer.Option()] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8765,
) -> None:
    """Запустити HTTP API (налаштування — змінні SAMICONTENT_* або .env)."""
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(Settings()), host=host, port=port)
