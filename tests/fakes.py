"""Тестові дублери бекенда моделі."""


class FakeBackend:
    """Повертає заготовлені відповіді по черзі й запам'ятовує, що йому надіслали."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[list[dict], dict | None]] = []

    async def complete(self, messages: list[dict], schema: dict | None) -> str:
        self.calls.append(([dict(m) for m in messages], schema))
        return self.replies.pop(0)


class RepeatBackend:
    """Завжди повертає ту саму відповідь (для тестів API, де викликів може бути кілька)."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls = 0

    async def complete(self, messages: list[dict], schema: dict | None) -> str:
        self.calls += 1
        return self.reply
