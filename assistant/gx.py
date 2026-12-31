#!/usr/bin/env python3
"""gx — the gpuos assistant, powered by NVIDIA Nemotron 3 Ultra (hosted NVIDIA API).

  gx.py                 interactive chat
  gx.py "question"      one-shot question
  gx.py --selftest      run the local tools without calling the API
  gx.py --models        list Nemotron models your key can use
  gx.py play NAME|CMD   launch a library game (or any command) straight into game mode
  gx.py games           list the game library
  gx.py shell           open the gpuos Shell window

API key: env NVIDIA_API_KEY, or the file ~/.config/gpuos/nvidia_api_key (chmod 600).
What is sent to NVIDIA: your messages and the tool results below (hardware stats,
app unit names). Never file contents or process command lines.
"""
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "layer"))
import hostos  # noqa: E402  (everything platform-specific: Linux or Windows)
import play  # noqa: E402  (gamer layer: cores, app scopes, protection rules)

API = "https://integrate.api.nvidia.com/v1"
PRIMARY = "nvidia/nemotron-3-ultra-550b-a55b"
FALLBACK = "nvidia/nemotron-3.5-super-vl-120b-a12b"
# GX_MODEL pins one model; otherwise try Ultra first and fall back to Super if the
# account can't use Ultra yet (NVIDIA answers 404 "Not found for account").
MODELS = [os.environ["GX_MODEL"]] if os.environ.get("GX_MODEL") else [PRIMARY, FALLBACK]
MODEL = MODELS[0]
KEY_FILE = hostos.config_path("nvidia_api_key")
PLAY = os.path.join(HERE, "..", "layer", "play.py")

SYSTEM = """You are gx, the built-in assistant of gpuos, a gaming-focused layer on this """ + hostos.platform_name() + """ PC
(NVIDIA GPU; on Intel hybrid CPUs, games use the fast P-cores and background apps the E-cores).
Help the user game: check hardware, explain performance, suggest settings, and launch games (including Steam games) in game mode.
GPU power-limit changes are made by the user on the GPU TUNING page; you can read the tuning state but not change it.
Use tools to get real numbers instead of guessing. Game mode puts the game on the P-cores at top priority and
moves named background apps to the E-cores at low priority, restoring them afterwards. Protected processes
(the user's protected-apps list) are never touched. Launching a game always asks the
user to confirm. Be brief and plain; say when you are unsure."""
if not hostos.FEATURES["game_mode"]:
    SYSTEM += ("\nOn this PC (" + hostos.platform_name() + ") gpuos game mode is not available yet: games start "
               "normally, without core pinning or app demotion. Say so if the user asks about game mode.")

TOOLS = [
    {"type": "function", "function": {
        "name": "system_status",
        "description": "Current GPU (load, VRAM, temperature, power, clocks), CPU load, and RAM use.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_apps",
        "description": "Running desktop apps/services (unit names only) and whether game mode may touch each.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "game_mode_preview",
        "description": "Show which running apps game mode would demote for the given name filters.",
        "parameters": {"type": "object", "properties": {
            "demote": {"type": "array", "items": {"type": "string"},
                       "description": "app name filters, e.g. ['spotify','chromium']"}}}}},
    {"type": "function", "function": {
        "name": "gpu_tuning",
        "description": "NVIDIA GPU tuning state: power limit (current/default/min/max), persistence mode, clocks, fan, P-state.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_games",
        "description": "Games in the gpuos library, including installed Steam games.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "launch_game",
        "description": "Launch a game command in game mode. The user must confirm in the terminal first.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string", "description": "a game name from list_games, or the shell command that starts the game"},
            "demote": {"type": "array", "items": {"type": "string"}}},
            "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "engine_bench",
        "description": "Run the BloodGPUOS engine test (Blood code calling CUDA): moves N objects for F frames on the GPU "
                       "and on one CPU core, reports microseconds per frame and whether GPU and CPU results match.",
        "parameters": {"type": "object", "properties": {
            "entities": {"type": "integer", "description": "number of objects, default 1048576"},
            "frames": {"type": "integer", "description": "frames to run, default 600"}}}}},
]


# ---------------- tools (run locally) ----------------

def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):  # e.g. nvidia-smi missing (no NVIDIA driver)
        return ""


def t_system_status(_):
    gpu = sh(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,"
              "power.draw,clocks.gr,clocks.mem", "--format=csv,noheader,nounits"])
    g = [x.strip() for x in gpu.split(",")] if gpu else []
    out = {"cpu": hostos.cpu_status(), "ram_mb": hostos.ram_mb()}
    if len(g) == 8:
        out["gpu"] = {"name": g[0], "util_pct": g[1], "vram_used_mb": g[2], "vram_total_mb": g[3],
                      "temp_c": g[4], "power_w": g[5], "core_mhz": g[6], "mem_mhz": g[7]}
    return out


def t_list_apps(_):
    if not hostos.FEATURES["game_mode"]:
        return {"apps": [], "note": "game mode is not available on " + hostos.platform_name() + " yet"}
    apps = []
    for unit in play.running_scopes():
        if not unit.startswith("app-"):
            continue
        why = play.protected_reason(play.scope_pids(unit))
        apps.append({"unit": unit, "game_mode_can_touch": why is None, "reason": "protected" if why else ""})
    return {"apps": apps}


def t_game_mode_preview(args):
    if not hostos.FEATURES["game_mode"]:
        return {"note": "game mode is not available on " + hostos.platform_name() + " yet; games start normally"}
    names = args.get("demote") or play.DEFAULT_DEMOTE
    rows = [{"unit": u, "action": "skip (protected)" if why else "demote"} for u, _p, why in play.candidates(names)]
    return {"p_cores": play.P_CORES, "e_cores": play.E_CORES, "filters": names, "matches": rows}


def confirm_terminal(cmd, demote):
    print(f"\n  gx wants to launch:  {cmd}\n  demoting apps matching: {demote}")
    try:
        return input("  Launch in game mode? [y/N] ").strip().lower() == "y"
    except EOFError:
        return False


CONFIRM = confirm_terminal  # the window app swaps in a dialog


def game_command(cmd, demote, steam_appid=None):
    if not hostos.FEATURES["game_mode"]:  # no game mode on this platform yet: start the game as it is
        return hostos.split_command(cmd)
    if steam_appid:  # Steam starts the game itself; play.py waits for and pins the game process
        return [sys.executable, PLAY, "run", "--steam-appid", str(steam_appid), "--demote", *demote, "--", *shlex.split(cmd)]
    return [sys.executable, PLAY, "run", "--demote", *demote, "--", *hostos.shell_argv(cmd)]


def run_game(cmd, demote=None, capture=False, steam_appid=None):
    """Run cmd in game mode. Returns exit code, or (exit code, output) when capture=True."""
    argv = game_command(cmd, demote or play.DEFAULT_DEMOTE, steam_appid)
    if capture:
        r = subprocess.run(argv, capture_output=True, text=True)
        return r.returncode, (r.stdout + r.stderr).strip()
    return subprocess.call(argv)


def t_launch_game(args):
    cmd = args.get("command", "").strip()
    demote = args.get("demote") or play.DEFAULT_DEMOTE
    if not cmd:
        return {"error": "no command given"}
    g = find_game(cmd)  # a library name (incl. Steam games) or a raw command
    if g and g.get("type") in ("web", "app"):
        return {"launched": False, "reason": f"{g['name']} is an app, not a game: open it from its tile in the gpuos library"}
    if g:
        cmd = g["command"]
    if not CONFIRM(cmd, demote):
        return {"launched": False, "reason": "user declined"}
    rc, out = run_game(cmd, demote, capture=True, steam_appid=g.get("steam_appid") if g else None)
    return {"launched": True, "exit_code": rc, "output_tail": out[-800:]}


def t_engine_bench(a):
    if not os.path.exists(ENGINE):
        return {"error": "engine not built: run engine/build.sh (needs nvcc, Blood and Clang)"}
    n = max(1, min(int(a.get("entities") or 1048576), 1 << 26))
    f = max(1, min(int(a.get("frames") or 600), 100000))
    try:
        r = subprocess.run([ENGINE, str(n), str(f)], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": str(e)}
    return {"exit_code": r.returncode, "results_match": r.returncode == 0, "output": r.stdout.strip()[-1500:]}


# ---------------- game library (shared with the gpuos Shell window) ----------------

ENGINE = os.path.normpath(os.path.join(HERE, "..", "engine", "bloodgpu"))  # built by engine/build.sh
GAMES_FILE = hostos.config_path("games.json")
DEMO_GAMES = [
    {"name": "Frame Benchmark", "command": os.path.normpath(os.path.join(HERE, "..", "layer", "framebench")) + " 1500 2700000"},
    {"name": "GPU Job System", "command": os.path.normpath(os.path.join(HERE, "..", "jobs")) + " 16384 5000 64"},
    {"name": "Blood CUDA Engine", "command": ENGINE + " 1048576 600"},
]


def load_games():
    try:
        return json.load(open(GAMES_FILE))
    except (OSError, ValueError):
        return list(DEMO_GAMES)


def save_games(games):
    os.makedirs(os.path.dirname(GAMES_FILE), exist_ok=True)
    json.dump(games, open(GAMES_FILE, "w"), indent=1)


# ---------------- Steam (Flatpak) ----------------

STEAM_ROOT = hostos.steam_root()
NOT_GAMES = re.compile(r"Proton|Steam Linux Runtime|Steamworks|Redistributable|SteamVR", re.I)


def steam_installed():
    return hostos.steam_installed()


def steam_libraries():
    libs = [STEAM_ROOT]
    try:
        vdf = open(os.path.join(STEAM_ROOT, "steamapps", "libraryfolders.vdf"), errors="replace").read()
        libs += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', vdf)]  # Windows: "D:\\Games"
    except OSError:
        pass
    return list(dict.fromkeys(libs))


def steam_art(appid):
    base = os.path.join(STEAM_ROOT, "appcache", "librarycache", str(appid))
    found = {}
    for root, _d, files in os.walk(base):
        for f in files:
            found.setdefault(f, os.path.join(root, f))
    for want in ("library_header.jpg", "library_hero.jpg", "library_capsule.jpg"):
        if want in found:
            return found[want]
    jpgs = [v for k, v in found.items() if k.endswith(".jpg")]
    return jpgs[0] if jpgs else ""


def steam_games():
    games = []
    if not steam_installed():
        return games
    for lib in steam_libraries():
        d = os.path.join(lib, "steamapps")
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if not (f.startswith("appmanifest_") and f.endswith(".acf")):
                continue
            try:
                txt = open(os.path.join(d, f), errors="replace").read()
            except OSError:
                continue
            appid = re.search(r'"appid"\s+"(\d+)"', txt); name = re.search(r'"name"\s+"([^"]+)"', txt)
            if appid and name and not NOT_GAMES.search(name.group(1)):
                games.append({"name": name.group(1), "steam_appid": appid.group(1), "art": steam_art(appid.group(1)),
                              "command": hostos.steam_game_command(appid.group(1))})
    return games


def all_games():
    mine = load_games()
    names = {g["name"].lower() for g in mine}
    return mine + [g for g in steam_games() if g["name"].lower() not in names]


def steam_big_picture():
    hostos.spawn(hostos.steam_big_picture_argv())


# ---------------- NVIDIA GPU tuning ----------------

TUNE_FIELDS = ["power.limit", "power.default_limit", "power.min_limit", "power.max_limit", "persistence_mode",
               "power.draw", "clocks.gr", "clocks.max.gr", "clocks.mem", "clocks.max.mem", "temperature.gpu",
               "fan.speed", "pstate"]


def gpu_tuning():
    out = sh(["nvidia-smi", f"--query-gpu={','.join(TUNE_FIELDS)}", "--format=csv,noheader,nounits"]).splitlines()
    vals = [v.strip() for v in out[0].split(",")] if out else []
    if len(vals) != len(TUNE_FIELDS):  # no NVIDIA driver running (e.g. in a VM): nvidia-smi prints an error
        return {}
    return dict(zip(TUNE_FIELDS, vals))


def tuning_command(action, value=None):
    """Command to change a GPU setting. Needs admin rights: a password prompt (pkexec) on Linux,
    a UAC prompt on Windows.  Settings last until reboot."""
    t = gpu_tuning()
    lo, hi, default = float(t["power.min_limit"]), float(t["power.max_limit"]), float(t["power.default_limit"])
    if action == "power":
        w = int(max(lo, min(hi, float(value))))
        return hostos.admin_argv([["nvidia-smi", "-pl", str(w)]])
    if action == "persist":
        return hostos.admin_argv([["nvidia-smi", "-pm", "1" if value else "0"]])
    if action == "reset":
        return hostos.admin_argv([["nvidia-smi", "-pl", str(int(default))], ["nvidia-smi", "-rgc"]])
    raise ValueError(action)


def t_gpu_tuning(_):
    return gpu_tuning()


def find_game(name):
    for g in all_games():
        if g["name"].lower() == name.lower():
            return g
    return None


TOOL_FUNCS = {"system_status": t_system_status, "list_apps": t_list_apps, "gpu_tuning": lambda a: t_gpu_tuning(a),
              "list_games": lambda a: {"games": [{"name": g["name"], "steam": bool(g.get("steam_appid")),
                                                "kind": "app" if g.get("type") in ("web", "app") else "game"} for g in all_games()]},
              "game_mode_preview": t_game_mode_preview, "launch_game": t_launch_game,
              "engine_bench": t_engine_bench}


# ---------------- API ----------------

ENV_FILE = os.path.join(HERE, "..", ".env")


def key_from_env_file(path):
    """Accept a bare nvapi- key, or NVIDIA_API_KEY=... / any VAR=nvapi-... line."""
    if not os.path.exists(path):
        return ""
    for line in open(path):
        line = line.strip().strip("'\"")
        if not line or line.startswith("#"):
            continue
        val = line.split("=", 1)[1].strip().strip("'\"") if "=" in line else line
        if val.startswith("nvapi-"):
            return val
    return ""


def api_key():
    k = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not k and os.path.exists(KEY_FILE):
        k = open(KEY_FILE).read().strip()
    if not k:
        k = key_from_env_file(ENV_FILE)
    if not k:
        sys.exit("No NVIDIA API key. Get one free at https://build.nvidia.com, then save it to\n"
                 f"  {KEY_FILE}  (chmod 600), or set NVIDIA_API_KEY.")
    return k


class ModelUnavailable(Exception):
    pass


def call(path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {api_key()}",
                                          "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        if e.code == 404 and body and "Not found for account" in detail:
            raise ModelUnavailable(detail)
        sys.exit(f"NVIDIA API error {e.code}: {detail}")
    except urllib.error.URLError as e:
        sys.exit(f"Could not reach the NVIDIA API: {e.reason}")


def clean(text):
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def complete(messages):
    """One chat request, falling back down MODELS when a model isn't enabled for this account."""
    global MODEL
    while True:
        try:
            return call("/chat/completions", {"model": MODEL, "messages": messages, "tools": TOOLS,
                                              "temperature": 0.3, "max_tokens": 2048})
        except ModelUnavailable:
            i = MODELS.index(MODEL)
            if i + 1 >= len(MODELS):
                sys.exit(f"{MODEL} isn't enabled for this NVIDIA account, and there is no fallback left.")
            print(f"  · {MODEL.split('/')[-1]} not enabled for this account yet, using "
                  f"{MODELS[i + 1].split('/')[-1]}", file=sys.stderr)
            MODEL = MODELS[i + 1]


def ask(messages):
    """Send the conversation, run any tool calls, return the final reply text."""
    for _ in range(6):  # at most 6 tool rounds per question
        resp = complete(messages)
        msg = resp["choices"][0]["message"]
        calls = msg.get("tool_calls") or []
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         **({"tool_calls": calls} if calls else {})})
        if not calls:
            return clean(msg.get("content"))
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            print(f"  · {name}", file=sys.stderr)
            fn = TOOL_FUNCS.get(name)
            result = fn(args) if fn else {"error": f"unknown tool {name}"}
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(result)})
    return "(stopped after too many tool calls)"


def cli_play(rest):
    """gx play [--demote=a,b] <game name | command ...>"""
    demote = None
    if rest and rest[0].startswith("--demote="):
        demote = [x for x in rest[0].split("=", 1)[1].split(",") if x]
        rest = rest[1:]
    if not rest:
        names = ", ".join(g["name"] for g in load_games())
        sys.exit(f"usage: gx play [--demote=app1,app2] <game name or command>\nlibrary: {names}")
    target = " ".join(rest)
    g = find_game(target)
    if g and g.get("type") in ("web", "app"):
        sys.exit(f"{g['name']} is an app: open it from its tile in the gpuos library.")
    cmd = g["command"] if g else target
    print(f"[gx] {'playing ' + g['name'] if g else 'running'} in game mode: {cmd}", flush=True)
    sys.exit(run_game(cmd, demote, steam_appid=g.get("steam_appid") if g else None))


def main():
    args = sys.argv[1:]
    if args[:1] == ["play"]:
        cli_play(args[1:])
    if args[:1] == ["games"]:
        for g in all_games():
            kind = "[Steam] " if g.get("steam_appid") else "[App] " if g.get("type") in ("web", "app") else ""
            print(f"{g['name']:24s} {kind}{g.get('url') or g.get('command', '')}")
        return
    if args[:1] == ["shell"]:
        bindir = ("Scripts", "pythonw.exe") if hostos.IS_WINDOWS else ("bin", "python")
        venv_py = os.path.join(HERE, "..", ".venv", *bindir)  # has PySide6
        py = venv_py if os.path.exists(venv_py) else sys.executable
        shell = os.path.join(HERE, "..", "shell", "gpuos_shell.py")
        if hostos.IS_WINDOWS:  # execv on Windows starts a new process anyway; let it run on its own
            hostos.spawn([py, shell]); return
        os.execv(py, [py, shell])
    if args[:1] == ["--selftest"]:
        for name in ("system_status", "list_apps", "game_mode_preview"):
            print(f"== {name}\n{json.dumps(TOOL_FUNCS[name]({}), indent=1)}")
        return
    if args[:1] == ["--models"]:
        ids = sorted(m["id"] for m in call("/models")["data"] if "nemotron" in m["id"].lower())
        print("\n".join(ids))
        return
    messages = [{"role": "system", "content": SYSTEM}]
    if args:
        messages.append({"role": "user", "content": " ".join(args)})
        print(ask(messages))
        return
    print(f"gx — gpuos assistant (tries {MODEL}{', falls back to ' + FALLBACK if len(MODELS) > 1 else ''}). "
          "Ctrl+D or 'exit' to quit.")
    while True:
        try:
            q = input("\nyou › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if q in ("exit", "quit"):
            break
        if q:
            messages.append({"role": "user", "content": q})
            print(f"\ngx › {ask(messages)}")


if __name__ == "__main__":
    main()
