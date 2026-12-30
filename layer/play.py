#!/usr/bin/env python3
"""play — gamer layer v0 (user space, no root).

  play.py status                         show cores and which running apps could be demoted
  play.py run [--demote NAME ...] -- CMD  run CMD as a game:
        * the game runs on the P-cores in its own systemd scope at top CPU and IO priority
        * running app scopes whose name matches NAME get moved to the E-cores at low priority
        * everything is put back when the game exits (also on Ctrl+C)

Safety: only app scopes you name are touched, and any scope containing a protected
process (see PROTECTED below: java, python, cron, plus your own list) is skipped no matter what.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import time

DEFAULT_DEMOTE = ["spotify", "discover"]
# Processes game mode must never touch. Built-in defaults, plus one regular expression per line in
# ~/.config/gpuos/protected.txt (kept on your PC, not in the repository) for your own important apps.
PROTECTED_DEFAULTS = [r"java", r"python", r"cron", r"claude", r"sshd", r"systemd"]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hostos  # noqa: E402  (platform layer)

PROTECTED_FILE = hostos.config_path("protected.txt")  # ~/.config/gpuos on Linux, %APPDATA%\gpuos on Windows


def _load_protected():
    extra = []
    try:
        for line in open(PROTECTED_FILE):
            line = line.strip()
            if line and not line.startswith("#"):
                extra.append(line)
    except OSError:
        pass
    return PROTECTED_DEFAULTS + extra


PROTECTED = _load_protected()
BG_WEIGHT = "10"
GAME_WEIGHT = "1000"


def cpus(path):
    try:
        out = set()
        for part in open(path).read().strip().split(","):
            a, _, b = part.partition("-")
            out.update(range(int(a), int(b or a) + 1))
        return sorted(out)
    except OSError:
        return []


P_CORES = cpus("/sys/devices/cpu_core/cpus") or list(range(os.cpu_count()))
E_CORES = cpus("/sys/devices/cpu_atom/cpus")


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def running_scopes():
    out = sh("systemctl", "--user", "list-units", "--type=scope,service", "--state=running", "--no-legend", "--plain")
    return [line.split()[0] for line in out.splitlines() if line.strip()]


def scope_pids(unit):
    cg = sh("systemctl", "--user", "show", "-p", "ControlGroup", "--value", unit)
    pids = []
    if not cg:
        return pids
    for root, _dirs, files in os.walk(f"/sys/fs/cgroup{cg}"):  # include nested cgroups
        if "cgroup.procs" in files:
            try:
                pids += [int(p) for p in open(os.path.join(root, "cgroup.procs")).read().split()]
            except OSError:
                pass
    return pids


def cmdline(pid):
    try:
        return open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


def protected_reason(pids):
    if not pids:
        return "no processes visible, can't check it"
    for pid in pids:
        cl = cmdline(pid)
        for pat in PROTECTED:
            if re.search(pat, cl, re.I):
                return f"pid {pid} matches protected '{pat}'"
    return None


def candidates(names):
    found = []
    for unit in running_scopes():
        if not unit.startswith("app-"):
            continue
        if not any(n.lower() in unit.lower() for n in names):
            continue
        pids = scope_pids(unit)
        found.append((unit, pids, protected_reason(pids)))
    return found


def tids(pid):
    try:
        return [int(t) for t in os.listdir(f"/proc/{pid}/task")]
    except OSError:
        return []


class Demotion:
    def __init__(self):
        self.weights = {}    # unit -> original CPUWeight value
        self.affinity = {}   # tid -> original affinity

    def apply(self, unit, pids):
        orig = sh("systemctl", "--user", "show", "-p", "CPUWeight", "--value", unit)
        self.weights[unit] = "" if orig in ("", "[not set]") else orig
        subprocess.run(["systemctl", "--user", "set-property", "--runtime", unit, f"CPUWeight={BG_WEIGHT}"], check=False)
        if E_CORES:
            for pid in pids:
                for t in tids(pid):
                    try:
                        self.affinity.setdefault(t, os.sched_getaffinity(t))
                        os.sched_setaffinity(t, E_CORES)
                    except OSError:
                        pass

    def restore(self):
        for unit, w in self.weights.items():
            subprocess.run(["systemctl", "--user", "set-property", "--runtime", unit, f"CPUWeight={w}"], check=False)
        for t, aff in self.affinity.items():
            try:
                os.sched_setaffinity(t, aff)
            except OSError:
                pass  # thread has exited
        self.weights.clear()
        self.affinity.clear()


def cmd_status(args):
    print(f"P-cores: {P_CORES}\nE-cores: {E_CORES or 'none'}")
    names = args.demote or DEFAULT_DEMOTE
    print(f"Demote list: {names}")
    for unit, pids, why in candidates(names):
        print(f"  {'SKIP (protected: ' + why + ')' if why else 'would demote'}  {unit}  pids={pids}")


def _ppids():
    """pid -> parent pid for every process we can read."""
    out = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                stat = open(f"/proc/{d}/stat").read()
                out[int(d)] = int(stat.rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                pass
    return out


def argv(pid):
    try:
        return open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace").split("\0")
    except OSError:
        return []


def steam_appid_of(pid):
    """AppId if this process is Steam's game wrapper ('reaper SteamLaunch AppId=N -- game...'), else None."""
    a = argv(pid)
    if not a or not os.path.basename(a[0]).startswith("reaper") or "SteamLaunch" not in a:
        return None
    for x in a:
        if x.startswith("AppId="):
            return x[6:]
    return None


def _steam_game_pids(appid):
    """The Steam 'reaper' process for this AppId and everything below it."""
    tree = _ppids()
    roots = [p for p in tree if steam_appid_of(p) == str(appid)]
    found, frontier = set(roots), list(roots)
    while frontier:
        parent = frontier.pop()
        for pid, pp in tree.items():
            if pp == parent and pid not in found:
                found.add(pid); frontier.append(pid)
    return found


def running_steam_games():
    """{appid: set of pids} for every Steam game running right now (found by Steam's 'reaper' wrapper)."""
    games = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            appid = steam_appid_of(int(d))
            if appid and appid not in games:
                games[appid] = _steam_game_pids(appid)
    return games


def pin_to_pcores(pids):
    for pid in pids:
        for t in tids(pid):
            try:
                os.sched_setaffinity(t, P_CORES)
            except OSError:
                pass


def run_steam_game(appid, launch_cmd, start_timeout=180):
    """Steam starts games itself, so the game is not our child. Ask Steam to start it,
    wait for the game's process tree to appear, keep it pinned to the P-cores, and
    return once it has exited."""
    subprocess.Popen(launch_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    print(f"[play] asked Steam to start app {appid}; waiting for the game process…", flush=True)
    t0, seen = time.time(), False
    while True:
        pids = _steam_game_pids(appid)
        if pids:
            if not seen:
                print(f"[play] game running ({len(pids)} processes) -> pinned to P-cores", flush=True)
            seen = True
            for pid in pids:
                for t in tids(pid):
                    try:
                        os.sched_setaffinity(t, P_CORES)
                    except OSError:
                        pass
        elif seen:
            print("[play] game exited", flush=True)
            return 0
        elif time.time() - t0 > start_timeout:
            print("[play] the game never started (timed out waiting for Steam)", flush=True)
            return 1
        time.sleep(2)


def cmd_run(args):
    if not args.cmd:
        sys.exit("give a command after --")
    names = args.demote or DEFAULT_DEMOTE
    dem = Demotion()
    for unit, pids, why in candidates(names):
        if why:
            print(f"[play] skipping {unit}: {why}")
            continue
        dem.apply(unit, pids)
        print(f"[play] demoted {unit} -> E-cores, CPUWeight={BG_WEIGHT}")
    unit = f"gamer-{int(time.time())}"
    game = ["systemd-run", "--user", "--scope", "--quiet", f"--unit={unit}",
            "-p", f"CPUWeight={GAME_WEIGHT}", "-p", f"IOWeight={GAME_WEIGHT}",
            "taskset", "-c", ",".join(map(str, P_CORES)), *args.cmd]
    old_int = signal.signal(signal.SIGINT, signal.SIG_IGN)  # let the game handle Ctrl+C; we still restore
    try:
        if args.steam_appid:
            rc = run_steam_game(args.steam_appid, args.cmd)
        else:
            rc = subprocess.call(game)
    finally:
        signal.signal(signal.SIGINT, old_int)
        dem.restore()
        print("[play] restored background apps")
    sys.exit(rc)


def main():
    if not hostos.FEATURES["game_mode"]:
        sys.exit(f"play: game mode is not available on {hostos.platform_name()} yet")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="sub", required=True)
    s = sub.add_parser("status"); s.add_argument("--demote", nargs="*")
    r = sub.add_parser("run"); r.add_argument("--demote", nargs="*")
    r.add_argument("--steam-appid", help="CMD asks Steam to start this app; wait for and pin the game itself")
    r.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.sub == "run" and a.cmd and a.cmd[0] == "--":
        a.cmd = a.cmd[1:]
    {"status": cmd_status, "run": cmd_run}[a.sub](a)


if __name__ == "__main__":
    main()
