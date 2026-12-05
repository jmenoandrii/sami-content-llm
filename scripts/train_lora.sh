#!/usr/bin/env bash
# Навчання LoRA на частці навчальної вибірки: scripts/train_lora.sh [100|50|25] [додаткові аргументи mlx_lm.lora]
set -euo pipefail
cd "$(dirname "$0")/.."
fraction="${1:-100}"
shift || true
run="models/runs/lora-${fraction}"
mkdir -p "$run/data"
cp "data/sft/train_${fraction}.jsonl" "$run/data/train.jsonl"
cp data/sft/valid.jsonl "$run/data/valid.jsonl"
cp config/lora.example.yaml "$run/config.yaml"
caffeinate -i uv run --group train mlx_lm.lora -c "$run/config.yaml" --data "$run/data" --adapter-path "$run" "$@" 2>&1 | tee "$run/train.log"
