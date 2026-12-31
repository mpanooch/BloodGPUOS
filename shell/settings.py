"""gpuos Settings — Display, Sound, Network, gpuos options and About, built into gpuos.

Display changes always ask "Keep this?" and switch back by themselves after 15 seconds,
so a resolution the monitor can't show never leaves you with a black screen.
"""
import json
import os
import platform
import re
import subprocess
import time
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "layer"))
import hostos  # noqa: E402  (platform layer: Linux or Windows)

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QMessageBox, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget)

from theme import G, head_font, section

CONFIG = hostos.config_path("settings.json")
DEFAULTS = {"demote": ["spotify", "discover"], "animation": True, "ai_model": "auto"}


def load():
    try:
        return {**DEFAULTS, **json.load(open(CONFIG))}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    json.dump(cfg, open(CONFIG, "w"), indent=1)


def run(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def card():
    f = QFrame(); f.setObjectName("card"); return f


def value(text, big=False):
    l = QLabel(text); l.setFont(head_font(22 if big else 16, True)); l.setWordWrap(True); return l


class Page(QWidget):
    def __init__(self, title, blurb=""):
        super().__init__()
        self.v = QVBoxLayout(self); self.v.setContentsMargins(4, 0, 4, 0); self.v.setSpacing(12)
        h = QLabel(title.upper()); h.setFont(head_font(24, True, 2)); self.v.addWidget(h)
        if blurb:
            b = QLabel(blurb); b.setObjectName("muted"); b.setWordWrap(True); self.v.addWidget(b)

    def refresh(self):
        pass


# ---------------- Display ----------------

class DisplayPage(Page):
    def __init__(self):
        super().__init__("Display", "Resolution and refresh rate for each monitor. Changes switch back after 15 seconds unless you keep them.")
        self.box = QVBoxLayout(); self.box.setSpacing(12); self.v.addLayout(self.box); self.v.addStretch()
        self.revert_timer = QTimer(self); self.revert_timer.setSingleShot(True)

    def refresh(self):
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.deleteLater()
        try:
            data = json.loads(run("kscreen-doctor", "-j"))
        except ValueError:
            self.box.addWidget(QLabel("Couldn't read the display setup.")); return
        for o in data.get("outputs", []):
            if not o.get("enabled") or not o.get("connected", True):
                continue
            c = card(); g = QGridLayout(c); g.setContentsMargins(16, 14, 16, 14); g.setHorizontalSpacing(14)
            modes = o.get("modes", [])
            cur = next((m for m in modes if m["id"] == o.get("currentModeId")), None)
            g.addWidget(section(o["name"]), 0, 0, 1, 3)
            g.addWidget(value(f"{cur['size']['width']} × {cur['size']['height']}  ·  {cur['refreshRate']:.0f} Hz" if cur else "—", True), 1, 0, 1, 3)
            combo = QComboBox()
            seen = {}
            for m in sorted(modes, key=lambda m: (-m["size"]["width"] * m["size"]["height"], -m["refreshRate"])):
                label = f"{m['size']['width']} × {m['size']['height']}  ·  {m['refreshRate']:.2f} Hz"
                if label not in seen:
                    seen[label] = m["id"]; combo.addItem(label, m["id"])
            if cur:
                combo.setCurrentIndex(max(0, combo.findData(cur["id"])))
            apply = QPushButton("APPLY"); apply.setObjectName("primary")
            apply.clicked.connect(lambda _=False, name=o["name"], cb=combo, old=o.get("currentModeId"): self.apply(name, cb.currentData(), old))
            g.addWidget(combo, 2, 0, 1, 2); g.addWidget(apply, 2, 2)
            self.box.addWidget(c)
        if not self.box.count():
            self.box.addWidget(QLabel("No displays found."))

    def apply(self, name, mode_id, old_id):
        if mode_id == old_id:
            return
        run("kscreen-doctor", f"output.{name}.mode.{mode_id}")
        box = QMessageBox(self); box.setWindowTitle("Keep this display setting?")
        box.setText(f"Keep the new setting for {name}?\nSwitching back in 15 seconds.")
        keep = box.addButton("KEEP", QMessageBox.AcceptRole); box.addButton("SWITCH BACK", QMessageBox.RejectRole)
        left = [15]

        def tick():
            left[0] -= 1
            box.setText(f"Keep the new setting for {name}?\nSwitching back in {left[0]} seconds.")
            if left[0] <= 0:
                box.reject()
        t = QTimer(box); t.timeout.connect(tick); t.start(1000)
        box.exec()
        if box.clickedButton() is not keep:
            run("kscreen-doctor", f"output.{name}.mode.{old_id}")
        QTimer.singleShot(800, self.refresh)


# ---------------- Sound ----------------

class SoundPage(Page):
    def __init__(self):
        super().__init__("Sound", "Choose where sound plays and set the volume.")
        c = card(); g = QVBoxLayout(c); g.setContentsMargins(16, 14, 16, 14); g.setSpacing(10)
        g.addWidget(section("Output"))
        self.outputs = QListWidget(); self.outputs.setObjectName("places"); self.outputs.setFixedHeight(170)
        self.outputs.itemClicked.connect(self.set_default); g.addWidget(self.outputs)
        g.addWidget(section("Volume"))
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal); self.slider.setRange(0, 150)
        self.vol = value("—", True); self.vol.setFixedWidth(80)
        self.mute = QPushButton("MUTE"); self.mute.setCheckable(True)
        row.addWidget(self.slider, 1); row.addWidget(self.vol); row.addWidget(self.mute); g.addLayout(row)
        self.v.addWidget(c); self.v.addStretch()
        self.slider.valueChanged.connect(lambda v: self.vol.setText(f"{v}%"))
        self.slider.sliderReleased.connect(lambda: run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{self.slider.value()}%"))
        self.mute.clicked.connect(lambda on: (run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if on else "0"),
                                             self.mute.setText("MUTED" if on else "MUTE")))

    def refresh(self):
        try:
            sinks = json.loads(run("pactl", "-f", "json", "list", "sinks"))
        except ValueError:
            sinks = []
        default = run("pactl", "get-default-sink")
        self.outputs.clear()
        for s in sinks:
            name, desc = s.get("name"), s.get("description", s.get("name"))
            self.outputs.addItem(("●  " if name == default else "○  ") + desc)
            self.outputs.item(self.outputs.count() - 1).setData(Qt.UserRole, name)
            if name == default:
                vols = [int(str(ch.get("value_percent", "0")).rstrip("%")) for ch in s.get("volume", {}).values()]
                v = max(vols) if vols else 0
                self.slider.blockSignals(True); self.slider.setValue(v); self.slider.blockSignals(False)
                self.vol.setText(f"{v}%")
                m = bool(s.get("mute")); self.mute.setChecked(m); self.mute.setText("MUTED" if m else "MUTE")

    def set_default(self, item):
        run("pactl", "set-default-sink", item.data(Qt.UserRole)); self.refresh()


# ---------------- Network ----------------

def nm_split(line):
    """Split one line of `nmcli -t` output (fields separated by ':', literal ':' written as '\\:')."""
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


def wifi_networks():
    """Nearby Wi-Fi networks, strongest first, one entry per name: [{ssid, signal, secure, in_use}]."""
    best = {}
    for line in run("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", timeout=20).splitlines():
        f = nm_split(line)
        if len(f) < 4 or not f[1]:  # hidden networks have no name
            continue
        try:
            sig = int(f[2])
        except ValueError:
            sig = 0
        n = {"ssid": f[1], "signal": sig, "secure": f[3] not in ("", "--"), "in_use": f[0].strip() == "*"}
        old = best.get(n["ssid"])
        if old is None or n["in_use"] or (sig > old["signal"] and not old["in_use"]):
            best[n["ssid"]] = n
    return sorted(best.values(), key=lambda n: (not n["in_use"], -n["signal"], n["ssid"].lower()))


def saved_wifi():
    """Names of saved Wi-Fi connections (NetworkManager names them after the network by default)."""
    out = set()
    for line in run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show").splitlines():
        f = nm_split(line)
        if len(f) >= 2 and f[1] in ("802-11-wireless", "wifi"):
            out.add(f[0])
    return out


def wifi_connect(ssid, password=None):
    """Join a network. The password goes through a private temporary file, not the command line,
    so other programs can't read it from the process list. Returns (ok, message)."""
    import tempfile
    cmd = ["nmcli", "device", "wifi", "connect", ssid]
    pw_file = None
    if password:
        fd, pw_file = tempfile.mkstemp(prefix="bloodgpuos-wifi-")  # created readable by this user only
        with os.fdopen(fd, "w") as fh:
            fh.write("802-11-wireless-security.psk:" + password + "\n")
        cmd += ["passwd-file", pw_file]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        msg = (r.stdout + r.stderr).strip().splitlines()
        return r.returncode == 0, (msg[-1] if msg else "")
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    finally:
        if pw_file:
            os.unlink(pw_file)


def bars(signal):
    n = max(1, min(4, (signal + 24) // 25))
    return "▂▄▆█"[:n] + "▁" * (4 - n)  # always 4 characters so the names line up


class NetworkPage(Page):
    done = Signal(bool, str)

    def __init__(self):
        super().__init__("Network", "Your connections and Wi-Fi. Click a network to join it.")
        self.box = QVBoxLayout(); self.box.setSpacing(10); self.v.addLayout(self.box)
        # Wi-Fi panel (shown only when the PC has a Wi-Fi adapter)
        self.wifi = QWidget(); w = QVBoxLayout(self.wifi); w.setContentsMargins(0, 8, 0, 0); w.setSpacing(10)
        head = QHBoxLayout(); head.addWidget(section("Wi-Fi")); head.addStretch()
        self.radio = QPushButton("WI-FI: ON"); self.radio.clicked.connect(self.toggle_radio); head.addWidget(self.radio)
        self.scan = QPushButton("SCAN"); self.scan.clicked.connect(self.refresh); head.addWidget(self.scan)
        w.addLayout(head)
        self.nets = QListWidget(); self.nets.setObjectName("wifilist"); self.nets.setMinimumHeight(200)
        self.nets.itemClicked.connect(self.pick); w.addWidget(self.nets, 1)
        self.join = QWidget(); j = QHBoxLayout(self.join); j.setContentsMargins(0, 0, 0, 0)
        self.join_name = QLabel(); self.join_name.setFont(head_font(16, True)); j.addWidget(self.join_name)
        self.pw = QLineEdit(); self.pw.setEchoMode(QLineEdit.Password); self.pw.setPlaceholderText("Wi-Fi password")
        self.pw.returnPressed.connect(self.connect_picked); j.addWidget(self.pw, 1)
        self.go = QPushButton("CONNECT"); self.go.setObjectName("primary"); self.go.clicked.connect(self.connect_picked)
        j.addWidget(self.go)
        self.forget = QPushButton("FORGET"); self.forget.clicked.connect(self.forget_picked); j.addWidget(self.forget)
        self.cancel = QPushButton("CANCEL"); self.cancel.clicked.connect(lambda: self.join.hide()); j.addWidget(self.cancel)
        self.join.hide(); w.addWidget(self.join)
        self.status = QLabel(""); self.status.setObjectName("muted"); self.status.setWordWrap(True); w.addWidget(self.status)
        self.v.addWidget(self.wifi, 1)
        self.picked = None
        self.done.connect(self.finished)

    def refresh(self):
        while self.box.count():
            w = self.box.takeAt(0).widget()
            if w:
                w.deleteLater()
        has_wifi = False
        for line in run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device").splitlines():
            parts = nm_split(line)
            if len(parts) < 4 or parts[1] in ("loopback",) or parts[0].startswith(("veth", "docker", "br-")):
                continue
            dev, typ, state, conn = parts
            has_wifi = has_wifi or typ == "wifi"
            c = card(); g = QGridLayout(c); g.setContentsMargins(16, 12, 16, 12)
            nice = {"ethernet": "Wired", "wifi": "Wi-Fi", "bt": "Bluetooth", "tun": "VPN / tunnel"}.get(typ, typ)
            g.addWidget(section(f"{nice}  ·  {dev}"), 0, 0)
            on = state.startswith("connected")
            st = QLabel("CONNECTED" if on else state.upper()); st.setFont(head_font(14, True, 1.5))
            st.setStyleSheet(f"color: {G['lime'] if on else G['muted']};"); g.addWidget(st, 0, 1, Qt.AlignRight)
            ip = run("nmcli", "-g", "IP4.ADDRESS", "device", "show", dev).split("|")[0] if on else ""
            g.addWidget(value(conn or "Not connected"), 1, 0)
            if ip:
                g.addWidget(QLabel(ip), 1, 1, Qt.AlignRight)
            self.box.addWidget(c)
        self.wifi.setVisible(has_wifi)
        if has_wifi:
            self.refresh_wifi()

    def refresh_wifi(self):
        radio_on = run("nmcli", "radio", "wifi") == "enabled"
        self.radio.setText("WI-FI: ON" if radio_on else "WI-FI: OFF")
        self.scan.setEnabled(radio_on)
        self.nets.clear()
        if not radio_on:
            self.status.setText("Wi-Fi is off. Press WI-FI: OFF to turn it on.")
            return
        self.saved = saved_wifi()
        nets = wifi_networks()
        from PySide6.QtWidgets import QListWidgetItem
        for n in nets:
            tags = ["CONNECTED" if n["in_use"] else "", "SAVED" if n["ssid"] in self.saved and not n["in_use"] else "",
                    "SECURED" if n["secure"] else "OPEN"]
            it = QListWidgetItem(f"{bars(n['signal']):<4}   {n['ssid']}      " + "  ·  ".join(t for t in tags if t))
            it.setData(Qt.UserRole, n)
            self.nets.addItem(it)
        self.status.setText(f"{len(nets)} networks nearby." if nets else "No networks found. Press SCAN to look again.")

    def toggle_radio(self):
        on = self.radio.text().endswith("ON")
        run("nmcli", "radio", "wifi", "off" if on else "on")
        if not on:
            time.sleep(2)  # give the adapter a moment to find networks
        self.refresh_wifi()

    def pick(self, item):
        n = item.data(Qt.UserRole); self.picked = n
        known = n["ssid"] in self.saved or n["in_use"]
        self.join_name.setText(n["ssid"])
        self.pw.clear(); self.pw.setVisible(n["secure"] and not known)
        self.go.setText("DISCONNECT" if n["in_use"] else "CONNECT")
        self.forget.setVisible(known)
        self.join.show()
        if self.pw.isVisible():
            self.pw.setFocus()

    def connect_picked(self):
        n = self.picked
        if not n:
            return
        if n["in_use"]:
            dev = next((nm_split(l)[0] for l in run("nmcli", "-t", "-f", "DEVICE,TYPE", "device").splitlines()
                        if nm_split(l)[1:2] == ["wifi"]), "")
            run("nmcli", "device", "disconnect", dev)
            self.join.hide(); self.refresh(); return
        if self.pw.isVisible() and len(self.pw.text()) < 8:
            self.status.setText("Wi-Fi passwords are at least 8 characters."); return
        password = self.pw.text() if self.pw.isVisible() else None
        self.status.setText(f"Connecting to {n['ssid']}…"); self.go.setEnabled(False)
        import threading
        threading.Thread(target=lambda: self.done.emit(*wifi_connect(n["ssid"], password)), daemon=True).start()

    def finished(self, ok, msg):
        self.go.setEnabled(True); self.pw.clear()
        if ok:
            self.join.hide(); self.status.setText(f"Connected to {self.picked['ssid']}.")
        else:
            wrong = "secrets were required" in msg.lower() or "password" in msg.lower()
            self.status.setText("Wrong password, or the network didn't answer. Try again." if wrong
                                else f"Couldn't connect: {msg or 'unknown error'}")
            if wrong and self.picked["ssid"] in saved_wifi():
                run("nmcli", "connection", "delete", "id", self.picked["ssid"])  # don't keep a bad password
            self.pw.setVisible(self.picked["secure"])
        QTimer.singleShot(500, self.refresh)

    def forget_picked(self):
        if self.picked and QMessageBox.question(self, "Forget network",
                                                f"Forget {self.picked['ssid']} and its password?") == QMessageBox.Yes:
            run("nmcli", "connection", "delete", "id", self.picked["ssid"])
            self.join.hide(); self.refresh()


# ---------------- gpuos ----------------

class GpuosPage(Page):
    changed = Signal(dict)

    def __init__(self):
        super().__init__("gpuos", "Options for gpuos itself.")
        self.cfg = load()
        c = card(); g = QVBoxLayout(c); g.setContentsMargins(16, 14, 16, 14); g.setSpacing(10)
        g.addWidget(section("Apps moved aside during game mode"))
        self.demote = QLineEdit(", ".join(self.cfg["demote"])); g.addWidget(self.demote)
        hint = QLabel("Comma-separated app names. Protected apps (built-in list plus ~/.config/gpuos/protected.txt) are always skipped.")
        hint.setObjectName("muted"); hint.setWordWrap(True); g.addWidget(hint)
        g.addWidget(section("Look"))
        self.anim = QCheckBox("Animated background (always pauses during games)"); self.anim.setChecked(self.cfg["animation"]); g.addWidget(self.anim)
        g.addWidget(section("gx assistant model"))
        self.model = QComboBox()
        for label, key in (("Automatic: Nemotron 3 Ultra, falls back to 3.5 Super", "auto"),
                           ("Nemotron 3 Ultra only", "nvidia/nemotron-3-ultra-550b-a55b"),
                           ("Nemotron 3.5 Super only", "nvidia/nemotron-3.5-super-vl-120b-a12b")):
            self.model.addItem(label, key)
        self.model.setCurrentIndex(max(0, self.model.findData(self.cfg["ai_model"]))); g.addWidget(self.model)
        save_btn = QPushButton("SAVE"); save_btn.setObjectName("primary"); save_btn.clicked.connect(self.save)
        self.saved = QLabel(""); self.saved.setObjectName("muted")
        row = QHBoxLayout(); row.addWidget(save_btn); row.addWidget(self.saved, 1); g.addLayout(row)
        self.v.addWidget(c); self.v.addStretch()

    def save(self):
        self.cfg = {**load(), "demote": [x.strip() for x in self.demote.text().split(",") if x.strip()],
                    "animation": self.anim.isChecked(), "ai_model": self.model.currentData()}
        save(self.cfg); self.changed.emit(self.cfg)
        self.saved.setText(f"Saved {time.strftime('%H:%M:%S')}")


# ---------------- About ----------------

class AboutPage(Page):
    def __init__(self):
        super().__init__("About this PC")
        self.grid = QGridLayout(); self.grid.setHorizontalSpacing(24); self.grid.setVerticalSpacing(10)
        c = card(); c.setLayout(self.grid); self.grid.setContentsMargins(16, 14, 16, 14)
        self.v.addWidget(c); self.v.addStretch()

    def refresh(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        osname = hostos.platform_name()
        cpu = hostos.cpu_model()
        mem = hostos.ram_mb()["total"] / 1024
        gpu = run("nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader").split(", ")
        cuda = (re.search(r"CUDA Version: ([\d.]+)", run("nvidia-smi")) or [None, "—"])[1]
        up = hostos.uptime_s()
        rows = [("gpuos", ("v0 · running on " if hostos.IS_WINDOWS else "v0 · built on ") + osname),
                ("Windows build" if hostos.IS_WINDOWS else "Kernel", platform.version() if hostos.IS_WINDOWS else platform.release()),
                ("CPU", cpu),
                ("Memory", f"{mem:.0f} GB"), ("GPU", f"{gpu[0]} · {gpu[1]}" if len(gpu) == 3 else "—"),
                ("NVIDIA driver", f"{gpu[2]} · CUDA {cuda}" if len(gpu) == 3 else "—"),
                ("Uptime", f"{int(up // 86400)} days, {int(up % 86400 // 3600)} hours")]
        for i, (k, v) in enumerate(rows):
            self.grid.addWidget(section(k), i, 0); self.grid.addWidget(value(v), i, 1)


class WindowsLinkPage(Page):
    """Windows: Display / Sound / Network are changed in Windows Settings (gpuos's own pages use KDE tools)."""
    def __init__(self, title, page):
        super().__init__(title, f"{title} settings are in Windows Settings on this PC.")
        b = QPushButton(f"OPEN WINDOWS {title.upper()} SETTINGS"); b.setObjectName("primary")
        b.clicked.connect(lambda: hostos.open_uri(hostos.system_settings_uri(page)))
        row = QHBoxLayout(); row.addWidget(b); row.addStretch(); self.v.addLayout(row); self.v.addStretch()

    def refresh(self):
        pass


class Settings(QWidget):
    title_changed = Signal(str)
    open_external = Signal(str)     # e.g. "KDE System Settings"
    changed = Signal(dict)

    def __init__(self, page=None, parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(18)
        side = QVBoxLayout(); side.setSpacing(8)
        self.nav = QListWidget(); self.nav.setObjectName("places"); self.nav.setFixedWidth(180)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pages = QStackedWidget()
        self.gpuos = GpuosPage(); self.gpuos.changed.connect(self.changed.emit)
        if hostos.FEATURES["settings_system"]:
            sys_pages = (("▣  Display", DisplayPage()), ("♪  Sound", SoundPage()), ("⇅  Network", NetworkPage()))
        else:  # Windows: these open the matching Windows Settings page
            sys_pages = (("▣  Display", WindowsLinkPage("Display", "display")),
                         ("♪  Sound", WindowsLinkPage("Sound", "sound")),
                         ("⇅  Network", WindowsLinkPage("Network", "network")))
        for name, p in (*sys_pages, ("◆  gpuos", self.gpuos), ("ⓘ  About", AboutPage())):
            self.nav.addItem(name); self.pages.addWidget(p)
        self.nav.currentRowChanged.connect(self.show_page)
        side.addWidget(self.nav, 1)
        full = "Windows Settings" if hostos.IS_WINDOWS else "KDE System Settings"
        adv = QPushButton("ADVANCED…"); adv.setToolTip(f"Open the full {full}")
        adv.clicked.connect(lambda: self.open_external.emit(full)); side.addWidget(adv)
        root.addLayout(side); root.addWidget(self.pages, 1)
        names = ["display", "sound", "network", "gpuos", "about"]
        row = names.index(page) if page in names else 0
        self.nav.setCurrentRow(row); self.show_page(row)  # load the first page's content now

    def show_page(self, i):
        self.pages.setCurrentIndex(i); self.pages.currentWidget().refresh()
        self.title_changed.emit(self.nav.item(i).text().split("  ", 1)[-1])

    def focus(self):
        self.nav.setFocus()

    def shutdown(self):
        pass
