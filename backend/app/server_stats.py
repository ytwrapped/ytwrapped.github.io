from __future__ import annotations

import ctypes
import os
import shutil
import time
from pathlib import Path

from .config import Settings
from .db import Database
from .recaps import RecapStore

_cache: tuple[float, dict] | None = None


def _linux_cpu() -> float | None:
    try:
        def snap() -> tuple[int, int]:
            with open("/proc/stat", "r", encoding="ascii") as fh:
                parts = fh.readline().split()
            values = [int(x) for x in parts[1:]]
            idle = values[3] + (values[4] if len(values) > 4 else 0)
            total = sum(values)
            return idle, total

        i1, t1 = snap()
        time.sleep(0.12)
        i2, t2 = snap()
        if t2 <= t1:
            return None
        return round(max(0.0, min(100.0, (1 - (i2 - i1) / (t2 - t1)) * 100)), 1)
    except Exception:
        return None


def _windows_memory() -> tuple[int, int] | None:
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(stat)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return int(stat.ullTotalPhys), int(stat.ullTotalPhys - stat.ullAvailPhys)
    except Exception:
        return None
    return None


def _memory() -> tuple[int, int] | None:
    try:
        with open("/proc/meminfo", "r", encoding="ascii") as fh:
            data = {}
            for line in fh:
                key, _, rest = line.partition(":")
                data[key] = int(rest.strip().split()[0]) * 1024
        total = data.get("MemTotal")
        available = data.get("MemAvailable")
        if total and available:
            return total, total - available
    except Exception:
        pass
    return _windows_memory()


def _uptime() -> int:
    try:
        with open("/proc/uptime", "r", encoding="ascii") as fh:
            return int(float(fh.read().split()[0]))
    except Exception:
        pass
    try:
        return int(ctypes.windll.kernel32.GetTickCount64() / 1000)
    except Exception:
        return 0


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except Exception:
        pass
    return total


def collect(settings: Settings, db: Database, store: RecapStore, queue, app_started: float) -> dict:
    global _cache
    now = time.time()
    if _cache and now - _cache[0] < 10:
        return _cache[1]

    cpu = _linux_cpu()
    mem = _memory()
    disk = shutil.disk_usage(str(settings.db_path.parent))
    stats = queue.stats()
    row = db.one("SELECT COUNT(*) AS n, COALESCE(AVG(generation_ms),0) AS avg FROM channels WHERE generation_ms IS NOT NULL")
    errors = db.one(
        "SELECT COUNT(*) AS n FROM events WHERE level='error' AND ts >= ?",
        (time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 86400)) + "+00:00",),
    )
    data = {
        "cpu_percent": cpu,
        "memory_total": mem[0] if mem else None,
        "memory_used": mem[1] if mem else None,
        "memory_percent": round(mem[1] / mem[0] * 100, 1) if mem and mem[0] else None,
        "disk_total": disk.total,
        "disk_used": disk.used,
        "disk_percent": round(disk.used / disk.total * 100, 1) if disk.total else 0,
        "db_size": db.size_bytes(),
        "cache_size": store.data_size(),
        "log_size": _dir_size(settings.log_dir),
        "backup_size": _dir_size(settings.backup_dir),
        "system_uptime": _uptime(),
        "app_uptime": int(now - app_started),
        "active": stats["active"],
        "queue": stats["queue"],
        "workers": stats["workers"],
        "avg_generation_ms": int(row["avg"] if row else 0),
        "generation_count": int(row["n"] if row else 0),
        "errors_24h": int(errors["n"] if errors else 0),
        "service": "ok",
        "platform": os.name,
    }
    _cache = (now, data)
    return data
