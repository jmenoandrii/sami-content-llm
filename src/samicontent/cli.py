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


@app.command("serve")
def serve_cmd(
    host: Annotated[str, typer.Option()] = "127.0.0.1",
    port: Annotated[int, typer.Option()] = 8765,
) -> None:
    """Запустити HTTP API (налаштування — змінні SAMICONTENT_* або .env)."""
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(Settings()), host=host, port=port)
