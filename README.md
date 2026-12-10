# YouTube Wrapped 2026

Статический frontend на GitHub Pages + FastAPI-backend на VPS.

```
frontend/   сайт для GitHub Pages (vanilla HTML/CSS/JS)
backend/    FastAPI, SQLite, очередь, админка
deploy/     Caddy, systemd, backup
docs/       архитектура, локальный запуск, деплой, API, безопасность
```

## Документация

- [Как всё устроено](docs/architecture.md)
- [Запуск на компьютере](docs/local-dev.md)
- [Деплой на VPS и GitHub Pages](docs/deploy.md)
- [API](docs/api.md)
- [Безопасность](docs/security.md)

## Быстрый локальный запуск

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.cli hash-password
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```powershell
python -m http.server 8899 --directory frontend
```

Сайт: <http://127.0.0.1:8899/>. Админка: <http://127.0.0.1:8000/admin/>.

Перед запуском создай `backend/.env` из `backend/.env.example`.

## Важно

- Ключ YouTube хранится только в `backend/.env`.
- `.env`, базы, логи и backups не коммитятся.
- Старый ключ из frontend нужно отозвать в Google Cloud.
