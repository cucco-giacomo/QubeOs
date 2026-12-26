"""Letture dei componenti su Qube OS (Linux), per la scheda Prestazioni.

- CPU: utilizzo totale e di ogni core (/proc/stat), CPU usata dai processi del gioco (/proc/<pid>/stat);
- RAM: memoria in uso (/proc/meminfo) e quella del gioco (VmRSS);
- GPU AMD e Intel: utilizzo, memoria video, temperatura, frequenza e consumo (sysfs del driver amdgpu,
  i915/xe e hwmon); NVIDIA: le stesse letture da NVML (libnvidia-ml), se c'è il driver.
"""
import ctypes
import os
import re
import time
from pathlib import Path

import log

IS_WINDOWS = False
ENGINE_NAMES = {"3D": "3D", "gfx": "3D", "compute": "Calcolo", "copy": "Copia", "video": "Video"}


def engine_label(name: str) -> str:
    return ENGINE_NAMES.get(name, name)


def _read(p, default=""):
    try:
        return Path(p).read_text().strip()
    except OSError:
        return default


def _drm_cards() -> list[Path]:
    return sorted(p for p in Path("/sys/class/drm").glob("card[0-9]") if (p / "device").exists())


def gpu_adapters() -> list[dict]:
    """Schede video: nome (lspci), memoria (amdgpu), driver."""
    out = []
    for card in _drm_cards():
        dev = card / "device"
        drv = Path(os.path.realpath(dev / "driver")).name if (dev / "driver").exists() else ""
        vram = int(_read(dev / "mem_info_vram_total", "0") or 0)
        slot = Path(os.path.realpath(dev)).name
        name = ""
        try:
            import subprocess
            r = subprocess.run(["lspci", "-s", slot], capture_output=True, text=True, timeout=5)
            name = r.stdout.split(": ", 1)[1].strip() if ": " in r.stdout else ""
        except Exception:                                  # noqa: BLE001
            pass
        out.append({"luid": card.name, "name": name or drv or card.name, "vram": vram, "driver": drv,
                    "path": str(dev)})
    return out


class Nvml:
    """NVIDIA: utilizzo, memoria, temperatura, frequenze e consumo (libnvidia-ml.so.1)."""

    def __init__(self):
        self.ok = False
        try:
            self.lib = ctypes.CDLL("libnvidia-ml.so.1")
            if self.lib.nvmlInit_v2() != 0:
                return
            self.dev = ctypes.c_void_p()
            self.ok = self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.dev)) == 0
        except OSError:
            self.ok = False

    def sample(self) -> dict:
        if not self.ok:
            return {}
        out = {}
        lib, dev = self.lib, self.dev

        class Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        class Mem(ctypes.Structure):
            _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]
        u, m, v = Util(), Mem(), ctypes.c_uint()
        if lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u)) == 0:
            out["sm"], out["mem_ctrl"] = float(u.gpu), float(u.memory)
        if lib.nvmlDeviceGetMemoryInfo(dev, ctypes.byref(m)) == 0:
            out["vram_total"], out["vram_used"] = float(m.total), float(m.used)
        if lib.nvmlDeviceGetTemperature(dev, 0, ctypes.byref(v)) == 0:
            out["temp"] = float(v.value)
        if lib.nvmlDeviceGetClockInfo(dev, 0, ctypes.byref(v)) == 0:
            out["clock_gpu"] = float(v.value)
        if lib.nvmlDeviceGetClockInfo(dev, 2, ctypes.byref(v)) == 0:
            out["clock_mem"] = float(v.value)
        if lib.nvmlDeviceGetPowerUsage(dev, ctypes.byref(v)) == 0:
            out["power"] = v.value / 1000
        return out


def _cpu_times() -> list[tuple[int, int]]:
    """(occupato, totale) per riga di /proc/stat: la prima è il totale, poi un core per riga."""
    out = []
    for line in _read("/proc/stat").splitlines():
        if not line.startswith("cpu"):
            break
        v = [int(x) for x in line.split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        out.append((sum(v) - idle, sum(v)))
    return out


def _hwmon(dev: Path, name: str) -> float | None:
    for h in (dev / "hwmon").glob("hwmon*"):
        v = _read(h / name)
        if v.lstrip("-").isdigit():
            return float(v)
    return None


class SystemSampler:
    """Una lettura al secondo di tutto il sistema e dei processi del gioco."""

    def __init__(self):
        self.ok = True
        self.adapters = gpu_adapters()
        self.nvml = Nvml()
        self.cores = os.cpu_count() or 1
        self.tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        self._times: dict[int, tuple] = {}
        self._cpu_prev = _cpu_times()

    def close(self):
        self.ok = False

    def _proc_cpu(self, pids) -> float:
        now = time.monotonic()
        total = 0.0
        for pid in pids:
            try:
                f = _read(f"/proc/{pid}/stat").rsplit(")", 1)[1].split()
                cpu = (int(f[11]) + int(f[12])) / self.tick
            except (IndexError, ValueError):
                continue
            prev = self._times.get(pid)
            self._times[pid] = (now, cpu)
            if prev and now > prev[0]:
                total += (cpu - prev[1]) / (now - prev[0]) / self.cores * 100
        return max(0.0, min(100.0, total))

    def _proc_ram(self, pids) -> float:
        import linuxsys
        return sum(linuxsys.memory_mb(pid) for pid in pids) * 1024 * 1024

    def _gpu(self, s: dict) -> None:
        a = next((x for x in self.adapters if x["driver"] in ("amdgpu", "i915", "xe")), None)
        if a is None:
            return
        dev = Path(a["path"])
        s["gpu_luid"] = a["luid"]
        s["gpu_name"] = a["name"]
        busy = _read(dev / "gpu_busy_percent")
        if busy.isdigit():
            s["engines"] = {"3D": float(busy)}
            s["gpu"] = float(busy)
        if a["vram"]:
            s["vram_total"] = float(a["vram"])
            used = _read(dev / "mem_info_vram_used")
            if used.isdigit():
                s["vram_used"] = float(used)
        hw = {}
        t = _hwmon(dev, "temp1_input")
        if t is not None:
            hw["temp"] = t / 1000
        clk = _hwmon(dev, "freq1_input")
        if clk is not None:
            hw["clock_gpu"] = clk / 1e6
        pw = _hwmon(dev, "power1_average") or _hwmon(dev, "power1_input")
        if pw is not None:
            hw["power"] = pw / 1e6
        if hw:
            s["nvml"] = hw                          # stesse chiavi delle letture NVIDIA

    def sample(self, pids: set[int]) -> dict:
        """Lettura di adesso (valori in %, byte, °C, MHz, W)."""
        s: dict = {}
        now = _cpu_times()
        use = []
        for (b0, t0), (b1, t1) in zip(self._cpu_prev, now):
            use.append(100.0 * (b1 - b0) / (t1 - t0) if t1 > t0 else 0.0)
        self._cpu_prev = now
        if use:
            s["cpu"] = min(100.0, use[0])
            s["cpu_max_core"] = min(100.0, max(use[1:] or use))
        s["cpu_game"] = self._proc_cpu(pids)
        mem = {}
        for line in _read("/proc/meminfo").splitlines():
            k, _, v = line.partition(":")
            if v.strip().split()[:1] and v.strip().split()[0].isdigit():
                mem[k] = int(v.split()[0]) * 1024
        if mem.get("MemTotal"):
            used = mem["MemTotal"] - mem.get("MemAvailable", 0)
            s["ram_total"], s["ram_used"] = float(mem["MemTotal"]), float(used)
            s["ram"] = 100.0 * used / mem["MemTotal"]
        s["ram_game"] = self._proc_ram(pids)
        s.setdefault("engines", {})
        s["engines_game"] = {}
        s["gpu_game"] = 0.0
        s["vram_game"] = 0.0
        self._gpu(s)
        nv = self.nvml.sample()
        if nv:
            s["nvml"] = nv
            s["gpu"] = nv.get("sm", s.get("gpu", 0.0))
            s["engines"] = {"3D": s["gpu"]}
            for k in ("vram_total", "vram_used"):
                if k in nv:
                    s[k] = nv[k]
            if not s.get("gpu_name") and self.adapters:
                s["gpu_name"] = self.adapters[0]["name"]
        s.setdefault("gpu", 0.0)
        return s
