"""Генерація полів товару: запит → модель → розбір → нормалізація → перевірка, з однією повторною спробою."""

import json
import time

from pydantic import BaseModel, ValidationError

from .backends import BackendConfig, ChatBackend
from .prompt import StyleExample, build_messages
from .schemas import ExtractedPage, GeneratedContent, GenerateRequest, Violation
from .validate import normalize, validate

MAX_ATTEMPTS = 2


class GenerationResult(BaseModel):
    content: GeneratedContent | None
    violations: list[Violation]
    attempts: int
    backend: str
    model: str
    latency_ms: int
    raw_replies: list[str]
    error: str | None
    source_warnings: list[str] = []


def parse_json_reply(text: str) -> dict:
    """Перший збалансований JSON-об'єкт у відповіді; огорожі ```json і текст довкола ігноруються."""
    start = text.find("{")
    while start != -1:
        depth, in_string, escaped = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
            elif ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        value = json.loads(text[start : i + 1])
                    except json.JSONDecodeError:
                        break
                    if isinstance(value, dict):
                        return value
                    break
        start = text.find("{", start + 1)
    raise ValueError("у відповіді немає JSON-об'єкта")


def _feedback(violations: list[Violation]) -> str:
    lines = [f"- {v.field}: {v.code} ({v.detail})" for v in violations]
    return "Відповідь не пройшла перевірку. Виправ і поверни повний JSON знову:\n" + "\n".join(lines)


async def generate(
    req: GenerateRequest,
    page: ExtractedPage,
    backend: ChatBackend,
    cfg: BackendConfig,
    examples: list[StyleExample],
    skill: str | None = None,
) -> GenerationResult:
    messages = build_messages(req, page, examples, skill)
    schema = GeneratedContent.model_json_schema() if cfg.json_schema else None
    raw: list[str] = []
    best: tuple[GeneratedContent, list[Violation]] | None = None
    content: GeneratedContent | None = None
    violations: list[Violation] = []
    error: str | None = None
    started = time.monotonic()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        reply = await backend.complete(messages, schema)
        raw.append(reply)
        try:
            content = normalize(GeneratedContent.model_validate(parse_json_reply(reply)), req)
            violations, error = validate(content, req), None
            if best is None or len(violations) <= len(best[1]):
                best = (content, violations)
            feedback = _feedback(violations) if violations else None
        except ValueError as e:
            content, violations = None, []
            error = "invalid_schema" if isinstance(e, ValidationError) else "invalid_json"
            feedback = (
                "Відповідь має бути одним JSON-об'єктом за описаною схемою, без пояснень. "
                f"Помилка: {error}. Поверни повний JSON знову."
            )
        if feedback is None:
            break
        if attempt < MAX_ATTEMPTS:
            messages = [*messages, {"role": "assistant", "content": reply}, {"role": "user", "content": feedback}]

    if content is None and best is not None:  # остання спроба не розібралась, але раніша була придатна
        (content, violations), error = best, None
    return GenerationResult(
        content=content,
        violations=violations,
        attempts=len(raw),
        backend=cfg.name,
        model=cfg.model,
        latency_ms=int((time.monotonic() - started) * 1000),
        raw_replies=raw,
        error=error,
        source_warnings=list(page.warnings),
    )
