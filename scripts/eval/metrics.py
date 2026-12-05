"""Метрики test20: python scripts/eval/metrics.py → таблиця + data/eval/test20/metrics.json."""
import json, re, statistics as st
from pathlib import Path
from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.teacher import build_case
from samicontent.generate import parse_json_reply
from samicontent.schemas import GeneratedContent
from samicontent.validate import normalize, validate

D = Path("data/eval/test20")
ids = json.loads((D / "ids.json").read_text())["ids"]
allowed = json.loads(Path("data/allowed.json").read_text())
cat = {p.id_product: p for p in (CatalogProduct.model_validate_json(l) for l in Path("data/catalog.jsonl").read_text().splitlines() if l)}
reqs = {i: build_case(cat[i], allowed)[0] for i in ids}
plain = lambda h: " ".join(re.sub(r"<[^>]+>", " ", h or "").split()).lower()
grams = lambda t, n=8: {tuple(w[k:k + n]) for w in [re.findall(r"\w+", t)] for k in range(len(w) - n + 1)}

def judge(i, raw):
    """(json_ok, content|None, violations) для однієї сирої відповіді."""
    try:
        c = normalize(GeneratedContent.model_validate(parse_json_reply(raw)), reqs[i])
    except Exception:
        return False, None, None
    return True, c, validate(c, reqs[i])

def feats(i, c):
    allowed_f = {f.id_feature for f in reqs[i].allowed_features}
    G = {(f.id_feature, f.id_feature_value) for f in cat[i].features if f.id_feature in allowed_f}
    F = {(f.id_feature, f.id_feature_value) for f in c.features}
    return len(F & G), len(F), len(G)

def summarise(rows):
    n = len(rows)
    tp = sum(r["tp"] for r in rows if r["content"]); nf = sum(r["nf"] for r in rows if r["content"]); ng = sum(r["ng"] for r in rows if r["content"])
    return {
        "n": n,
        "json_first": sum(r["json_first"] for r in rows) / n,
        "valid_first": sum(r["valid_first"] for r in rows) / n,
        "valid_final": sum(r["valid_final"] for r in rows) / n,
        "violations_final": st.mean(r["viol_final"] for r in rows),
        "precision": tp / nf if nf else None,
        "recall": tp / ng if ng else None,
        "copy_8gram": st.mean(r["copy"] for r in rows if r["content"]) if any(r["content"] for r in rows) else None,
        "desc_chars": st.median(len(plain(r["content"].description)) for r in rows if r["content"]) if any(r["content"] for r in rows) else None,
        "seconds_median": st.median(r["seconds"] for r in rows) if all(r["seconds"] is not None for r in rows) else None,
    }

def row(i, first_raw, content, violations, seconds):
    ok1, c1, v1 = judge(i, first_raw) if first_raw is not None else (False, None, None)
    r = {"id": i, "json_first": ok1, "valid_first": bool(ok1 and not v1), "content": content,
         "valid_final": bool(content is not None and not violations), "viol_final": len(violations) if content is not None else 1,
         "seconds": seconds, "tp": 0, "nf": 0, "ng": 0, "copy": 0.0}
    if content is not None:
        r["tp"], r["nf"], r["ng"] = feats(i, content)
        g = grams(plain(content.description)); src = grams(plain(cat[i].description))
        r["copy"] = len(g & src) / len(g) if g else 0.0
    return r

results = {}
for name in ("base", "lora25", "lora50", "lora100"):
    p = D / f"{name}.jsonl"
    if not p.exists():
        continue
    rows = []
    for l in p.read_text().splitlines():
        x = json.loads(l); res = x["result"]
        c = GeneratedContent.model_validate(res["content"]) if res["content"] else None
        rows.append(row(x["id_product"], (res["raw_replies"] or [None])[0], c, [v for v in res["violations"]], x["seconds"]))
    results[name] = summarise(rows)
sdir = D / "sonnet"
if sdir.exists() and any(sdir.iterdir()):
    rows = []
    for i in ids:
        f = sdir / f"{i}.json"
        if not f.exists():
            continue
        ok, c, v = judge(i, f.read_text())
        rows.append(row(i, f.read_text(), c, v or [], None))
    results["sonnet"] = summarise(rows)
# поточні тексти сайту: картка з полів каталогу
rows = []
for i in ids:
    p = cat[i]
    c = GeneratedContent(description_short=p.description_short, description=p.description, meta_title=p.meta_title,
                         meta_description=p.meta_description, tags=[t for t in p.tags], features=p.features,
                         proposed_new_values=[], proposed_new_tags=[])
    v = validate(c, reqs[i])
    rows.append({"id": i, "json_first": True, "valid_first": not v, "content": c, "valid_final": not v, "viol_final": len(v),
                 "seconds": None, "tp": 0, "nf": 0, "ng": 0, "copy": 1.0})
cur = summarise(rows); cur.update(precision=None, recall=None, copy_8gram=None)
results["current"] = cur
(D / "metrics.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
for k, v in results.items():
    print(k, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in v.items()})
