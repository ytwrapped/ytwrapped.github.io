from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .errors import ApiError, Maintenance, NotFound, RateLimited
from .events import log_event
from .ratelimit import limiter
from .schemas import EventIn, GenerateIn, ImportIn
from .utils import InvalidHandle, normalize_input

router = APIRouter(prefix="/api", tags=["public"])
ALLOWED_SECTIONS = {
    "intro",
    "first-last",
    "numbers",
    "calendar",
    "rhythm",
    "top-videos",
    "words",
    "viewers",
    "achievements",
    "author-type",
    "records",
    "next-year",
    "poster",
}


def client_ip(request: Request) -> str:
    remote = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and remote in {"127.0.0.1", "::1", "localhost"}:
        return forwarded.split(",")[0].strip()[:80]
    return (remote or "unknown")[:80]


def _ready(store, cid: str) -> dict:
    payload = store.payload(cid)
    if not payload:
        raise NotFound()
    return payload


@router.get("/health")
async def health(request: Request) -> dict:
    settings = request.app.state.settings
    db = request.app.state.db
    db.one("SELECT 1")
    return {
        "ok": True,
        "service": "youtube-wrapped-backend",
        "version": settings.version,
        "year": settings.year,
        "maintenance": request.app.state.runtime.bool("maintenance"),
    }


@router.get("/config")
async def config(request: Request) -> dict:
    runtime = request.app.state.runtime
    public = runtime.public()
    public["disabled_sections"] = [x for x in public.get("disabled_sections", []) if x in ALLOWED_SECTIONS]
    public["api_version"] = 1
    return public


@router.post("/recaps/generate")
async def generate(body: GenerateIn, request: Request):
    runtime = request.app.state.runtime
    store = request.app.state.store
    queue = request.app.state.queue
    settings = request.app.state.settings
    ip = client_ip(request)

    if runtime.bool("maintenance"):
        raise Maintenance(runtime.get("maintenance_message") or "Идёт техническое обслуживание.")

    allowed, retry = limiter.hit(
        "generate:" + ip,
        max(1, min(runtime.int("rate_generate_per_ip_hour"), 10_000)),
        3600,
    )
    if not allowed:
        log_event(request.app.state.db, settings, "rate_limited", "warn", ip=ip, meta={"endpoint": "generate"})
        raise RateLimited(retry)

    try:
        kind, value, handle_norm = normalize_input(body.handle)
    except InvalidHandle as exc:
        raise ApiError("invalid_handle", str(exc), 400)

    cid: str | None = value if kind == "id" else store.resolve_cid(handle_norm)
    if cid:
        channel = store.channel(cid)
        if channel and channel["hidden"]:
            raise NotFound()
        row = store.recap_row(cid)
        if row and store.fresh(row):
            if not runtime.bool("recap_open_enabled"):
                raise ApiError("recap_open_disabled", "Открытие сохранённых итогов временно приостановлено.", 403)
            payload = store.payload(cid)
            if payload:
                store.touch_open(cid)
                log_event(request.app.state.db, settings, "cache_hit", "info", cid=cid, handle=channel["handle"] if channel else value)
                log_event(request.app.state.db, settings, "recap_open", "info", cid=cid, handle=channel["handle"] if channel else value)
                return {"status": "ready", "recap": payload, "cached": True}

    if not runtime.bool("generation_enabled"):
        raise ApiError("generation_disabled", "Новые генерации временно приостановлены.", 503)

    job, created = await queue.submit(handle_norm, value, cid, force=False)
    if job["status"] == "done":
        payload = store.payload(job.get("cid") or "")
        if payload:
            return {"status": "ready", "recap": payload, "cached": False}
    if job["status"] == "error":
        return JSONResponse(
            status_code=502,
            content={
                "status": "error",
                "job_id": job["id"],
                "error": {
                    "code": job.get("error_code") or "generation_error",
                    "message": job.get("error_message") or "Не удалось собрать итоги.",
                },
            },
        )
    return JSONResponse(
        status_code=202,
        content={
            "status": "queued" if job["status"] == "queued" else "running",
            "job_id": job["id"],
            "position": queue.position(job),
        },
    )


@router.get("/recaps/{handle}")
async def get_recap(handle: str, request: Request) -> dict:
    runtime = request.app.state.runtime
    store = request.app.state.store
    try:
        kind, value, handle_norm = normalize_input(handle)
    except InvalidHandle as exc:
        raise ApiError("invalid_handle", str(exc), 400)
    cid = value if kind == "id" else store.resolve_cid(handle_norm)
    if not cid:
        raise NotFound()
    channel = store.channel(cid)
    if not channel or channel["hidden"]:
        raise NotFound()
    if not runtime.bool("recap_open_enabled"):
        raise ApiError("recap_open_disabled", "Открытие сохранённых итогов временно приостановлено.", 403)
    row = store.recap_row(cid)
    payload = store.payload(cid)
    if not row or not payload:
        raise NotFound()
    store.touch_open(cid)
    log_event(
        request.app.state.db,
        request.app.state.settings,
        "recap_open",
        "info",
        cid=cid,
        handle=channel["handle"],
        ip=client_ip(request),
    )
    return {"status": "ready", "recap": payload, "cached": store.fresh(row), "stale": not store.fresh(row)}


@router.get("/recaps/private/{token}")
async def get_private_recap(token: str, request: Request) -> dict:
    store = request.app.state.store
    result = store.get_private(token)
    if not result:
        raise NotFound("Расширенный рекап не найден или ссылка недействительна.", "private_not_found")
    channel = store.channel(result["recap"].get("cid", ""))
    log_event(
        request.app.state.db,
        request.app.state.settings,
        "recap_open",
        "info",
        cid=result["recap"].get("cid"),
        handle=channel["handle"] if channel else result["recap"].get("handle"),
        ip=client_ip(request),
        meta={"private": True},
    )
    return result


@router.delete("/recaps/private/{token}")
async def delete_private_recap(token: str, request: Request) -> dict:
    store = request.app.state.store
    ok = store.delete_private(token)
    if not ok:
        raise NotFound("Расширенный рекап не найден.", "private_not_found")
    log_event(
        request.app.state.db,
        request.app.state.settings,
        "import_delete",
        "info",
        ip=client_ip(request),
    )
    return {"ok": True}


@router.post("/recaps/import")
async def import_metrics(body: ImportIn, request: Request) -> dict:
    runtime = request.app.state.runtime
    store = request.app.state.store
    ip = client_ip(request)
    if not body.consent:
        raise ApiError("consent_required", "Нужно явное согласие на сохранение показателей.", 400)
    allowed, retry = limiter.hit(
        "import:" + ip,
        max(1, min(runtime.int("rate_import_per_ip_hour"), 10_000)),
        3600,
    )
    if not allowed:
        raise RateLimited(retry)
    if not body.metrics:
        raise ApiError("no_metrics", "Нет показателей для сохранения.", 400)
    channel = store.channel(body.cid)
    if not channel:
        raise NotFound("Сначала создай публичные итоги канала.")
    metrics = {}
    for key, value in body.metrics.items():
        if key not in {"views", "hours", "subs"}:
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if 0 < number <= 10**13:
            metrics[key] = number
    if not metrics:
        raise ApiError("invalid_metrics", "Показатели должны быть положительными числами.", 400)
    token, rec_id, created_at = store.create_private(body.cid, metrics, sorted(metrics))
    site = (runtime.get("public_site_url") or request.app.state.settings.public_site_url).rstrip("/")
    log_event(
        request.app.state.db,
        request.app.state.settings,
        "import_saved",
        "info",
        cid=body.cid,
        handle=channel["handle"],
        ip=ip,
        meta={"metrics": sorted(metrics), "record": rec_id},
    )
    return {
        "ok": True,
        "token": token,
        "id": rec_id,
        "url": f"{site}/?private={token}",
        "metrics": sorted(metrics),
        "created_at": created_at,
    }


@router.post("/events/import")
async def import_event(body: EventIn, request: Request) -> dict:
    runtime = request.app.state.runtime
    store = request.app.state.store
    db = request.app.state.db
    settings = request.app.state.settings
    ip = client_ip(request)
    allowed, retry = limiter.hit(
        "events:" + ip,
        max(1, min(runtime.int("rate_events_per_ip_hour"), 100_000)),
        3600,
    )
    if not allowed:
        raise RateLimited(retry)
    metrics = [x for x in body.metrics if x in {"views", "hours", "subs"}][:10]
    missing = [x for x in body.missing if x in {"views", "hours", "subs"}][:10]
    cid = body.cid if body.cid and store.channel(body.cid) else None
    if cid and body.success and metrics:
        row = store.channel(cid)
        current = set(db.load_json(row["csv_metrics"], []) if row else [])
        current.update(metrics)
        db.run("UPDATE channels SET csv_used=1, csv_metrics=? WHERE cid=?", (db.json(sorted(current)), cid))
    log_event(
        db,
        settings,
        "csv_import_ok" if body.success else "csv_import_error",
        "info" if body.success else "warn",
        cid=cid,
        handle=(body.handle or "")[:120] or None,
        ip=ip,
        meta={
            "metrics": metrics,
            "missing": missing,
            "error_code": body.error_code,
        },
    )
    return {"ok": True}


@router.get("/jobs/{job_id}")
async def job(job_id: str, request: Request) -> dict:
    return request.app.state.queue.get(job_id)
