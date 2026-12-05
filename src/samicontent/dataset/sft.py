"""Навчальні приклади для MLX з карток вчителя.

Учень отримує той самий запит, що й під час роботи сервісу: без SEO-скілу, зразків стилю й сусідніх варіантів.
Для товару береться ручна правка, інакше виправлена картка, інакше оригінал.
"""

import json
import random
from pathlib import Path

from ..prompt import build_messages
from ..schemas import ExtractedPage, GeneratedContent, GenerateRequest, ProposedValue
from ..validate import validate
from .catalog import CatalogProduct
from .clean import scrub_contacts_prices
from .teacher import TeacherRecord, build_case


def _as_model_writes(content: GeneratedContent, req: GenerateRequest) -> GeneratedContent:
    """Ціль у тому вигляді, який модель може вивести із запиту.

    Значень відкритих характеристик у запиті немає, тож їхні id повертаються в `proposed_new_values` текстом;
    `normalize()` сервісу знову зіставить їх з наявними.
    """
    hidden = {(f.id_feature, v.id_feature_value): (f.name, v.value)
              for f in req.allowed_features if f.kind == "open" for v in f.values}
    features, proposed = [], list(content.proposed_new_values)
    for pair in content.features:
        known = hidden.get((pair.id_feature, pair.id_feature_value))
        if known is None:
            features.append(pair)
        else:
            name, value = known
            proposed.append(ProposedValue(id_feature=pair.id_feature, value=value, evidence=f"{name}: {value}"))
    return content.model_copy(update={"features": features, "proposed_new_values": proposed})


def to_chat_record(req: GenerateRequest, content: GeneratedContent, page: ExtractedPage) -> dict:
    messages = build_messages(req.model_copy(update={"siblings": []}), page, [], None)
    return {"messages": [*messages, {"role": "assistant", "content": _as_model_writes(content, req).model_dump_json()}]}


def select_records(
    teacher: dict[int, TeacherRecord],
    fixed: dict[int, TeacherRecord],
    manual: dict[int, TeacherRecord],
    keep_original: set[int] = frozenset(),
    exclude: set[int] = frozenset(),
) -> dict[int, TeacherRecord]:
    chosen: dict[int, TeacherRecord] = {}
    for i, rec in teacher.items():
        if i in exclude:
            continue
        if i in manual:
            rec = manual[i]
        elif i not in keep_original and i in fixed and fixed[i].ready:
            rec = fixed[i]
        chosen[i] = rec
    return chosen


def _has_contacts(content: GeneratedContent) -> bool:
    texts = (content.description, content.description_short, content.meta_title, content.meta_description)
    return any(scrub_contacts_prices(t)[1] for t in texts)


def build_sft(
    records: dict[int, TeacherRecord],
    catalog: dict[int, CatalogProduct],
    allowed: dict,
    splits: dict,
    out_dir: Path,
    fractions: tuple[float, ...] = (0.25, 0.5, 1.0),
    seed: int = 71,
    active_only: bool = True,
    min_features: int = 5,
) -> dict:
    """Пише train.jsonl, valid.jsonl і вкладені train_<відсоток>.jsonl; повертає розміри та причини відмов."""
    rejected = {"violations": 0, "contacts": 0, "scope": 0}
    test = {*splits.get("test", []), *splits.get("ref_test", [])}
    sets: dict[str, list[dict]] = {}
    for name, split in (("train", "train"), ("valid", "val")):
        rows = []
        for i in sorted(set(splits.get(split, [])) - test):
            rec = records.get(i)
            if rec is None or rec.result.content is None:
                continue
            product = catalog[i]
            if (active_only and not product.active) or len(product.feature_values) < min_features:
                rejected["scope"] += 1
            elif _has_contacts(rec.result.content):
                rejected["contacts"] += 1
            elif validate(rec.result.content, rec.request):
                rejected["violations"] += 1
            else:
                rows.append(to_chat_record(rec.request, rec.result.content, build_case(product, allowed)[1]))
        sets[name] = rows
    shuffled = list(sets["train"])
    random.Random(seed).shuffle(shuffled)
    for fraction in fractions:
        sets[f"train_{round(fraction * 100)}"] = shuffled[: int(len(shuffled) * fraction)]
    sets["train"] = shuffled
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in sets.items():
        (out_dir / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return {**{name: len(rows) for name, rows in sets.items()}, "rejected": rejected}
