from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

import httpx

from .config import Settings
from .errors import NoVideos, QuotaExceeded, YouTubeError
from .quota import QuotaTracker

API_ROOT = "https://www.googleapis.com/youtube/v3/"
YEAR = 2026
_DUR_RE = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def duration_seconds(value: str) -> int:
    m = _DUR_RE.fullmatch(value or "")
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def _year(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).year
    except ValueError:
        return None


class YouTubeClient:
    def __init__(self, settings: Settings, quota: QuotaTracker, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.quota = quota
        self.client = client
        self._own_client = client is None
        self.total_calls = 0

    async def close(self) -> None:
        if self._own_client and self.client is not None:
            await self.client.aclose()

    def _client(self) -> httpx.AsyncClient:
        if self.client is None:
            self.client = httpx.AsyncClient(timeout=httpx.Timeout(18.0, connect=6.0))
        return self.client

    async def _get(self, method: str, params: dict[str, Any], units: int = 1) -> dict:
        if not self.settings.youtube_api_key:
            raise YouTubeError("youtube_not_configured", "YouTube API не настроен на сервере.")
        self.quota.check(units)
        query = {k: v for k, v in params.items() if v not in (None, "")}
        query["key"] = self.settings.youtube_api_key
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                r = await self._client().get(API_ROOT + method, params=query)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.6 * (attempt + 1))
                    continue
                self.quota.record(method, units, ok=False)
                self.total_calls += 1
                raise YouTubeError("youtube_unavailable", "YouTube API временно недоступен.") from exc

            self.total_calls += 1
            if r.status_code == 200:
                self.quota.record(method, units, ok=True)
                try:
                    return r.json()
                except ValueError as exc:
                    raise YouTubeError("youtube_error", "YouTube API вернул некорректный ответ.") from exc

            reason = ""
            message = ""
            try:
                body = r.json()
                err = body.get("error") or {}
                message = str(err.get("message") or "")[:300]
                errors = err.get("errors") or []
                if errors:
                    reason = str(errors[0].get("reason") or "")
            except ValueError:
                body = {}

            if r.status_code == 403 and reason in {"quotaExceeded", "dailyLimitExceeded"}:
                self.quota.record(method, units, ok=False)
                raise QuotaExceeded()
            if r.status_code == 404:
                self.quota.record(method, units, ok=False)
                raise YouTubeError("not_found", "Канал или ролик не найден.")
            if r.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                self.quota.record(method, units, ok=False)
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            self.quota.record(method, units, ok=False)
            if reason == "commentsDisabled":
                raise YouTubeError("comments_disabled", "Комментарии отключены.")
            if reason in {"forbidden", "ipRefererBlocked", "keyInvalid"}:
                raise YouTubeError("youtube_error", "YouTube API отклонил запрос. Проверь ключ и ограничения.")
            raise YouTubeError("youtube_error", "YouTube API вернул ошибку." + (f" {message}" if message and len(message) < 120 else ""))
        raise YouTubeError("youtube_unavailable", "YouTube API временно недоступен.") from last_error

    async def get_channel(self, handle: str | None, channel_id: str | None = None) -> dict:
        if channel_id:
            data = await self._get("channels", {"part": "snippet,statistics,contentDetails", "id": channel_id})
        else:
            data = await self._get("channels", {"part": "snippet,statistics,contentDetails", "forHandle": "@" + handle})
        items = data.get("items") or []
        if not items:
            raise YouTubeError("channel_not_found", "Канал не найден. Проверь хэндл.", 404)
        return items[0]

    def _channel_model(self, item: dict, fallback_handle: str) -> dict:
        snippet = item.get("snippet") or {}
        stats = item.get("statistics") or {}
        thumbs = snippet.get("thumbnails") or {}
        raw_handle = (snippet.get("customUrl") or "").strip()
        if raw_handle:
            handle = raw_handle if raw_handle.startswith("@") else "@" + raw_handle.lstrip("/")
            if "/" in handle:
                handle = "@" + fallback_handle
        else:
            handle = "@" + fallback_handle
        return {
            "cid": item.get("id"),
            "name": snippet.get("title") or "Без названия",
            "handle": handle,
            "avatar": ((thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url") or ""),
            "subs": int(stats.get("subscriberCount") or 0),
        }

    async def fetch_channel_data(
        self,
        handle_norm: str,
        handle_display: str,
        channel_id: str | None = None,
        year: int = YEAR,
    ) -> dict:
        self.total_calls = 0
        channel = await self.get_channel(handle_display, channel_id)
        model = self._channel_model(channel, handle_display)
        cid = model["cid"]
        uploads = (((channel.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads") or "")
        if not uploads:
            raise NoVideos()

        ids: list[str] = []
        token = ""
        stop = False
        pages = 0
        while not stop and len(ids) < 500 and pages < 12:
            pages += 1
            data = await self._get(
                "playlistItems",
                {"part": "contentDetails", "playlistId": uploads, "maxResults": 50, "pageToken": token},
            )
            for item in data.get("items") or []:
                details = item.get("contentDetails") or {}
                published = details.get("videoPublishedAt")
                y = _year(published)
                vid = details.get("videoId")
                if not vid or y is None:
                    continue
                if y == year:
                    ids.append(vid)
                elif y < year:
                    stop = True
                    break
            token = data.get("nextPageToken") or ""
            if not token:
                break
        if not ids:
            raise NoVideos()

        items: dict[str, dict] = {}
        for start in range(0, len(ids), 50):
            chunk = ids[start : start + 50]
            data = await self._get(
                "videos",
                {"part": "snippet,statistics,contentDetails", "id": ",".join(chunk)},
            )
            for item in data.get("items") or []:
                items[item.get("id")] = item

        vids = []
        for vid in ids:
            item = items.get(vid)
            if not item:
                continue
            snippet = item.get("snippet") or {}
            stats = item.get("statistics") or {}
            thumbs = snippet.get("thumbnails") or {}
            thumb = ((thumbs.get("maxres") or thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url") or "")
            published = snippet.get("publishedAt")
            if not published:
                continue
            vids.append(
                {
                    "id": vid,
                    "title": snippet.get("title") or "Без названия",
                    "date": published,
                    "views": int(stats.get("viewCount") or 0),
                    "likes": int(stats.get("likeCount") or 0),
                    "comments": int(stats.get("commentCount") or 0),
                    "sec": duration_seconds((item.get("contentDetails") or {}).get("duration") or ""),
                    "thumb": thumb,
                }
            )
        if not vids:
            raise NoVideos()

        commenters, commenter_errors = await self._commenters(cid, vids)
        from .utils import now_iso

        payload = {
            **model,
            "subs": model["subs"],
            "vids": vids,
            "commenters": commenters,
            "meta": {
                "year": year,
                "source": "youtube_api",
                "data_as_of": now_iso(),
                "commenters_sample": True,
                "commenters_videos": min(8, len([v for v in vids if v["comments"] > 0])),
                "comments_note": "Рейтинг собран по свежим комментариям под самыми обсуждаемыми роликами и не является полным списком зрителей.",
            },
        }
        return {
            "payload": payload,
            "cid": cid,
            "handle": model["handle"],
            "api_calls": self.total_calls,
            "commenter_errors": commenter_errors,
        }

    async def _commenters(self, own_cid: str, vids: list[dict]) -> tuple[list[dict], int]:
        found: dict[str, dict] = {}
        errors = 0
        candidates = sorted([v for v in vids if v.get("comments")], key=lambda v: v["comments"], reverse=True)[:8]
        for video in candidates:
            try:
                data = await self._get(
                    "commentThreads",
                    {
                        "part": "snippet",
                        "videoId": video["id"],
                        "maxResults": 100,
                        "order": "time",
                        "textFormat": "plainText",
                    },
                )
            except YouTubeError as exc:
                if exc.code != "comments_disabled":
                    errors += 1
                continue
            for item in data.get("items") or []:
                comment = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
                author_id = ((comment.get("authorChannelId") or {}).get("value") or "")
                if not author_id or author_id == own_cid:
                    continue
                current = found.get(author_id)
                if current is None:
                    current = {
                        "name": (comment.get("authorDisplayName") or "Зритель")[:80],
                        "img": comment.get("authorProfileImageUrl") or "",
                        "n": 0,
                    }
                    found[author_id] = current
                current["n"] += 1
        return sorted(found.values(), key=lambda x: x["n"], reverse=True)[:5], errors
