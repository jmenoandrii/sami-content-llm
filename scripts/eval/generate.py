"""Генерація на test20 в процесі (MLX): python scripts/eval/generate.py <base|models/runs/lora-N> <name>."""
import asyncio, json, sys, time
from pathlib import Path
from mlx_lm import load, generate as mlx_generate
from samicontent.backends import BackendConfig
from samicontent.dataset.catalog import CatalogProduct
from samicontent.dataset.teacher import build_case
from samicontent.generate import generate

run, name = sys.argv[1], sys.argv[2]
base = "mlx-community/Qwen3-4B-Instruct-2507-4bit"
model, tok = load(base) if run == "base" else load(base, adapter_path=run)

class Local:
    async def complete(self, messages, schema):
        prompt = tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
        return mlx_generate(model, tok, prompt=prompt, max_tokens=2500)

cfg = BackendConfig(name=name, base_url="http://local", model=f"{base}+{run}")
D = Path("data/eval/test20")

async def main():
    ids = json.loads((D / "ids.json").read_text())["ids"]
    allowed = json.loads(Path("data/allowed.json").read_text())
    cat = {p.id_product: p for p in (CatalogProduct.model_validate_json(l) for l in Path("data/catalog.jsonl").read_text().splitlines() if l)}
    out = D / f"{name}.jsonl"
    done = {json.loads(l)["id_product"] for l in out.read_text().splitlines()} if out.exists() else set()
    with out.open("a") as f:
        for i in ids:
            if i in done:
                continue
            req, page = build_case(cat[i], allowed)
            t = time.monotonic(); r = await generate(req, page, Local(), cfg, [], None); dt = time.monotonic() - t
            f.write(json.dumps({"id_product": i, "seconds": dt, "result": r.model_dump()}, ensure_ascii=False) + "\n"); f.flush()
            print(name, i, f"{dt:.0f}s attempts={r.attempts} violations={len(r.violations)} error={r.error}", flush=True)

asyncio.run(main())
