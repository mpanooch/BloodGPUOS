"""gpuos window management — tab apps, full-screen apps and the Meta+Esc "back to gpuos" key, via KWin.

Wayland doesn't let one app embed another's window, but KWin (the compositor under both the
KDE desktop and the gpuos session) can place, hide, raise and close windows. So:

  * a small persistent KWin script reports window open/close/title changes to gpuos over D-Bus
    (service org.gpuos.Shell, object /Shell) and registers the Meta+Esc shortcut;
  * gpuos sends KWin short one-shot scripts that apply the window state.

gpuos itself is full screen and kept *below* other windows (like a desktop), so KWin never puts it
over the apps it manages, even while it has focus.

Two kinds of managed windows:
  tab   — fitted inside the gpuos page frame without a title bar; hidden when another tab is selected
  full  — full screen on top of gpuos (library apps like Netflix); listed in the RUNNING strip

Only windows that gpuos launched itself (matched by app class within 30 s of launching) are managed.
Every other window on the desktop is left alone.
"""
import json
import os
import time

from PySide6.QtCore import ClassInfo, QObject, QTimer, Signal, Slot
from PySide6.QtDBus import QDBusConnection, QDBusInterface

SERVICE, PATH, IFACE = "org.gpuos.Shell", "/Shell", "org.gpuos.Shell"
CACHE = os.path.expanduser("~/.cache/gpuos/kwin")
WATCHER_NAME = f"gpuos-wm-watcher-{os.getpid()}"   # unique per run; the last name is saved so a crashed run's watcher gets removed
WATCHER_LAST = os.path.join(CACHE, "watcher.name")
HOME_KEY = "Meta+Escape"

WATCHER_JS = """
print("gpuos-wm watcher started");
function report(w) {
  if (!w.normalWindow) return;
  callDBus("%(s)s", "%(p)s", "%(i)s", "windowAdded", String(w.internalId), String(w.resourceClass), String(w.caption), String(w.pid));
  w.captionChanged.connect(function () {
    callDBus("%(s)s", "%(p)s", "%(i)s", "captionChanged", String(w.internalId), String(w.caption));
  });
  w.fullScreenChanged.connect(function () {
    callDBus("%(s)s", "%(p)s", "%(i)s", "fullscreenChanged", String(w.internalId), w.fullScreen ? "1" : "0");
  });
}
workspace.windowAdded.connect(report);
workspace.windowRemoved.connect(function (w) {
  callDBus("%(s)s", "%(p)s", "%(i)s", "windowRemoved", String(w.internalId));
});
registerShortcut("gpuos-home", "gpuos: back to gpuos", "%(k)s", function () {
  callDBus("%(s)s", "%(p)s", "%(i)s", "homePressed");
});
""" % {"s": SERVICE, "p": PATH, "i": IFACE, "k": HOME_KEY}

APPLY_JS = """
const S = %s;
let shell = null;
for (const w of workspace.windowList()) if (w.normalWindow && String(w.resourceClass) === "gpuos") shell = w;
// gpuos stays below other windows only while a tab app is showing; otherwise it's in front of everything
if (shell) { shell.keepAbove = false; shell.keepBelow = !!S.shell_below; }
for (const w of workspace.windowList()) {
  const id = String(w.internalId);
  if (S.close.indexOf(id) >= 0) { w.closeWindow(); continue; }
  if (S.release.indexOf(id) >= 0) { w.keepAbove = false; w.noBorder = false; w.minimized = false; w.fullScreen = false; continue; }
  if (S.pids_min.indexOf(w.pid) >= 0) { w.minimized = true; continue; }
  if (S.pids_front.indexOf(w.pid) >= 0) { w.minimized = false; workspace.activeWindow = w; continue; }
  if (S.fulls.indexOf(id) >= 0) {
    if (S.home) { w.minimized = true; continue; }
    if (id === S.front) { w.minimized = false; w.fullScreen = true; workspace.activeWindow = w; }
    continue;
  }
  if (S.tabs.indexOf(id) < 0) continue;
  w.noBorder = true;
  w.keepAbove = false;
  if (id === S.active && shell) {
    const g = shell.clientGeometry;
    if (w.fullScreen) w.fullScreen = false;
    w.setMaximize(false, false);
    w.minimized = false;
    w.frameGeometry = {x: g.x + S.rect[0], y: g.y + S.rect[1], width: S.rect[2], height: S.rect[3]};
    workspace.activeWindow = w;
  } else {
    w.minimized = true;
  }
}
if (shell && S.home && !S.active) workspace.activeWindow = shell;
"""


@ClassInfo({"D-Bus Interface": IFACE})
class WmBridge(QObject):
    """Receives window events from the KWin watcher script, and commands from other programs."""
    added = Signal(str, str, str, str)
    removed = Signal(str)
    caption = Signal(str, str)
    home = Signal()
    fullscreen = Signal(str, bool)
    open_app = Signal(str)
    select_tab = Signal(str)
    close_tab = Signal(str)

    @Slot(str, str, str, str)
    def windowAdded(self, wid, cls, cap, pid):
        self.added.emit(wid, cls, cap, pid)

    @Slot(str)
    def windowRemoved(self, wid):
        self.removed.emit(wid)

    @Slot(str, str)
    def captionChanged(self, wid, cap):
        self.caption.emit(wid, cap)

    @Slot(str, str)
    def fullscreenChanged(self, wid, on):
        self.fullscreen.emit(wid, on == "1")

    @Slot()
    def homePressed(self):
        """Meta+Esc: back to gpuos."""
        self.home.emit()

    @Slot(str)
    def openApp(self, name):
        """e.g. qdbus6 org.gpuos.Shell /Shell org.gpuos.Shell.openApp Terminal"""
        self.open_app.emit(name)

    @Slot(str)
    def closeTab(self, name):
        """Close the app in the tab (or RUNNING chip) whose title starts with name."""
        self.close_tab.emit(name)

    @Slot(str)
    def selectTab(self, name):
        """Select a tab by its title prefix, e.g. LIBRARY or TERMINAL."""
        self.select_tab.emit(name)


class KWinTabs(QObject):
    """Owns the D-Bus service and the watcher script, and pushes window state to KWin."""
    claimed = Signal(str, str, str, str)   # wid, app label, caption, mode ("tab" or "full")
    gone = Signal(str)                     # wid
    retitled = Signal(str, str)            # wid, caption
    left_fullscreen = Signal(str)          # a full-screen app was taken out of full screen (e.g. F11)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ok = False
        self.pending = []        # (label, class substrings, deadline, mode)
        self.tabs = []           # window ids shown in the tab area
        self.fulls = []          # window ids of full-screen apps
        self.n = 0
        os.makedirs(CACHE, exist_ok=True)
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return
        self.bridge = WmBridge()
        if not bus.registerService(SERVICE):
            return  # another gpuos is running and owns the windows
        bus.registerObject(PATH, self.bridge, QDBusConnection.ExportAllSlots)
        self.bridge.added.connect(self._added)
        self.bridge.removed.connect(self._removed)
        self.bridge.fullscreen.connect(lambda wid, on: (wid in self.fulls and not on) and self.left_fullscreen.emit(wid))
        self.bridge.caption.connect(lambda wid, cap: (wid in self.tabs or wid in self.fulls) and self.retitled.emit(wid, cap))
        self.kwin = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", bus)
        if not self.kwin.isValid():
            return
        try:  # remove a watcher left behind by a crashed run
            stale = open(WATCHER_LAST).read().strip()
            if stale:
                self._unload(stale)
        except OSError:
            pass
        for old in ("gpuos-wm-watcher",):  # name used by earlier versions
            self._unload(old)
        for f in os.listdir(CACHE):  # old per-run watcher files
            if f.startswith("watcher-") and f.endswith(".js"):
                try:
                    os.remove(os.path.join(CACHE, f))
                except OSError:
                    pass
        path = os.path.join(CACHE, f"watcher-{os.getpid()}.js")  # a fresh path each run, so KWin can't reuse an old copy
        open(path, "w").write(WATCHER_JS)
        self.ok = self._run(path, WATCHER_NAME, unload_after=False)
        if self.ok:
            open(WATCHER_LAST, "w").write(WATCHER_NAME)

    # ---- KWin script plumbing ----
    def _unload(self, name):
        self.kwin.call("unloadScript", name)

    def _run(self, path, name, unload_after=True):
        reply = self.kwin.call("loadScript", path, name)
        args = reply.arguments()
        if not args or int(args[0]) < 0:
            return False
        if os.environ.get("GPUOS_DEBUG"):
            print(f"[wm] loaded {name}", flush=True)
        # KWin's per-script object numbers shift as scripts are unloaded, so "run ScriptN" can hit the
        # wrong script. start() runs every loaded script that isn't running yet, which is exactly ours.
        self.kwin.call("start")
        if unload_after:
            QTimer.singleShot(1500, lambda: self._unload(name))
        return True

    def apply(self, active=None, rect=(0, 0, 800, 600), close=(), release=(), front="", home=False,
              pids_min=(), pids_front=(), shell_below=True):
        if not self.ok:
            return
        self.n += 1
        state = {"tabs": self.tabs, "fulls": self.fulls, "active": active or "", "rect": [int(v) for v in rect],
                 "close": list(close), "release": list(release), "front": front or "", "home": bool(home),
                 "pids_min": [int(p) for p in pids_min], "pids_front": [int(p) for p in pids_front],
                 "shell_below": bool(shell_below)}
        name = f"gpuos-apply-{os.getpid()}-{self.n}"
        path = os.path.join(CACHE, f"apply-{self.n % 20}.js")
        open(path, "w").write(APPLY_JS % json.dumps(state))
        self._run(path, name)

    # ---- launches and window events ----
    def expect(self, label, classes, mode="tab"):
        """An app was just launched from gpuos: its next matching window is managed (tab or full screen)."""
        self.pending.append((label, [c.lower() for c in classes], time.time() + 30, mode))

    def _added(self, wid, cls, cap, pid):
        if os.environ.get("GPUOS_DEBUG"):
            print(f"[wm] window added {cls}", flush=True)
        now = time.time()
        self.pending = [p for p in self.pending if p[2] > now]
        for i, (label, classes, _dl, mode) in enumerate(self.pending):
            if any(c in cls.lower() for c in classes) and wid not in self.tabs and wid not in self.fulls:
                self.pending.pop(i)
                (self.fulls if mode == "full" else self.tabs).append(wid)
                self.claimed.emit(wid, label, cap, mode)
                return

    def _removed(self, wid):
        for lst in (self.tabs, self.fulls):
            if wid in lst:
                lst.remove(wid)
                self.gone.emit(wid)

    def release(self, wid):
        """Pop a tab out into a normal window."""
        if wid in self.tabs:
            self.tabs.remove(wid)
        self.apply(release=[wid])

    def shutdown(self):
        """Give every managed window its normal look back and stop the watcher."""
        if not self.ok:
            return
        ids, self.tabs, self.fulls = list(self.tabs) + list(self.fulls), [], []
        if ids:
            self.apply(release=ids, shell_below=False)
            time.sleep(0.4)  # let KWin run it before we exit
            self._unload(f"gpuos-apply-{os.getpid()}-{self.n}")
        self._unload(WATCHER_NAME)
