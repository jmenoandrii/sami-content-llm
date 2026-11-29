import asyncio

from samicontent.backends import BackendConfig
from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.smoke import SmokeRow, build_case, smoke_eval, summarize
from samicontent.schemas import FeatureAssignment
from tests.fakes import RepeatBackend

PRODUCT = CatalogProduct(
    id_product=956, name="Офісний стілець KEN", brand="AMF", category="Офісні стільці",
    description="<p>ЕТАЛОННИЙ ТЕКСТ, якого модель бачити не повинна</p>", description_short="<p>ЕТАЛОН коротко</p>",
    features=[FeatureAssignment(id_feature=7, id_feature_value=412)],
    feature_values={"Матеріал каркаса": "Бук", "Висота, см": "76"}, tags=["стілець"],
)
ALLOWED = {
    "features": {"Офісні стільці": [{"id_feature": 7, "name": "Матеріал каркаса", "kind": "closed",
                                     "values": [{"id_feature_value": 412, "value": "Бук"}]}]},
    "tags": {"Офісні стільці": ["диван", "стілець"]},
}


def test_build_case_uses_catalog_data_but_never_the_reference_text():
    req, page = build_case(PRODUCT, ALLOWED)
    assert req.mode == "new" and req.product.name == "Офісний стілець KEN" and req.product.brand == "AMF"
    assert req.product.current.description == "" and req.product.current.description_short == ""
    assert [f.id_feature for f in req.allowed_features] == [7] and req.allowed_tags == ["диван", "стілець"]
    assert page.specs == {"Матеріал каркаса": "Бук", "Висота, см": "76"}
    assert "ЕТАЛОН" not in page.model_dump_json() + req.model_dump_json()


def test_build_case_for_category_without_dictionary():
    req, _ = build_case(PRODUCT.model_copy(update={"category": "Комоди"}), ALLOWED)
    assert req.allowed_features == [] and req.allowed_tags == []


def _cfg(name: str) -> BackendConfig:
    return BackendConfig(name=name, base_url="http://x/v1", model=f"m-{name}")


def test_smoke_eval_runs_every_backend_on_every_case_and_summarizes(valid_content):
    valid = valid_content.model_copy(update={"features": [], "tags": ["диван"]}).model_dump_json()
    cases = [build_case(PRODUCT.model_copy(update={"id_product": i}), ALLOWED) for i in (1, 2, 3)]
    backends = {"good": (_cfg("good"), RepeatBackend(valid)), "bad": (_cfg("bad"), RepeatBackend("не json"))}
    rows = asyncio.run(smoke_eval(cases, backends, limit=2))
    assert [(r.backend, r.id_product) for r in rows] == [("good", 1), ("good", 2), ("bad", 1), ("bad", 2)]
    good = [r for r in rows if r.backend == "good"]
    assert all(r.valid and r.violations == 0 and r.chars > 0 and r.content is not None for r in good)
    bad = [r for r in rows if r.backend == "bad"]
    assert all(not r.valid and r.error == "invalid_json" and r.chars == 0 for r in bad)
    assert backends["bad"][1].calls == 4  # дві спроби на кейс

    summary = {s.backend: s for s in summarize(rows)}
    assert summary["good"].n == 2 and summary["good"].valid_share == 1.0 and summary["good"].model == "m-good"
    assert summary["bad"].valid_share == 0.0 and summary["bad"].chars_median == 0


def test_summarize_counts_violations_mean():
    rows = [SmokeRow(backend="b", model="m", id_product=i, valid=v == 0, violations=v, latency_ms=l, chars=100)
            for i, (v, l) in enumerate([(0, 100), (3, 300), (1, 200)])]
    s = summarize(rows)[0]
    assert s.violations_mean == 4 / 3 and s.latency_median_ms == 200 and round(s.valid_share, 3) == 0.333


def test_smoke_command_uses_only_val_references(tmp_path, monkeypatch, valid_content):
    import json

    from typer.testing import CliRunner

    from samicontent import cli

    seen: list[str] = []

    class Spy(RepeatBackend):
        async def complete(self, messages, schema):
            seen.append(messages[-1]["content"])
            return await super().complete(messages, schema)

    reply = valid_content.model_copy(update={"features": [], "tags": ["стілець"]}).model_dump_json()
    monkeypatch.setattr(cli, "backend_factory", lambda cfg: Spy(reply))
    products = [PRODUCT.model_copy(update={"id_product": i, "name": f"Стілець N{i}"}) for i in (1, 2, 3)]
    (tmp_path / "catalog.jsonl").write_text("".join(p.model_dump_json() + "\n" for p in products), encoding="utf-8")
    (tmp_path / "splits.json").write_text(json.dumps({"ref_val": [2], "ref_test": [3], "val": [2], "test": [3]}), encoding="utf-8")
    (tmp_path / "allowed.json").write_text(json.dumps(ALLOWED), encoding="utf-8")
    (tmp_path / "c.yaml").write_text("backends:\n  - {name: a, base_url: 'http://x/v1', model: ma}\n", encoding="utf-8")
    out = tmp_path / "smoke.jsonl"
    result = CliRunner().invoke(cli.app, ["dataset", "smoke", "--candidates", str(tmp_path / "c.yaml"),
                                          "--data-dir", str(tmp_path), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert len(seen) == 1 and "Стілець N2" in seen[0]
    assert json.loads(out.read_text(encoding="utf-8").splitlines()[0])["id_product"] == 2
    assert "a | ma | 1 | 100 %" in result.stdout


class _Broken:
    calls = 0

    async def complete(self, messages, schema):
        self.calls += 1
        raise RuntimeError("Error code: 501 - structured output is unavailable")


def test_backend_failure_is_recorded_and_other_backends_still_run(valid_content):
    valid = valid_content.model_copy(update={"features": [], "tags": ["диван"]}).model_dump_json()
    cases = [build_case(PRODUCT.model_copy(update={"id_product": i}), ALLOWED) for i in (1, 2)]
    broken = _Broken()
    backends = {"broken": (_cfg("broken"), broken), "good": (_cfg("good"), RepeatBackend(valid))}
    rows = asyncio.run(smoke_eval(cases, backends))
    assert [(r.backend, r.id_product) for r in rows] == [("broken", 1), ("broken", 2), ("good", 1), ("good", 2)]
    assert all(not r.valid and r.content is None and "501" in r.error for r in rows if r.backend == "broken")
    assert broken.calls == 1  # бекенд, що впав, далі не викликається
    assert all(r.valid for r in rows if r.backend == "good")
