# YouTube Wrapped 2026 — архитектура

## Что это

Статический frontend на GitHub Pages + небольшой backend на VPS.

- `frontend/` — существующий дизайн без изменений: главная, 13 страниц рекапа,
  анимации, мобильная вёрстка, генератор постера (9:16, 1:1, 16:9).
- `backend/` — Python 3.10, FastAPI, SQLite (WAL), один uvicorn-воркер.
- `deploy/` — примеры Caddy, systemd и скрипт резервного копирования.
- `.github/workflows/` — публикация frontend на GitHub Pages и тесты backend.

Никакого Node.js/React на проде нет. Frontend остаётся vanilla HTML/CSS/JS.

## Поток данных

```
Браузер
  │  GET /{handle}            (GitHub Pages, 404.html отдаёт тот же index.html)
  │  POST /api/recaps/generate
  ▼
FastAPI ──► очередь (single-flight, не больше N параллельных)
  │             │
  │             ▼
  │        YouTube Data API v3  (ключ только в env backend)
  │             │
  │             ▼
  │        SQLite: channels / recaps / aliases
  ▼
JSON рекапа ──► браузер рисует существующие страницы
```

CSV/ZIP никогда не уходят на сервер. Frontend читает их через `FileReader`,
считает метрики локально и отправляет только явно согласованные числа
(`views`, `hours`, `subs`) на `POST /api/recaps/import`. Ответ — отдельная
tokenized-ссылка `/?private=<token>`. Публичный рекап при этом не меняется.

## Постоянные ссылки

- Ключ — постоянный YouTube Channel ID (`UC...`), а не хэндл.
- `POST /api/recaps/generate` находит канал по хэндлу, сохраняет алиас
  `handle_norm → cid`, поэтому старые ссылки продолжают работать после
  смены хэндла.
- `GET /api/recaps/{handle}` отдаёт сохранённый рекап по хэндлу или channel id.
- Frontend берёт handle из `location.pathname`. GitHub Pages отдаёт `404.html`
  (копия `index.html`) для любого `/{handle}`, поэтому прямые ссылки, F5 и
  переходы из Telegram работают. Кириллица и спецсимволы проходят через
  `decodeURIComponent` + `encodeURIComponent`.

## Приватность

| Данные | Где хранятся | Кто видит |
|---|---|---|
| Публичная статистика YouTube | SQLite `recaps.payload_json` | все |
| Имя/размер файла CSV | нигде | никто |
| Числа из CSV | SQLite `private_recaps`, отдельная запись | только владелец tokenized-ссылки |
| Метаданные импорта (какие метрики, без значений) | `events`, `channels.csv_metrics` | админ |
| IP | только необратимый хэш в `events.ip_hash` | админ |

Админка не получает значения CSV. В карточке рекапа видны только факт импорта,
перечень метрик и количество расширенных версий.

## Режимы и лимиты

Публичный `GET /api/config` управляет frontend без перепубликации:

- `maintenance` — баннер и заблокированная кнопка;
- `generation_enabled` — запрет новых генераций;
- `recap_open_enabled` — запрет открытия сохранённых;
- `csv_enabled` — скрытие/блокировка импорта CSV;
- `notice` — уведомление над формой;
- `disabled_sections` — отключение страниц рекапа (навигация перестраивается).

Лимиты на IP и очередь настраиваются в админке. Они хранятся в памяти одного
процесса — поэтому `--workers 1` обязателен.

## Компоненты backend

| Файл | Назначение |
|---|---|
| `app/main.py` | создание приложения, CORS, заголовки, ошибки, `/admin` |
| `app/api_public.py` | генерация, чтение, приватные ссылки, события, config |
| `app/api_admin.py` | вход, обзор, рекапы, YouTube, сервер, кэш, журнал, настройки |
| `app/queue_service.py` | single-flight очередь и статусы job |
| `app/youtube.py` | пагинация, повторы, комментарии, учёт квоты |
| `app/recaps.py` | сохранение, алиасы, TTL, приватные версии, очистка |
| `app/auth.py` | Argon2id, серверные сессии, CSRF |
| `app/settings_service.py` | runtime-настройки и публичный config |
| `app/db.py` | SQLite WAL, миграции, JSON-поля |
| `app/backup.py` | online backup SQLite для cron |

## Ограничения

- Только 2026 год. Выбора года, архива и года в URL нет.
- Один процесс uvicorn. Для нескольких воркеров понадобится внешняя очередь
  и общий rate limit, но для ~2 ГБ VPS это не нужно.
- Админка функциональная и простая; её полировка не входит в текущий этап.
