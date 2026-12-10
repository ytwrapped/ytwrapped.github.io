from __future__ import annotations


class ApiError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}

    def payload(self) -> dict:
        body = {"error": {"code": self.code, "message": self.message}}
        if self.details:
            body["error"]["details"] = self.details
        return body


class NotFound(ApiError):
    def __init__(self, message: str = "Рекап не найден.", code: str = "not_found"):
        super().__init__(code, message, 404)


class RateLimited(ApiError):
    def __init__(self, retry_after: int = 60):
        super().__init__("rate_limited", "Слишком много запросов. Попробуй немного позже.", 429)
        self.retry_after = retry_after


class QueueFull(ApiError):
    def __init__(self):
        super().__init__("queue_full", "Очередь генерации заполнена. Попробуй через пару минут.", 503)


class Maintenance(ApiError):
    def __init__(self, message: str = "Идёт техническое обслуживание. Попробуй позже."):
        super().__init__("maintenance", message, 503)


class YouTubeError(Exception):
    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class QuotaExceeded(YouTubeError):
    def __init__(self, message: str = "Дневная квота YouTube API исчерпана."):
        super().__init__("quota_exceeded", message, 503)


class NoVideos(YouTubeError):
    def __init__(self, message: str = "В 2026 году у канала нет опубликованных роликов."):
        super().__init__("no_videos", message, 404)
