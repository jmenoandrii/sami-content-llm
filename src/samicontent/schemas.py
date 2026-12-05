"""Схеми даних сервісу: запит на генерацію та результат."""

from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator


class FeatureValueOption(BaseModel):
    id_feature_value: int
    value: str


class FeatureOption(BaseModel):
    id_feature: int
    name: str
    values: list[FeatureValueOption]
    # closed — модель обирає id зі списку; open (числа, склад-речення) — пише значення,
    # сервіс зіставляє його з наявним, інакше воно йде на підтвердження менеджеру
    kind: Literal["closed", "open"] = "closed"


class FeatureAssignment(BaseModel):
    id_feature: int
    id_feature_value: int


class ProposedValue(BaseModel):
    """Нове значення характеристики, якого немає в довіднику; створюється лише після підтвердження менеджером."""

    id_feature: int
    value: str
    evidence: str


class CurrentFields(BaseModel):
    description_short: str = ""
    description: str = ""
    meta_title: str = ""
    meta_description: str = ""
    tags: list[str] = Field(default_factory=list)
    features: list[FeatureAssignment] = Field(default_factory=list)


class ProductContext(BaseModel):
    id_product: int | None = None
    name: str
    brand: str | None = None
    category: str | None = None
    current: CurrentFields = Field(default_factory=CurrentFields)


MAX_SOURCE_URLS = 5


class Source(BaseModel):
    """Звідки брати дані: одна чи кілька сторінок постачальника та/або вставлений текст."""

    url: HttpUrl | None = None
    urls: list[HttpUrl] = Field(default_factory=list)
    text: str | None = None

    def all_urls(self) -> list[str]:
        seen: list[str] = []
        for u in ([self.url] if self.url else []) + list(self.urls):
            if str(u) not in seen:
                seen.append(str(u))
        return seen

    @model_validator(mode="after")
    def _check(self) -> "Source":
        if not self.all_urls() and not (self.text and self.text.strip()):
            raise ValueError("source needs url(s) or text")
        if len(self.all_urls()) > MAX_SOURCE_URLS:
            raise ValueError(f"не більше {MAX_SOURCE_URLS} сторінок на товар")
        return self


class GenerateRequest(BaseModel):
    product: ProductContext
    source: Source
    allowed_features: list[FeatureOption] = Field(default_factory=list)
    allowed_tags: list[str] = Field(default_factory=list)
    mode: Literal["new", "rewrite"]
    backend: str | None = None
    siblings: list[str] = Field(default_factory=list)  # короткі описи вже згенерованих варіантів тієї ж моделі


class GeneratedContent(BaseModel):
    description_short: str
    description: str
    meta_title: str
    meta_description: str
    tags: list[str]
    features: list[FeatureAssignment]
    proposed_new_values: list[ProposedValue]
    proposed_new_tags: list[str]


class Violation(BaseModel):
    field: str
    code: str
    detail: str


class PagePart(BaseModel):
    """Одна сторінка постачальника до злиття."""

    url: str
    title: str = ""
    text: str = ""
    specs: dict[str, str] = Field(default_factory=dict)


class ExtractedPage(BaseModel):
    """Те, що вдалося витягнути зі сторінок постачальника та/або вставленого тексту.

    `text` і `specs` — злиття частин (`parts`); `warnings` — пропущені сторінки, скорочення тексту.
    """

    url: str | None = None
    title: str = ""
    text: str
    specs: dict[str, str] = Field(default_factory=dict)
    parts: list[PagePart] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
