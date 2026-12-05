"""Проста локальна сторінка: вставити дані товару → отримати картку від моделі."""

import gc
import time
from collections.abc import Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .backends import BackendConfig, ChatBackend
from .generate import generate
from .schemas import CurrentFields, ExtractedPage, FeatureOption, GenerateRequest, ProductContext, Source


class ProductForm(BaseModel):
    name: str
    brand: str = ""
    category: str = ""
    text: str = ""
    specs: str = ""
    current: str = ""
    model: str = ""


def _specs(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and value.strip():
            out[key.strip()] = value.strip()
    return out


def build_case_from_form(form: dict, allowed: dict) -> tuple[GenerateRequest, ExtractedPage]:
    f = ProductForm.model_validate(form)
    rewrite = bool(f.current.strip())
    source = f.text.strip() or ("Дані з каталогу магазину: поточний опис і характеристики." if rewrite else "")
    req = GenerateRequest(
        product=ProductContext(name=f.name, brand=f.brand or None, category=f.category or None,
                               current=CurrentFields(description=f.current)),
        source=Source(text=source or None),
        allowed_features=[FeatureOption.model_validate(o) for o in allowed.get("features", {}).get(f.category, [])],
        allowed_tags=list(allowed.get("tags", {}).get(f.category, [])),
        mode="rewrite" if rewrite else "new",
    )
    return req, ExtractedPage(title=f.name, text=source, specs=_specs(f.specs))


def create_ui_app(models: dict[str, Callable[[], ChatBackend]], allowed: dict) -> FastAPI:
    """`models` — назва → фабрика бекенда. У пам'яті тримається лише одна модель: інша вивантажується при зміні."""
    app = FastAPI(title="samicontent UI")
    categories = sorted(allowed.get("features", {}))
    loaded: dict[str, ChatBackend] = {}

    def backend_for(name: str) -> ChatBackend:
        if name not in loaded:
            loaded.clear()
            gc.collect()
            loaded[name] = models[name]()
        return loaded[name]

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        options = "".join(f"<option>{c}</option>" for c in categories)
        choices = "".join(f"<option>{m}</option>" for m in models)
        return PAGE.replace("{{options}}", options).replace("{{models}}", choices)

    @app.post("/generate")
    async def run(form: ProductForm) -> dict:
        try:
            req, extracted = build_case_from_form(form.model_dump(), allowed)
        except ValueError as e:
            raise HTTPException(422, f"потрібен текст постачальника або поточний опис: {e}") from e
        name = form.model or next(iter(models))
        if name not in models:
            raise HTTPException(422, f"невідома модель: {name}")
        started = time.monotonic()
        backend = backend_for(name)
        cfg = BackendConfig(name=name, base_url="http://local", model=name)
        result = await generate(req, extracted, backend, cfg, [], None)
        return {"content": result.content.model_dump() if result.content else None,
                "violations": [v.model_dump() for v in result.violations], "attempts": result.attempts,
                "error": result.error, "model": name, "seconds": round(time.monotonic() - started, 1),
                "raw": result.raw_replies[-1] if result.raw_replies and not result.content else None}

    return app


PAGE = """<!doctype html><html lang="uk"><head><meta charset="utf-8"><title>samicontent</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font:15px/1.5 system-ui,sans-serif;margin:0;color:#1d1d1f;background:#f5f5f7}
main{display:grid;grid-template-columns:minmax(320px,1fr) minmax(360px,1.3fr);gap:20px;padding:20px;max-width:1400px;margin:auto}
section{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 3px #0001}
h1{font-size:18px;margin:0 0 4px}small{color:#6e6e73}
label{display:block;font-weight:600;margin:12px 0 4px}
input,select,textarea{width:100%;box-sizing:border-box;font:inherit;padding:8px;border:1px solid #c7c7cc;border-radius:6px}
textarea{min-height:110px;resize:vertical}
button{margin-top:14px;padding:10px 18px;font:inherit;font-weight:600;color:#fff;background:#1f3864;border:0;border-radius:6px;cursor:pointer}
button:disabled{opacity:.5;cursor:wait}
.meta{color:#6e6e73;font-size:13px}.ok{color:#1a7f37}.bad{color:#b42318}
.field{margin:14px 0}.field b{display:block;font-size:13px;color:#6e6e73;text-transform:uppercase;letter-spacing:.03em}
.desc h1{font-size:16px;margin:12px 0 4px}pre{white-space:pre-wrap;font-size:12px;background:#f5f5f7;padding:10px;border-radius:6px}
</style></head><body><main>
<section><h1>Картка товару</h1>
<form id="f">
<label>Модель <small>(перше завантаження іншої моделі ~10–20 с)</small></label><select name="model">{{models}}</select>
<label>Назва товару</label><input name="name" required placeholder="Диван ОКСФОРД, велюр">
<label>Бренд</label><input name="brand">
<label>Категорія</label><select name="category"><option value="">— без довідника —</option>{{options}}</select>
<label>Текст постачальника</label><textarea name="text" placeholder="Опис зі сторінки постачальника"></textarea>
<label>Характеристики <small>(рядок «Назва: значення»)</small></label><textarea name="specs" placeholder="Ширина, см: 210&#10;Каркас: бук"></textarea>
<label>Поточний опис <small>(необов'язково; тоді модель переписує його)</small></label><textarea name="current"></textarea>
<button id="go">Згенерувати</button> <span id="st" class="meta"></span>
</form></section>
<section id="out"><h1>Результат</h1><p class="meta">Тут з'явиться картка. Генерація триває 20–60 с.</p></section>
</main><script>
const f=document.getElementById('f'),out=document.getElementById('out'),go=document.getElementById('go'),st=document.getElementById('st');
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
f.onsubmit=async e=>{e.preventDefault();go.disabled=true;const t0=Date.now();const tick=setInterval(()=>st.textContent=Math.round((Date.now()-t0)/1000)+' с…',500);
try{const r=await fetch('/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(new FormData(f)))});
const d=await r.json();if(!r.ok){out.innerHTML='<h1>Помилка</h1><p class="bad">'+esc(d.detail)+'</p>';return}
const c=d.content,v=d.violations;let h='<h1>Результат</h1><p class="meta">'+esc(d.model)+' · '+d.seconds+' с · спроб: '+d.attempts+' · '+(c&&!v.length?'<span class="ok">без порушень</span>':'<span class="bad">порушень: '+(c?v.length:'—')+'</span>')+'</p>';
if(!c){h+='<p class="bad">Відповідь не розібрано ('+esc(d.error)+')</p><pre>'+esc(d.raw)+'</pre>'}else{
h+='<div class="field"><b>Meta title</b>'+esc(c.meta_title)+'</div><div class="field"><b>Meta description</b>'+esc(c.meta_description)+'</div>';
h+='<div class="field"><b>Короткий опис</b>'+c.description_short+'</div><div class="field desc"><b>Повний опис</b>'+c.description+'</div>';
h+='<div class="field"><b>Теги</b>'+esc(c.tags.join(', ')||'—')+(c.proposed_new_tags.length?' · нові: '+esc(c.proposed_new_tags.join(', ')):'')+'</div>';
h+='<div class="field"><b>Характеристики</b>'+esc(c.features.map(x=>x.id_feature+':'+x.id_feature_value).join(', ')||'—')+(c.proposed_new_values.length?'<br>на підтвердження: '+esc(c.proposed_new_values.map(x=>x.id_feature+' = '+x.value).join('; ')):'')+'</div>';
if(v.length)h+='<div class="field bad"><b>Порушення</b>'+esc(v.map(x=>x.field+': '+x.detail).join('; '))+'</div>';
h+='<details><summary class="meta">JSON</summary><pre>'+esc(JSON.stringify(c,null,2))+'</pre></details>'}
out.innerHTML=h}catch(err){out.innerHTML='<p class="bad">'+esc(err)+'</p>'}finally{clearInterval(tick);st.textContent='';go.disabled=false}};
</script></body></html>"""
