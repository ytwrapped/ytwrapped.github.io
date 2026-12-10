# API

Базовый адрес: `https://api.example.com`. Все ответы — JSON.
Ошибки имеют вид `{"error": {"code": "...", "message": "..."}}`.

## Публичные

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/health` | health-check и режим обслуживания |
| GET | `/api/config` | публичные настройки для frontend |
| POST | `/api/recaps/generate` | генерация или отдача кэша |
| GET | `/api/recaps/{handle}` | сохранённый рекап по хэндлу или `UC...` |
| GET | `/api/jobs/{id}` | статус генерации для polling |
| POST | `/api/recaps/import` | сохранить CSV-метрики (нужно `consent: true`) |
| GET | `/api/recaps/private/{token}` | расширенный рекап по токену |
| DELETE | `/api/recaps/private/{token}` | удалить расширенный рекап |
| POST | `/api/events/import` | обезличенное событие CSV-импорта |

### POST `/api/recaps/generate`

```json
{ "handle": "@demo" }
```

- `200` — кэш актуален: `{"status": "ready", "recap": {...}, "cached": true}`
- `202` — поставлено в очередь: `{"status": "queued", "job_id": "...", "position": 1}`
- `429` — лимит; есть `Retry-After`
- `503` — обслуживание или генерация выключена

### POST `/api/recaps/import`

```json
{
  "cid": "UC...",
  "handle": "@demo",
  "consent": true,
  "metrics": { "views": 800000, "hours": 3850, "subs": 3500 }
}
```

Ответ: `{"token": "...", "url": "https://example.com/?private=...", "metrics": [...]}`.

Публичный рекап не меняется. Без `consent: true` — `400 consent_required`.

## Админские

Все пути ниже требуют cookie сессии. Изменяющие методы требуют заголовок
`X-CSRF-Token`, полученный при входе.

| Метод | Путь | Назначение |
|---|---|---|
| POST | `/api/admin/login` | вход, выдаёт cookie и CSRF |
| GET | `/api/admin/session` | текущая сессия |
| POST | `/api/admin/logout` | выход |
| GET | `/api/admin/overview` | KPI, графики, последние события |
| GET | `/api/admin/recaps` | список с фильтрами и пагинацией |
| GET | `/api/admin/recaps/{cid}` | карточка канала |
| POST | `/api/admin/recaps/{cid}/refresh` | принудительная генерация |
| POST | `/api/admin/recaps/{cid}/cache/clear` | удалить сохранённые данные |
| POST | `/api/admin/recaps/{cid}/hide` | скрыть/показать публичную версию |
| DELETE | `/api/admin/recaps/{cid}` | удалить канал, рекап и приватные версии |
| GET | `/api/admin/youtube` | квота и расход по методам |
| GET | `/api/admin/server` | CPU, память, диск, очередь |
| GET | `/api/admin/cache` | размеры, TTL, backups |
| POST | `/api/admin/cache/cleanup` | очистка по TTL и retention |
| POST | `/api/admin/cache/backup` | создать backup сейчас |
| GET | `/api/admin/cache/backups` | список backups |
| GET | `/api/admin/events` | журнал с фильтрами |
| GET | `/api/admin/settings` | runtime-настройки |
| PUT | `/api/admin/settings` | сохранить настройки |

## Коды ошибок

| Код | HTTP | Значение |
|---|---|---|
| `invalid_handle` | 400 | хэндл или ссылка не распознаны |
| `consent_required` | 400 | нет явного согласия на CSV |
| `not_found` | 404 | рекап/канал/токен не найден |
| `unauthorized` | 401 | нет сессии админки |
| `csrf_failed` | 403 | неверный или отсутствующий CSRF |
| `recap_open_disabled` | 403 | открытие сохранённых выключено |
| `maintenance` | 503 | режим обслуживания |
| `generation_disabled` | 503 | новые генерации выключены |
| `rate_limited` | 429 | превышен лимит |
| `quota_exceeded` | 503 | квота YouTube исчерпана |
| `youtube_unavailable` | 503 | YouTube временно недоступен |
