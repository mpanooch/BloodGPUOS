"""hostos — everything gpuos needs from the operating system, in one place.

gpuos runs on Linux (KDE Plasma, the original target) and on Windows 10/11.
The rest of gpuos asks this module instead of calling Linux or Windows tools
directly, so each platform difference lives here and nowhere else.

    IS_WINDOWS / IS_LINUX          which platform this is
    FEATURES                       what this platform build supports (see below)
    config_dir() data_dir() cache_dir()
    cpu_status() ram_mb() uptime_s() cpu_model() proc_name(pid)
    spawn(argv) split_command(cmd) shell_argv(cmd)
    admin_argv(commands)           run commands as admin (pkexec / UAC prompt)
    power_argv("reboot"|"poweroff")
    steam_root() steam_installed() steam_game_command(appid) steam_big_picture_argv()
    chrome_argv() nvidia_settings_argv() nv_logo()
"""
import os
import re
import shlex
import subprocess
import sys

IS_WINDOWS = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")

# What works on this platform.  Windows starts with the core shell; the rest is ported step by step.
FEATURES = {
    "game_mode": IS_LINUX,        # P-core pinning + background demotion (play.py; Windows port: next step)
    "app_tabs": IS_LINUX,         # outside apps inside gpuos tabs (KWin scripts; Windows port: later)
    "terminal": IS_LINUX,         # built-in terminal (Linux pty; Windows ConPTY port: later)
    "settings_system": IS_LINUX,  # Display / Sound / Network pages (KDE tools); Windows opens Windows Settings
    "persistence_mode": IS_LINUX, # nvidia-smi -pm exists on Linux only
    "login_session": IS_LINUX,    # gpuos as its own login session (Wayland)
}

# Testing: GPUOS_FEATURES_OFF=game_mode,app_tabs,...  (or "all") switches features off, so the code
# paths a Windows PC takes can be exercised on Linux too.
_off = os.environ.get("GPUOS_FEATURES_OFF", "")
for _k in (FEATURES if _off == "all" else [x.strip() for x in _off.split(",") if x.strip()]):
    if _k in FEATURES:
        FEATURES[_k] = False

HOME = os.path.expanduser("~")


# ---------------------------------------------------------------- folders
def _win_dir(env, fallback):
    return os.path.join(os.environ.get(env) or os.path.join(HOME, fallback), "gpuos")


def config_dir():
    """Settings, games.json, the API key file.  Linux ~/.config/gpuos, Windows %APPDATA%\\gpuos."""
    if IS_WINDOWS:
        return _win_dir("APPDATA", r"AppData\Roaming")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"), "gpuos")


def data_dir():
    """Browser profile and other app data.  Linux ~/.local/share/gpuos, Windows %LOCALAPPDATA%\\gpuos."""
    if IS_WINDOWS:
        return _win_dir("LOCALAPPDATA", r"AppData\Local")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share"), "gpuos")


def cache_dir():
    """Throw-away cache (app tile art).  Linux ~/.cache/gpuos, Windows %LOCALAPPDATA%\\gpuos\\cache."""
    if IS_WINDOWS:
        return os.path.join(_win_dir("LOCALAPPDATA", r"AppData\Local"), "cache")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"), "gpuos")


def config_path(*parts):
    return os.path.join(config_dir(), *parts)


# ---------------------------------------------------------------- system readings
def _psutil():
    try:
        import psutil  # required on Windows (requirements-windows.txt), optional on Linux
        return psutil
    except ImportError:
        return None


def cpu_status():
    """{"load_1min", "load_5min", "threads"} on Linux; on Windows there is no load average, so
    {"util_pct", "threads"} (CPU use over the last moment) instead."""
    threads = os.cpu_count()
    if hasattr(os, "getloadavg"):
        l1, l5, _ = os.getloadavg()
        return {"load_1min": round(l1, 2), "load_5min": round(l5, 2), "threads": threads}
    ps = _psutil()
    if ps:
        return {"util_pct": round(ps.cpu_percent(interval=0.2), 1), "threads": threads}
    return {"threads": threads}


def ram_mb():
    """{"total", "available"} in MiB."""
    if IS_LINUX:
        mem = {}
        try:
            for line in open("/proc/meminfo"):
                k, v = line.split(":")
                mem[k] = int(v.split()[0]) // 1024
            return {"total": mem["MemTotal"], "available": mem["MemAvailable"]}
        except (OSError, KeyError, ValueError):
            pass
    ps = _psutil()
    if ps:
        vm = ps.virtual_memory()
        return {"total": vm.total // 2**20, "available": vm.available // 2**20}
    if IS_WINDOWS:  # no psutil: ask Windows directly
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                        ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ave", ctypes.c_ulonglong)]
        m = MEMSTAT(); m.len = ctypes.sizeof(MEMSTAT)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return {"total": m.total // 2**20, "available": m.avail // 2**20}
    return {"total": 0, "available": 0}


def uptime_s():
    if IS_LINUX:
        try:
            return float(open("/proc/uptime").read().split()[0])
        except (OSError, ValueError):
            pass
    if IS_WINDOWS:
        import ctypes
        return ctypes.windll.kernel32.GetTickCount64() / 1000.0
    ps = _psutil()
    if ps:
        import time
        return time.time() - ps.boot_time()
    return 0.0


def cpu_model():
    if IS_LINUX:
        try:
            return next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), "—")
        except OSError:
            return "—"
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    import platform
    return platform.processor() or "—"


def proc_name(pid, fallback=""):
    """The real name of a running process (nvidia-smi cuts long names short)."""
    if IS_LINUX:
        try:
            return open(f"/proc/{pid}/comm").read().strip()
        except OSError:
            return fallback
    ps = _psutil()
    if ps:
        try:
            return ps.Process(int(pid)).name()
        except Exception:
            return fallback
    return fallback


# ---------------------------------------------------------------- starting programs
def split_command(cmd):
    """A command line (as saved in games.json) as an argv list.  Windows paths keep their backslashes."""
    if not IS_WINDOWS:
        return shlex.split(cmd)
    parts = shlex.split(cmd, posix=False)
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p for p in parts]


def shell_argv(cmd):
    """Run a command line through the platform shell."""
    return ["cmd", "/c", cmd] if IS_WINDOWS else ["sh", "-c", cmd]


def spawn(argv):
    """Start a program that keeps running on its own (not tied to gpuos, no console window)."""
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if IS_WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED | NEW_GROUP | NO_WINDOW
        kw["close_fds"] = True
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(argv, **kw)


def open_uri(uri):
    """Open steam://, ms-settings:, https:// and similar links with the system's handler."""
    if IS_WINDOWS:
        os.startfile(uri)  # noqa: S606  (Windows only)
    else:
        spawn(["xdg-open", uri])


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def admin_argv(commands):
    """argv that runs each argv in `commands` with admin rights, stopping at the first failure.
    Linux: pkexec (the desktop's password prompt; exit 126/127 = cancelled).
    Windows: a UAC prompt via PowerShell Start-Process -Verb RunAs (exit 1223 = cancelled)."""
    if not IS_WINDOWS:
        if len(commands) == 1:
            return ["pkexec", *commands[0]]
        return ["pkexec", "sh", "-c", " && ".join(shlex.join(c) for c in commands)]
    line = " && ".join(subprocess.list2cmdline(c) for c in commands)
    script = ("try { $p = Start-Process -FilePath 'cmd.exe' -ArgumentList " + _ps_quote("/c " + line) +
              " -Verb RunAs -WindowStyle Hidden -Wait -PassThru; exit $p.ExitCode }"
              " catch { exit 1223 }")  # 1223 = ERROR_CANCELLED (user said No to the UAC prompt)
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def admin_cancelled(rc):
    return rc in ((1223,) if IS_WINDOWS else (126, 127))


def power_argv(action):
    if IS_WINDOWS:
        return ["shutdown", "/r" if action == "reboot" else "/s", "/t", "0"]
    return ["systemctl", "reboot" if action == "reboot" else "poweroff"]


# ---------------------------------------------------------------- Steam
LINUX_STEAM_APP = "com.valvesoftware.Steam"  # the Flatpak Steam
_LINUX_STEAM_ROOT = os.path.join(HOME, ".var/app/com.valvesoftware.Steam/.local/share/Steam")


def _win_reg(root, path, name):
    try:
        import winreg
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def steam_root():
    if IS_WINDOWS:
        import winreg
        p = (_win_reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath")
             or _win_reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"))
        if p:
            return os.path.normpath(p)
        return os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam")
    return _LINUX_STEAM_ROOT


def steam_exe():
    if IS_WINDOWS:
        import winreg
        p = _win_reg(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamExe")
        return os.path.normpath(p) if p else os.path.join(steam_root(), "steam.exe")
    return None


def steam_installed():
    if IS_WINDOWS:
        return os.path.isfile(steam_exe())
    import shutil
    return bool(shutil.which("flatpak")) and os.path.isdir(_LINUX_STEAM_ROOT)


def steam_game_command(appid):
    """The games.json command that starts a Steam game."""
    if IS_WINDOWS:
        return subprocess.list2cmdline([steam_exe(), f"steam://rungameid/{appid}"])
    return f"flatpak run {LINUX_STEAM_APP} steam://rungameid/{appid}"


def steam_big_picture_argv():
    if IS_WINDOWS:
        return [steam_exe(), "-gamepadui"]
    return ["flatpak", "run", LINUX_STEAM_APP, "-gamepadui"]


# ---------------------------------------------------------------- other programs
def _first_file(paths):
    return next((p for p in paths if p and os.path.isfile(p)), None)


def chrome_argv():
    """Google Chrome (used for copy-protected video sites).  None if it isn't installed."""
    if IS_WINDOWS:
        import winreg
        exe = (_win_reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", "")
               or _win_reg(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", ""))
        exe = _first_file([exe] + [os.path.join(os.environ.get(v, ""), r"Google\Chrome\Application\chrome.exe")
                                   for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")])
        if exe:
            return [exe]
        edge = _first_file([os.path.join(os.environ.get(v, ""), r"Microsoft\Edge\Application\msedge.exe")
                            for v in ("ProgramFiles(x86)", "ProgramFiles")])
        return [edge] if edge else None  # Edge also plays Netflix etc. and has the same --app mode
    return ["flatpak", "run", "com.google.Chrome"]


def nvidia_settings_argv():
    """NVIDIA's own settings program, or None."""
    if IS_WINDOWS:
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        exe = _first_file([os.path.join(pf, r"NVIDIA Corporation\NVIDIA App\CEF\NVIDIA App.exe"),
                           os.path.join(pf, r"NVIDIA Corporation\Control Panel Client\nvcplui.exe")])
        return [exe] if exe else None
    import shutil
    return ["nvidia-settings"] if shutil.which("nvidia-settings") else None


def nvidia_settings_name():
    return "NVIDIA App" if IS_WINDOWS else "NVIDIA X Server Settings"


def nv_logo():
    """The NVIDIA logo the driver installs, if there is one (else gpuos draws its own mark)."""
    if IS_WINDOWS:
        return None
    return "/usr/share/pixmaps/nvidia-settings.png"


def system_settings_uri(page):
    """Windows Settings pages that replace the Linux-only Display / Sound / Network pages."""
    return {"display": "ms-settings:display", "sound": "ms-settings:sound",
            "network": "ms-settings:network-status", "about": "ms-settings:about"}.get(page, "ms-settings:")


def platform_name():
    if IS_WINDOWS:
        import platform
        rel, build = platform.release(), platform.version()
        try:
            if int(build.split(".")[-1]) >= 22000:
                rel = "11"  # Windows 11 still reports release "10"
        except ValueError:
            pass
        return f"Windows {rel}"
    try:
        info = dict(re.findall(r'^(\w+)="?([^"\n]*)"?', open("/etc/os-release").read(), re.M))
        return info.get("PRETTY_NAME", "Linux")
    except OSError:
        return "Linux"
