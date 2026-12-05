import json
from pathlib import Path
from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.teacher import build_case
from samicontent.prompt import build_messages
D = Path("data/eval/test20"); (D / "prompts").mkdir(exist_ok=True)
ids = json.loads((D / "ids.json").read_text())["ids"]
allowed = json.loads(Path("data/allowed.json").read_text())
cat = {p.id_product: p for p in (CatalogProduct.model_validate_json(l) for l in Path("data/catalog.jsonl").read_text().splitlines() if l)}
for i in ids:
    req, page = build_case(cat[i], allowed)
    m = build_messages(req, page, [], None)
    (D / "prompts" / f"{i}.md").write_text(f"# SYSTEM\n\n{m[0]['content']}\n\n# USER\n\n{m[1]['content']}\n", encoding="utf-8")
print(len(ids), "prompts")
