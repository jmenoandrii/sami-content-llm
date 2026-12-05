import asyncio
import json

from samicontent.dataset.sft import build_sft, select_records, to_chat_record
from samicontent.dataset.teacher import build_case, load_records, run_teacher
from samicontent.schemas import FeatureAssignment, FeatureOption, FeatureValueOption, GeneratedContent
from samicontent.validate import normalize

from .test_teacher import ALLOWED, CFG, BatchScripted, _item, _p


def _records(tmp_path, valid_content, ids):
    out = tmp_path / "teacher.jsonl"
    products = [_p(i, f"Товар{i} M{i}") for i in ids]
    asyncio.run(run_teacher(products, ALLOWED, out, BatchScripted(_item(valid_content)), CFG, skill="S", batch_size=50))
    return load_records(out), {p.id_product: p for p in products}


def _with(rec, **content):
    new = rec.result.content.model_copy(update=content)
    return rec.model_copy(update={"result": rec.result.model_copy(update={"content": new})})


def _lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def test_chat_record_is_service_request_without_skill_or_siblings(valid_content):
    req, page = build_case(_p(1, "Диван A"), ALLOWED, siblings=["СУСІД"])
    messages = to_chat_record(req, valid_content, page)["messages"]
    assert [m["role"] for m in messages] == ["system", "user", "assistant"]
    assert "СУСІД" not in messages[1]["content"] and "Правила SEO-тексту" not in messages[0]["content"]
    assert json.loads(messages[2]["content"]) == json.loads(valid_content.model_dump_json())


def test_selection_prefers_manual_then_fixed_and_honours_lists(tmp_path, valid_content):
    base, _ = _records(tmp_path, valid_content, [1, 2, 3, 4])
    fixed = {i: _with(base[i], meta_description="ВИПРАВЛЕНО") for i in (1, 2, 3)}
    manual = {2: _with(base[2], meta_description="ВРУЧНУ")}
    chosen = select_records(base, fixed, manual, keep_original={3}, exclude={4})
    assert {i: r.result.content.meta_description for i, r in chosen.items() if i in (1, 2)} == {1: "ВИПРАВЛЕНО", 2: "ВРУЧНУ"}
    assert chosen[3] == base[3] and sorted(chosen) == [1, 2, 3]


def test_build_sft_filters_and_nests_fractions(tmp_path, valid_content):
    ids = list(range(1, 15))
    recs, catalog = _records(tmp_path, valid_content, ids)
    recs[2] = _with(recs[2], meta_title="x" * 300)  # порушення
    recs[3] = _with(recs[3], meta_description="Телефонуйте 067 123 45 67")  # контакт у цілі
    catalog[4] = catalog[4].model_copy(update={"active": False})
    splits = {"train": [i for i in ids if i not in (13, 14)], "val": [13], "test": [14]}
    out = tmp_path / "sft"
    report = build_sft(recs, catalog, ALLOWED, splits, out, active_only=True, min_features=1)
    assert report == {"train": 9, "valid": 1, "train_25": 2, "train_50": 4, "train_100": 9,
                      "rejected": {"violations": 1, "contacts": 1, "scope": 1}}
    names = lambda f: {m["messages"][1]["content"] for m in _lines(out / f)}
    assert names("train_25.jsonl") < names("train_50.jsonl") < names("train_100.jsonl") == names("train.jsonl")
    assert not any("Товар14 " in n for n in names("train.jsonl") | names("valid.jsonl"))


def test_target_writes_open_feature_values_as_text_not_hidden_ids(valid_content):
    options = [
        FeatureOption(id_feature=7, name="Каркас", values=[FeatureValueOption(id_feature_value=412, value="Бук")]),
        FeatureOption(id_feature=9, name="Ширина, см", kind="open",
                      values=[FeatureValueOption(id_feature_value=777, value="210")]),
    ]
    req, page = build_case(_p(1, "Диван A"), ALLOWED, siblings=[])
    req = req.model_copy(update={"allowed_features": options})
    content = valid_content.model_copy(update={"features": [
        FeatureAssignment(id_feature=7, id_feature_value=412), FeatureAssignment(id_feature=9, id_feature_value=777)],
        "proposed_new_values": []})
    messages = to_chat_record(req, content, page)["messages"]
    target = GeneratedContent.model_validate_json(messages[-1]["content"])
    assert "777" not in messages[1]["content"]
    assert [(f.id_feature, f.id_feature_value) for f in target.features] == [(7, 412)]
    assert [(p.id_feature, p.value, p.evidence) for p in target.proposed_new_values] == [(9, "210", "Ширина, см: 210")]
    assert normalize(target, req).features == content.features  # сервіс повертає ті самі id
