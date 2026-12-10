# YouTube Wrapped 2026

Клиент-серверная версия сайта: статический frontend на GitHub Pages и
FastAPI-backend на VPS.

- `frontend/` — дизайн и все страницы рекапа, без сборки и Node.js.
- `backend/` — API, SQLite, очередь, админка, журнал, backup.
- `deploy/` — Caddy, systemd, скрипт backup.
- `.github/workflows/` — публикация frontend и тесты backend.

## Документация

- [Архитектура](architecture.md)
- [Локальный запуск](local-dev.md)
- [Деплой](deploy.md)
- [API](api.md)
- [Безопасность и приватность](security.md)
- [Визуальная проверка](visual-checklist.md)

## Быстрый старт

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.cli hash-password   # вставь хэш в backend/.env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Во втором терминале:

```powershell
python -m http.server 8899 --directory frontend
```

Открой <http://127.0.0.1:8899/>, админка — <http://127.0.0.1:8000/admin/>.
