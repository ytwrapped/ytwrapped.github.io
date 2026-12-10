# Деплой на VPS и GitHub Pages

Ниже — целевая схема. Команды выполняются на чистом Ubuntu 22.04/24.04.
Замени `example.com`, `api.example.com` и пути на свои.

## 0. Что понадобится

- VPS ~2 ГБ RAM, 1–2 vCPU, Ubuntu.
- Домен на GitHub Pages (`example.com`) и поддомен API (`api.example.com`).
- Репозиторий с этим кодом на GitHub.
- Ключ YouTube Data API v3 и Argon2id-хэш пароля админки.

## 1. DNS

| Тип | Имя | Значение |
|---|---|---|
| A | `example.com` | IP GitHub Pages (или CNAME на `<user>.github.io`) |
| CNAME | `www` | `example.com` |
| A | `api.example.com` | IP VPS |

Для GitHub Pages удобнее CNAME-запись на `<user>.github.io`; точные значения
GitHub показывает в Settings → Pages.

## 2. Пользователь и каталоги

```bash
sudo adduser --system --group --home /opt/recap recap
sudo mkdir -p /opt/recap/backend/{data,logs,backups}
sudo chown -R recap:recap /opt/recap
```

Скопируй проект в `/opt/recap` (git clone или rsync), оставь только нужное:

```
/opt/recap/
├── backend/
├── frontend/        # для справки; на VPS не обслуживается
├── deploy/
└── docs/
```

## 3. Python и зависимости

```bash
sudo apt update
sudo apt install -y python3.10 python3.10-venv python3-pip caddy
sudo -u recap python3.10 -m venv /opt/recap/backend/.venv
sudo -u recap /opt/recap/backend/.venv/bin/pip install -r /opt/recap/backend/requirements.txt
```

## 4. Переменные окружения

```bash
sudo -u recap cp /opt/recap/backend/.env.example /opt/recap/backend/.env
sudo -u recap nano /opt/recap/backend/.env
```

Обязательно:

- `ENV=production`
- `PUBLIC_SITE_URL=https://example.com`
- `PUBLIC_API_URL=https://api.example.com`
- `ALLOWED_ORIGINS=https://example.com,https://www.example.com`
- `DATABASE_PATH=/opt/recap/backend/data/recap.sqlite3`
- `LOG_DIR=/opt/recap/backend/logs`
- `BACKUP_DIR=/opt/recap/backend/backups`
- `YOUTUBE_API_KEY=...`
- `ADMIN_PASSWORD_HASH='$argon2id$...'`
- `COOKIE_SECURE=true`
- `IP_HASH_SALT=...`

Права:

```bash
sudo chown recap:recap /opt/recap/backend/.env
sudo chmod 600 /opt/recap/backend/.env
```

Создай базу:

```bash
sudo -u recap bash -c 'cd /opt/recap/backend && .venv/bin/python -m app.cli init-db'
```

## 5. systemd

```bash
sudo cp /opt/recap/deploy/recap.service /etc/systemd/system/recap.service
sudo systemctl daemon-reload
sudo systemctl enable --now recap
sudo systemctl status recap
curl http://127.0.0.1:8000/api/health
```

Смотри логи:

```bash
sudo journalctl -u recap -f
sudo tail -f /opt/recap/backend/logs/recap.log
```

## 6. Caddy

```bash
sudo cp /opt/recap/deploy/Caddyfile.example /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile   # замени api.example.com
sudo systemctl reload caddy
curl https://api.example.com/api/health
```

Проверь админку: `https://api.example.com/admin/`.

## 7. GitHub Pages

1. Settings → Pages → Source: **GitHub Actions**.
2. В `frontend/config.js` замени `https://api.example.com` на свой API-домен.
3. Закоммить и запушь в `main`. Workflow `Deploy frontend to GitHub Pages`
   скопирует `index.html` в `404.html` и опубликует `frontend/`.
4. Настрой Custom domain `example.com` и включи HTTPS.
5. Проверь:
   - `https://example.com/` — главная;
   - `https://example.com/demo` — прямая ссылка (404.html);
   - F5 на этой странице;
   - кириллический хэндл;
   - старую ссылку после смены хэндла.

## 8. Ключ YouTube

Старый ключ, который лежал в frontend, считается скомпрометированным.
Обязательно:

1. Google Cloud → APIs & Services → Credentials.
2. Удали старый ключ (или перевыпусти).
3. Создай новый ключ.
4. Ограничь его: API restriction — только **YouTube Data API v3**;
   Application restriction — **IP addresses** и IP VPS.
5. Положи новый ключ только в `backend/.env` и перезапусти сервис:

```bash
sudo systemctl restart recap
```

Никогда не возвращай ключ в `frontend/`, GitHub Actions, логи или сообщения
об ошибках.

## 9. Backup

```bash
sudo chmod +x /opt/recap/deploy/backup.sh
sudo crontab -u recap -e
```

Добавь:

```cron
15 3 * * * /opt/recap/deploy/backup.sh >> /opt/recap/backend/logs/backup.log 2>&1
```

Скрипт делает `sqlite3` online backup, проверяет `integrity_check` и удаляет
копии старше 30 дней. Восстановление:

```bash
sudo systemctl stop recap
sudo cp /opt/recap/backend/backups/recap-YYYYMMDD-HHMMSS.sqlite3 \
        /opt/recap/backend/data/recap.sqlite3
sudo chown recap:recap /opt/recap/backend/data/recap.sqlite3
sudo systemctl start recap
```

## 10. Обновление

```bash
cd /opt/recap
sudo -u recap git pull
sudo -u recap backend/.venv/bin/pip install -r backend/requirements.txt
sudo systemctl restart recap
```

Frontend обновляется отдельным пушем в GitHub — workflow перепубликует Pages.
