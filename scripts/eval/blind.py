import json, random, re
from pathlib import Path
D = Path("data/eval/test20"); B = D / "blind"; B.mkdir(exist_ok=True)
cat = {p["id_product"]: p for p in map(json.loads, open("data/catalog.jsonl"))}
refs = {r["id_product"]: r for r in map(json.loads, open("data/reference/reference.jsonl")) if r.get("id_product")}
load = lambda n: {x["id_product"]: x["result"]["content"] for x in map(json.loads, open(D / f"{n}.jsonl"))}
lora, base = load("lora100"), load("base")
txt = lambda h: " ".join(re.sub(r"<[^>]+>", " ", h or "").split())
def first(html):
    parts = re.split(r"<h[1-3][^>]*>.*?</h[1-3]>", html or "", flags=re.S)
    body = next((p for p in parts if txt(p)), html)
    return txt(body)
card = lambda short, full: f"**Короткий опис:** {txt(short)}\n\n**Повний опис:** {full}"
ids = [i for i in json.loads((D / "ids.json").read_text())["ids"] if base.get(i) and lora.get(i)]
rng = random.Random(1205); rng.shuffle(ids); ids = sorted(ids[:5])
pairs = []
for i in ids:
    L = card(lora[i]["description_short"], first(lora[i]["description"]))
    others = {"base": card(base[i]["description_short"], first(base[i]["description"])),
              "current": card(cat[i]["description_short"], first(cat[i]["description"])),
              "reference": card(refs[i].get("short"), txt(refs[i].get("full")))}
    for k, v in others.items():
        pairs.append((i, k, L, v))
rng.shuffle(pairs)
md = ["# Сліпе порівняння текстів", "", "Для кожної пари обери кращий текст картки товару (A або B) з погляду покупця й магазину:",
      "конкретність і правдивість фактів, зрозумілість, природна українська, відсутність штампів і води.",
      "Запиши відповідь у рядку «Вибір:» (A, B або =, якщо рівноцінні). Порядок і джерела текстів приховано.", ""]
key = []
for n, (i, k, L, v) in enumerate(pairs, 1):
    a_is_lora = rng.random() < 0.5
    A, Bt = (L, v) if a_is_lora else (v, L)
    md += [f"## Пара {n} · {cat[i]['name']}", "", "### A", "", A, "", "### B", "", Bt, "", "**Вибір:** ", "", "---", ""]
    key.append({"pair": n, "id_product": i, "other": k, "A": "lora100" if a_is_lora else k, "B": k if a_is_lora else "lora100"})
(B / "blind.md").write_text("\n".join(md), encoding="utf-8")
(B / "blind.key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
print(ids, len(pairs))
