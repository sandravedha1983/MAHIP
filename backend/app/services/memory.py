"""Small, dependency-free memory diagnostics for long-running workers."""

import logging
import os
import ctypes
from ctypes import wintypes

try:
    import resource
except ImportError:  # pragma: no cover - Windows development environments
    resource = None


logger = logging.getLogger("mahip.memory")


def _windows_memory(peak: bool) -> float | None:
    if os.name != "nt":
        return None
    try:
        class _Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("page_faults", wintypes.DWORD),
                ("peak_working_set", ctypes.c_size_t),
                ("working_set", ctypes.c_size_t),
                ("quota_peak_paged_pool", ctypes.c_size_t),
                ("quota_paged_pool", ctypes.c_size_t),
                ("quota_peak_nonpaged_pool", ctypes.c_size_t),
                ("quota_nonpaged_pool", ctypes.c_size_t),
                ("pagefile_usage", ctypes.c_size_t),
                ("peak_pagefile_usage", ctypes.c_size_t),
            ]

        counters = _Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        get_info = ctypes.WinDLL("psapi").GetProcessMemoryInfo
        get_info.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_Counters),
            wintypes.DWORD,
        ]
        get_info.restype = wintypes.BOOL
        if not get_info(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return None
        value = counters.peak_working_set if peak else counters.working_set
        return value / (1024 * 1024)
    except (AttributeError, OSError, TypeError):
        return None


def _available_memory_mib() -> float | None:
    """Return available system memory where the host exposes it."""
    try:
        with open("/proc/meminfo", encoding="utf-8") as meminfo:
            for line in meminfo:
                if line.startswith("MemAvailable:"):
                    return float(line.split()[1]) / 1024
    except (FileNotFoundError, OSError, ValueError):
        pass
    if os.name == "nt":
        try:
            class _MemoryStatus(ctypes.Structure):
                _fields_ = [("length", wintypes.DWORD), ("memory_load", wintypes.DWORD),
                            ("total_phys", ctypes.c_ulonglong), ("avail_phys", ctypes.c_ulonglong),
                            ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                            ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                            ("avail_extended", ctypes.c_ulonglong)]
            status = _MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return status.avail_phys / (1024 * 1024)
        except (AttributeError, OSError, TypeError):
            pass
    return None


def _current_rss_mib() -> float | None:
    # Render runs Linux, where /proc reports the current resident set size.
    try:
        with open("/proc/self/status", encoding="utf-8") as status_file:
            for line in status_file:
                if line.startswith("VmRSS:"):
                    return float(line.split()[1]) / 1024
    except (FileNotFoundError, OSError, ValueError):
        pass
    if os.name == "nt":
        return _windows_memory(False)
    return None


def _peak_rss_mib() -> float | None:
    if os.name == "nt":
        return _windows_memory(True)
    if resource is None:
        return None
    try:
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports KiB; macOS reports bytes. Windows has no resource module
        # in normal deployments, but this fallback keeps local diagnostics safe.
        return value / 1024 if os.name != "nt" else value / (1024 * 1024)
    except (OSError, ValueError):
        return None


def log_memory(stage: str) -> dict[str, float | str | None]:
    snapshot = {
        "stage": stage,
        "current_rss_mib": _current_rss_mib(),
        "peak_rss_mib": _peak_rss_mib(),
        "available_system_mib": _available_memory_mib(),
    }
    logger.info(
        "memory_diagnostic stage=%s current_rss_mib=%s peak_rss_mib=%s available_system_mib=%s",
        stage,
        f"{snapshot['current_rss_mib']:.1f}" if snapshot["current_rss_mib"] is not None else "unknown",
        f"{snapshot['peak_rss_mib']:.1f}" if snapshot["peak_rss_mib"] is not None else "unknown",
        f"{snapshot['available_system_mib']:.1f}" if snapshot["available_system_mib"] is not None else "unknown",
    )
    return snapshot
