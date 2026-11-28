# samicontent

Сервіс генерації контенту товарів меблевого магазину українською: повний і короткий опис, meta title, meta description, теги та характеристики. Характеристики й теги обираються лише з довідника магазину, нові значення лише пропонуються.

Моделі перемикаються конфігом і викликаються одним OpenAI-сумісним клієнтом:

| Бекенд | Що це |
|---|---|
| `ollama-base` | готова відкрита модель через [Ollama](https://ollama.com) |
| `mlx-lora` | власна дотренована модель через `mlx_lm.server` (з'явиться в Плані 2) |
| `api-reference` | комерційний API як еталон (обирається в Плані 2) |

Архітектура та потік даних — [docs/architecture.md](docs/architecture.md).

## Вимоги

- Python 3.12 і [uv](https://docs.astral.sh/uv/)
- Ollama з моделлю за замовчуванням:

  ```bash
  ollama pull qwen2.5:3b
  ollama create samicontent-qwen2.5-3b -f examples/ollama/qwen2.5-3b-16k.Modelfile
  ```

  Ollama за замовчуванням завантажує модель із вікном контексту 4096 токенів і мовчки обрізає довший запит. OpenAI-сумісний ендпоінт не приймає `num_ctx`, тому вікно (16 384) задається у Modelfile похідної моделі. Перевірити: колонка `CONTEXT` в `ollama ps`.

## Запуск

```bash
uv sync
cp config/backends.example.yaml config/backends.yaml   # за потреби відредагуйте; файл у .gitignore
make test
make demo     # одна генерація: examples/request_sofa.json + examples/supplier_page_sofa.html
make serve    # HTTP API на http://127.0.0.1:8765
```

Ключі API — лише змінними оточення (наприклад `SAMICONTENT_API_KEY`, ім'я задається `api_key_env` у конфігу) або у файлі `.env`.

### CLI

```bash
uv run samicontent generate --request examples/request_sofa.json \
    (--html-file PAGE.html | --url https://… [--url https://…] | --text-file TEXT.txt) \
    [--backend ollama-base] [--examples style.jsonl] [--out result.json]
```

`--url` можна повторити до 5 разів, якщо товар описано на кількох сторінках постачальника (напр. два варіанти моделі). Тексти сторінок ідуть у запит блоками із заголовком сторінки; характеристики, що відрізняються, позначаються сторінкою: `Ширина: 170 см (Диван Барон 2) / 225 см (Диван Барон 3)`. Сторінка, що не завантажилась, пропускається з попередженням у `source_warnings`. Загальний обсяг тексту джерел у запиті — до 6000 символів (короткі сторінки віддають невикористаний бюджет довгим).

Код виходу: `0` — без порушень, `2` — є порушення (результат усе одно надруковано), `1` — помилка.

### HTTP API

| Метод | Шлях | Опис |
|---|---|---|
| `POST` | `/jobs` | поставити задачу (`GenerateRequest`) → `202 {"id"}` |
| `GET` | `/jobs/{id}` | статус `queued` / `running` / `done` / `failed`, результат |
| `POST` | `/extract` | `{"url"}` → витягнутий текст і характеристики |
| `GET` | `/models` | доступні бекенди |
| `GET` | `/health` | перевірка |

```bash
curl -s -X POST localhost:8765/jobs -H 'content-type: application/json' -d @examples/request_sofa.json
curl -s localhost:8765/jobs/<id>
```

Сервіс розрахований на **один процес** (один воркер у процесі; другий екземпляр на тій самій БД при старті поверне в чергу задачі першого). За замовчуванням слухає лише `127.0.0.1`; якщо відкриваєте його в мережу (напр. для PrestaShop-модуля), задайте `SAMICONTENT_API_TOKEN`. Завантаження сторінок не ходить на `localhost`, приватні та службові адреси (`blocked_host`), зокрема через перенаправлення, і обмежене 15 с на весь запит.

Налаштування (`SAMICONTENT_*`): `DB_PATH` (`var/jobs.sqlite`), `BACKENDS_PATH` (`config/backends.yaml`), `STYLE_EXAMPLES_PATH`, `API_TOKEN` (якщо задано — потрібен `Authorization: Bearer …`).

## Запуск на іншому комп'ютері

Код береться з git, приватні дані переносяться окремо. Для порівняння моделей і генерації вчителем база магазину не потрібна: усе потрібне вже лежить у `data/`.

### 1. Код і залежності

```bash
git clone https://github.com/jmenoandrii/sami-content-llm.git
cd sami-content-llm
git checkout feature/dataset-training
uv sync                # Python 3.12 підтягне сам uv (.python-version)
make test              # тести на приватних сторінках пропускаються, якщо їх немає
```

Порівняння моделей (`dataset smoke`) працює на будь-якій ОС з Ollama. Для навчання LoRA (MLX) потрібен Mac на Apple Silicon.

### 2. Приватні дані

Теку `data/` перенесіть з робочого комп'ютера вручну (флешка, зашифрований архів). У git її немає, і викладати її не можна:

| Файл | Звідки | Для чого |
|---|---|---|
| `data/catalog.jsonl` | `dataset export` | товари каталогу |
| `data/allowed.json` | `dataset export` | довідники характеристик і тегів |
| `data/splits.json` | `dataset split` | розбиття train / val / test |
| `data/reference/` | еталонні тексти + `dataset reference` | еталон і зразки стилю |

За потреби перенесіть також `tests/fixtures/html/private/` (реальні сторінки постачальників для тестів) і `.env` (лише якщо на тому комп'ютері буде доступ до копії БД магазину).

### 3. Моделі в Ollama

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull qwen3.5:4b
ollama pull phi4-mini:3.8b
ollama pull ministral-3:3b
ollama pull gemma4:e4b
examples/ollama/make-16k.sh qwen3:4b-instruct-2507-q4_K_M qwen3.5:4b phi4-mini:3.8b ministral-3:3b gemma4:e4b
cp config/candidates.example.yaml config/candidates.yaml
```

`make-16k.sh` створює похідні моделі `samicontent-*` з вікном 16 384 токени. Перевірити: колонка `CONTEXT` в `ollama ps` під час запуску. Довідкова `samicontent-qwen2.5-3b` створюється так, як описано в розділі «Вимоги».

### 4. Порівняння базових моделей

```bash
uv run samicontent dataset smoke                         # усі кандидати з config/candidates.yaml
uv run samicontent dataset smoke --only gemma4-e4b       # окремо; результат дописується в той самий файл
```

Береться лише val-еталон, test не використовується. У термінал виводиться таблиця: частка валідних відповідей, середня кількість порушень, медіанна латентність і довжина опису. Відповіді моделей зберігаються в `data/smoke/smoke.jsonl`: цей файл переносять назад для сліпого перегляду текстів. Запуск без `--only` перезаписує файл.

Qwen3.5 і Gemma 4 за замовчуванням «думають» перед відповіддю. У конфігу для них стоїть `reasoning_effort: none`, без нього весь `max_tokens` іде на міркування і відповідь порожня.

## Джерела даних

`--url` / `source.url` проходить через реєстр адаптерів (`src/samicontent/extract/adapters/`):

| Сайт | Обробка |
|---|---|
| `fabrica-vika.com.ua` | адаптер: атрибути WooCommerce + «технічний паспорт»; з опису відкинуто порівняння з конкурентами, сервіс, FAQ, інші моделі, гід по тканинах |
| `come-for.com`, `intarsio.com.ua` | адаптер OpenCart: пари характеристик зі списку атрибутів, блок опису без скриптів |
| інші сайти | загальний екстрактор: основний текст (trafilatura), пари з таблиць `th/td`, `dt/dd`, «Ключ: значення», таблиці з рядком-заголовком (колонки цін і коди категорій відкидаються) |
| сайти за Cloudflare-захистом (напр. `nowystyl.ua`) | не завантажуються (`http_error`) — вставте текст вручну |

Реальні сторінки постачальників для тестів лежать у `tests/fixtures/html/private/` (не публікуються); тести на них пропускаються, якщо файлів немає. У репозиторії — синтетичні сторінки з тією самою розміткою.

## Контрольний приклад

Вхід — [examples/request_sofa.json](examples/request_sofa.json) і синтетична сторінка [examples/supplier_page_sofa.html](examples/supplier_page_sofa.html). Приклад успішного запуску `make demo` на `qwen2.5:3b` (скорочено). Відповідь малої моделі недетермінована: інший запуск може повернути порушення (код виходу `2`), і це очікувана поведінка — валідатор показує, що саме не так.

```json
{
  "content": {
    "description_short": "<p>Компактний диван Оксфорд з механізмом «єврокнижка» і нішею для білизни.</p>",
    "description": "<h1><strong>Повний опис</strong></h1><p>…</p><h1><strong>Комплектація та матеріали</strong></h1><ul>…</ul><h1><strong>Розміри</strong></h1><p>…</p>",
    "meta_title": "Диван Оксфорд з механізмом «єврокнижка»",
    "meta_description": "Диван Оксфорд: компактна модель з механізмом «єврокнижка» і нішею для білизни. Каркас масив бука, 210×95 см.",
    "tags": ["диван", "розкладний диван", "диван з нішею"],
    "features": [{"id_feature": 7, "id_feature_value": 412}, {"id_feature": 9, "id_feature_value": 501}],
    "proposed_new_values": [],
    "proposed_new_tags": []
  },
  "violations": [],
  "attempts": 1,
  "backend": "ollama-base",
  "model": "qwen2.5:3b"
}
```

## Дані та ваги

Демо-набір і LoRA-адаптер з'являться в Плані 2. Повний датасет, експорти каталогу й тексти постачальників у репозиторій не потрапляють (`data/`, `models/` у `.gitignore`).
