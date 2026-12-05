"""Єдиний запит до моделі — однаковий для всіх бекендів, вчителя й навчальних прикладів."""

from importlib.resources import files
from pathlib import Path
from string import Template

from pydantic import BaseModel

from .schemas import ExtractedPage, GeneratedContent, GenerateRequest
from .skill import SKILL_HEADING
from .validate import ALLOWED_TAGS, LIMITS, SECTION_TITLES


class StyleExample(BaseModel):
    input: str
    output: GeneratedContent


def load_style_examples(path: Path | None) -> list[StyleExample]:
    if path is None or not Path(path).is_file():
        return []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [StyleExample.model_validate_json(line) for line in lines if line.strip()]


def system_prompt() -> str:
    template = Template(files("samicontent.prompts").joinpath("system_uk.md").read_text(encoding="utf-8"))
    return template.substitute(
        sections=", ".join(f"«{t}»" for t in SECTION_TITLES),
        tags=", ".join(f"<{t}>" for t in sorted(ALLOWED_TAGS)),
        short_limit=LIMITS["description_short"],
        title_limit=LIMITS["meta_title"],
        meta_limit=LIMITS["meta_description"],
    )


def user_prompt(req: GenerateRequest, page: ExtractedPage) -> str:
    p = req.product
    lines = [
        f"Товар: {p.name}",
        f"Бренд: {p.brand or '—'}",
        f"Категорія: {p.category or '—'}",
        f"Режим: {'переписування наявного товару' if req.mode == 'rewrite' else 'новий товар'}",
    ]
    if req.mode == "rewrite":
        lines += ["", "Поточний короткий опис:", p.current.description_short or "—"]
        lines += ["", "Поточний опис (перепиши його, збережи факти):", p.current.description or "—"]

    urls = [part.url for part in page.parts] or ([page.url] if page.url else [])
    lines += ["", f"Джерело: {', '.join(urls) if urls else 'текст, вставлений менеджером'}"]
    if page.title:
        lines.append(f"Назва на сторінці: {page.title}")
    if len(page.parts) > 1:
        lines.append(
            "Сторінки нижче (блоки «###») описують варіанти одного товару: не роби з них окремі секції опису, "
            "напиши один опис товару, а відмінності варіантів (розміри, кількість місць) згадай у тексті. "
            "Розбіжні характеристики позначені назвою варіанта в дужках."
        )
    lines += ["", "Текст постачальника:", page.text or "—"]
    if page.specs:
        lines += ["", "Характеристики зі сторінки:", *(f"- {k}: {v}" for k, v in page.specs.items())]
    if req.siblings:
        lines += [
            "",
            "Сусідні варіанти цієї моделі вже описано так. Пиши інакше: інший зачин, інші речення й акценти, "
            "але ті самі факти моделі:",
            *(f"- {s}" for s in req.siblings),
        ]

    lines.append("")
    if req.allowed_features:
        lines.append(
            "Дозволені характеристики (у features — лише id звідси; "
            "для «вільне значення» пиши значення з джерела в proposed_new_values):"
        )
        for f in req.allowed_features:
            if f.kind == "open":
                lines.append(f"[{f.id_feature}] {f.name}: вільне значення")
                continue
            values = "; ".join(f"[{v.id_feature_value}] {v.value}" for v in f.values)
            lines.append(f"[{f.id_feature}] {f.name}: {values}")
    else:
        lines.append("Дозволених характеристик немає — features залиш порожнім, усе знайдене клади в proposed_new_values.")

    lines += ["", f"Дозволені теги: {', '.join(req.allowed_tags) if req.allowed_tags else 'немає'}"]
    return "\n".join(lines)


def build_messages(
    req: GenerateRequest, page: ExtractedPage, examples: list[StyleExample], skill: str | None = None
) -> list[dict[str, str]]:
    """Без `skill` вивід ідентичний для всіх бекендів; `skill` додає лише вчитель."""
    system = system_prompt()
    if skill:
        system = f"{system}\n\n{SKILL_HEADING}\n\n{skill}"
    messages = [{"role": "system", "content": system}]
    for ex in examples:
        messages.append({"role": "user", "content": ex.input})
        messages.append({"role": "assistant", "content": ex.output.model_dump_json()})
    messages.append({"role": "user", "content": user_prompt(req, page)})
    return messages
