# Локальный запуск

Нужны Python 3.10+ и любой статический сервер для `frontend/`.

## 1. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Пароль админки (Argon2id). Скопируй вывод в ADMIN_PASSWORD_HASH.
python -m app.cli hash-password
python -m app.cli secret   # для IP_HASH_SALT
```

Создай `backend/.env` на основе `.env.example`. Для локальной разработки:

```env
ENV=development
PUBLIC_SITE_URL=http://localhost:8899
PUBLIC_API_URL=http://localhost:8000
DATABASE_PATH=./data/recap.sqlite3
LOG_DIR=./logs
BACKUP_DIR=./backups
YOUTUBE_API_KEY=твой-ключ
ADMIN_PASSWORD_HASH='$argon2id$...'
COOKIE_SECURE=false
IP_HASH_SALT=любая-длинная-строка
```

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Backend: <http://127.0.0.1:8000>, админка: <http://127.0.0.1:8000/admin/>.

## 2. Frontend

Из корня проекта:

```powershell
python -m http.server 8899 --directory frontend
```

Открой <http://127.0.0.1:8899/>. `frontend/config.js` сам подставляет
`http://localhost:8000` на localhost и `https://api.example.com` на остальных
доменах — перед публикацией замени второй адрес на свой.

Для проверки чистых ссылок нужен сервер с fallback на `index.html`
(в проде это делает GitHub Pages через `404.html`). Простейший вариант —
запускать `frontend/index.html` через локальный SPA-сервер или открывать
`http://127.0.0.1:8899/?private=...` для приватных ссылок.

## 3. Инициализация базы

Схема создаётся автоматически при старте. Вручную:

```powershell
python -m app.cli init-db
```

## 4. Тесты

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q tests
```

Тесты не ходят в сеть: YouTube-клиент подменяется фикстурой.

## 5. Демо-данные

В репозитории нет обязательного сида. Чтобы посмотреть вёрстку без ключа,
можно временно создать канал через админку после реальной генерации либо
использовать сохранённую базу. Не добавляй фейковые данные в production.
