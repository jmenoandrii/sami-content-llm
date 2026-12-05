import json, re
from pathlib import Path
grams = lambda t: {tuple(w[k:k+8]) for w in [re.findall(r"\w+", " ".join(re.sub(r"<[^>]+>", " ", t or "").split()).lower())] for k in range(len(w)-7)}
train = [json.loads(json.loads(l)["messages"][2]["content"]) for l in open("data/sft/train.jsonl")]
T = [grams(c["description"] + " " + c["description_short"]) for c in train]
allT = set().union(*T)
s = json.load(open("data/splits.json")); cat = {p["id_product"]: p for p in map(json.loads, open("data/catalog.jsonl"))}
refs = {r["id_product"]: r for r in map(json.loads, open("data/reference/reference.jsonl")) if r.get("id_product")}
test = [i for i in s["test"] if i not in set(s.get("eval_exclude", []))]
def worst(g):
    return max((len(g & t) / len(g) for t in T), default=0) if g else 0
ref_scores = [worst(grams((refs[i].get("full") or "") + " " + (refs[i].get("short") or ""))) for i in test if i in refs]
cur_scores = [worst(grams(cat[i]["description"])) for i in test]
print("train targets", len(train))
print("ref_test vs train targets: max", round(max(ref_scores), 3), ">=0.5:", sum(x >= 0.5 for x in ref_scores), "of", len(ref_scores))
print("test current desc vs train targets: max", round(max(cur_scores), 3), ">=0.5:", sum(x >= 0.5 for x in cur_scores), "of", len(cur_scores))
print("test current desc share of 8-grams found anywhere in train targets (mean):", round(sum(len(grams(cat[i]["description"]) & allT) / max(1, len(grams(cat[i]["description"]))) for i in test) / len(test), 3))
