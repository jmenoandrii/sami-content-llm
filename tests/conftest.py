import socket

import pytest


@pytest.fixture
def sample_request_dict() -> dict:
    """Мінімальний синтетичний запит: диван, одна характеристика з двома значеннями."""
    return {
        "product": {
            "id_product": None,
            "name": "Диван Оксфорд",
            "brand": "ДК меблі",
            "category": "Дивани",
            "current": {},
        },
        "source": {"text": "Диван Оксфорд. Каркас: масив бука. Ширина 210 см."},
        "allowed_features": [
            {
                "id_feature": 7,
                "name": "Матеріал каркаса",
                "values": [
                    {"id_feature_value": 412, "value": "Бук"},
                    {"id_feature_value": 413, "value": "ДСП"},
                ],
            }
        ],
        "allowed_tags": ["диван", "розкладний диван"],
        "mode": "new",
    }


VALID_DESCRIPTION = (
    "<h1><strong>Повний опис</strong></h1>"
    "<p>Диван Оксфорд — компактна модель для вітальні.</p>"
    "<h1><strong>Комплектація та матеріали</strong></h1>"
    "<ul><li>Каркас: масив бука</li></ul>"
    "<h1><strong>Розміри</strong></h1>"
    "<p>Ширина 210 см.</p>"
)


@pytest.fixture
def sample_request(sample_request_dict):
    from samicontent.schemas import GenerateRequest

    return GenerateRequest.model_validate(sample_request_dict)


@pytest.fixture
def valid_content():
    from samicontent.schemas import FeatureAssignment, GeneratedContent

    return GeneratedContent(
        description_short="<p>Компактний диван із каркасом з бука.</p>",
        description=VALID_DESCRIPTION,
        meta_title="Диван Оксфорд — купити в Києві",
        meta_description="Диван Оксфорд з каркасом із масиву бука, ширина 210 см. Доставка по Україні.",
        tags=["диван"],
        features=[FeatureAssignment(id_feature=7, id_feature_value=412)],
        proposed_new_values=[],
        proposed_new_tags=[],
    )


@pytest.fixture
def fixture_html():
    from pathlib import Path

    base = Path(__file__).parent / "fixtures" / "html"
    return lambda name: (base / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def no_dns(monkeypatch, request):
    """Тести не ходять у DNS: вигадані домени «не розв'язуються», а домен з маркером internal_dns — у 10.0.0.7."""
    from samicontent.extract import fetch

    async def fake_resolve(host: str) -> list[str]:
        if host == "internal.example":
            return ["10.0.0.7"]
        raise socket.gaierror("no dns in tests")

    if "real_dns" not in request.keywords:
        monkeypatch.setattr(fetch, "resolve", fake_resolve)
