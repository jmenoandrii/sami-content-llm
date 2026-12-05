from fastapi.testclient import TestClient

from samicontent.ui import build_case_from_form, create_ui_app

ALLOWED = {"features": {"Дивани": [{"id_feature": 7, "name": "Каркас",
                                    "values": [{"id_feature_value": 412, "value": "Бук"}]}]},
           "tags": {"Дивани": ["диван"]}}
FORM = {"name": "Диван Оксфорд", "brand": "Віка", "category": "Дивани", "text": "Каркас із бука.",
        "specs": "Ширина, см: 210\nКаркас: Бук\nбез двокрапки"}


def test_form_becomes_new_product_request_with_category_dictionary():
    req, page = build_case_from_form(FORM, ALLOWED)
    assert req.mode == "new" and req.product.name == "Диван Оксфорд" and req.source.text == "Каркас із бука."
    assert [f.id_feature for f in req.allowed_features] == [7] and req.allowed_tags == ["диван"]
    assert page.specs == {"Ширина, см": "210", "Каркас": "Бук"}


def test_current_description_switches_to_rewrite():
    req, _ = build_case_from_form({**FORM, "text": "", "current": "<p>Старий опис</p>"}, ALLOWED)
    assert req.mode == "rewrite" and req.product.current.description == "<p>Старий опис</p>"


class Fake:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def complete(self, messages, schema):
        self.calls.append(messages)
        return self.reply


def test_page_and_generate_endpoint(valid_content):
    reply = valid_content.model_copy(update={"features": [], "tags": ["диван"]}).model_dump_json()
    fake = Fake("<think>\n\n</think>\n\n" + reply)
    client = TestClient(create_ui_app({"lora-100": lambda: fake}, ALLOWED))
    page = client.get("/")
    assert page.status_code == 200 and "<form" in page.text and "Дивани" in page.text and "lora-100" in page.text
    r = client.post("/generate", json=FORM)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content"]["meta_title"] == valid_content.meta_title and body["violations"] == []
    assert body["model"] == "lora-100" and "Диван Оксфорд" in fake.calls[0][-1]["content"]
    assert client.post("/generate", json={**FORM, "text": ""}).status_code == 422


def test_model_is_chosen_per_request_and_only_one_is_loaded(valid_content):
    reply = valid_content.model_copy(update={"features": [], "tags": ["диван"]}).model_dump_json()
    loaded = []

    def factory(name):
        def make():
            loaded.append(name)
            return Fake(reply)
        return make

    client = TestClient(create_ui_app({"lora-100": factory("lora-100"), "base": factory("base")}, ALLOWED))
    assert client.post("/generate", json={**FORM, "model": "base"}).json()["model"] == "base"
    client.post("/generate", json={**FORM, "model": "base"})
    client.post("/generate", json=FORM)  # без вибору — перша модель
    assert loaded == ["base", "lora-100"]
    assert client.post("/generate", json={**FORM, "model": "nope"}).status_code == 422
