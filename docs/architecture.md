# Архітектура

## Компоненти

```mermaid
flowchart LR
    PS["PrestaShop-модуль<br/>sami_ai_content<br/>(План 4)"] -- "POST /jobs<br/>GenerateRequest" --> API
    CLI["CLI<br/>samicontent generate"] --> GEN
    subgraph Service["samicontent (цей репозиторій)"]
        API["api.py<br/>FastAPI"] --> JOBS[("jobs.py<br/>SQLite-черга")]
        JOBS --> W["воркер"]
        W --> EXT["extract/<br/>fetch + generic + адаптери"]
        W --> GEN["generate.py"]
        GEN --> PR["prompt.py<br/>єдиний запит"]
        GEN --> BE["backends.py<br/>OpenAI-сумісний клієнт"]
        GEN --> VAL["validate.py<br/>normalize + validate"]
    end
    EXT -- "HTTP GET" --> SUP["сайт постачальника"]
    BE --> OLL["Ollama<br/>готова модель"]
    BE --> MLX["mlx_lm.server<br/>власна LoRA"]
    BE --> APIREF["комерційний API<br/>еталон"]
```

## Потік даних

| Крок | Компонент | Вхід | Вихід |
|---|---|---|---|
| 1 | PS-модуль / CLI | товар, довідник характеристик і тегів | `GenerateRequest` (назва, бренд, категорія, поточні поля, `source`, `allowed_features`, `allowed_tags`, `mode`) |
| 2 | `extract` | `source.url` / `source.urls` (до 5) та/або `source.text` | `ExtractedPage`: `parts` (по сторінці), злиті `text` (≤ 6000 символів, блоки із заголовками) і `specs` (розбіжні значення позначені сторінкою), `warnings`; помилки `bad_scheme`, `too_large`, `not_html`, `http_error`, `timeout`, `too_little_text` |
| 3 | `prompt` | `GenerateRequest` + `ExtractedPage` + зразки стилю | повідомлення chat (system / приклади / user) — однакові для всіх бекендів |
| 4 | `backends` | повідомлення, JSON-схема (якщо бекенд підтримує) | сирий текст відповіді |
| 5 | `generate` | сирий текст | `GeneratedContent` після `parse_json_reply` → `normalize`; при порушеннях — одна повторна спроба зі списком порушень |
| 6 | `validate` | `GeneratedContent`, дозволені значення | список `Violation` (ліміти 49/160/800, секції, HTML, характеристики, теги) |
| 7 | `jobs` / CLI | `GenerationResult` (+ `source_warnings`) | задача `done` / `failed` з результатом і сирими відповідями |

Нові значення характеристик і нові теги ніколи не записуються автоматично: вони повертаються в `proposed_new_values` / `proposed_new_tags` для підтвердження менеджером.
