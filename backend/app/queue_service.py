from __future__ import annotations

import asyncio
import uuid
from typing import Any

from .db import Database
from .errors import ApiError, NoVideos, QueueFull, QuotaExceeded, YouTubeError
from .events import log_event
from .recaps import RecapStore
from .settings_service import RuntimeSettings
from .utils import now_iso
from .youtube import YouTubeClient


class GenerationQueue:
    def __init__(
        self,
        db: Database,
        runtime: RuntimeSettings,
        store: RecapStore,
        youtube: YouTubeClient,
        workers: int = 4,
    ):
        self.db = db
        self.runtime = runtime
        self.store = store
        self.youtube = youtube
        self.worker_count = max(2, min(8, workers))
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._workers: list[asyncio.Task] = []
        self._lock = asyncio.Lock()
        self._inflight: dict[str, str] = {}
        self._active = 0
        self._cond = asyncio.Condition()
        self._stopping = False

    async def start(self) -> None:
        self._stopping = False
        self._workers = [asyncio.create_task(self._worker(i), name=f"recap-worker-{i}") for i in range(self.worker_count)]
        log_event(self.db, self.runtime.settings, "backend_start", "info", meta={"queue_workers": self.worker_count})

    async def stop(self) -> None:
        self._stopping = True
        for task in self._workers:
            task.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers = []
        log_event(self.db, self.runtime.settings, "backend_stop", "info")

    async def _gate(self) -> None:
        async with self._cond:
            limit = max(1, min(self.runtime.int("max_parallel"), 8))
            while self._active >= limit and not self._stopping:
                await self._cond.wait()
            self._active += 1

    async def _release(self) -> None:
        async with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify_all()

    async def submit(self, handle_norm: str, handle: str, cid: str | None = None, force: bool = False) -> tuple[dict, bool]:
        key = f"cid:{cid}" if cid else f"h:{handle_norm}"
        async with self._lock:
            existing_id = self._inflight.get(key)
            if not existing_id and cid:
                existing_id = self._inflight.get(f"h:{handle_norm}")
            if existing_id:
                row = self.db.one("SELECT * FROM jobs WHERE id=?", (existing_id,))
                if row and row["status"] in {"queued", "running"}:
                    return dict(row), False

            stale = self.db.one(
                "SELECT * FROM jobs WHERE status IN ('queued','running') AND "
                "(handle_norm=? OR (? IS NOT NULL AND cid=?)) ORDER BY created_at LIMIT 1",
                (handle_norm, cid, cid),
            )
            if stale:
                self._inflight[key] = stale["id"]
                return dict(stale), False

            max_queue = max(1, min(self.runtime.int("max_queue"), 200))
            queued = self.db.one("SELECT COUNT(*) AS n FROM jobs WHERE status='queued'")
            if queued and int(queued["n"]) >= max_queue:
                log_event(self.db, self.runtime.settings, "queue_full", "warn", cid=cid, handle=handle)
                raise QueueFull()

            job_id = uuid.uuid4().hex
            now = now_iso()
            self.db.run(
                "INSERT INTO jobs(id, cid, handle_norm, handle, status, created_at) VALUES(?,?,?,?, 'queued', ?)",
                (job_id, cid, handle_norm, handle, now),
            )
            if cid:
                self.db.run("UPDATE channels SET generation_requests=generation_requests+1 WHERE cid=?", (cid,))
            self._inflight[key] = job_id
            await self._queue.put(job_id)
            log_event(
                self.db,
                self.runtime.settings,
                "recap_request",
                "info",
                cid=cid,
                handle=handle,
                meta={"force": force},
            )
            row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
            return dict(row), True

    async def _worker(self, index: int) -> None:
        while not self._stopping:
            try:
                job_id = await self._queue.get()
            except asyncio.CancelledError:
                return
            try:
                await self._run(job_id)
            except asyncio.CancelledError:
                return
            except Exception:
                # Не даём воркеру умереть из-за единичной ошибки.
                pass
            finally:
                self._queue.task_done()

    async def _run(self, job_id: str) -> None:
        row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not row or row["status"] != "queued":
            return
        job = dict(row)
        await self._gate()
        started = now_iso()
        started_ts = asyncio.get_event_loop().time()
        self.db.run("UPDATE jobs SET status='running', started_at=? WHERE id=?", (started, job_id))
        log_event(
            self.db,
            self.runtime.settings,
            "generation_start",
            "info",
            cid=job.get("cid"),
            handle=job.get("handle"),
        )
        try:
            self.youtube.quota.daily_limit = max(100, self.runtime.int("youtube_daily_quota"))
            result = await self.youtube.fetch_channel_data(
                handle_norm=job["handle_norm"],
                handle_display=job["handle"],
                channel_id=job.get("cid"),
                year=self.runtime.settings.year,
            )
            elapsed_ms = int((asyncio.get_event_loop().time() - started_ts) * 1000)
            self.store.save(
                handle_norm=job["handle_norm"],
                payload=result["payload"],
                api_calls=int(result.get("api_calls") or 0),
                generation_ms=elapsed_ms,
            )
            self.db.run(
                "UPDATE jobs SET status='done', cid=?, finished_at=?, api_calls=? WHERE id=?",
                (result["cid"], now_iso(), int(result.get("api_calls") or 0), job_id),
            )
            log_event(
                self.db,
                self.runtime.settings,
                "generation_ok",
                "info",
                cid=result["cid"],
                handle=result["handle"],
                meta={
                    "api_calls": result.get("api_calls"),
                    "ms": elapsed_ms,
                    "videos": len(result["payload"].get("vids") or []),
                    "commenter_errors": result.get("commenter_errors", 0),
                },
            )
        except QuotaExceeded as exc:
            self._fail(job_id, job, "quota_exceeded", exc.message)
            log_event(
                self.db,
                self.runtime.settings,
                "quota_exceeded",
                "error",
                cid=job.get("cid"),
                handle=job.get("handle"),
            )
        except NoVideos as exc:
            self._fail(job_id, job, "no_videos", exc.message)
            log_event(
                self.db,
                self.runtime.settings,
                "generation_error",
                "warn",
                cid=job.get("cid"),
                handle=job.get("handle"),
                meta={"code": "no_videos"},
            )
        except YouTubeError as exc:
            self._fail(job_id, job, exc.code, exc.message)
            log_event(
                self.db,
                self.runtime.settings,
                "youtube_error",
                "error",
                cid=job.get("cid"),
                handle=job.get("handle"),
                meta={"code": exc.code},
            )
        except asyncio.CancelledError:
            self._fail(job_id, job, "cancelled", "Генерация прервана.")
            raise
        except Exception:
            self._fail(job_id, job, "generation_error", "Не удалось собрать итоги. Попробуй позже.")
            log_event(
                self.db,
                self.runtime.settings,
                "generation_error",
                "error",
                cid=job.get("cid"),
                handle=job.get("handle"),
                meta={"code": "internal"},
            )
        finally:
            self.store.mark_error(None)
            for key, value in list(self._inflight.items()):
                if value == job_id:
                    self._inflight.pop(key, None)
            await self._release()

    def _fail(self, job_id: str, job: dict, code: str, message: str) -> None:
        self.db.run(
            "UPDATE jobs SET status='error', error_code=?, error_message=?, finished_at=? WHERE id=?",
            (code, message[:300], now_iso(), job_id),
        )
        self.store.mark_error(job.get("cid"))

    def position(self, job: dict) -> int:
        if job.get("status") != "queued":
            return 0
        row = self.db.one(
            "SELECT COUNT(*) AS n FROM jobs WHERE status='queued' AND created_at < ?",
            (job.get("created_at"),),
        )
        return int(row["n"]) + 1 if row else 1

    def get(self, job_id: str) -> dict:
        row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not row:
            raise ApiError("job_not_found", "Задача не найдена.", 404)
        job = dict(row)
        out: dict[str, Any] = {
            "id": job["id"],
            "status": job["status"],
            "position": self.position(job),
            "created_at": job["created_at"],
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "error_code": job.get("error_code"),
            "error_message": job.get("error_message"),
        }
        if job["status"] == "done" and job.get("cid"):
            payload = self.store.payload(job["cid"])
            if payload:
                out["recap"] = payload
            else:
                out["status"] = "error"
                out["error_code"] = "not_found"
                out["error_message"] = "Рекап был удалён."
        return out

    def stats(self) -> dict:
        running = self.db.one("SELECT COUNT(*) AS n FROM jobs WHERE status='running'")
        queued = self.db.one("SELECT COUNT(*) AS n FROM jobs WHERE status='queued'")
        return {
            "active": int(running["n"]) if running else 0,
            "queue": int(queued["n"]) if queued else 0,
            "workers": self.worker_count,
        }
