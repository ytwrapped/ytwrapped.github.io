from __future__ import annotations

import time

from conftest import generate, login, payload, wait_job


def test_health_and_config(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    body = cfg.json()
    assert body["year"] == 2026
    assert body["maintenance"]["enabled"] is False
    assert body["csv_enabled"] is True


def test_generate_cached_and_open(client, fake_youtube):
    first = generate(client, "@demo")
    assert first["status"] == "ready"
    recap = first["recap"]
    assert recap["name"] == "Демо-канал"
    assert len(recap["vids"]) == 3
    assert recap["vids"][0]["date"].startswith("2026-")
    assert fake_youtube["calls"] == 1

    second = generate(client, "https://www.youtube.com/@demo")
    assert second["status"] == "ready"
    assert second.get("cached") is True
    assert fake_youtube["calls"] == 1

    got = client.get("/api/recaps/demo")
    assert got.status_code == 200
    assert got.json()["recap"]["cid"] == recap["cid"]

    # кэш не тратит API-квоту: повторное открытие идёт из SQLite
    assert fake_youtube["calls"] == 1


def test_invalid_handle(client):
    r = client.post("/api/recaps/generate", json={"handle": "https://evil.example/@demo"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_handle"
    r = client.post("/api/recaps/generate", json={"handle": "!!!"})
    assert r.status_code == 400


def test_private_import_and_protection(client, fake_youtube):
    generate(client)
    r = client.post(
        "/api/recaps/import",
        json={"cid": payload()["cid"], "metrics": {"views": 111, "hours": 99}, "consent": False},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "consent_required"

    r = client.post(
        "/api/recaps/import",
        json={
            "cid": payload()["cid"],
            "handle": "@demo",
            "metrics": {"views": 800000, "hours": 3850, "subs": 3500, "hack": 1},
            "consent": True,
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()
    token = data["token"]
    assert data["url"].endswith("/?private=" + token)
    assert set(data["metrics"]) == {"hours", "subs", "views"}

    private = client.get(f"/api/recaps/private/{token}")
    assert private.status_code == 200
    assert private.json()["recap"]["csv"] == {"hours": 3850, "subs": 3500, "views": 800000}
    assert private.json()["recap"]["private"] is True

    # публичный рекап не перезаписан
    public = client.get("/api/recaps/demo").json()["recap"]
    assert "csv" not in public

    # админ видит только метаданные расширенной версии
    headers = login(client)
    detail = client.get(f"/api/admin/recaps/{payload()['cid']}", headers=headers).json()
    assert detail["private_count"] == 1
    assert detail["private_versions"][0]["metrics"] == ["hours", "subs", "views"]
    assert "payload_json" not in detail
    assert "800000" not in str(detail)

    assert client.delete(f"/api/recaps/private/{token}").status_code == 200
    assert client.get(f"/api/recaps/private/{token}").status_code == 404


def test_admin_auth_csrf_and_settings(client, fake_youtube):
    assert client.get("/api/admin/session").status_code == 401
    assert client.get("/api/admin/overview").status_code == 401

    bad = client.post("/api/admin/login", json={"password": "wrong"})
    assert bad.status_code == 401

    headers = login(client)
    session = client.get("/api/admin/session")
    assert session.status_code == 200
    assert session.json()["csrf"] == headers["X-CSRF-Token"]

    no_csrf = client.put("/api/admin/settings", json={"values": {"maintenance": True}})
    assert no_csrf.status_code == 403

    ok = client.put(
        "/api/admin/settings",
        json={"values": {"maintenance": True, "maintenance_message": "Обновление", "disabled_sections": ["viewers", "bad"]}},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["values"]["maintenance"] == "1"

    cfg = client.get("/api/config").json()
    assert cfg["maintenance"]["enabled"] is True
    assert cfg["maintenance"]["message"] == "Обновление"
    assert cfg["disabled_sections"] == ["viewers"]

    blocked = client.post("/api/recaps/generate", json={"handle": "@demo"})
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "maintenance"

    client.put("/api/admin/settings", json={"values": {"maintenance": False}}, headers=headers)
    assert client.post("/api/recaps/generate", json={"handle": "@demo"}).status_code == 202


def test_admin_recap_filters_actions_and_delete(client, fake_youtube):
    generate(client)
    headers = login(client)
    listing = client.get("/api/admin/recaps?q=demo&csv=no&visibility=public", headers=headers)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["handle"] == "@demo"
    assert item["public_url"].endswith("/demo")

    detail = client.get(f"/api/admin/recaps/{item['cid']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["videos_count"] == 3

    hide = client.post(f"/api/admin/recaps/{item['cid']}/hide", json={"hidden": True}, headers=headers)
    assert hide.status_code == 200
    assert client.get("/api/recaps/demo").status_code == 404
    client.post(f"/api/admin/recaps/{item['cid']}/hide", json={"hidden": False}, headers=headers)
    assert client.get("/api/recaps/demo").status_code == 200

    clear = client.post(f"/api/admin/recaps/{item['cid']}/cache/clear", headers=headers)
    assert clear.status_code == 200
    assert client.get("/api/recaps/demo").status_code == 404
    generate(client)
    assert fake_youtube["calls"] == 2

    delete = client.delete(f"/api/admin/recaps/{item['cid']}", headers=headers)
    assert delete.status_code == 200
    assert client.get("/api/recaps/demo").status_code == 404


def test_csv_event_logging_has_no_values(client, fake_youtube):
    generate(client)
    r = client.post(
        "/api/events/import",
        json={"cid": payload()["cid"], "handle": "@demo", "success": True, "metrics": ["views", "hours"], "missing": ["subs"]},
    )
    assert r.status_code == 200
    headers = login(client)
    events = client.get("/api/admin/events?type=csv_import_ok", headers=headers).json()
    assert events["total"] == 1
    event = events["items"][0]
    assert event["meta"]["metrics"] == ["views", "hours"]
    assert "views_" not in str(event)

    listing = client.get("/api/admin/recaps?csv=yes", headers=headers).json()
    assert listing["total"] == 1
    assert listing["items"][0]["csv_metrics"] == ["hours", "views"]


def test_single_flight_and_alias(client, fake_youtube):
    fake_youtube["delay"] = 0.3
    r1 = client.post("/api/recaps/generate", json={"handle": "@demo"})
    r2 = client.post("/api/recaps/generate", json={"handle": "@demo"})
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["job_id"] == r2.json()["job_id"]
    wait_job(client, r1.json()["job_id"])
    assert fake_youtube["calls"] == 1

    fake_youtube["handle"] = "@newdemo"
    fake_youtube["name"] = "Новое имя"
    client.app.state.store.clear_cache(payload()["cid"])
    changed = generate(client, "@demo")
    assert changed["recap"]["handle"] == "@newdemo"
    assert changed["recap"]["name"] == "Новое имя"
    # старый хэндл остаётся алиасом постоянного channel id
    old = generate(client, "@demo")
    assert old["recap"]["cid"] == payload()["cid"]


def test_rate_limit_and_import_limits(client, fake_youtube, app):
    app.state.runtime.db.set_setting("rate_generate_per_ip_hour", "1")
    first = client.post("/api/recaps/generate", json={"handle": "@demo"})
    assert first.status_code == 202
    wait_job(client, first.json()["job_id"])
    second = client.post("/api/recaps/generate", json={"handle": "@another"})
    assert second.status_code == 429
    assert "Retry-After" in second.headers


def test_backup_and_cache_page(client, fake_youtube):
    generate(client)
    headers = login(client)
    cache = client.get("/api/admin/cache", headers=headers)
    assert cache.status_code == 200
    assert cache.json()["recaps_count"] == 1
    backup = client.post("/api/admin/cache/backup", headers=headers)
    assert backup.status_code == 200, backup.text
    assert backup.json()["size_bytes"] > 0
    backups = client.get("/api/admin/cache/backups", headers=headers).json()["items"]
    assert len(backups) == 1
    cleanup = client.post("/api/admin/cache/cleanup", headers=headers)
    assert cleanup.status_code == 200


def test_youtube_and_server_pages(client, fake_youtube):
    generate(client)
    headers = login(client)
    yt = client.get("/api/admin/youtube", headers=headers)
    assert yt.status_code == 200
    assert yt.json()["limit"] == 10000
    server = client.get("/api/admin/server", headers=headers)
    assert server.status_code == 200
    assert "cpu_percent" in server.json()
    overview = client.get("/api/admin/overview", headers=headers)
    assert overview.status_code == 200
    assert overview.json()["totals"]["recaps"] == 1


def test_open_saved_when_generation_disabled(client, fake_youtube, app):
    generate(client)
    client.post(
        "/api/admin/login",
        json={"password": "test-password-12345"},
    )
    csrf = client.get("/api/admin/session").json()["csrf"]
    client.put(
        "/api/admin/settings",
        json={"values": {"generation_enabled": False}},
        headers={"X-CSRF-Token": csrf},
    )
    assert client.post("/api/recaps/generate", json={"handle": "@demo"}).status_code == 200
    assert client.post("/api/recaps/generate", json={"handle": "@other"}).status_code == 503
