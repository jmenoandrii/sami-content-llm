BACKENDS ?= $(if $(wildcard config/backends.yaml),config/backends.yaml,config/backends.example.yaml)

.PHONY: test demo serve

test:
	uv run pytest

demo:
	uv run samicontent generate --backends $(BACKENDS) \
		--request examples/request_sofa.json --html-file examples/supplier_page_sofa.html

serve:
	SAMICONTENT_BACKENDS_PATH=$(BACKENDS) uv run samicontent serve
