#!/usr/bin/env bash
# Створює похідні моделі Ollama з контекстом 16k: Ollama за замовчуванням вантажить моделі з num_ctx 4096,
# а запит із довідником характеристик і текстом постачальника довший.
# Використання: examples/ollama/make-16k.sh qwen3.5:4b phi4-mini:3.8b ...
set -euo pipefail
for tag in "$@"; do
  name="samicontent-$(echo "$tag" | tr ':' '-' | sed 's/-q4_K_M$//')"
  printf 'FROM %s\nPARAMETER num_ctx 16384\n' "$tag" | ollama create "$name" -f /dev/stdin >/dev/null
  echo "$tag → $name"
done
