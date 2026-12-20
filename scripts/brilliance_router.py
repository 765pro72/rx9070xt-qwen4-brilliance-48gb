import collections
import ctypes
import hashlib
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ENGINE_VERSION = os.environ.get("BRILLIANCE_ENGINE_VERSION", "12.20").strip().lower()
if ENGINE_VERSION == "12.14":
    APP_DIR = r"E:\Brilliance\app"
    RADIANCE_EXE = os.path.join(APP_DIR, "bin", "radiance-patched.exe")
    RADIANCE_HOME_VAL = f"{APP_DIR}\\share\\radiance"
    SERVER_KERNELS_VAL = None
elif ENGINE_VERSION == "r2":
    APP_DIR = r"E:\Brilliance\app-r2"
    RADIANCE_EXE = os.path.join(APP_DIR, "bin", "radiance.exe")
    RADIANCE_HOME_VAL = f"{APP_DIR}\\share\\radiance-qwen4;{APP_DIR}\\share\\radiance"
    SERVER_KERNELS_VAL = "libr4d_qwen4,libr4d,libavx,libgeneric,libref,spechub"
else:
    APP_DIR = r"E:\Brilliance\app-1220"
    RADIANCE_EXE = os.path.join(APP_DIR, "bin", "radiance.exe")
    RADIANCE_HOME_VAL = f"{APP_DIR}\\share\\radiance-qwen4;{APP_DIR}\\share\\radiance"
    SERVER_KERNELS_VAL = "libr4d_qwen4,libr4d,libavx,libgeneric,libref,spechub"
INTERNAL_HOST = "127.0.0.1"
INTERNAL_PORT = 18339
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 18338
INTERNAL_MODEL_ID = "qwen4-35b-a3b"

PROFILES = {
    "qwen4-256k-fast": {
        "config": r"E:\Brilliance\radiance-256k.yaml",
        "log": r"E:\Brilliance\router_256k.log",
        "max_model_len": 327680,
    },
    "qwen4-chat": {
        "config": r"E:\Brilliance\radiance-chat-256k.yaml",
        "log": r"E:\Brilliance\router_chat_256k.log",
        "max_model_len": 327680,
    },
    "qwen4-512k-long": {
        "config": r"E:\Brilliance\radiance-512k.yaml",
        "log": r"E:\Brilliance\router_512k.log",
        "max_model_len": 524288,
    },
}
TIER_ORDER = ["qwen4-256k-fast", "qwen4-512k-long"]
PHYSICAL_MAX_LEN = {
    "qwen4-256k-fast": 327680,
    "qwen4-chat": 327680,
    "qwen4-512k-long": 524288,
}
VIRTUAL_THINK_TIERS = {
    "qwen4-auto": "auto",
    "qwen4-med": "med",
    "qwen4-high": "high",
    "qwen4-xhigh": "xhigh",
    "qwen4-voice": "voice",
}
PROFILE_ALIASES = {
    "qwen4-96k-fast": ("qwen4-256k-fast", 327680),
    "qwen4-64k-fast": ("qwen4-256k-fast", 327680),
    "qwen4-worker": ("qwen4-256k-fast", 327680),
    "qwen4-96k-vision": ("qwen4-256k-fast", 327680),
    "qwen4-chat-vision": ("qwen4-chat", 327680),
}
DEFAULT_PROFILE = "qwen4-256k-fast"
VISION_PROFILE = "qwen4-256k-fast"
CHAT_PROFILE = "qwen4-chat"
CHAT_VISION_PROFILE = "qwen4-chat"

IDLE_UNLOAD_SECONDS = int(os.environ.get("BRILLIANCE_IDLE_UNLOAD_S", "900"))
DEFAULT_PRESENCE_PENALTY = float(os.environ.get("BRILLIANCE_PRESENCE_PENALTY", "0.0"))
DEFAULT_TEMPERATURE = float(os.environ.get("BRILLIANCE_TEMPERATURE", "0.7"))
DEFAULT_TOP_P = float(os.environ.get("BRILLIANCE_TOP_P", "0.95"))
DEFAULT_TOP_K = int(os.environ.get("BRILLIANCE_TOP_K", "20"))
THERMAL_KICK_TEMPERATURE = float(os.environ.get("BRILLIANCE_THERMAL_KICK_TEMP", "0.85"))
THERMAL_KICK_PRESENCE_PENALTY = float(os.environ.get("BRILLIANCE_THERMAL_KICK_PRESENCE", "0.5"))
DEFAULT_REPETITION_PENALTY = float(os.environ.get("BRILLIANCE_REPETITION_PENALTY", "1.0"))
CPU_AFFINITY_MASK = int(os.environ.get("BRILLIANCE_CPU_AFFINITY", "0x555"), 0)
USE_HIGH_PRIORITY = os.environ.get("BRILLIANCE_HIGH_PRIORITY", "0").strip().lower() not in ("0", "false", "off")
FIXED_GPU_HEADROOM_MIB = int(os.environ.get("BRILLIANCE_GPU_HEADROOM_MIB", "0"))
GAME_YIELD_ENABLED_DEFAULT = os.environ.get("BRILLIANCE_GAME_YIELD", "1").strip().lower() not in ("0", "false", "off")
EXTRA_GAME_EXES = [x.strip().lower() for x in os.environ.get("BRILLIANCE_GAME_EXES", "").split(",") if x.strip()]
MT3_CONTROL_URL = os.environ.get("BRILLIANCE_MT3_URL", "http://127.0.0.1:18301/internal/mode")
_MT3_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _notify_mt3_mode(mode, reason="", wait_exit=False, timeout=8.0):
    try:
        payload = json.dumps({
            "mode": mode,
            "reason": reason,
            "wait_exit": bool(wait_exit),
            "wait_ready": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            MT3_CONTROL_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _MT3_NO_PROXY_OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None

_VOLATILE_GPU_SUBSTRS = (
    "chrome", "msedge", "firefox", "antigravity", "code", "electron",
    "awesun", "qq", "wechat", "weixin", "deskbox", "webview", "obs", "discord",
)
_GAME_DIR_MARKERS = (
    "\\steamapps\\common\\", "\\epic games\\", "\\rockstar games\\",
    "\\riot games\\", "\\battle.net\\", "\\xboxgames\\",
    "\\ubisoft game launcher\\games\\", "\\ea games\\", "\\gog galaxy\\games\\",
    "\\genshin impact\\", "\\wuthering waves\\", "\\honkai", "\\zenlesszonezero",
    "\\gta6",
)
_GAME_EXES = {"larp.exe"}
_GAME_IGNORE_EXES = {
    "steam.exe", "steamwebhelper.exe", "wallpaper32.exe", "wallpaper64.exe",
    "wallpaper_engine.exe", "crashpad_handler.exe", "unitycrashhandler64.exe",
    "unrealcefsubprocess.exe", "webhelper.exe", "vc_redist.x64.exe",
    "dxsetup.exe", "ueprereqsetup_x64.exe", "antigravity.exe", "chrome.exe",
}
_VRAM_CACHE_LOCK = threading.Lock()
_VRAM_CACHE = {"ts": 0.0, "data": None}


def _ps_run(ps_script, timeout=4.0):
    if os.name != "nt":
        return ""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def probe_gpu_vram(force=False):
    """Read dedicated GPU VRAM per process via Windows GPU Performance Counters (5s TTL)."""
    now = time.time()
    with _VRAM_CACHE_LOCK:
        if not force and _VRAM_CACHE["data"] is not None and (now - _VRAM_CACHE["ts"]) < 5.0:
            return _VRAM_CACHE["data"]
    ps = (
        "$c=(Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | "
        "Where-Object {$_.CookedValue -gt 0}; "
        "$by=@{}; foreach($s in $c){if($s.InstanceName -match 'pid_(\\d+)'){$p=[int]$matches[1];$by[$p]+=[double]$s.CookedValue}}; "
        "$rows=$by.GetEnumerator() | ForEach-Object { $pr=Get-Process -Id $_.Key -ErrorAction SilentlyContinue; "
        "$nm=if($pr){$pr.ProcessName}else{'unknown'}; "
        "if($nm -ne 'radiance-patched' -and $nm -ne 'radiance'){[PSCustomObject]@{pid=$_.Key;name=$nm;mib=[math]::Round($_.Value/1MB,1)}} } | "
        "Sort-Object mib -Descending; "
        "@($rows) | ConvertTo-Json -Compress"
    )
    raw = _ps_run(ps, timeout=4.0)
    procs = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                procs = [parsed]
            elif isinstance(parsed, list):
                procs = parsed
        except Exception:
            procs = []
    total_other = round(sum(float(p.get("mib", 0)) for p in procs), 1)
    volatile_mib = round(
        sum(
            float(p.get("mib", 0))
            for p in procs
            if any(sub in str(p.get("name", "")).lower() for sub in _VOLATILE_GPU_SUBSTRS)
        ),
        1,
    )
    data = {
        "total_other_mib": total_other,
        "volatile_mib": volatile_mib,
        "top_procs": procs[:8],
        "ts": now,
    }
    with _VRAM_CACHE_LOCK:
        _VRAM_CACHE["ts"] = now
        _VRAM_CACHE["data"] = data
    return data


def compute_dynamic_headroom(vram_snap, retry_bump_mib=0):
    """Choose optimal --gpu-headroom-mib from live desktop GPU load (or fixed override)."""
    if FIXED_GPU_HEADROOM_MIB > 0:
        return min(1536, FIXED_GPU_HEADROOM_MIB + retry_bump_mib)
    vol = float((vram_snap or {}).get("volatile_mib", 0.0))
    tot = float((vram_snap or {}).get("total_other_mib", 0.0))
    if vol < 100.0 and tot < 500.0:
        base = 512
    elif vol < 200.0 and tot < 1550.0:
        base = 640
    elif vol < 1200.0 and tot < 2400.0:
        base = 896
    else:
        base = 960
    return min(1536, base + retry_bump_mib)


def _match_game_process(name, exe_path):
    nl = (name or "").strip().lower()
    pl = (exe_path or "").strip().lower()
    if not nl or nl in _GAME_IGNORE_EXES or "wallpaper" in nl or "wallpaper_engine" in pl:
        return False
    if nl in EXTRA_GAME_EXES or nl in _GAME_EXES:
        return True
    if pl and any(m in pl for m in _GAME_DIR_MARKERS):
        return True
    return False


def detect_running_game():
    """Return (process_name, executable_path) if a PC game is running, else None."""
    ps = (
        "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
        "Where-Object { $_.ExecutablePath } | "
        "Select-Object Name,ExecutablePath | ConvertTo-Json -Compress"
    )
    raw = _ps_run(ps, timeout=4.0)
    if not raw:
        return None
    try:
        items = json.loads(raw)
        if isinstance(items, dict):
            items = [items]
        for it in items:
            nm = it.get("Name", "")
            ep = it.get("ExecutablePath", "")
            if _match_game_process(nm, ep):
                return (nm, ep)
    except Exception:
        pass
    return None


def _get_ram_info_mib():
    """Return (total_mib, avail_mib) physical RAM via Windows GlobalMemoryStatusEx."""
    if os.name != "nt":
        return 32768, 32768
    try:
        from ctypes import wintypes
        class _MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", wintypes.DWORD),
                ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("sullAvailExtendedVirtual", ctypes.c_uint64),
            ]
        ms = _MemoryStatusEx()
        ms.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            return int(ms.ullTotalPhys // (1024 * 1024)), int(ms.ullAvailPhys // (1024 * 1024))
    except Exception:
        pass
    return 32768, 32768


def _get_avail_ram_mib():
    """Return available physical RAM in MiB via Windows GlobalMemoryStatusEx."""
    return _get_ram_info_mib()[1]


def compute_dynamic_host_budget(profile_name, avail_ram_mib):
    """Compute (host_pool_mib, expert_ram_mib, weights_disk_tier, prefix_cache_mib) for available RAM."""
    src_path = PROFILES[profile_name]["config"]
    cfg_hp, cfg_er, cfg_wdt, cfg_pc = 13312, 0, False, 0
    try:
        with open(src_path, "r", encoding="utf-8") as f:
            txt = f.read()
        m_hp = re.search(r"^\s*host-pool-mib:\s*(\d+)", txt, flags=re.MULTILINE)
        m_er = re.search(r"^\s*expert-ram-mib:\s*(\d+)", txt, flags=re.MULTILINE)
        m_wdt = re.search(r"^\s*weights-disk-tier:\s*(true|false)", txt, flags=re.MULTILINE | re.IGNORECASE)
        m_pc = re.search(r"^\s*prefix-cache-mib:\s*(\d+)", txt, flags=re.MULTILINE)
        if m_hp:
            cfg_hp = int(m_hp.group(1))
        if m_er:
            cfg_er = int(m_er.group(1))
        if m_wdt:
            cfg_wdt = m_wdt.group(1).lower() == "true"
        if m_pc:
            cfg_pc = int(m_pc.group(1))
    except Exception:
        pass
    total_ram_mib, _ = _get_ram_info_mib()
    if (
        PHYSICAL_MAX_LEN.get(profile_name, 0) <= 98304
        and total_ram_mib < 40960
        and avail_ram_mib < 24576
    ):
        if avail_ram_mib >= 18432:
            return min(cfg_hp, 9216), 0, True, 0
        safe_hp = max(1024, ((int(avail_ram_mib) - 8192) // 256) * 256)
        return min(cfg_hp, safe_hp), 0, True, 0
    if total_ram_mib >= 40960:
        if avail_ram_mib >= cfg_hp + cfg_pc + 8192:
            return cfg_hp, 0, False, cfg_pc
        if avail_ram_mib >= cfg_hp + 8192:
            return cfg_hp, 0, False, 0
        hp = min(cfg_hp, max(5120, ((int(avail_ram_mib) - 8192) // 256) * 256))
        er = min(4096, max(0, ((int(avail_ram_mib) - 6144 - hp) // 256) * 256))
        return hp, er, True, 0
    if avail_ram_mib >= cfg_hp + cfg_er + 5120:
        return cfg_hp, cfg_er, cfg_wdt, 0
    budget_mib = max(4096, int(avail_ram_mib) - 5120)
    hp = min(cfg_hp, max(5120, ((budget_mib - 256) // 256) * 256))
    er = min(cfg_er, max(0, ((budget_mib - hp) // 256) * 256))
    return hp, er, True, 0


def _build_runtime_yaml(profile_name, headroom_mib, host_pool_mib=None, expert_ram_mib=None, weights_disk_tier=None, prefix_cache_mib=None):
    src_path = PROFILES[profile_name]["config"]
    with open(src_path, "r", encoding="utf-8") as f:
        txt = f.read()
    new_txt, n = re.subn(
        r"(^\s*gpu-headroom-mib:\s*)\d+",
        rf"\g<1>{int(headroom_mib)}",
        txt,
        count=1,
        flags=re.MULTILINE,
    )
    if n == 0:
        new_txt = txt
    if host_pool_mib is not None:
        new_txt = re.sub(
            r"(^\s*host-pool-mib:\s*)\d+",
            rf"\g<1>{int(host_pool_mib)}",
            new_txt,
            count=1,
            flags=re.MULTILINE,
        )
    if weights_disk_tier is not None:
        wdt_str = "true" if weights_disk_tier else "false"
        new_txt = re.sub(
            r"(^\s*weights-disk-tier:\s*)(true|false)",
            rf"\g<1>{wdt_str}",
            new_txt,
            count=1,
            flags=re.MULTILINE | re.IGNORECASE,
        )
    if expert_ram_mib is not None:
        new_txt = re.sub(
            r"(^\s*expert-ram-mib:\s*)\d+",
            rf"\g<1>{int(expert_ram_mib)}",
            new_txt,
            count=1,
            flags=re.MULTILINE,
        )
    if prefix_cache_mib is not None:
        new_txt = re.sub(
            r"(^\s*prefix-cache-mib:\s*)\d+",
            rf"\g<1>{int(prefix_cache_mib)}",
            new_txt,
            count=1,
            flags=re.MULTILINE,
        )
        if int(prefix_cache_mib) == 0:
            new_txt = re.sub(r"^\s*prefix-cache-save:.*\r?\n?", "", new_txt, flags=re.MULTILINE)
    out_path = os.path.join(r"E:\Brilliance", f".runtime_{profile_name}.yaml")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(new_txt)
    return out_path


def _parse_backend_log_stats(log_path, ready_s=0.0):
    stats = {"ready_s": round(ready_s, 1)}
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except Exception:
        return stats
    m_exp = re.search(
        r"routed experts:\s+VRAM\s+([\d.]+\s+\w+)\s+\((\d+)\),\s+pinned pool\s+([\d.]+\s+\w+)\s+\((\d+)\),\s+RAM store\s+([\d.]+\s+\w+)\s+\((\d+)",
        txt,
    )
    if m_exp:
        stats.update({
            "vram_gib": m_exp.group(1),
            "vram_exp": int(m_exp.group(2)),
            "pinned_gib": m_exp.group(3),
            "pinned_exp": int(m_exp.group(4)),
            "ram_store_mib": m_exp.group(5),
            "ram_store_exp": int(m_exp.group(6)),
        })
    m_tune = re.search(r"tune cache \(card \d+\):\s+(\d+)\s+row", txt)
    if m_tune:
        stats["tune_rows"] = int(m_tune.group(1))
    m_patch = re.search(r"--mm-max-patches\s+(\d+)", txt)
    if m_patch:
        stats["mm_max_patches"] = int(m_patch.group(1))
    m_mod = re.search(r"--model\s+(\S+)", txt)
    if m_mod:
        stats["model_file"] = os.path.basename(m_mod.group(1))
    return stats


class _WindowsKillOnCloseJob:
    """Windows Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE so closing CMD [X] kills backend."""

    def __init__(self):
        self.handle = None
        if os.name != "nt":
            return
        from ctypes import wintypes

        class LARGE_INTEGER(ctypes.Union):
            _fields_ = [("QuadPart", ctypes.c_longlong)]

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", LARGE_INTEGER),
                ("PerJobUserTimeLimit", LARGE_INTEGER),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._k32 = k32

        hjob = k32.CreateJobObjectW(None, None)
        if not hjob:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(hjob, 9, ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            err = ctypes.get_last_error()
            k32.CloseHandle(hjob)
            raise OSError(err, "SetInformationJobObject failed")
        self.handle = hjob

    def assign(self, proc):
        if not self.handle or proc is None:
            return
        ok = self._k32.AssignProcessToJobObject(self.handle, ctypes.c_void_p(int(proc._handle)))
        if not ok:
            err = ctypes.get_last_error()
            print(f"[router] Warning: AssignProcessToJobObject failed (err={err})", flush=True)


def _apply_windows_affinity_priority(proc):
    """Pin backend to P-Cores and HIGH_PRIORITY_CLASS to prevent Win11 E-Core scheduling jitter."""
    if os.name != "nt" or proc is None:
        return
    try:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetProcessAffinityMask.restype = wintypes.BOOL
        k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
        k32.SetPriorityClass.restype = wintypes.BOOL
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = ctypes.c_void_p(int(proc._handle))
        if CPU_AFFINITY_MASK > 0:
            ok_aff = k32.SetProcessAffinityMask(handle, ctypes.c_size_t(CPU_AFFINITY_MASK))
            if not ok_aff:
                print(f"[router] Warning: SetProcessAffinityMask(0x{CPU_AFFINITY_MASK:x}) failed (err={ctypes.get_last_error()})", flush=True)
        if USE_HIGH_PRIORITY:
            ok_pri = k32.SetPriorityClass(handle, 0x00000080)  # HIGH_PRIORITY_CLASS
            if not ok_pri:
                print(f"[router] Warning: SetPriorityClass(HIGH) failed (err={ctypes.get_last_error()})", flush=True)
        print(f"[router] Applied Windows P-Core affinity=0x{CPU_AFFINITY_MASK:x} high_priority={USE_HIGH_PRIORITY}", flush=True)
    except Exception as e:
        print(f"[router] Warning: affinity/priority setup skipped: {e}", flush=True)


def _count_text_tokens(text):
    if not text:
        return 0
    if text.startswith("data:image/"):
        return 2048
    n_non_ascii = sum(1 for ch in text if ord(ch) > 127)
    n_ascii = len(text) - n_non_ascii
    return int(n_non_ascii * 1.3 + n_ascii * 0.34)


def _walk_value_tokens(val):
    if isinstance(val, str):
        return _count_text_tokens(val)
    if isinstance(val, dict):
        if val.get("type") == "image_url" or "image_url" in val:
            return 2048
        total = 0
        for k, v in val.items():
            if k == "url" and isinstance(v, str) and v.startswith("data:image/"):
                total += 2048
            else:
                total += _walk_value_tokens(v)
        return total
    if isinstance(val, list):
        return sum(_walk_value_tokens(x) for x in val)
    if val is None:
        return 0
    return _count_text_tokens(str(val))


def _value_has_image(val):
    if isinstance(val, str):
        return val.startswith("data:image/")
    if isinstance(val, dict):
        if val.get("type") in ("image_url", "input_image", "image") or "image_url" in val:
            return True
        return any(_value_has_image(v) for v in val.values())
    if isinstance(val, list):
        return any(_value_has_image(x) for x in val)
    return False


def request_has_image(obj):
    if not isinstance(obj, dict):
        return False
    msgs = obj.get("messages")
    if isinstance(msgs, list):
        return any(_value_has_image(m) for m in msgs)
    return False


def estimate_request_tokens(obj):
    """Conservative token estimator that skips base64 image payloads (counting 2048 tok/image)."""
    if not isinstance(obj, dict):
        return 0
    total = 0
    msgs = obj.get("messages")
    if isinstance(msgs, list):
        for m in msgs:
            total += 8 + _walk_value_tokens(m)
    tools = obj.get("tools")
    if isinstance(tools, list):
        total += _walk_value_tokens(tools)
    return total


_ERR_RE = re.compile(
    r"(traceback|exception|error:|syntaxerror|typeerror|nameerror|valueerror|"
    r"filenotfounderror|modulenotfounderror|importerror|attributeerror|keyerror|"
    r"indexerror|errno\s+\d+|exit\s*code\s*[1-9]\d*|returned non-zero|command failed|"
    r"failed:|fatal:|panic:|fs_not_found|permission denied)",
    re.IGNORECASE,
)


def _extract_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return ""


def detect_error_fingerprint(text):
    """Return a normalized error fingerprint if text looks like a tool/command failure, else ''."""
    if not text:
        return ""
    stripped = text.lstrip()
    if stripped.startswith("Showing lines "):
        return ""
    scan_text = text if len(text) <= 8000 else (text[:1500] + "\n" + text[-2500:])
    if not _ERR_RE.search(scan_text):
        return ""
    # Pick up to 3 most informative error-bearing lines
    lines = [ln.strip() for ln in scan_text.splitlines() if ln.strip()]
    picked = []
    for ln in reversed(lines):
        if _ERR_RE.search(ln) or len(picked) < 2:
            norm = re.sub(r"0x[0-9a-fA-F]+", "0xX", ln.lower())
            norm = re.sub(r"\b\d+\b", "N", norm)
            norm = re.sub(r"\s+", " ", norm)[:120]
            picked.append(norm)
            if len(picked) >= 3:
                break
    if not picked:
        return ""
    return hashlib.sha1("|".join(picked).encode("utf-8")).hexdigest()[:12]


def count_consecutive_tool_errors(msgs):
    """Count consecutive trailing tool responses with the exact same normalized error fingerprint."""
    if not isinstance(msgs, list):
        return 0, ""
    tool_texts = []
    for m in reversed(msgs):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "tool":
            tool_texts.append(_extract_text(m.get("content")))
        elif role == "user":
            # Stop at the user turn boundary if no tool results after it, or after collecting trailing tool loop
            if tool_texts:
                break
            return 0, ""
    if not tool_texts:
        return 0, ""
    first_fp = detect_error_fingerprint(tool_texts[0])
    if not first_fp:
        return 0, ""
    streak = 1
    for txt in tool_texts[1:]:
        fp = detect_error_fingerprint(txt)
        if fp == first_fp:
            streak += 1
        else:
            break
    return streak, first_fp


def compute_prefix_hashes(obj):
    msgs = obj.get("messages") if isinstance(obj, dict) else None
    sys_msg = msgs[0] if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict) and msgs[0].get("role") == "system" else None
    tools = obj.get("tools") if isinstance(obj, dict) else None
    raw = json.dumps({"s": sys_msg, "t": tools}, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:10]


class BackendManager:
    def __init__(self):
        self.cond = threading.Condition()
        self.active_profile = None
        self.last_profile = DEFAULT_PROFILE
        self.proc = None
        self.log_fp = None
        self.in_flight = 0
        self.switching = False
        self.unhealthy = False
        self.auto_low_streak = 0
        self.vision_idle_streak = 0
        self.last_prefix_hash = None
        self.last_activity = time.monotonic()
        self.game_yield_enabled = GAME_YIELD_ENABLED_DEFAULT
        self.last_yield_reason = ""
        self.last_error = ""
        self.active_headroom_mib = None
        self.active_stats = {}
        self.events = collections.deque(maxlen=40)
        self.job = _WindowsKillOnCloseJob()
        t = threading.Thread(target=self._idle_watchdog, daemon=True)
        t.start()

    def add_event(self, kind, msg):
        ts = time.strftime("%H:%M:%S")
        self.events.appendleft({"ts": ts, "kind": kind, "msg": msg})

    def _idle_watchdog(self):
        tick = 0
        while True:
            time.sleep(5)
            tick += 1
            if IDLE_UNLOAD_SECONDS > 0:
                with self.cond:
                    if (
                        self.proc is not None
                        and not self.switching
                        and self.in_flight == 0
                        and (time.monotonic() - self.last_activity) >= IDLE_UNLOAD_SECONDS
                    ):
                        prof = self.active_profile
                        msg = f"Idle for {IDLE_UNLOAD_SECONDS}s — unloading {prof} to free 100% VRAM & RAM"
                        print(f"[router] {msg}", flush=True)
                        self.add_event("idle_unload", msg)
                        self.last_yield_reason = "idle_ttl"
                        self.stop_locked()
                        self.add_event("mt3_reclaim", "Notified Hy-MT3 to reclaim RX 9070 XT")
                        threading.Thread(
                            target=_notify_mt3_mode,
                            args=("gpu", "qwen4_unloaded", False, 5.0),
                            daemon=True,
                        ).start()
                        continue

            if tick % 2 == 0 and self.game_yield_enabled:
                with self.cond:
                    can_check = self.proc is not None and not self.switching and self.in_flight == 0
                if can_check:
                    game = detect_running_game()
                    if game:
                        with self.cond:
                            if self.game_yield_enabled and self.proc is not None and not self.switching and self.in_flight == 0:
                                prof = self.active_profile
                                msg = f"Game detected ({game[0]}) — yielding {prof} to free 100% RX 9070 XT VRAM"
                                print(f"[router] {msg}", flush=True)
                                self.add_event("game_yield", msg)
                                self.last_yield_reason = f"game:{game[0]}"
                                self.stop_locked()
                                threading.Thread(
                                    target=_notify_mt3_mode,
                                    args=("cpu", f"game:{game[0]}", False, 5.0),
                                    daemon=True,
                                ).start()
                elif (
                    self.proc is None
                    and not self.switching
                    and str(self.last_yield_reason).startswith("game:")
                ):
                    game = detect_running_game()
                    if game is None:
                        with self.cond:
                            if (
                                self.proc is None
                                and not self.switching
                                and str(self.last_yield_reason).startswith("game:")
                            ):
                                self.last_yield_reason = ""
                                em = "Game exited — GPU free, notifying Hy-MT3 to reclaim RX 9070 XT"
                                print(f"[router] {em}", flush=True)
                                self.add_event("game_exit", em)
                                threading.Thread(
                                    target=_notify_mt3_mode,
                                    args=("gpu", "game_exited", False, 5.0),
                                    daemon=True,
                                ).start()

    def _is_healthy(self):
        if self.unhealthy or self.proc is None or self.proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"http://{INTERNAL_HOST}:{INTERNAL_PORT}/v1/models", timeout=2) as r:
                return r.status == 200
        except Exception:
            return False

    def mark_unhealthy(self):
        with self.cond:
            self.unhealthy = True

    def stop_locked(self):
        if self.proc is not None:
            print(f"[router] Stopping {self.active_profile} (pid={self.proc.pid})...", flush=True)
            stopped = False
            if os.name == "nt":
                try:
                    subprocess.run(
                        [RADIANCE_EXE, "--send-ctrl-break", str(self.proc.pid)],
                        capture_output=True,
                        timeout=5,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    self.proc.wait(timeout=15)
                    stopped = True
                except Exception as e:
                    print(f"[router] Graceful Ctrl-Break failed ({e}), falling back to terminate", flush=True)
            if not stopped:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=8)
                except Exception:
                    try:
                        self.proc.kill()
                        self.proc.wait(timeout=5)
                    except Exception:
                        pass
            self.proc = None
        if self.log_fp is not None:
            try:
                self.log_fp.close()
            except Exception:
                pass
            self.log_fp = None
        self.active_profile = None
        self.active_headroom_mib = None
        self.active_stats = {}
        self.unhealthy = False
        if os.name == "nt":
            exe_name = os.path.basename(RADIANCE_EXE)
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                try:
                    tl = subprocess.run(
                        ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    if exe_name.lower() not in (tl.stdout or "").lower():
                        break
                except Exception:
                    break
                time.sleep(0.25)
        time.sleep(2.0)

    def choose_profile(self, requested_model, est_tokens, allow_auto_scale, has_image=False):
        if requested_model == CHAT_PROFILE:
            with self.cond:
                self.vision_idle_streak = 0
                return CHAT_PROFILE
        if not allow_auto_scale:
            return requested_model if requested_model in PROFILES else DEFAULT_PROFILE
        with self.cond:
            cur = self.active_profile if self.active_profile in TIER_ORDER else DEFAULT_PROFILE
            if est_tokens > PHYSICAL_MAX_LEN[cur] * 0.90:
                target = TIER_ORDER[-1]
                for tier in TIER_ORDER:
                    if est_tokens <= PHYSICAL_MAX_LEN[tier] * 0.90:
                        target = tier
                        break
                self.auto_low_streak = 0
                self.vision_idle_streak = 0
                if target != cur:
                    msg = f"Auto-expand: est_tokens={est_tokens} exceeds {cur} (90% of {PHYSICAL_MAX_LEN[cur]}) -> {target}"
                    print(f"[router] {msg}", flush=True)
                    self.add_event("auto_expand", msg)
                return target
            elif cur != DEFAULT_PROFILE and TIER_ORDER.index(cur) > TIER_ORDER.index(DEFAULT_PROFILE):
                if est_tokens < PHYSICAL_MAX_LEN[DEFAULT_PROFILE] * 0.72:
                    self.auto_low_streak += 1
                    if self.auto_low_streak >= 2:
                        self.auto_low_streak = 0
                        target = DEFAULT_PROFILE
                        msg = f"Auto-shrink: est_tokens={est_tokens} stayed <72% for 2 turns -> {DEFAULT_PROFILE}"
                        print(f"[router] {msg}", flush=True)
                        self.add_event("auto_shrink", msg)
                    else:
                        self.vision_idle_streak = 0
                        return cur
                else:
                    self.auto_low_streak = 0
                    self.vision_idle_streak = 0
                    return cur
            else:
                self.auto_low_streak = 0
                target = DEFAULT_PROFILE
            self.vision_idle_streak = 0
            return target

    def acquire_profile(self, profile_name, force_restart=False):
        if profile_name not in PROFILES:
            profile_name = DEFAULT_PROFILE
        with self.cond:
            while self.switching:
                self.cond.wait()
            if not force_restart and self.active_profile == profile_name and self._is_healthy():
                self.in_flight += 1
                self.last_activity = time.monotonic()
                return profile_name
            self.switching = True
            while self.in_flight > 0:
                self.cond.wait()
            try:
                meta = PROFILES[profile_name]
                env = os.environ.copy()
                env["PATH"] = f"{APP_DIR}\\bin;{APP_DIR}\\runtime;" + env.get("PATH", "")
                env["RADIANCE_HOME"] = RADIANCE_HOME_VAL
                if SERVER_KERNELS_VAL:
                    env["BRILLIANCE_SERVER_KERNELS"] = SERVER_KERNELS_VAL
                env["BRILLIANCE_HOST_MISC_MIB"] = "1536"
                env["BRILLIANCE_HOST_FLOOR_MIB"] = "2048"
                env["BRILLIANCE_COPY_KERNELS"] = "1"
                env["BRILLIANCE_PRIORITY"] = "above"
                env["BRILLIANCE_EVENT_SPIN"] = "1"

                vram_snap = None
                headroom_mib = None
                avail_ram_mib = None
                hp_mib, er_mib, wdt, pc_mib = None, None, None, None
                self.last_error = ""

                for startup_try in range(2):
                    # Always stop previous Qwen4 backend FIRST so pinned RAM & VRAM are 100% freed before probing!
                    self.stop_locked()
                    mt3_res = _notify_mt3_mode("cpu", reason=f"qwen4_start:{profile_name}", wait_exit=True, timeout=10.0)
                    if mt3_res and mt3_res.get("yielded_from_gpu"):
                        ym = "Hy-MT3 yielded RX 9070 XT -> 8 E-core CPU (0 MiB VRAM)"
                        print(f"[router] {ym}", flush=True)
                        self.add_event("mt3_yield", ym)
                        time.sleep(0.5)
                    if vram_snap is None:
                        avail_ram_mib = _get_avail_ram_mib()
                        hp_mib, er_mib, wdt, pc_mib = compute_dynamic_host_budget(profile_name, avail_ram_mib)
                        vram_snap = probe_gpu_vram(force=True)
                        headroom_mib = compute_dynamic_headroom(vram_snap)
                    runtime_cfg = _build_runtime_yaml(
                        profile_name,
                        headroom_mib,
                        host_pool_mib=hp_mib,
                        expert_ram_mib=er_mib,
                        weights_disk_tier=wdt,
                        prefix_cache_mib=pc_mib,
                    )
                    msg = (
                        f"Starting {profile_name} (dynamic headroom={headroom_mib} MiB, "
                        f"host_pool={hp_mib} MiB, expert_ram={er_mib} MiB, disk_tier={wdt}, "
                        f"prefix_cache={pc_mib} MiB, avail_ram={avail_ram_mib} MiB, "
                        f"other={vram_snap.get('total_other_mib', 0)} MiB, "
                        f"volatile={vram_snap.get('volatile_mib', 0)} MiB)..."
                    )
                    print(f"[router] {msg}", flush=True)
                    self.add_event("startup", msg)
                    t0 = time.perf_counter()
                    self.log_fp = open(meta["log"], "w", encoding="utf-8", errors="replace")
                    self.proc = subprocess.Popen(
                        [RADIANCE_EXE, "--config", runtime_cfg],
                        env=env,
                        stdout=self.log_fp,
                        stderr=subprocess.STDOUT,
                        creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0,
                    )
                    self.job.assign(self.proc)
                    _apply_windows_affinity_priority(self.proc)
                    self.active_profile = profile_name
                    self.last_profile = profile_name
                    self.active_headroom_mib = headroom_mib
                    self.last_yield_reason = ""
                    self.unhealthy = False
                    deadline = time.time() + 180
                    early_rc = None
                    while time.time() < deadline:
                        if self.proc.poll() is not None:
                            early_rc = self.proc.returncode
                            break
                        if self._is_healthy():
                            ready_s = time.perf_counter() - t0
                            self.active_stats = _parse_backend_log_stats(meta["log"], ready_s=ready_s)
                            ready_msg = (
                                f"{profile_name} READY in {ready_s:.1f}s "
                                f"(VRAM={self.active_stats.get('vram_exp', '?')}, "
                                f"RAM={self.active_stats.get('ram_store_mib', '?')}, "
                                f"headroom={headroom_mib} MiB)"
                            )
                            print(f"[router] {ready_msg}", flush=True)
                            self.add_event("ready", ready_msg)
                            self.in_flight += 1
                            self.last_activity = time.monotonic()
                            return profile_name
                        time.sleep(0.5)

                    if early_rc is not None and startup_try == 0:
                        try:
                            self.log_fp.flush()
                            with open(meta["log"], "r", encoding="utf-8", errors="replace") as rf:
                                ltxt = rf.read()
                        except Exception:
                            ltxt = ""
                        if any(
                            k in ltxt
                            for k in (
                                "host admission",
                                "host-floor",
                                "lower --expert-ram-mib",
                                "refused before the pools",
                                "the host cannot pin it",
                            )
                        ):
                            er_mib = 0
                            wdt = True
                            pc_mib = 0
                            m_avail = re.search(
                                r"([\d.]+)\s*GiB of memory is available,\s*([\d.]+)\s*GiB more is still to be allocated[^\n]*?with\s*([\d.]+)\s*GiB to spare",
                                ltxt,
                                re.I,
                            )
                            m_pin = re.search(r"room for pins:\s*([\d.]+)\s*GiB", ltxt, re.I)
                            if m_avail:
                                avail_g, still_g, spare_g = float(m_avail.group(1)), float(m_avail.group(2)), float(m_avail.group(3))
                                excess_mib = int(max(0.5, (still_g - (avail_g - spare_g) + 0.4)) * 1024)
                                hp_mib = max(1024, ((hp_mib - excess_mib) // 256) * 256)
                            elif m_pin:
                                cap_mib = int(float(m_pin.group(1)) * 1024) - 768
                                hp_mib = max(1024, min(hp_mib - 1536, (cap_mib // 256) * 256))
                            else:
                                hp_mib = max(1024, hp_mib - 1536)
                            retry_msg = (
                                f"Host RAM admission tight — auto-retrying with host_pool={hp_mib} MiB, "
                                f"expert_ram={er_mib} MiB"
                            )
                            print(f"[router] {retry_msg}", flush=True)
                            self.add_event("retry_ram_oom", retry_msg)
                            continue
                        if "other processes took" in ltxt or "out of memory" in ltxt:
                            m_sug = re.search(r"set --gpu-headroom-mib to at least (\d+)", ltxt, re.I)
                            suggested = int(m_sug.group(1)) if m_sug else 0
                            next_hr = min(1280, max(headroom_mib + 256, suggested + 64))
                            if next_hr > headroom_mib:
                                retry_msg = f"Startup VRAM spike detected — auto-retrying with headroom={next_hr} MiB"
                                print(f"[router] {retry_msg}", flush=True)
                                self.add_event("retry_oom", retry_msg)
                                headroom_mib = next_hr
                                continue
                    self.stop_locked()
                    if early_rc is not None:
                        err_msg = f"Brilliance {profile_name} exited early with code {early_rc}; check {meta['log']}"
                        self.last_error = err_msg
                        raise RuntimeError(err_msg)
                    err_msg = f"Timed out waiting for {profile_name} to become ready"
                    self.last_error = err_msg
                    raise RuntimeError(err_msg)
            finally:
                self.switching = False
                self.cond.notify_all()

    def release_profile(self):
        with self.cond:
            self.in_flight = max(0, self.in_flight - 1)
            self.last_activity = time.monotonic()
            if self.in_flight == 0:
                self.cond.notify_all()

    def preload(self, profile_name):
        self.acquire_profile(profile_name)
        self.release_profile()


MANAGER = BackendManager()

DASHBOARD_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Brilliance 桌面 AI 控制面 (RX 9070 XT)</title>
<style>
  :root{--bg:#0d1117;--card:#161b22;--bd:#30363d;--fg:#e6edf3;--mut:#8b949e;--acc:#58a6ff;--ok:#3fb950;--warn:#d29922;--bad:#f85149;}
  *{box-sizing:border-box}
  body{margin:0;padding:20px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:var(--bg);color:var(--fg);font-size:14px}
  .wrap{max-width:1100px;margin:0 auto;display:grid;gap:14px}
  .top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:14px 18px}
  .title{font-size:18px;font-weight:700}
  .sub{color:var(--mut);font-size:12px;margin-top:3px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
  .card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:14px 16px}
  .card h3{margin:0 0 10px;font-size:14px;color:var(--mut);font-weight:600;text-transform:uppercase;letter-spacing:.4px}
  .kv{display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px dashed #21262d}
  .kv:last-child{border-bottom:none}
  .badge{display:inline-block;padding:2px 8px;border-radius:99px;font-size:12px;font-weight:600}
  .b-ok{background:rgba(63,185,80,.15);color:var(--ok)}
  .b-warn{background:rgba(210,153,34,.15);color:var(--warn)}
  .b-bad{background:rgba(248,81,73,.15);color:var(--bad)}
  .bar{height:14px;background:#21262d;border-radius:7px;overflow:hidden;display:flex;margin:10px 0 6px}
  .seg-vram{background:#3fb950}.seg-pin{background:#58a6ff}.seg-ram{background:#d29922}
  .btns{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
  button{cursor:pointer;border:1px solid var(--bd);background:#21262d;color:var(--fg);padding:7px 12px;border-radius:7px;font-size:13px;font-weight:500}
  button:hover{border-color:var(--acc);background:#292e36}
  button.danger{border-color:#6e2b29;color:#ffa198}
  button.danger:hover{border-color:var(--bad);background:#3b1a19}
  button.primary{border-color:#1f6feb;color:#79c0ff}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{text-align:left;padding:5px 6px;border-bottom:1px solid #21262d}
  th{color:var(--mut);font-weight:500}
  .logs{max-height:240px;overflow:auto;font-family:Consolas,monospace;font-size:12px;line-height:1.5}
  .log-row{padding:3px 0;border-bottom:1px solid #1c2128}
  .ts{color:var(--mut);margin-right:6px}
  a{color:var(--acc);text-decoration:none}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <div class="title">Brilliance Win11 控制面 <span id="st-badge" class="badge b-warn">连接中...</span></div>
      <div class="sub">API: <code>http://127.0.0.1:18338/v1</code> · 模型: <code id="mod-name">-</code> · <a href="/">← 返回原版中文监控面板</a></div>
    </div>
    <div class="btns">
      <button class="danger" onclick="doUnload()">🎮 一键卸载（释放 100% 显存）</button>
      <button id="gy-btn" onclick="toggleGameYield()">游戏自动让位: ...</button>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h3>当前后端状态</h3>
      <div class="kv"><span>当前档位</span><b id="prof">-</b></div>
      <div class="kv"><span>动态显存预留</span><b id="hr">-</b></div>
      <div class="kv"><span>空闲自动卸载</span><b id="idle">-</b></div>
      <div class="kv"><span>上次让位原因</span><span id="yre">-</span></div>
      <div class="kv"><span>算子 Tune / 视觉</span><span id="meta">-</span></div>
      <div class="btns">
        <button class="primary" onclick="doSwitch('qwen4-256k-fast')">⚡ 256K 干活/代码 (默认·含视觉)</button>
        <button onclick="doSwitch('qwen4-chat')">🎨 256K 深度创作/画图 (Chat·含视觉)</button>
        <button onclick="doSwitch('qwen4-512k-long')">🐋 512K 超长纯显存</button>
      </div>
    </div>

    <div class="card">
      <h3>专家驻留分布 (10,230 Experts)</h3>
      <div class="bar">
        <div id="b-vram" class="seg-vram" style="width:0%"></div>
        <div id="b-pin" class="seg-pin" style="width:0%"></div>
        <div id="b-ram" class="seg-ram" style="width:0%"></div>
      </div>
      <div class="kv"><span>🟢 VRAM 显存驻留</span><b id="s-vram">-</b></div>
      <div class="kv"><span>🔵 Pinned 锁页内存</span><b id="s-pin">-</b></div>
      <div class="kv"><span>🟡 RAM Store 溢出</span><b id="s-ram">-</b></div>
      <div class="kv"><span>桌面总占用 / 易波动进程</span><b id="s-other">-</b></div>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <h3>RX 9070 XT 显存占用 Top 6 <button style="float:right;padding:2px 8px;font-size:11px" onclick="refresh(true)">刷新</button></h3>
      <table><thead><tr><th>进程</th><th>PID</th><th>专用显存</th><th>属性</th></tr></thead><tbody id="gpu-tbl"></tbody></table>
    </div>
    <div class="card">
      <h3>路由器实时事件</h3>
      <div id="ev-box" class="logs"></div>
    </div>
  </div>
</div>

<script>
const VOL = ['chrome','msedge','firefox','antigravity','code','electron','awesun','qq','wechat','weixin','deskbox','webview','obs','discord'];
let curGy = true;
async function refresh(fresh=false){
  try{
    const r = await fetch('/api/status' + (fresh ? '?fresh=1' : ''));
    const d = await r.json();
    const b = document.getElementById('st-badge');
    if(d.switching){ b.className='badge b-warn'; b.textContent='切换/加载中'; }
    else if(d.active){ b.className='badge b-ok'; b.textContent='运行中'; }
    else { b.className='badge b-bad'; b.textContent='已卸载（0 显存占用）'; }

    document.getElementById('prof').textContent = d.active || '无（按需自动拉起）';
    document.getElementById('mod-name').textContent = (d.active_stats && d.active_stats.model_file) || 'Unbound v1.4';
    document.getElementById('hr').textContent = d.active_headroom_mib ? (d.active_headroom_mib + ' MiB (自动)') : '-';
    document.getElementById('idle').textContent = d.active ? (d.idle_remaining_s + 's / ' + d.idle_unload_s + 's') : '已释放';
    document.getElementById('yre').textContent = d.last_yield_reason || '无';
    const st = d.active_stats || {};
    document.getElementById('meta').textContent = (st.tune_rows ?? '-') + ' 行 tune · mm-max-patches=' + (st.mm_max_patches ?? '-');

    curGy = !!d.game_yield_enabled;
    const gyb = document.getElementById('gy-btn');
    gyb.textContent = '游戏自动让位: ' + (curGy ? '开启 ✅' : '关闭 ⏸️');

    const ve = st.vram_exp || 0, pe = st.pinned_exp || 0, re = st.ram_store_exp || 0;
    const tot = Math.max(1, ve + pe + re);
    document.getElementById('b-vram').style.width = (ve * 100 / tot).toFixed(1) + '%';
    document.getElementById('b-pin').style.width = (pe * 100 / tot).toFixed(1) + '%';
    document.getElementById('b-ram').style.width = (re * 100 / tot).toFixed(1) + '%';
    document.getElementById('s-vram').textContent = st.vram_gib ? `${st.vram_gib} (${ve})` : '-';
    document.getElementById('s-pin').textContent = st.pinned_gib ? `${st.pinned_gib} (${pe})` : '-';
    document.getElementById('s-ram').textContent = st.ram_store_mib ? `${st.ram_store_mib} (${re})` : '-';

    const vp = d.vram_probe || {};
    document.getElementById('s-other').textContent = `${vp.total_other_mib ?? '-'} MiB / ${vp.volatile_mib ?? '-'} MiB`;
    const tb = document.getElementById('gpu-tbl');
    tb.innerHTML = (vp.top_procs || []).slice(0, 6).map(p => {
      const isVol = VOL.some(k => String(p.name||'').toLowerCase().includes(k));
      return `<tr><td>${p.name}</td><td>${p.pid}</td><td><b>${p.mib} MiB</b></td><td>${isVol?'<span class="badge b-warn">易波动</span>':'常驻'}</td></tr>`;
    }).join('');

    const eb = document.getElementById('ev-box');
    eb.innerHTML = (d.events || []).map(e => `<div class="log-row"><span class="ts">${e.ts}</span><b>[${e.kind}]</b> ${e.msg}</div>`).join('');
  }catch(e){}
}
async function doUnload(){
  const r = await fetch('/api/unload', {method:'POST'});
  const d = await r.json();
  if(!d.ok) alert(d.error || '卸载失败');
  refresh(true);
}
async function doSwitch(p){
  await fetch('/api/switch', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({profile:p})});
  refresh(true);
}
async function toggleGameYield(){
  await fetch('/api/game-yield', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({enabled:!curGy})});
  refresh(false);
}
refresh(true);
setInterval(() => refresh(false), 4000);
</script>
</body>
</html>
"""

IDLE_PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Radiance 中文监控面板 - 已卸载</title>
<style>
  body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d1117;color:#e6edf3;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
  .box{max-width:460px;padding:24px 28px;background:#161b22;border:1px solid #30363d;border-radius:12px;text-align:center}
  h2{margin:0 0 8px;font-size:18px}
  p{margin:0 0 18px;color:#8b949e;font-size:14px;line-height:1.6}
  .btns{display:flex;gap:10px;justify-content:center;flex-wrap:wrap}
  button,a{cursor:pointer;padding:8px 14px;border-radius:8px;border:1px solid #30363d;background:#21262d;color:#e6edf3;text-decoration:none;font-size:13px}
  button.pri{border-color:#1f6feb;color:#79c0ff}
</style>
</head>
<body>
<div class="box">
  <h2>Brilliance 当前已卸载（0 显存占用）</h2>
  <p>后端已让出 100% 显卡与内存资源；只要 DSH 或任意客户端发来请求，就会在 ~10 秒内自动拉起。</p>
  <div class="btns">
    <button id="wakeBtn" class="pri" onclick="wake()">⚡ 立即拉起 256K 满速档</button>
    <a href="/control">⚙️ 打开路由控制面</a>
  </div>
  <p id="msg" style="margin-top:12px;margin-bottom:0"></p>
</div>
<script>
async function wake(){
  const btn = document.getElementById('wakeBtn');
  const msg = document.getElementById('msg');
  btn.disabled = true;
  msg.style.color = '';
  msg.textContent = '正在拉起 256K 满速档，请稍候...';
  try{
    const sr = await fetch('/api/switch', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({profile:'qwen4-256k-fast'})});
    if(!sr.ok){ const sd = await sr.json().catch(()=>({})); throw new Error(sd.error || ('HTTP ' + sr.status)); }
  }catch(e){
    msg.style.color = '#f85149';
    msg.textContent = '拉起请求失败: ' + e.message;
    btn.disabled = false;
    return;
  }
  const t = setInterval(async () => {
    try{
      const r = await fetch('/api/state'); const d = await r.json();
      if(d.active){ clearInterval(t); location.reload(); return; }
      if(!d.switching && d.last_error){
        clearInterval(t);
        msg.style.color = '#f85149';
        msg.textContent = '拉起失败: ' + d.last_error;
        btn.disabled = false;
      }
    }catch(e){}
  }, 1000);
}
</script>
</body>
</html>
"""

RADIANCE_ZH_INJECT_SCRIPT = r"""<script id="brilliance-zh-cn">
(function(){
  const EXACT = {
    "radiance":"Radiance 中文监控面板",
    "Overview":"总览",
    "Models":"模型",
    "Monitoring":"实时监控",
    "Performance":"性能指标",
    "Requests":"请求记录",
    "Sessions":"前缀会话",
    "Details":"算子与内核详情",
    "Engine Sandbox":"引擎沙盒测试",
    "Time range":"时间范围",
    "Switch theme":"切换明暗主题",
    "Terms of use":"使用条款",
    "API key":"API 密钥",
    "Enter API key":"输入 API 密钥",
    "Save":"保存",
    "This server requires an API key. It is saved in this browser only.":"此服务器需要 API 密钥，仅保存在本地浏览器中。",
    "GPUs":"显卡",
    "Host":"主机内存",
    "Host memory":"主机内存",
    "Host memory in use":"已用主机内存",
    "VRAM":"显存",
    "VRAM in use":"已用显存",
    "Active":"活跃",
    "Active requests":"活跃请求",
    "Busy":"忙碌",
    "Idle":"空闲",
    "Parked":"已停泊",
    "Parks":"停泊次数",
    "Restores":"恢复次数",
    "Loads":"加载次数",
    "Last load":"上次加载耗时",
    "Model":"模型",
    "Model buffers and driver":"模型缓冲区与驱动",
    "Power":"功耗",
    "Power draw":"实时功耗",
    "Priority":"优先级",
    "State":"状态",
    "State over time":"状态变化趋势",
    "Temperature":"温度",
    "Temperatures":"温度",
    "Groups":"分组",
    "Loaded":"已加载",
    "Loading":"加载中",
    "Not loaded":"未加载",
    "Restoring":"恢复中",
    "Unloading":"卸载中",
    "Failed":"失败",
    "Waiting for room":"等待显存空间",
    "Prefill":"预填充",
    "Decode":"解码生成",
    "Throughput":"吞吐速度",
    "KV cache":"KV 缓存",
    "KV tokens":"KV 上下文 Token",
    "KV dropped":"KV 丢弃",
    "KV dropped since start":"启动以来 KV 丢弃",
    "Nothing dropped yet":"暂无丢弃",
    "Expert hit rate":"专家显存命中率",
    "Expert moves":"专家搬运",
    "Experts":"专家分布",
    "Acceptance":"投机采样接受率",
    "Acceptance by position":"各位置投机接受率",
    "Tokens per step":"每步生成 Token",
    "Tokens generated":"已生成 Token",
    "Prompt tokens":"输入 Token",
    "Prefix cache hits":"前缀缓存命中",
    "Mean speed":"平均速度",
    "Median time to first token":"首字延迟中位数 (TTFT)",
    "Time to first token":"首字延迟",
    "Speed by context":"不同上下文长度速度",
    "Vision encode":"视觉编码",
    "Clocks":"核心/显存频率",
    "Fan":"风扇转速",
    "GPU busy":"GPU 占用率",
    "Memory busy":"显存控制器占用率",
    "Requests served":"已服务请求",
    "Completed":"已完成",
    "Finished":"已完成",
    "Running":"运行中",
    "Running now":"当前运行",
    "Preempted":"被抢占",
    "Expired":"已过期",
    "Recomputed":"重算",
    "Offloaded (kept)":"已卸载(保留)",
    "Deleted by a client":"客户端取消",
    "Evicted (accelerator)":"从显卡逐出",
    "Evicted (host)":"从主机内存逐出",
    "Snapshots dropped":"状态快照丢弃",
    "Store full":"存储已满",
    "No longer reachable":"已不可达",
    "What happened":"事件统计",
    "Traffic":"流量",
    "Inputs":"输入",
    "Mean":"均值",
    "Step":"步数",
    "step":"步",
    "tok/s":"tok/s",
    "accelerator":"显卡",
    "best":"最佳",
    "hits":"命中",
    "in use":"已用",
    "preempted":"抢占",
    "running":"运行中",
    "waiting":"等待中",
    "Status":"状态",
    "Context":"上下文",
    "Speed":"速度",
    "Prompt":"提示词",
    "Written":"输出",
    "Reused":"复用",
    "First token":"首字延迟",
    "Progress":"进度",
    "Age":"耗时/距今",
    "Export":"导出",
    "Clear":"清空",
    "Send":"发送",
    "Stop":"停止",
    "reasoning":"思考过程",
    "no answer":"无正文",
    "Total":"总计",
    "Nothing at this time":"暂无数据",
    "No data in this time range":"当前时间范围内暂无数据",
    "No data for this model yet":"该模型暂无运行数据",
    "No hardware figures for this model's accelerators yet":"暂无显卡硬件监控数据",
    "The model is on no accelerator right now":"该模型当前未驻留显卡",
    "This model is not loaded right now. The charts show its earlier activity.":"该模型当前未加载，图表展示的是此前的历史活动。",
    "Conversations are listed while the model is loaded":"模型加载后会在此列出活跃会话",
    "Available after two finished requests":"完成至少 2 次请求后显示",
    "No cached conversations":"暂无前缀缓存会话",
    "Conversation":"会话",
    "On accelerators":"显卡内",
    "Prefix cache hits":"前缀缓存命中",
    "Resumable":"可恢复",
    "Reusable":"可复用",
    "Will resume":"将续接",
    "Tokens cached":"已缓存 Token",
    "Tokens":"Token 数",
    "Where":"位置",
    "Kernel libraries":"内核库",
    "Kernels":"内核",
    "Kernels in use":"已启用内核",
    "Built for":"目标架构",
    "By size":"按体积",
    "Control vector":"控制向量",
    "Filter by op, kernel or geometry":"按算子、内核或形状过滤",
    "Geometry":"张量形状",
    "Kernel":"内核实现",
    "Launches":"启动次数",
    "Library":"所属库",
    "Memory":"内存",
    "Notes":"说明",
    "Op":"算子",
    "Ops":"算子列表",
    "Program":"程序",
    "Version":"版本",
    "Weights":"权重分布",
    "Speeds and memory here are not the same as running that profile on its own.":"沙盒共享当前实例的显存与队列，速度和占用与独立运行略有差异。",
    "cached for the next turn":"已为下一轮缓存",
    "capacity if all flexible space is used":"全弹性空间可用上限",
    "capacity now":"当前容量",
    "off the accelerator":"移出显卡",
    "onto the accelerator":"搬入显存",
    "tokens of context":"Token 上下文",
    "Last duration":"上次耗时",
    "Retention policy":"保留策略"
  };

  const REGEX = [
    [/^of\s+(\d+)\s+slots$/i, "共 $1 槽位"],
    [/^tokens a second$/i, "Token / 秒"],
    [/^of\s+(.+?)\s+allowed$/i, "上限 $1"],
    [/^of\s+([\d.,]+(?:\s*\w+)?)$/i, "共 $1"],
    [/^(\d+)\s+not loaded$/i, "$1 个未加载"],
    [/^(\d+)\s+waiting$/i, "$1 个等待中"],
    [/^Queues\s*\((\d+)\s+open\)$/i, "硬件队列（已开 $1）"],
    [/^([\d.,]+)\s+units by where they are$/i, "$1 个专家单元按位置分布"],
    [/^([\d.,]+)\s+units\s*·\s*(.+)$/i, "$1 个单元 · $2"],
    [/^(\d+)\s+in the last hour(.*)$/i, "最近 1 小时内 $1 条$2"],
    [/^No requests in the last hour(.*)$/i, "最近 1 小时暂无请求$1"],
    [/^No active requests under\s+(.+)$/i, "$1 下暂无活跃请求"],
    [/^over\s+([\d.,]+)\s+finished$/i, "统计自 $1 次已完成"],
    [/^token-weighted over\s+([\d.,]+)\s+finished$/i, "按 Token 加权（$1 次已完成）"],
    [/^requests completed under\s+(.+)$/i, "已完成请求（$1）"],
    [/^(\d+)\s+of\s+(\d+)\s+distinct$/i, "共 $2 种算子，显示 $1 种"],
    [/^(\d+)\s+will restart$/i, "$1 个将重新加载"],
    [/^up\s+(.+)$/i, "已运行 $1"],
    [/^across\s+(\d+)\s+of\s+(\d+)\s+accelerators$/i, "覆盖 $1 / $2 张加速卡"],
    [/^·\s*([\d.]+\s*\w+)\s+parked copies$/i, "· $1 停泊副本"],
    [/^\(last turn under\s+(.+)\)$/i, "（上轮由 $1 处理）"]
  ];

  function translateText(str){
    if(!str) return str;
    const m = str.match(/^(\s*)(.*?)(\s*)$/);
    if(!m) return str;
    const lead = m[1], core = m[2], trail = m[3];
    if(!core || !/[A-Za-z]/.test(core)) return str;
    if(Object.prototype.hasOwnProperty.call(EXACT, core)){
      return lead + EXACT[core] + trail;
    }
    for(let i=0;i<REGEX.length;i++){
      if(REGEX[i][0].test(core)){
        return lead + core.replace(REGEX[i][0], REGEX[i][1]) + trail;
      }
    }
    return str;
  }

  function walk(root){
    if(!root) return;
    if(root.nodeType === 3){
      const nv = translateText(root.nodeValue);
      if(nv !== root.nodeValue) root.nodeValue = nv;
      return;
    }
    if(root.nodeType !== 1) return;
    const tag = root.tagName;
    if(tag === "SCRIPT" || tag === "STYLE" || tag === "CODE" || tag === "PRE" || tag === "TEXTAREA") return;
    for(const attr of ["placeholder","title","aria-label"]){
      const v = root.getAttribute && root.getAttribute(attr);
      if(v){
        const tv = translateText(v);
        if(tv !== v) root.setAttribute(attr, tv);
      }
    }
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    let n;
    while((n = w.nextNode())){
      const p = n.parentElement;
      if(p && (p.tagName === "SCRIPT" || p.tagName === "STYLE" || p.tagName === "CODE" || p.tagName === "PRE")) continue;
      const nv = translateText(n.nodeValue);
      if(nv !== n.nodeValue) n.nodeValue = nv;
    }
    if(root.querySelectorAll){
      root.querySelectorAll("[placeholder],[title],[aria-label]").forEach(el => {
        for(const attr of ["placeholder","title","aria-label"]){
          const v = el.getAttribute(attr);
          if(v){
            const tv = translateText(v);
            if(tv !== v) el.setAttribute(attr, tv);
          }
        }
      });
    }
  }

  function ensureCornerLink(){
    if(document.getElementById("brilliance-ctrl-link")) return;
    const a = document.createElement("a");
    a.id = "brilliance-ctrl-link";
    a.href = "/control";
    a.textContent = "⚙️ 路由控制面";
    a.style.cssText = "position:fixed;left:12px;bottom:8px;z-index:40;padding:3px 9px;border-radius:6px;background:rgba(22,27,34,.82);border:1px solid rgba(139,148,158,.35);color:#9db4d0;font:12px/1.5 system-ui,sans-serif;text-decoration:none;backdrop-filter:blur(4px)";
    document.body.appendChild(a);
  }

  let scheduled = false;
  function schedule(){
    if(scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      walk(document.body);
      ensureCornerLink();
    });
  }

  function boot(){
    if(!document.body) return;
    walk(document.body);
    ensureCornerLink();
    new MutationObserver(schedule).observe(document.body, {
      childList: true, subtree: true, characterData: true
    });
  }
  if(document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
</script>
"""


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[router] {self.address_string()} - {fmt % args}\n")

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _send_html(self, status, html_text):
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def do_GET(self):
        path_only = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path_only in ("/control", "/dashboard"):
            self._send_html(200, DASHBOARD_HTML)
            return
        if path_only == "/api/state":
            self._send_json(200, {
                "status": "ok",
                "active": MANAGER.active_profile,
                "switching": MANAGER.switching,
                "in_flight": MANAGER.in_flight,
                "last_yield_reason": MANAGER.last_yield_reason,
                "last_error": MANAGER.last_error,
            })
            return
        if path_only == "/api/status":
            fresh = "fresh=1" in self.path
            vram_snap = probe_gpu_vram(force=fresh)
            proc = MANAGER.proc
            last_act = MANAGER.last_activity
            idle_rem = (
                max(0, int(IDLE_UNLOAD_SECONDS - (time.monotonic() - last_act)))
                if (proc is not None and IDLE_UNLOAD_SECONDS > 0)
                else 0
            )
            payload = {
                "status": "ok",
                "active": MANAGER.active_profile,
                "switching": MANAGER.switching,
                "in_flight": MANAGER.in_flight,
                "unhealthy": MANAGER.unhealthy,
                "idle_unload_s": IDLE_UNLOAD_SECONDS,
                "idle_remaining_s": idle_rem,
                "game_yield_enabled": MANAGER.game_yield_enabled,
                "last_yield_reason": MANAGER.last_yield_reason,
                "active_headroom_mib": MANAGER.active_headroom_mib,
                "active_stats": dict(MANAGER.active_stats),
                "vram_probe": vram_snap,
                "events": list(MANAGER.events),
            }
            self._send_json(200, payload)
            return
        if path_only == "/v1/models":
            now = int(time.time())
            data = []
            caps = {
                "chat": True,
                "tools": True,
                "reasoning": True,
                "image": True,
                "reasoning_efforts": ["none", "minimal", "low", "high", "xhigh"],
            }
            for pid, meta in PROFILES.items():
                if meta.get("hidden"):
                    continue
                is_res = MANAGER.active_profile == pid
                data.append({
                    "id": pid,
                    "object": "model",
                    "created": now,
                    "owned_by": "brilliance-router",
                    "max_model_len": meta["max_model_len"],
                    "state": "resident" if is_res else "on-demand",
                    "capabilities": caps,
                })
            # Advertise only qwen4-auto; other VIRTUAL_THINK_TIERS & PROFILE_ALIASES remain silently routable.
            data.append({
                "id": "qwen4-auto",
                "object": "model",
                "created": now,
                "owned_by": "brilliance-router",
                "max_model_len": PROFILES[DEFAULT_PROFILE]["max_model_len"],
                "state": "resident" if MANAGER.active_profile else "on-demand",
                "capabilities": caps,
            })
            self._send_json(200, {"object": "list", "data": data})
            return
        if self.path.rstrip("/") == "/health":
            self._send_json(200, {
                "status": "ok",
                "active": MANAGER.active_profile,
                "switching": MANAGER.switching,
                "idle_unload_s": IDLE_UNLOAD_SECONDS,
                "unhealthy": MANAGER.unhealthy,
                "last_error": MANAGER.last_error,
            })
            return
        is_api = path_only.startswith("/v1") or path_only.startswith("/api") or path_only in ("/diagnostics", "/metrics")
        if not is_api:
            p = MANAGER.proc
            alive = (p is not None and p.poll() is None)
            if not alive:
                self._send_html(200, IDLE_PAGE_HTML)
                return
        self._proxy_once(b"", is_stream_req=False, auto_escalated=False)

    def do_POST(self):
        path_only = self.path.split("?", 1)[0].rstrip("/")
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""

        if path_only == "/api/unload":
            with MANAGER.cond:
                if MANAGER.in_flight > 0:
                    self._send_json(409, {"ok": False, "error": "有请求正在生成中，请稍后再卸载"})
                    return
                if MANAGER.proc is not None:
                    MANAGER.add_event("manual_unload", f"Manual unload of {MANAGER.active_profile} via dashboard")
                    MANAGER.last_yield_reason = "manual"
                    MANAGER.stop_locked()
                    MANAGER.add_event("mt3_reclaim", "Notified Hy-MT3 to reclaim RX 9070 XT")
                    threading.Thread(
                        target=_notify_mt3_mode,
                        args=("gpu", "qwen4_unloaded", False, 5.0),
                        daemon=True,
                    ).start()
            self._send_json(200, {"ok": True})
            return

        if path_only == "/api/switch":
            try:
                req = json.loads(body.decode("utf-8")) if body else {}
                prof = req.get("profile", "")
            except Exception:
                prof = ""
            if prof not in PROFILES:
                self._send_json(400, {"ok": False, "error": f"Unknown profile: {prof}"})
                return
            MANAGER.add_event("manual_switch", f"Dashboard requested switch -> {prof}")
            def _bg_preload(target_prof):
                try:
                    MANAGER.preload(target_prof)
                except Exception as e:
                    err_s = str(e)
                    MANAGER.last_error = err_s
                    MANAGER.add_event("switch_error", f"Switch to {target_prof} failed: {err_s}")
                    print(f"[router] ERROR switch to {target_prof}: {err_s}", flush=True)
            threading.Thread(target=_bg_preload, args=(prof,), daemon=True).start()
            self._send_json(202, {"ok": True, "switching_to": prof})
            return

        if path_only == "/api/game-yield":
            try:
                req = json.loads(body.decode("utf-8")) if body else {}
            except Exception:
                req = {}
            with MANAGER.cond:
                if "enabled" in req:
                    MANAGER.game_yield_enabled = bool(req["enabled"])
                else:
                    MANAGER.game_yield_enabled = not MANAGER.game_yield_enabled
                MANAGER.add_event("game_yield_cfg", f"Game auto-yield {'enabled' if MANAGER.game_yield_enabled else 'disabled'}")
                gy = MANAGER.game_yield_enabled
            self._send_json(200, {"ok": True, "game_yield_enabled": gy})
            return

        req_model = MANAGER.active_profile or MANAGER.last_profile or DEFAULT_PROFILE
        allow_auto_scale = True
        auto_escalated = False
        thermal_kicked = False
        is_stream_req = False

        if body:
            try:
                obj = json.loads(body.decode("utf-8"))
                mutated = False
                is_stream_req = obj.get("stream") is True
                msgs = obj.get("messages")

                if isinstance(msgs, list) and len(msgs) > 3:
                    ph = compute_prefix_hashes(obj)
                    if MANAGER.last_prefix_hash and MANAGER.last_prefix_hash != ph:
                        msg = f"Prefix hash changed {MANAGER.last_prefix_hash} -> {ph} (msgs={len(msgs)})"
                        print(f"[router] WARNING: {msg}", flush=True)
                        MANAGER.add_event("prefix_miss", msg)
                    MANAGER.last_prefix_hash = ph

                m = obj.get("model")
                think_mode = VIRTUAL_THINK_TIERS.get(m)
                if m in PROFILE_ALIASES:
                    req_model = PROFILE_ALIASES[m][0]
                    allow_auto_scale = req_model == DEFAULT_PROFILE
                elif m in PROFILES:
                    req_model = m
                    allow_auto_scale = req_model == DEFAULT_PROFILE
                elif think_mode:
                    req_model = DEFAULT_PROFILE
                    allow_auto_scale = True

                # Thinking tier control (zero prompt mutation unless 4-strike brake triggers)
                ctk = obj.get("chat_template_kwargs")
                think_disabled = (
                    obj.get("enable_thinking") is False
                    or (isinstance(ctk, dict) and ctk.get("enable_thinking") is False)
                    or obj.get("reasoning_effort") in ("none", "off", "minimal")
                )
                if (
                    think_mode is None
                    and not think_disabled
                    and obj.get("thinking_token_budget") is None
                    and obj.get("reasoning_effort") in (None, "", "default", "auto")
                ):
                    think_mode = "xhigh" if req_model in (CHAT_PROFILE, CHAT_VISION_PROFILE) else "auto"

                if think_mode == "voice":
                    req_model = DEFAULT_PROFILE
                    allow_auto_scale = False
                    obj.pop("reasoning_effort", None)
                    obj.pop("thinking_token_budget", None)
                    obj["enable_thinking"] = False
                    if not isinstance(ctk, dict):
                        ctk = {}
                    ctk["enable_thinking"] = False
                    obj["chat_template_kwargs"] = ctk
                    think_disabled = True
                    mutated = True
                elif think_mode == "med":
                    obj.pop("reasoning_effort", None)
                    obj["thinking_token_budget"] = 2048
                    mutated = True
                elif think_mode == "high":
                    obj.pop("reasoning_effort", None)
                    obj["thinking_token_budget"] = 8192
                    mutated = True
                elif think_mode == "xhigh":
                    obj.pop("thinking_token_budget", None)
                    obj["reasoning_effort"] = "xhigh"
                    mutated = True
                elif think_mode == "auto":
                    streak, fp = count_consecutive_tool_errors(msgs)
                    if streak >= 4:
                        obj.pop("thinking_token_budget", None)
                        obj["reasoning_effort"] = "xhigh"
                        auto_escalated = True
                        thermal_kicked = True
                        if isinstance(msgs, list) and msgs and isinstance(msgs[-1], dict):
                            brake_note = f"\n\n[SYSTEM STOP-LOSS] Same tool error (fp={fp}) repeated {streak} times. STOP retrying; summarize the exact error, what you already tried, and hand back to the user."
                            c = msgs[-1].get("content")
                            if isinstance(c, str) and "[SYSTEM STOP-LOSS]" not in c:
                                msgs[-1]["content"] = c + brake_note
                            elif isinstance(c, list):
                                c.append({"type": "text", "text": brake_note})
                        msg = f"Auto 2+2 BRAKE triggered (streak={streak}, fp={fp}, thermal={THERMAL_KICK_TEMPERATURE})"
                        print(f"[router] {msg}", flush=True)
                        MANAGER.add_event("auto_brake", msg)
                    elif streak >= 2:
                        obj.pop("thinking_token_budget", None)
                        obj["reasoning_effort"] = "xhigh"
                        auto_escalated = True
                        thermal_kicked = True
                        msg = f"Auto 2+2 ESCALATE -> xhigh + thermal={THERMAL_KICK_TEMPERATURE} (streak={streak}, fp={fp})"
                        print(f"[router] {msg}", flush=True)
                        MANAGER.add_event("auto_escalate", msg)
                    else:
                        obj.pop("reasoning_effort", None)
                        obj["thinking_token_budget"] = 8192
                    mutated = True
                else:
                    re_val = obj.get("reasoning_effort")
                    if re_val == "medium":
                        obj["reasoning_effort"] = "high"
                        mutated = True
                    elif re_val == "max":
                        obj["reasoning_effort"] = "xhigh"
                        mutated = True

                # Clean sampling defaults for both models (0.7 / 0.95 / 20 / 0.0 / 1.0 unless Thermal Kick)
                raw_temp = obj.get("temperature")
                if thermal_kicked:
                    base_t = float(raw_temp) if isinstance(raw_temp, (int, float)) else 0.0
                    obj["temperature"] = max(base_t, THERMAL_KICK_TEMPERATURE)
                    if THERMAL_KICK_PRESENCE_PENALTY > 0.0 and obj.get("presence_penalty") in (None, 0, 0.0):
                        obj["presence_penalty"] = THERMAL_KICK_PRESENCE_PENALTY
                    mutated = True
                elif raw_temp is None or (not think_disabled and isinstance(raw_temp, (int, float)) and raw_temp < 0.5):
                    obj["temperature"] = DEFAULT_TEMPERATURE
                    mutated = True
                if obj.get("top_p") is None and DEFAULT_TOP_P > 0.0:
                    obj["top_p"] = DEFAULT_TOP_P
                    mutated = True
                if obj.get("top_k") is None and DEFAULT_TOP_K > 0:
                    obj["top_k"] = DEFAULT_TOP_K
                    mutated = True
                if DEFAULT_PRESENCE_PENALTY != 0.0 and obj.get("presence_penalty") in (None, 0, 0.0):
                    obj["presence_penalty"] = DEFAULT_PRESENCE_PENALTY
                    mutated = True
                raw_rep = obj.get("repetition_penalty")
                if DEFAULT_REPETITION_PENALTY > 1.0 and (raw_rep is None or (isinstance(raw_rep, (int, float)) and raw_rep <= 1.0)):
                    obj["repetition_penalty"] = DEFAULT_REPETITION_PENALTY
                    mutated = True

                if is_stream_req:
                    so = obj.get("stream_options")
                    if not isinstance(so, dict):
                        obj["stream_options"] = {"include_usage": True}
                        mutated = True
                    elif "include_usage" not in so:
                        so["include_usage"] = True
                        mutated = True

                if "model" in obj:
                    obj["model"] = INTERNAL_MODEL_ID
                    mutated = True

                est_tokens = estimate_request_tokens(obj)
                has_img = request_has_image(obj)
                req_model = MANAGER.choose_profile(req_model, est_tokens, allow_auto_scale, has_image=has_img)

                if mutated:
                    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            except Exception as e:
                print(f"[router] Request inspect warning: {e}", flush=True)

        self._proxy_with_retry(req_model, body, is_stream_req=is_stream_req, auto_escalated=auto_escalated, thermal_kicked=thermal_kicked)

    def _proxy_with_retry(self, req_model, body, is_stream_req=False, auto_escalated=False, thermal_kicked=False):
        current_model = req_model
        force_restart = False
        for attempt in range(2):
            try:
                MANAGER.acquire_profile(current_model, force_restart=force_restart)
            except Exception as e:
                self._send_json(503, {"error": {"message": str(e), "type": "router_error"}})
                return
            force_restart = False
            try:
                action, next_val = self._proxy_once(
                    body,
                    is_stream_req=is_stream_req,
                    auto_escalated=auto_escalated,
                    thermal_kicked=thermal_kicked,
                    current_model=current_model,
                    can_retry=(attempt == 0),
                )
            finally:
                MANAGER.release_profile()
            if action == "done":
                return
            if action == "expand" and next_val in PROFILES:
                current_model = next_val
                continue
            if action == "restart":
                force_restart = True
                continue
            return

    def _proxy_once(self, body, is_stream_req=False, auto_escalated=False, thermal_kicked=False, current_model=DEFAULT_PROFILE, can_retry=False):
        conn = http.client.HTTPConnection(INTERNAL_HOST, INTERNAL_PORT, timeout=1800)
        headers_sent = False
        _CLIENT_DISCONNECT_ERRS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

        def _client_write(data):
            try:
                self.wfile.write(data)
                return True
            except (*_CLIENT_DISCONNECT_ERRS, OSError):
                return False

        def _client_flush():
            try:
                self.wfile.flush()
                return True
            except (*_CLIENT_DISCONNECT_ERRS, OSError):
                return False

        try:
            fwd_headers = {}
            for k, v in self.headers.items():
                lk = k.lower()
                if lk in ("host", "content-length", "connection", "transfer-encoding", "accept-encoding"):
                    continue
                fwd_headers[k] = v
            if body:
                fwd_headers["Content-Length"] = str(len(body))
            conn.request(self.command, self.path, body=body if body else None, headers=fwd_headers)
            resp = conn.getresponse()

            # Pre-header retry checks (400 context overflow or 5xx hipError crash)
            if can_retry and resp.status in (400, 500, 502, 503):
                err_body = resp.read()
                err_txt = err_body.decode("utf-8", errors="replace").lower()
                if resp.status == 400 and any(w in err_txt for w in ("too long", "context length", "exceeds", "max_model_len")):
                    if current_model in TIER_ORDER:
                        idx = TIER_ORDER.index(current_model)
                        if idx + 1 < len(TIER_ORDER):
                            next_tier = TIER_ORDER[idx + 1]
                            print(f"[router] Guard-2 (400 overflow): expanding {current_model} -> {next_tier} and retrying", flush=True)
                            return ("expand", next_tier)
                if resp.status in (500, 502, 503) and any(w in err_txt for w in ("hiperror", "launch failure", "device lost")):
                    msg = f"Backend {resp.status} hipError detected — restarting {current_model}"
                    print(f"[router] {msg}", flush=True)
                    MANAGER.add_event("hip_heal", msg)
                    MANAGER.mark_unhealthy()
                    return ("restart", current_model)
                # Not retryable: forward error response as-is
                try:
                    self.send_response(resp.status, resp.reason)
                    for k, v in resp.getheaders():
                        if k.lower() not in ("transfer-encoding", "connection", "keep-alive", "content-length"):
                            self.send_header(k, v)
                    self.send_header("Content-Length", str(len(err_body)))
                    self.end_headers()
                    headers_sent = True
                    if _client_write(err_body):
                        _client_flush()
                except (*_CLIENT_DISCONNECT_ERRS, OSError):
                    pass
                return ("done", None)

            ct = resp.getheader("Content-Type", "application/json")
            is_stream = "text/event-stream" in ct.lower()
            is_html_get = (self.command == "GET") and ("text/html" in ct.lower()) and (not is_stream)

            if is_html_get:
                raw_html = resp.read()
                try:
                    html_txt = raw_html.decode("utf-8", errors="replace")
                    html_txt = re.sub(r"<title>\s*radiance\s*</title>", "<title>Radiance 中文监控面板</title>", html_txt, count=1, flags=re.I)
                    if "</body>" in html_txt.lower():
                        html_txt = re.sub(r"</body>", lambda _: RADIANCE_ZH_INJECT_SCRIPT + "</body>", html_txt, count=1, flags=re.I)
                    else:
                        html_txt += RADIANCE_ZH_INJECT_SCRIPT
                    mod_bytes = html_txt.encode("utf-8")
                except Exception:
                    mod_bytes = raw_html
                try:
                    self.send_response(resp.status, resp.reason)
                    for k, v in resp.getheaders():
                        lk = k.lower()
                        if lk in ("transfer-encoding", "connection", "keep-alive", "content-length"):
                            continue
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(mod_bytes)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    headers_sent = True
                    if _client_write(mod_bytes):
                        _client_flush()
                except (*_CLIENT_DISCONNECT_ERRS, OSError):
                    pass
                return ("done", None)

            try:
                self.send_response(resp.status, resp.reason)
                cl = resp.getheader("Content-Length")
                for k, v in resp.getheaders():
                    lk = k.lower()
                    if lk in ("transfer-encoding", "connection", "keep-alive"):
                        continue
                    self.send_header(k, v)
                if is_stream or cl is None:
                    self.send_header("Connection", "close")
                    self.close_connection = True
                self.end_headers()
                headers_sent = True
            except (*_CLIENT_DISCONNECT_ERRS, OSError):
                return ("done", None)

            if is_stream:
                if auto_escalated and is_stream_req and resp.status == 200:
                    note_txt = f"[⚙️ Auto → xhigh + thermal {THERMAL_KICK_TEMPERATURE}/p={THERMAL_KICK_PRESENCE_PENALTY}]\n" if thermal_kicked else "[⚙️ Auto → xhigh]\n"
                    note_chunk = {
                        "id": "chatcmpl-router-note",
                        "object": "chat.completion.chunk",
                        "created": int(time.time()),
                        "model": INTERNAL_MODEL_ID,
                        "choices": [{"index": 0, "delta": {"reasoning_content": note_txt}, "finish_reason": None}],
                    }
                    if not _client_write(f"data: {json.dumps(note_chunk, ensure_ascii=False)}\n\n".encode("utf-8")):
                        return ("done", None)
                    if not _client_flush():
                        return ("done", None)
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    if b"hipError" in line or b"launch failure" in line:
                        MANAGER.mark_unhealthy()
                    if not _client_write(line):
                        return ("done", None)
                    if not _client_flush():
                        return ("done", None)
            else:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    if not _client_write(chunk):
                        return ("done", None)
                _client_flush()
            return ("done", None)
        except Exception as e:
            if headers_sent and isinstance(e, _CLIENT_DISCONNECT_ERRS):
                return ("done", None)
            is_get_poll = (self.command == "GET") and (not is_stream_req)
            if not is_get_poll and not MANAGER._is_healthy():
                MANAGER.mark_unhealthy()
            if can_retry and not headers_sent:
                print(f"[router] Pre-header backend connection error ({e}) — restarting {current_model} and retrying", flush=True)
                return ("restart", current_model)
            if not headers_sent:
                try:
                    self._send_json(502, {"error": {"message": f"Backend proxy error: {e}", "type": "proxy_error"}})
                except Exception:
                    pass
            return ("done", None)
        finally:
            conn.close()


def main():
    def handle_sig(signum, frame):
        with MANAGER.cond:
            MANAGER.stop_locked()
        os._exit(0)

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    if os.name == "nt":
        k32 = ctypes.windll.kernel32
        CTRL_HANDLER = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def _win_ctrl(event):
            if event in (0, 1, 2, 5, 6):
                with MANAGER.cond:
                    MANAGER.stop_locked()
                os._exit(0)
            return False

        _ctrl_ref = CTRL_HANDLER(_win_ctrl)
        k32.SetConsoleCtrlHandler(_ctrl_ref, True)

    running_game = detect_running_game() if MANAGER.game_yield_enabled else None
    if running_game:
        g_msg = f"Startup skipped preload: game {running_game[0]} is running"
        print(f"[router] {g_msg}", flush=True)
        with MANAGER.cond:
            MANAGER.add_event("game_yield", g_msg)
            MANAGER.last_yield_reason = f"game:{running_game[0]}"
        threading.Thread(
            target=_notify_mt3_mode,
            args=("cpu", f"game:{running_game[0]}", False, 5.0),
            daemon=True,
        ).start()
    else:
        print(f"[router] Preloading default profile: {DEFAULT_PROFILE}...", flush=True)
        try:
            MANAGER.preload(DEFAULT_PROFILE)
        except Exception as e:
            err_msg = f"Startup preload failed (router will stay up on-demand): {e}"
            print(f"[router] {err_msg}", flush=True)
            with MANAGER.cond:
                MANAGER.add_event("preload_error", err_msg)

    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), ProxyHandler)
    print(f"[router] Listening on http://{LISTEN_HOST}:{LISTEN_PORT}/v1 (models: {list(PROFILES.keys()) + list(VIRTUAL_THINK_TIERS.keys())})", flush=True)
    try:
        srv.serve_forever()
    finally:
        with MANAGER.cond:
            MANAGER.stop_locked()


if __name__ == "__main__":
    main()
