BACKENDS ?= $(if $(wildcard config/backends.yaml),config/backends.yaml,config/backends.example.yaml)

.PHONY: test demo serve

test:
	uv run pytest

demo:
	uv run samicontent generate --backends $(BACKENDS) \
		--request examples/request_sofa.json --html-file examples/supplier_page_sofa.html

serve:
	SAMICONTENT_BACKENDS_PATH=$(BACKENDS) uv run samicontent serve

# власна модель з адаптером LoRA (Apple Silicon): make serve-mlx [FRACTION=100]
FRACTION ?= 100
serve-mlx:
	uv run --group train mlx_lm.server --model mlx-community/Qwen3-4B-Instruct-2507-4bit \
		--adapter-path models/runs/lora-$(FRACTION) --port 8090

# локальна сторінка з власною моделлю (вибір адаптера на сторінці): make ui
ui:
	uv run --group train samicontent ui
