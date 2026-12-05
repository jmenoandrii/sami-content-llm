"""Генерація власною моделлю в процесі (mlx-lm), без mlx_lm.server.

Сервер mlx-lm 0.32 падає на порожньому блоці <think></think>, який дотренована модель виводить перед JSON,
тому для демонстрації й оцінки модель викликається напряму. Потрібна група залежностей `train`.
"""

BASE_MODEL = "mlx-community/Qwen3-4B-Instruct-2507-4bit"


class MLXLocalBackend:
    def __init__(self, adapter_path: str | None = None, model: str = BASE_MODEL, max_tokens: int = 2500):
        from mlx_lm import load

        self.model, self.tokenizer = load(model, adapter_path=adapter_path) if adapter_path else load(model)
        self.max_tokens = max_tokens

    async def complete(self, messages: list[dict[str, str]], schema: dict | None) -> str:
        from mlx_lm import generate

        prompt = self.tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
        return generate(self.model, self.tokenizer, prompt=prompt, max_tokens=self.max_tokens)
