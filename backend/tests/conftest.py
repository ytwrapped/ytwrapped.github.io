from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from app.auth import hash_password  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.ratelimit import limiter, login_guard  # noqa: E402

PASSWORD = "test-password-12345"


@pytest.fixture(autouse=True)
def reset_limiters():
    limiter._events.clear()
    login_guard._fails.clear()
    login_guard._blocked.clear()
    yield


def payload(handle: str = "@demo", name: str = "Демо-канал") -> dict:
    return {
        "cid": "UCdemo12345678901234567890",
        "name": name,
        "handle": handle,
        "avatar": "",
        "subs": 12400,
        "vids": [
            {
                "id": "v1",
                "title": "Первый ролик года",
                "date": "2026-01-10T12:00:00+00:00",
                "views": 100000,
                "likes": 5000,
                "comments": 120,
                "sec": 620,
                "thumb": "",
            },
            {
                "id": "v2",
                "title": "Второй ролик года",
                "date": "2026-06-01T18:30:00+00:00",
                "views": 250000,
                "likes": 12000,
                "comments": 340,
                "sec": 1200,
                "thumb": "",
            },
            {
                "id": "v3",
                "title": "Третий ролик года",
                "date": "2026-11-20T09:00:00+00:00",
                "views": 50000,
                "likes": 2600,
                "comments": 40,
                "sec": 300,
                "thumb": "",
            },
        ],
        "commenters": [
            {"name": "techno_maks", "img": "", "n": 4},
            {"name": "lena.video", "img": "", "n": 3},
        ],
        "meta": {
            "year": 2026,
            "source": "youtube_api",
            "data_as_of": "2026-12-10T10:00:00+00:00",
            "commenters_sample": True,
        },
    }


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        env="test",
        db_path=tmp_path / "data" / "recap.sqlite3",
        migrations_dir=BACKEND / "migrations",
        admin_dir=BACKEND / "admin",
        log_dir=tmp_path / "logs",
        backup_dir=tmp_path / "backups",
        youtube_api_key="test-key",
        admin_password_hash=hash_password(PASSWORD),
        cookie_secure=False,
        allowed_origins=["http://testserver"],
        public_site_url="http://testserver",
        public_api_url="http://testserver",
        max_parallel=1,
        max_queue=5,
        daily_quota=10000,
        ip_hash_salt="test-salt",
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def fake_youtube(app):
    state = {"calls": 0, "handle": "@demo", "name": "Демо-канал", "delay": 0.0}

    async def fake(handle_norm, handle_display, channel_id=None, year=2026):
        state["calls"] += 1
        if state["delay"]:
            import asyncio

            await asyncio.sleep(state["delay"])
        data = payload(state["handle"], state["name"])
        if channel_id:
            data["cid"] = channel_id
        return {
            "payload": data,
            "cid": data["cid"],
            "handle": data["handle"],
            "api_calls": 6,
            "commenter_errors": 0,
        }

    app.state.youtube.fetch_channel_data = fake
    return state


def wait_job(client: TestClient, job_id: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        r = client.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200, r.text
        last = r.json()
        if last.get("status") in {"done", "error"}:
            return last
        time.sleep(0.04)
    raise AssertionError(f"job timeout: {last}")


def generate(client: TestClient, handle: str = "@demo") -> dict:
    r = client.post("/api/recaps/generate", json={"handle": handle})
    assert r.status_code in {200, 202}, r.text
    data = r.json()
    if data.get("status") == "ready":
        return data
    job = wait_job(client, data["job_id"])
    if job.get("status") == "done":
        return {"status": "ready", "recap": job["recap"], "job_id": job["id"]}
    return job


def login(client: TestClient) -> dict:
    r = client.post("/api/admin/login", json={"password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": r.json()["csrf"]}
