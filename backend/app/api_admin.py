from __future__ import annotations

import os
import secrets
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from .auth import (
    clear_session_cookie,
    create_session,
    current_session,
    hash_password,
    login_allowed,
    login_failed,
    login_success,
    require_admin,
    set_session_cookie,
    verify_password,
)
from .config import Settings
from .db import Database
from .errors import ApiError, NotFound, RateLimited
from .events import ALLOWED_EVENT_TYPES, LEVELS, hash_ip, log_event
from .schemas import DeleteRecapsIn, LoginIn, SettingsIn
from .server_stats import collect as collect_server_stats
from .settings_service import SECTION_LABELS
from .utils import now_iso, parse_dt, safe_handle

auth_router = APIRouter(prefix="/api/admin", tags=["admin-auth"])
router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

APP_STARTED = time.time()


def _ip(request: Request) -> str:
    from .api_public import client_ip

    return client_ip(request)


def _db(request: Request) -> Database:
    return request.app.state.db


# ---------------------------------------------------------------- auth
@auth_router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    ip = _ip(request)
    if not settings.admin_password_hash:
        raise ApiError("admin_not_configured", "Пароль администратора не настроен на сервере.", 503)
    allowed, retry = login_allowed(ip)
    if not allowed:
        raise RateLimited(retry)
    if not verify_password(settings.admin_password_hash, body.password):
        login_failed(ip)
        log_event(db, settings, "admin_login_failed", "warn", ip=ip)
        raise ApiError("invalid_password", "Неверный пароль.", 401)
    login_success(ip)
    token, csrf, expires = create_session(db, settings, hash_ip(ip, settings), request.headers.get("user-agent", ""))
    set_session_cookie(response, settings, token)
    log_event(db, settings, "admin_login", "info", ip=ip)
    return {"ok": True, "csrf": csrf, "expires_at": expires}


@auth_router.get("/session")
def session_info(request: Request):
    session = current_session(request)
    if not session:
        raise ApiError("unauthorized", "Требуется вход в административную панель.", 401)
    return {"ok": True, "csrf": session["csrf"], "expires_at": session["expires_at"]}


@auth_router.post("/logout")
def logout(request: Request, response: Response, session: dict = Depends(require_admin)):
    db = _db(request)
    db.run("DELETE FROM admin_sessions WHERE token_hash=?", (session["token_hash"],))
    clear_session_cookie(response, request.app.state.settings)
    return {"ok": True}


# ---------------------------------------------------------------- overview
def _day_str(offset: int = 0) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=offset)).isoformat()


def _daily_events(db: Database, event_type: str, days: int = 14) -> dict[str, int]:
    start = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    rows = db.all(
        "SELECT substr(ts,1,10) AS d, COUNT(*) AS n FROM events WHERE type=? AND ts>=? GROUP BY d",
        (event_type, start),
    )
    return {r["d"]: int(r["n"]) for r in rows}


def _series(db: Database, days: int = 14) -> list[dict]:
    opens = _daily_events(db, "recap_open", days)
    csvs = _daily_events(db, "csv_import_ok", days)
    hits = _daily_events(db, "cache_hit", days)
    created_rows = db.all(
        "SELECT substr(created_at,1,10) AS d, COUNT(*) AS n FROM channels WHERE created_at>=? GROUP BY d",
        ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds"),),
    )
    created = {r["d"]: int(r["n"]) for r in created_rows}
    quota_rows = db.all(
        "SELECT day, COALESCE(SUM(units),0) AS n FROM api_usage WHERE day>=? GROUP BY day",
        (_day_str(days),),
    )
    quota = {r["day"]: int(r["n"]) for r in quota_rows}
    out = []
    for offset in range(days - 1, -1, -1):
        day = _day_str(offset)
        out.append(
            {
                "date": day,
                "recaps": created.get(day, 0),
                "opens": opens.get(day, 0),
                "csv": csvs.get(day, 0),
                "cache_hits": hits.get(day, 0),
                "quota": quota.get(day, 0),
            }
        )
    return out


@router.get("/overview")
def overview(request: Request):
    db = _db(request)
    store = request.app.state.store
    runtime = request.app.state.runtime
    quota = request.app.state.youtube.quota
    now = datetime.now(timezone.utc)

    def count(sql: str, params=()) -> int:
        row = db.one(sql, params)
        return int(row["n"]) if row else 0

    total = count("SELECT COUNT(*) AS n FROM recaps")
    channels = count("SELECT COUNT(*) AS n FROM channels")
    today = _day_str()
    week = (now - timedelta(days=7)).isoformat(timespec="seconds")
    month = (now - timedelta(days=30)).isoformat(timespec="seconds")
    today_recaps = count("SELECT COUNT(*) AS n FROM channels WHERE substr(created_at,1,10)=?", (today,))
    week_recaps = count("SELECT COUNT(*) AS n FROM channels WHERE created_at>=?", (week,))
    month_recaps = count("SELECT COUNT(*) AS n FROM channels WHERE created_at>=?", (month,))
    csv_recaps = count("SELECT COUNT(*) AS n FROM channels WHERE csv_used=1")
    opens = count("SELECT COALESCE(SUM(opens),0) AS n FROM channels")
    generations = count("SELECT COUNT(*) AS n FROM jobs")
    quota_info = quota.today()
    events = db.all("SELECT id, ts, level, type, cid, handle FROM events ORDER BY id DESC LIMIT 8")
    return {
        "totals": {
            "recaps": total,
            "channels": channels,
            "today": today_recaps,
            "week": week_recaps,
            "month": month_recaps,
            "csv_recaps": csv_recaps,
            "csv_percent": round(csv_recaps / total * 100, 1) if total else 0,
            "opens": opens,
            "generations": generations,
            "db_size": db.size_bytes(),
            "cache_size": store.data_size(),
            "quota_used": quota_info["used"],
            "quota_limit": quota_info["limit"],
            "quota_percent": round(quota_info["used"] / quota_info["limit"] * 100, 1) if quota_info["limit"] else 0,
        },
        "service": {
            "status": "ok",
            "maintenance": runtime.bool("maintenance"),
            "queue": request.app.state.queue.stats(),
            "uptime": int(time.time() - APP_STARTED),
        },
        "series": _series(db, 14),
        "recent_events": [dict(e) for e in events],
    }


# ---------------------------------------------------------------- recaps
SORT_COLUMNS = {
    "created_at": "c.created_at",
    "updated_at": "c.updated_at",
    "last_open_at": "c.last_open_at",
    "opens": "c.opens",
    "name": "c.name",
    "data_size": "c.data_size",
    "handle": "c.handle",
}


def _recap_where(q: str, status: str, csv: str, visibility: str, date_from: str, date_to: str):
    where = ["1=1"]
    params: list = []
    if q:
        like = f"%{q[:80]}%"
        where.append("(c.name LIKE ? OR c.handle LIKE ? OR c.handle_norm LIKE ?)")
        params += [like, like, like]
    if status in {"ready", "stale", "error"}:
        where.append("c.status=?")
        params.append(status)
    if csv == "yes":
        where.append("c.csv_used=1")
    elif csv == "no":
        where.append("c.csv_used=0")
    if visibility == "hidden":
        where.append("c.hidden=1")
    elif visibility == "public":
        where.append("c.hidden=0")
    if date_from:
        where.append("substr(c.created_at,1,10)>=?")
        params.append(date_from[:10])
    if date_to:
        where.append("substr(c.created_at,1,10)<=?")
        params.append(date_to[:10])
    return " AND ".join(where), params


def _recap_item(row, store) -> dict:
    return {
        "cid": row["cid"],
        "name": row["name"],
        "handle": row["handle"],
        "avatar": row["avatar"],
        "subs": row["subs"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_open_at": row["last_open_at"],
        "opens": row["opens"],
        "csv_used": bool(row["csv_used"]),
        "csv_metrics": list(__import__("json").loads(row["csv_metrics"] or "[]")),
        "data_size": row["data_size"],
        "status": row["status"],
        "hidden": bool(row["hidden"]),
        "generation_ms": row["generation_ms"],
        "api_calls": row["api_calls"],
        "public_url": store.public_url(row["handle"]),
        "youtube_url": f"https://www.youtube.com/{row['handle']}",
    }


@router.get("/recaps")
def list_recaps(
    request: Request,
    q: str = Query("", max_length=100),
    status: str = Query(""),
    csv: str = Query(""),
    visibility: str = Query(""),
    date_from: str = Query("", max_length=10),
    date_to: str = Query("", max_length=10),
    sort: str = Query("created_at"),
    order: str = Query("desc"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
):
    db = _db(request)
    store = request.app.state.store
    where, params = _recap_where(q, status, csv, visibility, date_from, date_to)
    total_row = db.one(f"SELECT COUNT(*) AS n FROM channels c WHERE {where}", params)
    total = int(total_row["n"]) if total_row else 0
    sort_col = SORT_COLUMNS.get(sort, "c.created_at")
    direction = "ASC" if order.lower() == "asc" else "DESC"
    offset = (page - 1) * per_page
    rows = db.all(
        f"SELECT c.*, (SELECT COUNT(*) FROM private_recaps p WHERE p.cid=c.cid) AS private_count "
        f"FROM channels c WHERE {where} ORDER BY {sort_col} {direction} LIMIT ? OFFSET ?",
        [*params, per_page, offset],
    )
    items = [_recap_item(r, store) | {"private_count": int(r["private_count"] or 0)} for r in rows]
    return {
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": max(1, (total + per_page - 1) // per_page),
    }


@router.get("/recaps/{cid}")
def recap_detail(cid: str, request: Request):
    db = _db(request)
    store = request.app.state.store
    channel = store.channel(cid)
    if not channel:
        raise NotFound("Канал не найден.")
    recap = store.recap_row(cid)
    payload = store.payload(cid)
    jobs = db.all("SELECT * FROM jobs WHERE cid=? ORDER BY created_at DESC LIMIT 20", (cid,))
    events = db.all("SELECT id, ts, level, type, handle, meta_json FROM events WHERE cid=? ORDER BY id DESC LIMIT 50", (cid,))
    private = db.all(
        "SELECT id, metrics_json, created_at, updated_at, last_open_at, opens, size_bytes FROM private_recaps WHERE cid=? ORDER BY created_at DESC",
        (cid,),
    )
    private_versions = [
        {
            "id": r["id"],
            "metrics": db.load_json(r["metrics_json"], []),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "last_open_at": r["last_open_at"],
            "opens": r["opens"],
            "size_bytes": r["size_bytes"],
        }
        for r in private
    ]
    item = _recap_item({**channel, "data_size": recap["size_bytes"] if recap else channel["data_size"]}, store)
    item.update(
        {
            "recap_created_at": recap["created_at"] if recap else None,
            "recap_updated_at": recap["updated_at"] if recap else None,
            "data_as_of": recap["data_as_of"] if recap else None,
            "recap_status": recap["status"] if recap else "missing",
            "private_versions": private_versions,
            "private_count": len(private_versions),
            "videos_count": len((payload or {}).get("vids") or []),
            "commenters_count": len((payload or {}).get("commenters") or []),
            "jobs": [
                {
                    "id": j["id"],
                    "status": j["status"],
                    "error_code": j["error_code"],
                    "error_message": j["error_message"],
                    "created_at": j["created_at"],
                    "started_at": j["started_at"],
                    "finished_at": j["finished_at"],
                    "api_calls": j["api_calls"],
                }
                for j in jobs
            ],
            "events": [
                {
                    "id": e["id"],
                    "ts": e["ts"],
                    "level": e["level"],
                    "type": e["type"],
                    "meta": db.load_json(e["meta_json"], {}),
                }
                for e in events
            ],
        }
    )
    return item


@router.post("/recaps/{cid}/refresh")
async def refresh_recap(cid: str, request: Request):
    db = _db(request)
    store = request.app.state.store
    queue = request.app.state.queue
    channel = store.channel(cid)
    if not channel:
        raise NotFound("Канал не найден.")
    job, created = await queue.submit(channel["handle_norm"], channel["handle"], cid, force=True)
    log_event(
        db,
        request.app.state.settings,
        "recap_update",
        "info",
        cid=cid,
        handle=channel["handle"],
        meta={"job": job["id"]},
    )
    return {"ok": True, "job": queue.get(job["id"]), "created": created}


@router.post("/recaps/{cid}/cache/clear")
def clear_recap_cache(cid: str, request: Request):
    db = _db(request)
    store = request.app.state.store
    if not store.channel(cid):
        raise NotFound("Канал не найден.")
    store.clear_cache(cid)
    log_event(db, request.app.state.settings, "cache_clear", "info", cid=cid)
    return {"ok": True}


@router.post("/recaps/{cid}/hide")
def hide_recap(cid: str, request: Request, body: dict = Body(...)):
    db = _db(request)
    store = request.app.state.store
    channel = store.channel(cid)
    if not channel:
        raise NotFound("Канал не найден.")
    hidden = 1 if body.get("hidden") else 0
    db.run("UPDATE channels SET hidden=? WHERE cid=?", (hidden, cid))
    log_event(
        db,
        request.app.state.settings,
        "recap_update",
        "info",
        cid=cid,
        handle=channel["handle"],
        meta={"hidden": bool(hidden)},
    )
    return {"ok": True, "hidden": bool(hidden)}


@router.delete("/recaps/{cid}")
def delete_recap(cid: str, request: Request):
    db = _db(request)
    store = request.app.state.store
    channel = store.channel(cid)
    if not channel:
        raise NotFound("Канал не найден.")
    store.delete_channel(cid)
    log_event(
        db,
        request.app.state.settings,
        "recap_delete",
        "warn",
        cid=cid,
        handle=channel["handle"],
    )
    return {"ok": True}


# ---------------------------------------------------------------- youtube
@router.get("/youtube")
def youtube_stats(request: Request):
    db = _db(request)
    quota = request.app.state.youtube.quota
    info = quota.today()
    start = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat(timespec="seconds")
    series = db.all(
        "SELECT day, COALESCE(SUM(units),0) AS units, COALESCE(SUM(requests),0) AS requests, "
        "COALESCE(SUM(errors),0) AS errors FROM api_usage WHERE day>=? GROUP BY day ORDER BY day",
        (_day_str(14),),
    )
    daily = {r["day"]: dict(r) for r in series}
    points = []
    for offset in range(13, -1, -1):
        day = _day_str(offset)
        points.append(
            {
                "date": day,
                "units": int(daily.get(day, {}).get("units", 0)),
                "requests": int(daily.get(day, {}).get("requests", 0)),
                "errors": int(daily.get(day, {}).get("errors", 0)),
            }
        )
    cache_saved = db.one(
        "SELECT COUNT(*) AS n FROM events WHERE type='cache_hit' AND ts>=?",
        (start,),
    )
    total_requests = max(0, info["requests"])
    total_errors = max(0, info["errors"])
    return {
        **info,
        "success": max(0, total_requests - total_errors),
        "cache_saved": int(cache_saved["n"]) if cache_saved else 0,
        "series": points,
        "status": "ok" if info["remaining"] > 0 else "quota_exhausted",
        "note": "Расход квоты — локальная оценка по типам методов. Google Cloud может показывать другие значения.",
    }


# ---------------------------------------------------------------- server
@router.get("/server")
def server_stats(request: Request):
    stats = collect_server_stats(
        request.app.state.settings,
        _db(request),
        request.app.state.store,
        request.app.state.queue,
        APP_STARTED,
    )
    return stats


# ---------------------------------------------------------------- cache
@router.get("/cache")
def cache_stats(request: Request):
    db = _db(request)
    store = request.app.state.store
    rows = db.all("SELECT cid, updated_at, size_bytes FROM recaps")
    fresh = sum(1 for r in rows if store.fresh(dict(r)))
    private = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(size_bytes),0) AS s FROM private_recaps")
    backups = db.all("SELECT * FROM backups ORDER BY created_at DESC LIMIT 10")
    return {
        "recaps_count": len(rows),
        "recaps_size": sum(int(r["size_bytes"]) for r in rows),
        "fresh": fresh,
        "stale": len(rows) - fresh,
        "private_count": int(private["n"] if private else 0),
        "private_size": int(private["s"] if private else 0),
        "db_size": db.size_bytes(),
        "last_cleanup_at": db.get_setting("last_cleanup_at", ""),
        "last_backup_at": db.get_setting("last_backup_at", ""),
        "backups": [dict(b) for b in backups],
        "retention_days": request.app.state.runtime.int("retention_days"),
        "cache_ttl_hours": request.app.state.runtime.int("cache_ttl_hours"),
    }


@router.post("/cache/cleanup")
def cleanup_cache(request: Request):
    store = request.app.state.store
    result = store.cleanup()
    log_event(
        _db(request),
        request.app.state.settings,
        "cache_clear",
        "info",
        meta=result,
    )
    return {"ok": True, **result}


@router.post("/cache/delete")
def delete_many(body: DeleteRecapsIn, request: Request):
    if not body.confirm:
        raise ApiError("confirm_required", "Нужно подтверждение удаления.", 400)
    db = _db(request)
    store = request.app.state.store
    removed = 0
    for cid in body.cids[:100]:
        if store.channel(cid):
            store.delete_channel(cid)
            log_event(db, request.app.state.settings, "recap_delete", "warn", cid=cid)
            removed += 1
    return {"ok": True, "removed": removed}


def _create_backup(request: Request) -> dict:
    settings: Settings = request.app.state.settings
    db: Database = _db(request)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = settings.backup_dir / f"recap-{stamp}.sqlite3"
    try:
        db.backup(dest)
    except Exception:
        log_event(db, settings, "backup_error", "error")
        raise ApiError("backup_failed", "Не удалось создать резервную копию.", 500)
    size = dest.stat().st_size if dest.exists() else 0
    rec_id = uuid.uuid4().hex
    now = now_iso()
    db.run(
        "INSERT INTO backups(id, path, size_bytes, created_at, status) VALUES(?,?,?,?, 'ok')",
        (rec_id, dest.name, size, now),
    )
    db.set_setting("last_backup_at", now)
    old = db.all("SELECT id, path FROM backups ORDER BY created_at DESC LIMIT -1 OFFSET 10")
    for row in old:
        try:
            (settings.backup_dir / row["path"]).unlink(missing_ok=True)
        except Exception:
            pass
        db.run("DELETE FROM backups WHERE id=?", (row["id"],))
    log_event(db, settings, "backup_created", "info", meta={"size": size, "file": dest.name})
    return {"ok": True, "id": rec_id, "file": dest.name, "size_bytes": size, "created_at": now}


@router.post("/cache/backup")
def backup_now(request: Request):
    return _create_backup(request)


@router.get("/cache/backups")
def backups(request: Request):
    db = _db(request)
    rows = db.all("SELECT * FROM backups ORDER BY created_at DESC LIMIT 20")
    return {"items": [dict(r) for r in rows]}


# ---------------------------------------------------------------- events
@router.get("/events")
def list_events(
    request: Request,
    type: str = Query("", max_length=60),
    level: str = Query("", max_length=10),
    q: str = Query("", max_length=100),
    date_from: str = Query("", max_length=10),
    date_to: str = Query("", max_length=10),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
):
    db = _db(request)
    where = ["1=1"]
    params: list = []
    if type:
        where.append("type=?")
        params.append(type)
    if level in LEVELS:
        where.append("level=?")
        params.append(level)
    if q:
        like = f"%{q[:80]}%"
        where.append("(cid LIKE ? OR handle LIKE ? OR type LIKE ?)")
        params += [like, like, like]
    if date_from:
        where.append("substr(ts,1,10)>=?")
        params.append(date_from[:10])
    if date_to:
        where.append("substr(ts,1,10)<=?")
        params.append(date_to[:10])
    clause = " AND ".join(where)
    total_row = db.one(f"SELECT COUNT(*) AS n FROM events WHERE {clause}", params)
    total = int(total_row["n"]) if total_row else 0
    rows = db.all(
        f"SELECT id, ts, level, type, cid, handle, meta_json FROM events WHERE {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        [*params, per_page, (page - 1) * per_page],
    )
    return {
        "items": [
            {
                "id": r["id"],
                "ts": r["ts"],
                "level": r["level"],
                "type": r["type"],
                "cid": r["cid"],
                "handle": r["handle"],
                "meta": db.load_json(r["meta_json"], {}),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": max(1, (total + per_page - 1) // per_page),
        "types": sorted(ALLOWED_EVENT_TYPES),
    }


# ---------------------------------------------------------------- settings
SETTINGS_META = {
    "maintenance": {"type": "bool", "label": "Режим технического обслуживания"},
    "maintenance_message": {"type": "text", "label": "Сообщение при обслуживании", "max": 300},
    "generation_enabled": {"type": "bool", "label": "Разрешить новые генерации"},
    "recap_open_enabled": {"type": "bool", "label": "Разрешить открытие сохранённых рекапов"},
    "csv_enabled": {"type": "bool", "label": "Разрешить импорт CSV на сайте"},
    "max_parallel": {"type": "int", "label": "Параллельные генерации", "min": 1, "max": 8},
    "max_queue": {"type": "int", "label": "Максимальная очередь", "min": 1, "max": 200},
    "cache_ttl_hours": {"type": "int", "label": "Срок актуальности кэша, ч", "min": 1, "max": 720},
    "retention_days": {"type": "int", "label": "Хранение данных, дней", "min": 1, "max": 30},
    "log_retention_days": {"type": "int", "label": "Хранение логов, дней", "min": 1, "max": 365},
    "rate_generate_per_ip_hour": {"type": "int", "label": "Генераций с IP в час", "min": 1, "max": 10000},
    "rate_import_per_ip_hour": {"type": "int", "label": "Импортов с IP в час", "min": 1, "max": 10000},
    "rate_events_per_ip_hour": {"type": "int", "label": "Событий CSV с IP в час", "min": 1, "max": 100000},
    "youtube_daily_quota": {"type": "int", "label": "Дневная квота YouTube API", "min": 100, "max": 1000000},
    "notice": {"type": "text", "label": "Уведомление на главной", "max": 500},
    "public_site_url": {"type": "text", "label": "Публичный адрес сайта", "max": 200},
}


def _validate_settings(values: dict) -> dict:
    out: dict = {}
    for key, value in values.items():
        if key not in SETTINGS_META:
            continue
        meta = SETTINGS_META[key]
        if meta["type"] == "bool":
            out[key] = bool(value)
        elif meta["type"] == "int":
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise ApiError("invalid_setting", f"Поле «{meta['label']}» должно быть числом.", 400)
            out[key] = max(meta["min"], min(meta["max"], number))
        elif key == "disabled_sections":
            continue
        else:
            text = str(value or "").strip()
            out[key] = text[: meta.get("max", 500)]
    if "disabled_sections" in values:
        if not isinstance(values["disabled_sections"], list):
            raise ApiError("invalid_setting", "disabled_sections должен быть списком.", 400)
        out["disabled_sections"] = [x for x in values["disabled_sections"] if x in SECTION_LABELS][:20]
    if "public_site_url" in out:
        url = out["public_site_url"].rstrip("/")
        if not (url.startswith("https://") or url.startswith("http://")):
            raise ApiError("invalid_setting", "Адрес сайта должен начинаться с https:// или http://", 400)
        if " " in url or "@" in url:
            raise ApiError("invalid_setting", "Некорректный адрес сайта.", 400)
        out["public_site_url"] = url
    return out


@router.get("/settings")
def get_settings(request: Request):
    runtime = request.app.state.runtime
    values = runtime.all()
    return {
        "values": values,
        "meta": SETTINGS_META,
        "sections": [{"key": k, "label": v} for k, v in SECTION_LABELS.items()],
        "disabled_sections": runtime.sections(),
    }


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request):
    runtime = request.app.state.runtime
    incoming = _validate_settings(body.values)
    before = runtime.all()
    runtime.update(incoming)
    changed = [k for k in incoming if before.get(k) != runtime.get(k)]
    log_event(
        _db(request),
        request.app.state.settings,
        "settings_change",
        "info",
        meta={"changed": changed},
    )
    return {"ok": True, "values": runtime.all(), "changed": changed}


@router.get("/backup/status")
def backup_status(request: Request):
    db = _db(request)
    return {"last_backup_at": db.get_setting("last_backup_at", ""), "last_cleanup_at": db.get_setting("last_cleanup_at", "")}
