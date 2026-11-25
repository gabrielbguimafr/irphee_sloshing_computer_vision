"""What this computer offers for processing: cores and memory.

No extra dependency (no psutil): each system is asked in its own way.

* **Cores usable by this process**: ``os.process_cpu_count`` (Python 3.13+)
  or the CPU affinity (Linux), limited by a container CPU quota (cgroups v2
  ``cpu.max`` / v1 ``cpu.cfs_quota_us``), else ``os.cpu_count``.
* **Physical cores**: logical cores include Hyper-Threading / SMT siblings,
  which add little to video decoding. Windows: ``GetLogicalProcessorInformation``;
  Linux: ``/proc/cpuinfo`` / sysfs core ids; macOS: ``sysctl hw.physicalcpu``.
* **Performance cores (Apple Silicon)**: the M chips mix fast performance
  cores and slow efficiency cores (``sysctl hw.perflevel0.physicalcpu`` /
  ``hw.perflevel1``). A video on an efficiency core would hold the whole
  queue back, so the planning counts the performance cores.
* **Memory**: total and available (Windows ``GlobalMemoryStatusEx``; Linux
  ``/proc/meminfo`` MemAvailable; macOS ``hw.memsize`` and the free +
  inactive + speculative pages of ``vm_stat``).

Every probe falls back to a safe value when it fails: the planning then
simply uses fewer parallel videos.
"""

from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Resources:
    system: str                  # "Windows" | "Linux" | "Darwin"
    machine: str                 # "AMD64", "x86_64", "arm64"...
    logical: int                 # logical cores this process may use
    physical: int                # physical cores (<= logical)
    performance: int             # performance cores (Apple Silicon), otherwise = physical
    efficiency: int              # efficiency cores (Apple Silicon), otherwise 0
    memory_total_mb: int         # 0 = unknown
    memory_available_mb: int     # 0 = unknown

    @property
    def apple_silicon(self) -> bool:
        return self.system == "Darwin" and self.machine == "arm64"

    def describe(self) -> str:
        cores = f"{self.logical} logical / {self.physical} physical cores"
        if self.efficiency:
            cores += f" ({self.performance} performance + {self.efficiency} efficiency)"
        mem = (f", {self.memory_available_mb / 1024:.1f} of {self.memory_total_mb / 1024:.1f} GB memory free"
               if self.memory_total_mb else "")
        return f"{self.system} {self.machine}: {cores}{mem}"


# =========================================================================
# helpers
# =========================================================================
def _sysctl(name: str) -> int | None:
    try:
        out = subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=2)
        return int(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


# =========================================================================
# cores
# =========================================================================
def usable_cpus() -> int:
    """Logical cores this process may use (affinity and container quota included)."""
    n = None
    if hasattr(os, "process_cpu_count"):                 # Python 3.13+
        n = os.process_cpu_count()
    if n is None and hasattr(os, "sched_getaffinity"):   # Linux
        try:
            n = len(os.sched_getaffinity(0))
        except OSError:
            n = None
    n = n or os.cpu_count() or 1
    quota = _cgroup_cpu_quota()
    if quota is not None:
        n = min(n, max(1, int(quota + 0.5)))
    return max(1, n)


def _cgroup_cpu_quota() -> float | None:
    """CPUs allowed by a Linux container (cgroups), None when unlimited/unknown."""
    if not sys.platform.startswith("linux"):
        return None
    t = _read("/sys/fs/cgroup/cpu.max")                  # v2: "<quota> <period>" or "max <period>"
    if t:
        parts = t.split()
        if len(parts) == 2 and parts[0] != "max":
            try:
                return int(parts[0]) / int(parts[1])
            except ValueError:
                return None
        return None
    q, p = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"), _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    try:
        if q and p and int(q) > 0:
            return int(q) / int(p)
    except ValueError:
        pass
    return None


def physical_cores() -> int | None:
    if sys.platform == "darwin":
        return _sysctl("hw.physicalcpu")
    if sys.platform.startswith("win"):
        return _windows_physical_cores()
    if sys.platform.startswith("linux"):
        ids = set()
        base = Path("/sys/devices/system/cpu")
        for d in base.glob("cpu[0-9]*"):
            pkg, core = _read(str(d / "topology/physical_package_id")), _read(str(d / "topology/core_id"))
            if pkg is not None and core is not None:
                ids.add((pkg.strip(), core.strip()))
        if ids:
            return len(ids)
        info = _read("/proc/cpuinfo") or ""
        pairs = set(re.findall(r"physical id\s*:\s*(\d+)[\s\S]*?core id\s*:\s*(\d+)", info))
        return len(pairs) or None
    return None


def _windows_physical_cores() -> int | None:
    try:
        import ctypes
        from ctypes import wintypes

        class _Info(ctypes.Structure):           # SYSTEM_LOGICAL_PROCESSOR_INFORMATION
            _fields_ = [("mask", ctypes.c_size_t), ("relationship", wintypes.DWORD),
                        ("_union", ctypes.c_byte * 16)]

        k = ctypes.windll.kernel32
        size = wintypes.DWORD(0)
        k.GetLogicalProcessorInformation(None, ctypes.byref(size))
        n = size.value // ctypes.sizeof(_Info)
        buf = (_Info * n)()
        if not k.GetLogicalProcessorInformation(buf, ctypes.byref(size)):
            return None
        return sum(1 for i in buf if i.relationship == 0) or None    # RelationProcessorCore
    except Exception:  # noqa: BLE001 — any failure: unknown
        return None


def apple_core_levels() -> tuple[int, int] | None:
    """(performance, efficiency) cores on Apple Silicon, None elsewhere."""
    if sys.platform != "darwin":
        return None
    nlevels = _sysctl("hw.nperflevels")
    if not nlevels or nlevels < 2:
        return None
    p = _sysctl("hw.perflevel0.physicalcpu")
    e = _sysctl("hw.perflevel1.physicalcpu")
    return (p, e or 0) if p else None


# =========================================================================
# memory
# =========================================================================
def memory_mb() -> tuple[int, int]:
    """(total, available) in MB; (0, 0) when unknown."""
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class _Mem(ctypes.Structure):        # MEMORYSTATUSEX
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                            ("aev", ctypes.c_ulonglong)]

            m = _Mem()
            m.length = ctypes.sizeof(_Mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return int(m.total >> 20), int(m.avail >> 20)
            return 0, 0
        if sys.platform == "darwin":
            total = _sysctl("hw.memsize") or 0
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2).stdout
            page = int(re.search(r"page size of (\d+)", out).group(1)) if "page size of" in out else 4096
            pages = sum(int(v) for k, v in re.findall(r"Pages (free|inactive|speculative):\s+(\d+)", out))
            return int(total >> 20), int(pages * page >> 20)
        info = _read("/proc/meminfo") or ""
        t = re.search(r"MemTotal:\s+(\d+)", info)
        a = re.search(r"MemAvailable:\s+(\d+)", info)
        return (int(t.group(1)) >> 10 if t else 0), (int(a.group(1)) >> 10 if a else 0)
    except Exception:  # noqa: BLE001 — unknown memory: the planning ignores it
        return 0, 0


def peak_memory_mb() -> int:
    """Peak memory (resident set) of THIS process so far, in MB (0 = unknown)."""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):   # PROCESS_MEMORY_COUNTERS
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                            ("peak_ws", ctypes.c_size_t), ("ws", ctypes.c_size_t),
                            ("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("c", ctypes.c_size_t),
                            ("d", ctypes.c_size_t), ("e", ctypes.c_size_t), ("f", ctypes.c_size_t)]

            c = _Counters()
            c.cb = ctypes.sizeof(_Counters)
            k32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
            k32.GetCurrentProcess.restype = wintypes.HANDLE          # 64-bit handle, not a C int
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return int(c.peak_ws >> 20)
            return 0
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(r >> 20) if sys.platform == "darwin" else int(r >> 10)   # bytes on macOS, KB on Linux
    except Exception:  # noqa: BLE001
        return 0


# =========================================================================
def detect() -> Resources:
    logical = usable_cpus()
    phys = physical_cores() or logical
    phys = max(1, min(phys, logical))
    levels = apple_core_levels()
    perf, eff = levels if levels else (phys, 0)
    perf = max(1, min(perf, logical))
    total, avail = memory_mb()
    return Resources(platform.system(), platform.machine(), logical, phys, perf, eff, total, avail)
