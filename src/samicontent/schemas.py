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


class Source(BaseModel):
    url: HttpUrl | None = None
    text: str | None = None

    @model_validator(mode="after")
    def _url_or_text(self) -> "Source":
        if self.url is None and not (self.text and self.text.strip()):
            raise ValueError("source needs url or text")
        return self


class GenerateRequest(BaseModel):
    product: ProductContext
    source: Source
    allowed_features: list[FeatureOption] = Field(default_factory=list)
    allowed_tags: list[str] = Field(default_factory=list)
    mode: Literal["new", "rewrite"]
    backend: str | None = None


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


class ExtractedPage(BaseModel):
    """Те, що вдалося витягнути зі сторінки постачальника або вставленого тексту."""

    url: str | None = None
    title: str = ""
    text: str
    specs: dict[str, str] = Field(default_factory=dict)
