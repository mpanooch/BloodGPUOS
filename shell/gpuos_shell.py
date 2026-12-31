#!/usr/bin/env python3
"""gpuos Shell — the window environment for gpuos.

Left: live hardware.  Middle: game library (click = play in game mode).  Right: gx assistant.
F11 toggles fullscreen.  --screenshot PATH renders the window offscreen to a PNG and exits.
The animated background pauses while a game runs or the window is minimised.
"""
import html
import math
import os
import random
import sys
import threading
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "assistant"))
import gx  # noqa: E402
hostos = gx.hostos  # platform layer (layer/hostos.py): Linux or Windows

# Qt binding: PySide6 (from ~/gpuos/.venv) first, PyQt5 as a fallback.
try:
    from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QThread, QTimer, Qt, Signal  # noqa: E402
    from PySide6.QtGui import (QAction, QBrush, QColor, QConicalGradient, QFont, QFontDatabase,  # noqa: E402
                               QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                               QPolygonF, QRadialGradient)
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QDialogButtonBox, QFileDialog,  # noqa: E402
                                   QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                                   QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider,
                                   QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)
    from PySide6.QtWidgets import QTabBar  # noqa: E402
    QT_BINDING = "PySide6"
except ImportError:
    from PyQt5.QtCore import QEvent, QObject, QPointF, QRectF, QThread, QTimer, Qt, pyqtSignal as Signal  # noqa: E402
    from PyQt5.QtGui import (QBrush, QColor, QConicalGradient, QFont, QFontDatabase, QIcon,  # noqa: E402
                             QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                             QRadialGradient)
    from PyQt5.QtWidgets import (QAbstractButton, QAction, QApplication, QDialog, QDialogButtonBox,  # noqa: E402
                                 QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                                 QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSlider,
                                 QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)
    from PyQt5.QtWidgets import QTabBar  # noqa: E402
    QT_BINDING = "PyQt5"

try:  # app tabs need KWin + QtDBus (PySide6 build); Linux only for now
    import wm  # noqa: E402
    if not hostos.FEATURES["app_tabs"]:
        wm = None
except Exception:
    wm = None
try:  # built-in gpuos Terminal (Linux pty; Windows port pending) and Browser (PySide6 build)
    import term  # noqa: E402
    if not hostos.FEATURES["terminal"]:
        term = None
except Exception:
    term = None
try:
    import browser  # noqa: E402  (must be imported before QApplication exists)
except Exception:
    browser = None
try:
    import appart  # noqa: E402  (app tile artwork)
except Exception:
    appart = None
try:
    import files  # noqa: E402
    import settings  # noqa: E402
except Exception:
    files = settings = None

EMBLEM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "emblem.svg")  # BloodGPUOS emblem (our own artwork)
SESSION = "--session" in sys.argv or os.environ.get("GPUOS_SESSION") == "1"  # running as its own login session

# ---- palette (BloodGPUOS red): every colour has a job ----
G = {
    "void": "#070304",     # window ground (near-black, red cast)
    "deep": "#12060A",
    "nv": "#D3122F",       # blood red: primary accent, borders, active state
    "lime": "#FF4D5E",     # highlights, hover, peaks
    "mint": "#FF8A70",     # ember: assistant, secondary data
    "forest": "#5A0E18",   # gradient starts, tracks
    "moss": "#2A0A10",     # quiet fills
    "ink": "#F7E9EB",
    "muted": "#A88A8F",
    "warn": "#E8D35A", "bad": "#FFA23A",
}
TILE_HUES = [("#4A0A12", "#D3122F"), ("#3D0B1E", "#FF8A70"), ("#4A1406", "#FF4D5E"),
             ("#3A0A0A", "#C0392B"), ("#40081A", "#E0336B"), ("#33101A", "#B8325A")]
HEAD = "Rajdhani"
BODY = "Exo 2"


def qc(hexs, a=255):
    c = QColor(hexs); c.setAlpha(a); return c


QSS = f"""
QWidget {{ color: {G['ink']}; font-family: '{BODY}', 'Noto Sans'; font-size: 13px; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {G['muted']}; }}
QLabel#pill {{ background: rgba(42,10,16,0.8); border: 1px solid rgba(211,18,47,0.35); border-radius: 12px;
              padding: 3px 12px; color: {G['muted']}; font-family: '{HEAD}'; font-size: 14px; font-weight: 600;
              letter-spacing: 1px; }}
QPushButton {{ background: rgba(42,10,16,0.85); border: 1px solid rgba(211,18,47,0.4); border-radius: 4px;
              padding: 7px 14px; font-family: '{HEAD}'; font-size: 15px; font-weight: 600; letter-spacing: 1px; }}
QPushButton:hover, QPushButton:focus {{ border-color: {G['lime']}; color: {G['lime']}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {G['lime']}, stop:1 {G['nv']});
              color: #12060A; border: none; }}
QPushButton#primary:hover {{ color: #000; }}
QPushButton#primary:disabled {{ background: {G['forest']}; color: {G['muted']}; }}
QLineEdit {{ background: rgba(12,4,6,0.85); border: 1px solid rgba(211,18,47,0.3); border-radius: 4px;
            padding: 8px 10px; selection-background-color: {G['nv']}; }}
QLineEdit:focus {{ border-color: {G['nv']}; }}
QTextBrowser {{ background: transparent; border: none; }}
QScrollArea, QScrollArea > QWidget > QWidget, QWidget#gridhost {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 6px; }}
QScrollBar::handle:vertical {{ background: rgba(211,18,47,0.45); border-radius: 3px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 6px; }}
QScrollBar::handle:horizontal {{ background: rgba(211,18,47,0.45); border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QMenu {{ background: {G['deep']}; border: 1px solid {G['nv']}; }}
QMenu::item:selected {{ background: {G['moss']}; color: {G['lime']}; }}
QDialog, QMessageBox {{ background: {G['deep']}; }}
QPushButton#nav {{ background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
              padding: 6px 4px; color: {G['muted']}; font-size: 16px; letter-spacing: 2px; }}
QPushButton#nav:hover {{ color: {G['lime']}; }}
QPushButton#nav:checked {{ color: {G['ink']}; border-bottom: 2px solid {G['nv']}; }}
QPushButton#modebtn {{ background: rgba(42,10,16,0.8); border: 1px solid rgba(211,18,47,0.35); border-radius: 12px;
              padding: 4px 14px; color: {G['muted']}; font-size: 14px; }}
QPushButton#modebtn:hover {{ border-color: {G['lime']}; color: {G['lime']}; }}
QPushButton#steam {{ border-color: {G['mint']}; color: {G['mint']}; }}
QSlider::groove:horizontal {{ height: 6px; background: rgba(90,14,24,0.6); border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {G['forest']}, stop:1 {G['lime']}); border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {G['lime']}; width: 16px; margin: -6px 0; border-radius: 8px; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: rgba(42,10,16,0.88); border: 1px solid rgba(211,18,47,0.35); border-bottom: none;
              padding: 8px 14px 8px 16px; margin-right: 4px; min-width: 90px; color: {G['muted']};
              font-family: '{HEAD}'; font-size: 15px; font-weight: 600; letter-spacing: 1.5px;
              border-top-left-radius: 10px; max-width: 230px; }}
QTabBar::tab:hover {{ color: {G['lime']}; }}
QTabBar::tab:selected {{ background: rgba(211,18,47,0.20); color: {G['ink']}; border-color: {G['nv']};
              border-top: 2px solid {G['lime']}; }}
QTabBar::close-button {{ image: url(%CLOSE%); subcontrol-position: right; margin-left: 6px; }}
QTabBar::close-button:hover {{ background: rgba(255,77,94,0.25); border-radius: 3px; }}
QPushButton#popout {{ background: transparent; border: none; padding: 0 4px; color: {G['muted']}; font-size: 14px; }}
QPushButton#popout:hover {{ color: {G['lime']}; }}
QPushButton#navbtn {{ padding: 6px 0; font-size: 16px; }}
QLineEdit#address {{ font-family: '{BODY}'; font-size: 13px; padding: 7px 12px; border-radius: 14px; }}
QProgressBar#loadbar {{ background: transparent; border: none; }}
QProgressBar#loadbar::chunk {{ background: {G['lime']}; }}
QListWidget#places {{ background: rgba(12,4,6,0.6); border: 1px solid rgba(211,18,47,0.25); border-radius: 6px;
              padding: 6px; outline: none; font-size: 14px; }}
QListWidget#places::item {{ padding: 8px 8px; border-radius: 4px; color: {G['ink']}; }}
QListWidget#places::item:hover {{ background: rgba(211,18,47,0.12); }}
QListWidget#places::item:selected {{ background: rgba(211,18,47,0.28); color: {G['lime']}; }}
QFrame#card {{ background: rgba(12,4,6,0.65); border: 1px solid rgba(211,18,47,0.28); border-radius: 6px; }}
QListView#filegrid, QTreeView#filelist {{ background: rgba(10,3,5,0.75); border: 1px solid rgba(211,18,47,0.25);
              border-radius: 6px; outline: none; selection-background-color: rgba(211,18,47,0.30);
              selection-color: {G['ink']}; alternate-background-color: rgba(211,18,47,0.04); }}
QListView#filegrid::item {{ padding: 4px; border-radius: 6px; }}
QListView#filegrid::item:hover, QTreeView#filelist::item:hover {{ background: rgba(211,18,47,0.12); }}
QListView#filegrid::item:selected, QTreeView#filelist::item:selected {{ background: rgba(211,18,47,0.30); color: {G['lime']}; }}
QHeaderView::section {{ background: rgba(42,10,16,0.9); color: {G['muted']}; border: none;
              border-right: 1px solid rgba(211,18,47,0.2); padding: 6px 8px; font-family: '{HEAD}';
              font-size: 13px; font-weight: 600; letter-spacing: 1.5px; }}
QComboBox {{ background: rgba(12,4,6,0.85); border: 1px solid rgba(211,18,47,0.35); border-radius: 4px; padding: 7px 10px; }}
QComboBox:hover {{ border-color: {G['lime']}; }}
QComboBox QAbstractItemView {{ background: {G['deep']}; border: 1px solid {G['nv']}; selection-background-color: {G['moss']};
              selection-color: {G['lime']}; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {G['nv']}; border-radius: 3px; background: rgba(12,4,6,0.85); }}
QCheckBox::indicator:checked {{ background: {G['nv']}; }}
QListWidget#procs {{ background: rgba(12,4,6,0.6); border: 1px solid rgba(211,18,47,0.25); border-radius: 6px;
              font-family: 'Hack'; font-size: 12px; outline: none; }}
QListWidget#wifilist {{ background: rgba(12,4,6,0.6); border: 1px solid rgba(211,18,47,0.25); border-radius: 6px;
              padding: 6px; outline: none; font-family: '{BODY}'; font-size: 15px; }}
QListWidget#wifilist::item {{ padding: 11px 12px; border-radius: 4px; margin: 2px 0; color: {G['ink']}; }}
QListWidget#wifilist::item:hover {{ background: rgba(211,18,47,0.12); }}
QListWidget#wifilist::item:selected {{ background: rgba(211,18,47,0.28); color: {G['lime']}; }}
QFrame#chip {{ background: rgba(211,18,47,0.16); border: 1px solid {G['nv']}; border-radius: 4px; }}
QPushButton#chipbtn {{ background: transparent; border: none; padding: 4px 6px; color: {G['lime']}; font-size: 14px; }}
QPushButton#chipbtn:hover {{ color: {G['ink']}; }}
QPushButton#chipx {{ background: transparent; border: none; padding: 4px 8px; color: {G['muted']}; font-size: 14px; }}
QPushButton#chipx:hover {{ color: {G['bad']}; }}
QToolTip {{ background: {G['deep']}; color: {G['ink']}; border: 1px solid {G['nv']}; }}
"""


QSS = QSS.replace("%CLOSE%", os.path.join(HERE, "close.svg"))


def chamfer(r, c=14):
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    return QPolygonF([QPointF(x + c, y), QPointF(x + w, y), QPointF(x + w, y + h - c),
                      QPointF(x + w - c, y + h), QPointF(x, y + h), QPointF(x, y + c)])


def label(text, name=None):
    l = QLabel(text)
    if name:
        l.setObjectName(name)
    return l


def head_font(px, weight=QFont.DemiBold, spacing=0.0):
    f = QFont(HEAD); f.setPixelSize(px); f.setWeight(weight)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


# ---------------- background ----------------

class Backdrop(QWidget):
    """Animated ground: glows, perspective grid floor, drifting particles, light sweep, emblem watermark."""

    def __init__(self):
        super().__init__(); self.setObjectName("root"); self.t = 0.0
        rnd = random.Random(7)
        self.parts = [(rnd.random(), rnd.random(), rnd.uniform(0.6, 2.2), rnd.uniform(0.01, 0.04)) for _ in range(46)]
        self.logo = QIcon(EMBLEM).pixmap(512, 512) if os.path.exists(EMBLEM) else QPixmap()
        self.timer = QTimer(self); self.timer.timeout.connect(self.step); self.timer.start(50)  # 20 fps

    def step(self):
        self.t += 0.05; self.update()

    enabled = True

    def set_running(self, on):
        on = on and self.enabled
        if on and not self.timer.isActive():
            self.timer.start(50)
        elif not on:
            self.timer.stop()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w, h, t = self.width(), self.height(), self.t
        bg = QLinearGradient(0, 0, 0, h); bg.setColorAt(0, qc("#070304")); bg.setColorAt(1, qc("#110508"))
        p.fillRect(self.rect(), bg)

        for cx, cy, rad, col, a in ((w * 0.86, h * 0.08, w * 0.55, G["nv"], 70), (w * 0.08, h * 0.95, w * 0.5, G["mint"], 38),
                                    (w * 0.5, h * 0.62, w * 0.45, G["nv"], 26 + 10 * math.sin(t * 0.6))):
            g = QRadialGradient(cx, cy, rad); g.setColorAt(0, qc(col, int(a))); g.setColorAt(1, qc(col, 0))
            p.fillRect(self.rect(), g)

        # perspective grid floor
        hz = h * 0.62; cx = w / 2
        for i in range(-16, 17):
            f = abs(i) / 16
            p.setPen(QPen(qc(G["nv"], int(46 - 26 * f)), 1))
            p.drawLine(QPointF(cx + i * w * 0.012, hz), QPointF(cx + i * w * 0.11, h))
        phase = (t * 0.35) % 1.0
        for k in range(14):
            f = (k + phase) / 14
            y = hz + (h - hz) * f * f
            p.setPen(QPen(qc(G["nv"], int(8 + 70 * f)), 1))
            p.drawLine(QPointF(0, y), QPointF(w, y))
        hzfade = QLinearGradient(0, hz - 2, 0, hz + 60); hzfade.setColorAt(0, qc("#0E0407", 255)); hzfade.setColorAt(1, qc("#0E0407", 0))
        p.fillRect(QRectF(0, hz - 2, w, 62), QBrush(hzfade))
        p.setPen(QPen(qc(G["lime"], 70), 1)); p.drawLine(QPointF(0, hz), QPointF(w, hz))

        # watermark
        if not self.logo.isNull():
            p.setOpacity(0.045)
            s = int(h * 0.75)
            p.drawPixmap(int(w - s * 0.72), int(h - s * 0.82), self.logo.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            p.setOpacity(1.0)

        # particles
        p.setPen(Qt.NoPen)
        for x0, y0, r, v in self.parts:
            y = (y0 - t * v) % 1.0
            p.setBrush(qc(G["lime"], int(40 + 50 * (1 - y))))
            p.drawEllipse(QPointF(x0 * w, y * h), r, r)

        # light sweep
        sx = ((t * 90) % (w + 900)) - 450
        sw = QLinearGradient(sx, 0, sx + 380, h * 0.35)
        sw.setColorAt(0, qc(G["lime"], 0)); sw.setColorAt(0.5, qc(G["lime"], 16)); sw.setColorAt(1, qc(G["lime"], 0))
        p.fillRect(self.rect(), sw)
        p.end()


class HudPanel(QFrame):
    """Glass panel with chamfered corners, red corner brackets and a title."""

    def __init__(self, title, accent=None):
        super().__init__(); self.title = title; self.accent = accent or G["nv"]
        self.setAttribute(Qt.WA_TranslucentBackground)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        poly = chamfer(r, 16)
        fill = QLinearGradient(0, 0, 0, r.height())
        fill.setColorAt(0, QColor(30, 10, 14, 205)); fill.setColorAt(1, QColor(14, 5, 8, 215))
        p.setBrush(fill); p.setPen(QPen(qc(self.accent, 60), 1)); p.drawPolygon(poly)
        p.setPen(QPen(qc(self.accent, 230), 2))
        x, y, w, h, c = r.x(), r.y(), r.width(), r.height(), 16
        p.drawPolyline(QPolygonF([QPointF(x, y + c + 26), QPointF(x, y + c), QPointF(x + c, y), QPointF(x + c + 26, y)]))
        p.drawPolyline(QPolygonF([QPointF(x + w, y + h - c - 26), QPointF(x + w, y + h - c), QPointF(x + w - c, y + h),
                                  QPointF(x + w - c - 26, y + h)]))
        if self.title:
            p.setBrush(qc(self.accent)); p.setPen(Qt.NoPen); p.drawRect(QRectF(x + 20, y + 22, 7, 7))
            p.setFont(head_font(15, QFont.Bold, 2.5)); p.setPen(qc(G["ink"], 225))
            p.drawText(QPointF(x + 35, y + 30), self.title)
        p.end()


class RingGauge(QWidget):
    def __init__(self, caption):
        super().__init__(); self.caption = caption; self.val = 0.0; self.text = "—"; self.color = None
        self.setFixedSize(112, 112)

    def set(self, frac, text, color=None):
        self.val = max(0.0, min(1.0, frac)); self.text = text; self.color = color; self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(9, 9, 94, 94)
        p.setPen(QPen(qc(G["forest"], 150), 8, Qt.SolidLine, Qt.FlatCap)); p.drawArc(r, 225 * 16, -270 * 16)
        for i in range(28):  # tick ring
            a = math.radians(225 - i * 270 / 27)
            p.setPen(QPen(qc(G["nv"], 70), 1))
            p.drawLine(QPointF(56 + 52 * math.cos(a), 56 - 52 * math.sin(a)), QPointF(56 + 55 * math.cos(a), 56 - 55 * math.sin(a)))
        if self.val > 0.002:
            g = QConicalGradient(56, 56, 225)
            g.setColorAt(0, qc(G["forest"])); g.setColorAt(0.4, qc(self.color or G["nv"])); g.setColorAt(0.75, qc(self.color or G["lime"]))
            p.setPen(QPen(QBrush(g), 8, Qt.SolidLine, Qt.RoundCap)); p.drawArc(r, 225 * 16, int(-270 * 16 * self.val))
        p.setPen(qc(self.color or G["ink"])); p.setFont(head_font(30, QFont.Bold))
        p.drawText(QRectF(0, 30, 112, 40), Qt.AlignCenter, self.text)
        p.setPen(qc(G["muted"])); p.setFont(head_font(12, QFont.DemiBold, 1.5))
        p.drawText(QRectF(0, 66, 112, 20), Qt.AlignCenter, self.caption)
        p.end()


class Spark(QWidget):
    def __init__(self):
        super().__init__(); self.data = deque([0.0] * 60, maxlen=60); self.setFixedHeight(46)

    def push(self, v):
        self.data.append(v); self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(qc(G["nv"], 30), 1))
        for y in (h * 0.25, h * 0.5, h * 0.75):
            p.drawLine(QPointF(0, y), QPointF(w, y))
        pts = [QPointF(i * w / 59, h - 2 - (h - 4) * v / 100) for i, v in enumerate(self.data)]
        area = QPainterPath(QPointF(0, h))
        for pt in pts:
            area.lineTo(pt)
        area.lineTo(QPointF(w, h)); area.closeSubpath()
        g = QLinearGradient(0, 0, 0, h); g.setColorAt(0, qc(G["nv"], 110)); g.setColorAt(1, qc(G["nv"], 0))
        p.fillPath(area, g)
        line = QPainterPath(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)
        p.setPen(QPen(qc(G["lime"]), 1.6)); p.setBrush(Qt.NoBrush); p.drawPath(line)
        p.setBrush(qc(G["lime"])); p.setPen(Qt.NoPen); p.drawEllipse(pts[-1], 3, 3)
        p.end()


class SegMeter(QWidget):
    def __init__(self, title):
        super().__init__(); self.title = title; self.frac = 0.0; self.text = "—"; self.hot = False
        self.setFixedHeight(38)

    def set(self, frac, text, hot=False):
        self.frac = max(0.0, min(1.0, frac)); self.text = text; self.hot = hot; self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        p.setFont(head_font(14, QFont.DemiBold, 1)); p.setPen(qc(G["muted"]))
        p.drawText(QRectF(0, 0, w, 18), Qt.AlignLeft | Qt.AlignVCenter, self.title.upper())
        p.setPen(qc(G["ink"])); p.drawText(QRectF(0, 0, w, 18), Qt.AlignRight | Qt.AlignVCenter, self.text)
        n, gap = 26, 3
        sw = (w - gap * (n - 1)) / n
        lit = round(self.frac * n)
        for i in range(n):
            r = QRectF(i * (sw + gap), 24, sw, 9)
            if i < lit:
                f = i / (n - 1)
                col = QColor(G["warn"]) if self.hot else QColor.fromRgbF(0.35 + 0.65 * f, 0.04 + 0.26 * f, 0.08 + 0.29 * f)
                p.fillRect(r, col)
            else:
                p.fillRect(r, qc(G["forest"], 90))
        p.end()


# ---------------- background workers ----------------

class StatsWorker(QThread):
    stats = Signal(dict)

    def run(self):
        while not self.isInterruptionRequested():
            try:
                self.stats.emit(gx.t_system_status({}))
            except Exception as e:
                self.stats.emit({"error": str(e)})
            for _ in range(10):
                if self.isInterruptionRequested():
                    return
                time.sleep(0.1)


class ChatWorker(QThread):
    reply = Signal(str, str)

    def __init__(self, messages):
        super().__init__(); self.messages = messages

    def run(self):
        try:
            text = gx.ask(self.messages)
        except SystemExit as e:
            text = f"⚠ {e}"
        except Exception as e:
            text = f"⚠ {type(e).__name__}: {e}"
        self.reply.emit(text, gx.MODEL)


class GameWorker(QThread):
    done = Signal(str, int, str)

    def __init__(self, game, demote, use_mode=True):
        super().__init__(); self.game, self.demote, self.use_mode = game, demote, use_mode

    def run(self):
        if not self.use_mode:  # game mode switched OFF: just start the game
            import subprocess
            r = subprocess.run(hostos.split_command(self.game["command"]), capture_output=True, text=True)
            self.done.emit(self.game["name"], r.returncode, (r.stdout + r.stderr).strip()); return
        rc, out = gx.run_game(self.game["command"], self.demote, capture=True, steam_appid=self.game.get("steam_appid"))
        self.done.emit(self.game["name"], rc, out)


class ConfirmBridge(QObject):
    """Lets gx (in a worker thread) ask the user to confirm a launch with a dialog."""
    ask = Signal(str, list)

    def __init__(self, parent):
        super().__init__(); self.parent = parent; self.answer = False; self.event = threading.Event()
        self.ask.connect(self._show, Qt.QueuedConnection)

    def _show(self, cmd, demote):
        if hasattr(self.parent, "front"):
            self.parent.front()
        if hostos.FEATURES["game_mode"]:
            r = QMessageBox.question(self.parent, "Launch in game mode?",
                                     f"gx wants to launch:\n\n{cmd}\n\nApps moved aside while playing: {', '.join(demote)}")
        else:
            r = QMessageBox.question(self.parent, "Launch game?", f"gx wants to launch:\n\n{cmd}")
        self.answer = r == QMessageBox.Yes
        self.event.set()

    def __call__(self, cmd, demote):
        self.event.clear(); self.ask.emit(cmd, list(demote)); self.event.wait(); return self.answer


# ---------------- panels ----------------

class StatsPanel(HudPanel):
    def __init__(self):
        super().__init__("SYSTEM"); self.setFixedWidth(290)
        v = QVBoxLayout(self); v.setContentsMargins(22, 50, 22, 22); v.setSpacing(12)
        self.gpu_name = QLabel("GPU"); self.gpu_name.setFont(head_font(20, QFont.Bold, 1))
        self.gpu_name.setStyleSheet(f"color: {G['lime']};")
        v.addWidget(self.gpu_name)
        rings = QHBoxLayout(); self.load = RingGauge("GPU LOAD"); self.temp = RingGauge("TEMP")
        rings.addWidget(self.load); rings.addStretch(); rings.addWidget(self.temp); v.addLayout(rings)
        cap = QHBoxLayout(); cap.addWidget(label("LOAD · LAST 60s", "muted")); cap.addStretch()
        self.power = label("— W", "muted"); cap.addWidget(self.power); v.addLayout(cap)
        self.spark = Spark(); v.addWidget(self.spark)
        self.vram = SegMeter("VRAM"); self.cpu = SegMeter("CPU load"); self.ram = SegMeter("RAM")
        for w in (self.vram, self.cpu, self.ram):
            v.addWidget(w)
        self.clocks = label("", "muted"); v.addWidget(self.clocks)
        v.addStretch()
        cores = label(f"GAME  ▸  P-cores {gx.play.P_CORES[0]}–{gx.play.P_CORES[-1]}\n"
                      f"BACKGROUND  ▸  E-cores {gx.play.E_CORES[0]}–{gx.play.E_CORES[-1]}"
                      if gx.play.E_CORES and hostos.FEATURES["game_mode"] else "", "muted")
        cores.setFont(head_font(14, QFont.DemiBold, 1)); v.addWidget(cores)

    def update_stats(self, s):
        g = s.get("gpu")
        if g:
            t, util = float(g["temp_c"]), float(g["util_pct"])
            self.gpu_name.setText(g["name"].replace("NVIDIA GeForce ", "").upper())
            self.load.set(util / 100, f"{util:.0f}%")
            self.temp.set(t / 100, f"{t:.0f}°", None if t < 70 else G["warn"] if t < 83 else G["bad"])
            self.spark.push(util)
            self.power.setText(f"{float(g['power_w']):.0f} W")
            used, tot = float(g["vram_used_mb"]), float(g["vram_total_mb"])
            self.vram.set(used / tot, f"{used / 1024:.1f} / {tot / 1024:.0f} GB")
            self.clocks.setText(f"CORE {g['core_mhz']} MHz   ·   MEM {g['mem_mhz']} MHz")
        else:  # no NVIDIA driver answering (no NVIDIA card, a virtual machine, or the driver isn't loaded)
            self.gpu_name.setText("NO NVIDIA GPU FOUND")
            self.clocks.setText("Needs an NVIDIA card + driver")
        c, r = s.get("cpu"), s.get("ram_mb")
        if c and "load_1min" in c:  # Linux: load average
            frac = c["load_1min"] / c["threads"]
            self.cpu.set(frac, f"{c['load_1min']:.1f} / {c['threads']}", hot=frac > 0.85)
        elif c and "util_pct" in c:  # Windows: CPU use in %
            frac = c["util_pct"] / 100
            self.cpu.set(frac, f"{c['util_pct']:.0f}%  ·  {c['threads']} threads", hot=frac > 0.85)
        if r:
            used = r["total"] - r["available"]
            self.ram.set(used / r["total"], f"{used / 1024:.0f} / {r['total'] / 1024:.0f} GB")


class Tile(QAbstractButton):
    def __init__(self, game, idx):
        super().__init__(); self.game = game; self.hues = TILE_HUES[idx % len(TILE_HUES)]; self.hover = False
        self.setFixedSize(224, 214); self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(game.get("url") or game.get("command", ""))
        art = game.get("art") or ""
        self.pix = QPixmap(art) if art and os.path.exists(art) else QPixmap()
        self.icon = QPixmap()  # app icon (web/installed apps), drawn centred on a tinted tile
        if game.get("type") in ("web", "app") and appart:
            path = appart.art_path(game)
            if path:
                self.icon = QIcon(path).pixmap(256, 256)
        self.tint = None
        if not self.icon.isNull():
            # the icon's strongest colour (Netflix's red, not the white around it)
            img = self.icon.toImage().scaled(16, 16, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            best, score = None, 0
            for yy in range(16):
                for xx in range(16):
                    c = img.pixelColor(xx, yy)
                    h, sat, val, a = c.getHsv()
                    if a > 128 and sat * val > score:
                        best, score = c, sat * val
            if best is None or score < 60 * 120:  # grey/white icon: use the accent red
                self.tint = QColor(G["forest"])
            else:
                h, sat, val, _a = best.getHsv()
                self.tint = QColor.fromHsv(h, min(255, sat + 20), max(90, min(210, val)))

    def enterEvent(self, e):
        self.hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False; self.update(); super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        poly = chamfer(r, 18)
        if self.hover:
            p.setPen(QPen(qc(G["lime"], 70), 6)); p.setBrush(Qt.NoBrush); p.drawPolygon(poly)
        p.setPen(Qt.NoPen); p.setBrush(QColor(16, 6, 9, 235)); p.drawPolygon(poly)
        art = QRectF(r.x(), r.y(), r.width(), 132)
        path = QPainterPath(); path.addPolygon(poly)
        p.save(); p.setClipPath(path)
        p.setClipRect(art, Qt.IntersectClip)
        g = QLinearGradient(art.topLeft(), art.bottomRight())
        if self.tint:  # app: dark → the icon's own colour
            g.setColorAt(0, self.tint.darker(320)); g.setColorAt(1, self.tint.darker(140))
        else:
            g.setColorAt(0, qc(self.hues[0])); g.setColorAt(1, qc(self.hues[1], 220))
        p.fillRect(art, QBrush(g))
        if not self.icon.isNull():
            glow = QRadialGradient(art.center(), art.height() * 0.75)
            glow.setColorAt(0, QColor(255, 255, 255, 40)); glow.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(art, QBrush(glow))
            side = int(min(art.height() - 30, 92))
            ic = self.icon.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap(int(art.center().x() - ic.width() / 2), int(art.center().y() - ic.height() / 2), ic)
        if not self.pix.isNull():  # real cover art, cropped to fill, with a red grade
            sc = self.pix.scaled(int(art.width()), int(art.height()), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap(int(art.x()), int(art.y()), sc, int((sc.width() - art.width()) / 2), int((sc.height() - art.height()) / 2),
                         int(art.width()), int(art.height()))
            tint = QLinearGradient(art.topLeft(), art.bottomRight()); tint.setColorAt(0, qc(G["nv"], 10)); tint.setColorAt(1, qc(G["nv"], 70))
            p.fillRect(art, QBrush(tint))
        p.setPen(QPen(QColor(255, 255, 255, 26), 1)); p.setBrush(Qt.NoBrush)  # hex mesh (outline only)
        s = 16
        for row in (range(10) if self.pix.isNull() and self.icon.isNull() else ()):
            for col in range(9):
                cx = art.x() + col * s * 1.75 + (s * 0.875 if row % 2 else 0); cy = art.y() + row * s * 1.5
                hexp = QPolygonF([QPointF(cx + s * math.cos(math.radians(60 * k + 30)), cy + s * math.sin(math.radians(60 * k + 30))) for k in range(6)])
                p.drawPolygon(hexp)
        shade = QLinearGradient(0, art.y(), 0, art.bottom()); shade.setColorAt(0.5, QColor(0, 0, 0, 0)); shade.setColorAt(1, QColor(0, 0, 0, 120))
        p.fillRect(art, QBrush(shade))
        p.restore()
        if self.pix.isNull() and self.icon.isNull():
            initials = "".join(w[0] for w in self.game["name"].split()[:2]).upper()
            p.setFont(head_font(60, QFont.Bold, 2)); p.setPen(QColor(255, 255, 255, 235))
            p.drawText(art, Qt.AlignCenter, initials)
        badge = "STEAM" if self.game.get("steam_appid") else ("APP" if self.game.get("type") in ("web", "app") else "")
        if badge == "APP":
            b = QRectF(r.right() - 56, r.y() + 10, 44, 20)
            p.setPen(Qt.NoPen); p.setBrush(QColor(8, 3, 5, 200)); p.drawPolygon(chamfer(b, 6))
            p.setPen(qc(G["lime"])); p.setFont(head_font(12, QFont.Bold, 2)); p.drawText(b, Qt.AlignCenter, "APP")
        if self.game.get("steam_appid"):
            b = QRectF(r.right() - 74, r.y() + 10, 62, 20)
            p.setPen(Qt.NoPen); p.setBrush(QColor(8, 3, 5, 200)); p.drawPolygon(chamfer(b, 6))
            p.setPen(qc(G["mint"])); p.setFont(head_font(12, QFont.Bold, 2)); p.drawText(b, Qt.AlignCenter, "STEAM")
        p.setFont(head_font(19, QFont.Bold, 0.5)); p.setPen(qc(G["ink"]))
        p.drawText(QRectF(r.x() + 16, art.bottom() + 12, r.width() - 32, 26), Qt.AlignLeft | Qt.AlignVCenter, self.game["name"])
        p.setFont(head_font(14, QFont.Bold, 1.5)); p.setPen(qc(G["lime"] if self.hover else G["nv"]))
        is_app = self.game.get("type") in ("web", "app")
        p.drawText(QRectF(r.x() + 16, art.bottom() + 40, r.width() - 32, 22), Qt.AlignLeft | Qt.AlignVCenter,
                   "▶  OPEN" if is_app else ("▶  PLAY  ·  GAME MODE" if hostos.FEATURES["game_mode"] else "▶  PLAY"))
        p.setPen(QPen(qc(G["lime"] if self.hover else G["nv"], 255 if self.hover else 140), 1.5)); p.setBrush(Qt.NoBrush)
        p.drawPolygon(poly)
        p.end()


# Sites whose video is copy-protected: the gpuos Browser can't play them, so they open with Chrome's app mode.
DRM_SITES = ("netflix.", "disneyplus.", "primevideo.", "amazon.", "hulu.", "max.com", "hbomax.", "paramountplus.",
             "stan.com.au", "binge.com.au", "open.spotify.com", "music.apple.", "tv.apple.", "crunchyroll.")
CHROME = hostos.chrome_argv() or []  # Chrome (or Edge on Windows); [] = not installed
CHROME_CLASSES = ["google-chrome", "com.google.chrome", "chrome-"]


def needs_chrome(url):
    return bool(CHROME) and any(d in url.lower() for d in DRM_SITES)


def popular_apps():
    """One-click apps for the + ADD menu (installed apps are used when present)."""
    import shutil
    installed = set()
    if hostos.IS_LINUX and shutil.which("flatpak"):
        import subprocess
        installed = set(subprocess.run(["flatpak", "list", "--app", "--columns=application"],
                                       capture_output=True, text=True).stdout.split())
    apps = [{"name": "Netflix", "type": "web", "url": "https://www.netflix.com"},
            {"name": "Disney+", "type": "web", "url": "https://www.disneyplus.com"},
            {"name": "Prime Video", "type": "web", "url": "https://www.primevideo.com"},
            {"name": "YouTube", "type": "web", "url": "https://www.youtube.com"},
            {"name": "Twitch", "type": "web", "url": "https://www.twitch.tv"}]
    apps.append({"name": "Spotify", "type": "app", "command": "flatpak run com.spotify.Client", "classes": ["spotify"]}
                if "com.spotify.Client" in installed else {"name": "Spotify", "type": "web", "url": "https://open.spotify.com"})
    apps.append({"name": "Discord", "type": "app", "command": "flatpak run com.discordapp.Discord", "classes": ["discord"]}
                if "com.discordapp.Discord" in installed else {"name": "Discord", "type": "web", "url": "https://discord.com/app"})
    return apps


class ArtWorker(QThread):
    """Downloads/copies artwork for library apps that don't have any yet."""
    done = Signal()

    def __init__(self, entries):
        super().__init__(); self.entries = entries

    def run(self):
        for e in self.entries:
            try:
                appart.fetch(e)
            except Exception:
                pass
        self.done.emit()


class AddWebDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Add web app"); self.setMinimumWidth(480)
        f = QFormLayout(self)
        self.name = QLineEdit(); self.url = QLineEdit(); self.url.setPlaceholderText("https://www.example.com")
        f.addRow("Name", self.name); f.addRow("Web address", self.url)
        note = QLabel("Netflix, Disney+, Prime Video and similar open with Chrome so their protected video can play.")
        note.setObjectName("muted"); note.setWordWrap(True); f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); f.addRow(bb)

    def entry(self):
        url = self.url.text().strip()
        if url and "://" not in url:
            url = "https://" + url
        return {"name": self.name.text().strip(), "type": "web", "url": url}


class AddGameDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent); self.setWindowTitle("Add game"); self.setMinimumWidth(480)
        f = QFormLayout(self)
        self.name = QLineEdit(); self.cmd = QLineEdit()
        browse = QPushButton("Browse…"); browse.clicked.connect(self.pick)
        row = QHBoxLayout(); row.addWidget(self.cmd); row.addWidget(browse)
        f.addRow("Name", self.name); f.addRow("Command", row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); f.addRow(bb)

    def pick(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose the game's program")
        if p:
            self.cmd.setText(p)
            if not self.name.text():
                self.name.setText(os.path.splitext(os.path.basename(p))[0].replace("_", " ").title())


class LibraryPanel(HudPanel):
    status = Signal(str)

    def __init__(self):
        super().__init__("LIBRARY"); self.workers = []
        self.mode_enabled = lambda: True  # the shell replaces this with its AUTO/OFF setting
        self.art_tried = set()
        v = QVBoxLayout(self); v.setContentsMargins(24, 14, 24, 20); v.setSpacing(14)
        top = QHBoxLayout(); top.addStretch()
        self.count = label("", "muted"); self.count.setFont(head_font(14, QFont.DemiBold, 1)); top.addWidget(self.count)
        top.addSpacing(10)
        self.addbtn = QPushButton("+ ADD"); self.addbtn.clicked.connect(self.add_menu); top.addWidget(self.addbtn)
        v.addLayout(top)
        dm = QHBoxLayout(); l = label("MOVE ASIDE WHILE PLAYING", "muted"); l.setFont(head_font(13, QFont.DemiBold, 1.5)); dm.addWidget(l)
        self.demote = QLineEdit(", ".join(gx.play.DEFAULT_DEMOTE))
        self.demote.setToolTip("App names pushed onto the E-cores at low priority during a game. Protected apps are always skipped.")
        dm.addWidget(self.demote, 1); v.addLayout(dm)
        if not hostos.FEATURES["game_mode"]:  # nothing is moved aside without game mode
            l.hide(); self.demote.hide()
        self.grid_host = QWidget(); self.grid_host.setObjectName("gridhost"); self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(18); self.grid.setContentsMargins(0, 6, 0, 0); self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(self.grid_host)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.viewport().setAutoFillBackground(False); self.grid_host.setAutoFillBackground(False)
        self.scroll = sc; self.cols = 0; self.tiles = []
        v.addWidget(sc, 1)
        self.last = label(("Click a game to play it in game mode" if hostos.FEATURES["game_mode"] else "Click a game to play it")
                          + "  ·  Steam games are found automatically  ·  right-click your own games to remove", "muted")
        self.last.setWordWrap(True); v.addWidget(self.last)
        self.refresh()

    def fetch_missing_art(self, games):
        if not appart or getattr(self, "art_worker", None) and self.art_worker.isRunning():
            return
        missing = [g for g in games if g.get("type") in ("web", "app") and not appart.art_path(g)
                   and g["name"] not in self.art_tried]
        if missing:
            self.art_tried.update(g["name"] for g in missing)
            self.art_worker = ArtWorker(missing)
            self.art_worker.done.connect(self.refresh); self.art_worker.start()

    def demote_list(self):
        return [x.strip() for x in self.demote.text().split(",") if x.strip()]

    def refresh(self):
        games_ = gx.all_games()
        napps = sum(1 for g in games_ if g.get("type") in ("web", "app"))
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide(); w.deleteLater()  # hide now, or the old tile shows through until Qt deletes it
        games = gx.all_games()
        ng = len(games) - napps
        self.count.setText(f"{ng} GAME{'S' if ng != 1 else ''}  ·  {napps} APP{'S' if napps != 1 else ''}")
        self.tiles = []
        self.fetch_missing_art(games)
        for i, g in enumerate(games):
            t = Tile(g, i)
            t.clicked.connect(lambda _=False, g=g: self.play(g))
            t.setContextMenuPolicy(Qt.CustomContextMenu)
            t.customContextMenuRequested.connect(lambda pos, g=g, t=t: self.menu(g, t.mapToGlobal(pos)))
            self.tiles.append(t)
        self.cols = 0; self.reflow()

    def reflow(self):
        """Fit as many tile columns as the panel width allows."""
        avail = self.scroll.viewport().width()
        cols = max(1, (avail + 18) // (224 + 18))
        if cols == self.cols:
            return
        self.cols = cols
        for t in self.tiles:
            self.grid.removeWidget(t)
        for i, t in enumerate(self.tiles):
            self.grid.addWidget(t, i // cols, i % cols)

    def resizeEvent(self, e):
        super().resizeEvent(e); self.reflow()

    def menu(self, g, pos):
        if g.get("steam_appid"):
            return  # Steam games are managed in Steam
        m = QMenu(self); rm = m.addAction(f"Remove {g['name']}")
        if m.exec(pos) == rm:
            gx.save_games([x for x in gx.load_games() if x["name"] != g["name"]]); self.refresh()

    open_app = Signal(dict)  # the shell opens apps (web apps, installed apps) as tabs

    def add_menu(self):
        m = QMenu(self)
        game = m.addAction("Game or program…")
        web = m.addAction("Web app…")
        m.addSeparator()
        have = {g["name"].lower() for g in gx.load_games()}
        pops = {}
        sub = m.addMenu("Popular apps")
        for a in popular_apps():
            act = sub.addAction(a["name"] + ("   ✓ added" if a["name"].lower() in have else ""))
            act.setEnabled(a["name"].lower() not in have); pops[act] = a
        chosen = m.exec(self.addbtn.mapToGlobal(self.addbtn.rect().bottomLeft()))
        if chosen == game:
            self.add_game()
        elif chosen == web:
            d = AddWebDialog(self)
            if d.exec() and d.entry()["name"] and d.entry()["url"]:
                self.save_entry(d.entry())
        elif chosen in pops:
            self.save_entry(dict(pops[chosen]))

    def save_entry(self, entry):
        games = [g for g in gx.load_games() if g["name"].lower() != entry["name"].lower()]
        games.append(entry); gx.save_games(games); self.refresh()
        self.last.setText(f"Added {entry['name']}. Click its tile to open it.")

    def add_game(self):
        d = AddGameDialog(self)
        if d.exec() and d.name.text().strip() and d.cmd.text().strip():
            games = gx.load_games(); games.append({"name": d.name.text().strip(), "command": d.cmd.text().strip()})
            gx.save_games(games); self.refresh()

    def play(self, g):
        if g.get("type") in ("web", "app"):  # apps open as tabs, never in game mode
            self.open_app.emit(g); return
        use = self.mode_enabled()
        if use:
            self.status.emit(f"GAME MODE ON  ·  {g['name'].upper()}")
            self.last.setText(f"Playing {g['name']}… background apps moved to the E-cores.")
        else:
            self.last.setText(f"Playing {g['name']}" + (" (game mode is off)." if hostos.FEATURES["game_mode"] else "…"))
        w = GameWorker(g, self.demote_list(), use); w.done.connect(self.finished); self.workers.append(w); w.start()

    def finished(self, name, rc, out):
        tail = [ln for ln in out.splitlines() if not ln.startswith("[play]")][-2:]
        self.last.setText(f"{name} exited ({'ok' if rc == 0 else 'code ' + str(rc)}). " + " ".join(tail))
        self.status.emit("GAME MODE OFF")
        self.workers = [w for w in self.workers if w.isRunning()]


class ChatPanel(HudPanel):
    def __init__(self):
        super().__init__("GX ASSISTANT", G["mint"]); self.setFixedWidth(400)
        self.messages = [{"role": "system", "content": gx.SYSTEM}]; self.worker = None
        v = QVBoxLayout(self); v.setContentsMargins(22, 14, 22, 22); v.setSpacing(12)
        top = QHBoxLayout(); top.addStretch()
        self.model = label("NEMOTRON · NOT ASKED YET", "pill")
        self.model.setToolTip("Tries Nemotron 3 Ultra first, falls back to Nemotron 3.5 Super if your account can't use Ultra yet.")
        top.addWidget(self.model); v.addLayout(top)
        self.view = QTextBrowser(); self.view.setOpenExternalLinks(True); v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.input = QLineEdit(); self.input.setPlaceholderText("Ask gx… e.g. is my GPU running hot?")
        self.input.returnPressed.connect(self.send)
        self.btn = QPushButton("SEND"); self.btn.setObjectName("primary"); self.btn.clicked.connect(self.send)
        row.addWidget(self.input, 1); row.addWidget(self.btn); v.addLayout(row)
        self.html = []
        self.add("gx", "Online. I can check your hardware, explain performance, and launch games"
                       + (" in game mode" if hostos.FEATURES["game_mode"] else "") + ". Launching always asks you first.")

    def add(self, who, text):
        color = G["mint"] if who == "gx" else G["lime"]
        body = html.escape(text).replace("\n", "<br>")
        self.html.append(f"<div style='margin:0 0 16px 0'>"
                         f"<span style='color:{color};font-family:{HEAD};font-size:15px;font-weight:700;letter-spacing:2px'>"
                         f"{who.upper()}</span>"
                         f"<div style='margin-top:4px;line-height:150%;color:{G['ink']}'>{body}</div></div>")
        self.view.setHtml("".join(self.html))
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())

    def send(self):
        q = self.input.text().strip()
        if not q or (self.worker and self.worker.isRunning()):
            return
        self.input.clear(); self.add("you", q)
        self.messages.append({"role": "user", "content": q})
        self.btn.setEnabled(False); self.btn.setText("· · ·")
        self.worker = ChatWorker(self.messages); self.worker.reply.connect(self.got); self.worker.start()

    def got(self, text, model):
        self.add("gx", text); self.btn.setEnabled(True); self.btn.setText("SEND")
        nice = {"nemotron-3-ultra-550b-a55b": "NEMOTRON 3 ULTRA",
                "nemotron-3.5-super-vl-120b-a12b": "NEMOTRON 3.5 SUPER"}.get(model.split("/")[-1], model.split("/")[-1].upper())
        self.model.setText(nice)


class TuneWorker(QThread):
    done = Signal(int, str)

    def __init__(self, argv):
        super().__init__(); self.argv = argv

    def run(self):
        import subprocess
        try:
            r = subprocess.run(self.argv, capture_output=True, text=True, timeout=120)
            self.done.emit(r.returncode, (r.stdout + r.stderr).strip())
        except Exception as e:
            self.done.emit(1, str(e))


class Readout(QWidget):
    def __init__(self, title):
        super().__init__(); self.title = title; self.val = "—"; self.sub = ""; self.setFixedHeight(78)

    def set(self, val, sub=""):
        self.val, self.sub = val, sub; self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(qc(G["nv"], 60), 1)); p.setBrush(QColor(12, 4, 6, 170)); p.drawPolygon(chamfer(r, 10))
        p.setPen(qc(G["muted"])); p.setFont(head_font(12, QFont.DemiBold, 2))
        p.drawText(QRectF(14, 8, r.width() - 20, 16), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.setPen(qc(G["ink"])); p.setFont(head_font(28, QFont.Bold, 0.5))
        p.drawText(QRectF(14, 24, r.width() - 20, 32), Qt.AlignLeft | Qt.AlignVCenter, self.val)
        p.setPen(qc(G["nv"])); p.setFont(head_font(13, QFont.DemiBold, 1))
        p.drawText(QRectF(14, 54, r.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, self.sub)
        p.end()


class TuningPanel(HudPanel):
    """NVIDIA GPU tuning via nvidia-smi. Changes need root (KDE password prompt) and last until reboot."""

    def __init__(self):
        super().__init__("NVIDIA GPU"); self.worker = None; self.t = {}
        v = QVBoxLayout(self); v.setContentsMargins(24, 48, 24, 20); v.setSpacing(12)
        grid = QGridLayout(); grid.setSpacing(12)
        self.r_limit = Readout("POWER LIMIT"); self.r_draw = Readout("POWER DRAW"); self.r_core = Readout("CORE CLOCK")
        self.r_mem = Readout("MEMORY CLOCK"); self.r_temp = Readout("TEMPERATURE"); self.r_state = Readout("PERFORMANCE STATE")
        self.r_driver = Readout("DRIVER"); self.r_pcie = Readout("PCIe LINK"); self.r_video = Readout("VIDEO ENGINES")
        for i, w in enumerate((self.r_limit, self.r_draw, self.r_core, self.r_mem, self.r_temp, self.r_state,
                               self.r_driver, self.r_pcie, self.r_video)):
            grid.addWidget(w, i // 3, i % 3)
        v.addLayout(grid)

        h = label("PRESETS", "muted"); h.setFont(head_font(13, QFont.Bold, 2.5)); v.addWidget(h)
        pr = QHBoxLayout(); pr.setSpacing(12)
        self.presets = []
        perf = "max power  ·  persistence on" if hostos.FEATURES["persistence_mode"] else "max power"
        for name, desc in (("QUIET", "200 W  ·  cooler, quieter"), ("BALANCED", "NVIDIA default"), ("PERFORMANCE", perf)):
            b = QPushButton(f"{name}\n{desc}"); b.setMinimumHeight(56)
            b.setStyleSheet("text-align: left; padding: 10px 16px; font-size: 16px;")
            b.clicked.connect(lambda _=False, n=name: self.preset(n)); pr.addWidget(b); self.presets.append(b)
        v.addLayout(pr)

        h2 = label("POWER LIMIT", "muted"); h2.setFont(head_font(13, QFont.Bold, 2.5)); v.addWidget(h2)
        sl = QHBoxLayout(); sl.setSpacing(14)
        self.lo = label("100 W", "muted"); self.slider = QSlider(Qt.Horizontal); self.hi = label("340 W", "muted")
        self.slider.setRange(100, 340); self.slider.valueChanged.connect(lambda val: self.sval.setText(f"{val} W"))
        self.sval = QLabel("— W"); self.sval.setFont(head_font(24, QFont.Bold)); self.sval.setFixedWidth(90)
        apply = QPushButton("APPLY"); apply.setObjectName("primary"); apply.clicked.connect(self.apply_power)
        for w in (self.lo, self.slider, self.hi, self.sval, apply):
            sl.addWidget(w, 1 if w is self.slider else 0)
        v.addLayout(sl)

        row = QHBoxLayout(); row.setSpacing(12)
        self.persist = QPushButton("PERSISTENCE MODE: —"); self.persist.clicked.connect(self.toggle_persist)
        self.persist.setToolTip("Keeps the driver loaded between programs, so games start their GPU work slightly faster.")
        reset = QPushButton("RESET TO DEFAULTS"); reset.clicked.connect(lambda: self.run_cmd(gx.tuning_command("reset"), "Reset to NVIDIA defaults"))
        nvs = QPushButton("ADVANCED…"); nvs.setToolTip("Open NVIDIA's own settings app"); nvs.clicked.connect(self.open_nvidia_settings)
        for w in (self.persist, reset, nvs):
            row.addWidget(w)
        self.persist.setVisible(hostos.FEATURES["persistence_mode"])  # Linux-only nvidia-smi feature
        row.addStretch(); v.addLayout(row)
        h3 = label("PROGRAMS USING THE GPU", "muted"); h3.setFont(head_font(13, QFont.Bold, 2.5)); v.addWidget(h3)
        self.procs = QListWidget(); self.procs.setObjectName("procs"); self.procs.setMinimumHeight(80)
        v.addWidget(self.procs, 1)
        self.status = label(("Changes ask Windows for permission" if hostos.IS_WINDOWS else "Changes ask for your password")
                            + " and last until you restart the PC.", "muted")
        self.status.setWordWrap(True); v.addWidget(self.status)
        self.refresh()
        tm = QTimer(self); tm.timeout.connect(self.refresh); tm.start(2000)

    def refresh(self):
        if not self.isVisible() and self.t:
            return
        try:
            t = gx.gpu_tuning()
        except Exception:
            return
        if not t:
            return
        try:
            float(t["power.limit"]), float(t["power.min_limit"]), float(t["power.max_limit"])
        except (KeyError, ValueError):  # readings not available on this GPU/driver
            return
        first = not self.t
        self.t = t
        f = lambda k: float(t[k])
        self.r_limit.set(f"{f('power.limit'):.0f} W", f"default {f('power.default_limit'):.0f}  ·  range {f('power.min_limit'):.0f}–{f('power.max_limit'):.0f}")
        self.r_draw.set(f"{f('power.draw'):.0f} W", f"{f('power.draw') / f('power.limit') * 100:.0f}% of limit")
        self.r_core.set(f"{t['clocks.gr']} MHz", f"max {t['clocks.max.gr']} MHz")
        self.r_mem.set(f"{t['clocks.mem']} MHz", f"max {t['clocks.max.mem']} MHz")
        self.r_temp.set(f"{t['temperature.gpu']}°C", f"fan {t['fan.speed']}%")
        self.r_state.set(t["pstate"], "P0 = full speed  ·  P8 = idle")
        self.refresh_extra()
        on = t["persistence_mode"].lower() == "enabled"
        self.persist.setText(f"PERSISTENCE MODE: {'ON' if on else 'OFF'}")
        if first:
            self.slider.setRange(int(f("power.min_limit")), int(f("power.max_limit")))
            self.lo.setText(f"{f('power.min_limit'):.0f} W"); self.hi.setText(f"{f('power.max_limit'):.0f} W")
            self.slider.setValue(int(f("power.limit"))); self.sval.setText(f"{int(f('power.limit'))} W")

    def refresh_extra(self):
        import re
        import subprocess
        try:
            q = subprocess.run(["nvidia-smi", "--query-gpu=driver_version,pcie.link.gen.current,pcie.link.gen.max,"
                                "pcie.link.width.current,pcie.link.width.max,vbios_version,utilization.encoder,utilization.decoder",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10).stdout.strip().split(", ")
            table = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return
        cuda = (re.search(r"CUDA Version: ([\d.]+)", table) or [None, "—"])[1]
        if len(q) == 8:
            self.r_driver.set(q[0], f"CUDA {cuda}  ·  VBIOS {q[5]}")
            self.r_pcie.set(f"Gen {q[1]} x{q[3]}", f"max Gen {q[2]} x{q[4]}  ·  drops when idle")
            self.r_video.set(f"{q[6]}% / {q[7]}%", "encoder / decoder use")
        rows = re.findall(r"\|\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\w+)\s+(.+?)\s+(\d+)MiB\s*\|", table)
        self.procs.clear()
        for pid, typ, name, mib in sorted(rows, key=lambda r: -int(r[3])):
            kind = {"G": "graphics", "C": "compute", "C+G": "both"}.get(typ, typ)
            # nvidia-smi cuts long names short; the system knows the real one
            pname = hostos.proc_name(pid, os.path.basename(name.split()[0]))
            self.procs.addItem(f"{int(mib):>6} MiB   {kind:<9} {pname[:40]}  (pid {pid})")
        if not rows:
            self.procs.addItem("No programs are using the GPU right now.")

    def run_cmd(self, argv, what):
        if self.worker and self.worker.isRunning():
            return
        self.status.setText(f"{what}… " + ("allow the change in the Windows prompt." if hostos.IS_WINDOWS
                                            else "enter your password in the prompt."))
        self.worker = TuneWorker(argv)
        self.worker.done.connect(lambda rc, out: self.finished(rc, out, what)); self.worker.start()

    def finished(self, rc, out, what):
        if rc == 0:
            self.status.setText(f"✓ {what}. Lasts until you restart the PC.")
        elif hostos.admin_cancelled(rc):
            self.status.setText(f"{what}: cancelled.")
        else:
            self.status.setText(f"{what} failed: {out.splitlines()[-1] if out else 'code ' + str(rc)}")
        self.t = {}; self.refresh()

    def apply_power(self):
        w = self.slider.value()
        self.run_cmd(gx.tuning_command("power", w), f"Power limit set to {w} W")

    def preset(self, name):
        t = self.t or gx.gpu_tuning()
        if name == "QUIET":
            self.run_cmd(gx.tuning_command("power", 200), "Quiet preset (200 W)")
        elif name == "BALANCED":
            self.run_cmd(gx.tuning_command("reset"), "Balanced preset (NVIDIA defaults)")
        else:
            mx = int(float(t["power.max_limit"]))
            if hostos.FEATURES["persistence_mode"]:
                self.run_cmd(hostos.admin_argv([["nvidia-smi", "-pl", str(mx)], ["nvidia-smi", "-pm", "1"]]),
                             f"Performance preset ({mx} W, persistence on)")
            else:
                self.run_cmd(gx.tuning_command("power", mx), f"Performance preset ({mx} W)")

    def toggle_persist(self):
        on = (self.t.get("persistence_mode", "").lower() == "enabled")
        self.run_cmd(gx.tuning_command("persist", not on), f"Persistence mode {'off' if on else 'on'}")

    def open_nvidia_settings(self):
        argv = hostos.nvidia_settings_argv()
        if argv:
            hostos.spawn(argv)
        else:
            self.status.setText(f"{hostos.nvidia_settings_name()} isn't installed.")


class BuiltinHost(HudPanel):
    """Red frame around a built-in gpuos app (Terminal, Browser)."""

    def __init__(self, title, widget, accent=None):
        super().__init__(title, accent)
        self.widget = widget
        v = QVBoxLayout(self); v.setContentsMargins(16, 44, 16, 16); v.addWidget(widget)


class AppHost(HudPanel):
    """The page behind an app tab. KWin places the app's window inside this frame."""

    def __init__(self):
        super().__init__("APP")
        v = QVBoxLayout(self); v.setContentsMargins(24, 60, 24, 24)
        self.msg = label("Opening…", "muted"); self.msg.setAlignment(Qt.AlignCenter); v.addWidget(self.msg, 1)

    def show_app(self, name):
        self.title = name.upper(); self.msg.setText(f"{name} is shown here. If it isn't, click its tab again."); self.update()


class Shell(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle("BloodGPUOS"); self.resize(1480, 900)
        icon = os.path.join(HERE, "gpuos.svg")
        if os.path.exists(icon):
            self.setWindowIcon(QIcon(icon))
        self.bg = Backdrop(); self.setCentralWidget(self.bg)
        v = QVBoxLayout(self.bg); v.setContentsMargins(20, 14, 20, 18); v.setSpacing(16)

        bar = QHBoxLayout(); bar.setSpacing(14)
        if os.path.exists(EMBLEM):
            logo = QLabel(); logo.setPixmap(QIcon(EMBLEM).pixmap(40, 40))
            bar.addWidget(logo)
        word = QLabel(f"<span style='color:{G['nv']}'>BLOOD</span>GPU<span style='color:{G['lime']}'>OS</span>"); word.setTextFormat(Qt.RichText)
        word.setFont(head_font(32, QFont.Bold, 3)); bar.addWidget(word)
        sep = QFrame(); sep.setFixedSize(1, 30); sep.setStyleSheet(f"background: {G['nv']};"); bar.addWidget(sep)
        sub = QLabel("POWERED BY NVIDIA GEFORCE RTX"); sub.setFont(head_font(14, QFont.DemiBold, 2.5))
        sub.setStyleSheet(f"color: {G['muted']};"); bar.addWidget(sub)
        bar.addSpacing(10)
        self.mode = QPushButton("GAME MODE · AUTO"); self.mode.setObjectName("modebtn"); self.mode.setCursor(Qt.PointingHandCursor)
        self.mode.setToolTip("AUTO: game mode switches on by itself whenever a game is running (Steam games or games\n"
                             "from the gpuos library) and off when you quit. Click to switch between AUTO and OFF.")
        self.mode.clicked.connect(self.toggle_auto)
        self.auto = True          # game mode follows running games
        self.auto_game = None     # (appid, name, Demotion) while an outside-launched game is running
        bar.addWidget(self.mode)
        bar.addStretch()
        if gx.steam_installed():
            st = QPushButton("STEAM BIG PICTURE"); st.setObjectName("steam"); st.clicked.connect(self.open_steam)
            st.setToolTip("Open Steam in Big Picture mode"); bar.addWidget(st)
        self.running_box = QHBoxLayout(); self.running_box.setSpacing(6); bar.addLayout(self.running_box)
        self.running = {}  # key -> chip widget; keys are window ids (full-screen apps) or "game:<appid>"
        apps = QPushButton("APPS"); apps.clicked.connect(lambda: self.apps_menu(apps)); bar.addWidget(apps)
        self.power_btn = QPushButton("⏻"); self.power_btn.setToolTip("Power")
        self.power_btn.clicked.connect(lambda: self.power_menu(self.power_btn))
        bar.addSpacing(16)
        self.clock = QLabel(); self.clock.setFont(head_font(20, QFont.DemiBold, 2)); bar.addWidget(self.clock)
        bar.addSpacing(8); bar.addWidget(self.power_btn)
        v.addLayout(bar)

        body = QHBoxLayout(); body.setSpacing(16)
        self.stats = StatsPanel(); self.lib = LibraryPanel(); self.tune = TuningPanel(); self.chat = ChatPanel()
        self.apphost = AppHost()
        self.pages = QStackedWidget(); self.pages.addWidget(self.lib); self.pages.addWidget(self.tune); self.pages.addWidget(self.apphost)
        self.tabbar = QTabBar(); self.tabbar.setDrawBase(False); self.tabbar.setExpanding(False)
        self.tabbar.setTabsClosable(True); self.tabbar.setMovable(True); self.tabbar.setElideMode(Qt.ElideRight)
        self.tabbar.setUsesScrollButtons(True)
        for name in ("LIBRARY", "GPU TUNING"):
            i = self.tabbar.addTab("NVIDIA GPU" if name == "GPU TUNING" else name); self.tabbar.setTabData(i, name)
            self.tabbar.setTabButton(i, QTabBar.RightSide, None)
        self.tabbar.currentChanged.connect(self.tab_changed)
        self.tabbar.tabCloseRequested.connect(self.tab_close)
        center = QVBoxLayout(); center.setSpacing(0); center.setContentsMargins(0, 0, 0, 0)
        center.addWidget(self.tabbar); center.addWidget(self.pages, 1)
        body.addWidget(self.stats); body.addLayout(center, 1); body.addWidget(self.chat)
        self.tabsys = wm.KWinTabs(self) if wm and "--screenshot" not in sys.argv else None
        if self.tabsys and self.tabsys.ok:
            self.tabsys.claimed.connect(self.window_claimed)
            self.tabsys.bridge.home.connect(self.go_home)
            self.tabsys.left_fullscreen.connect(self.app_left_fullscreen)
            self.tabsys.gone.connect(self.app_gone)
            self.tabsys.retitled.connect(self.app_retitled)
            self.tabsys.bridge.open_app.connect(self.open_app)
            self.tabsys.bridge.select_tab.connect(self.select_tab)
            self.tabsys.bridge.close_tab.connect(self.close_tab_named)
        self.reapply = QTimer(self); self.reapply.setSingleShot(True); self.reapply.timeout.connect(self.push_tabs)
        self.tab_buttons = {}
        self.builtins = {}
        v.addLayout(body, 1)

        self.lib.status.connect(self.set_mode)
        self.lib.mode_enabled = lambda: self.auto and hostos.FEATURES["game_mode"]
        self.lib.open_app.connect(self.open_library_app)
        gx.CONFIRM = ConfirmBridge(self)
        self.tick(); t = QTimer(self); t.timeout.connect(self.tick); t.start(1000)
        self.sw = StatsWorker(); self.sw.stats.connect(self.stats.update_stats); self.sw.start()
        if settings:
            self.apply_settings(settings.load())
            self.auto = settings.load().get("game_mode_auto", True)
        self.set_mode(self.idle_label())
        self.gamewatch = QTimer(self); self.gamewatch.timeout.connect(self.watch_games); self.gamewatch.start(3000)

    def show_page(self, i):
        self.tabbar.setCurrentIndex(i)

    # ---- tabs ----
    def tab_index(self, wid):
        for i in range(self.tabbar.count()):
            if self.tabbar.tabData(i) == wid:
                return i
        return -1

    def tab_changed(self, i):
        key = self.tabbar.tabData(i)
        if key == "LIBRARY":
            self.pages.setCurrentWidget(self.lib)
        elif key == "GPU TUNING":
            self.pages.setCurrentWidget(self.tune); self.tune.t = {}; self.tune.refresh()
        elif key and key in self.builtins:
            h = self.builtins[key]; self.pages.setCurrentWidget(h)
            w = h.widget
            QTimer.singleShot(0, (w.focus if hasattr(w, "focus") else w.setFocus))
        elif key:
            self.apphost.show_app(self.tabbar.tabText(i)); self.pages.setCurrentWidget(self.apphost)
        self.push_tabs()

    def active_wid(self):
        key = self.tabbar.tabData(self.tabbar.currentIndex())
        return key if key and key not in ("LIBRARY", "GPU TUNING") and not key.startswith("int-") else None

    def app_rect(self):
        tl = self.apphost.mapTo(self, self.apphost.rect().topLeft())
        inset = 7  # keep the red edges visible around the app
        return (tl.x() + inset, tl.y() + inset, self.apphost.width() - 2 * inset, self.apphost.height() - 2 * inset)

    def wm(self, **kw):
        """Push window state to KWin. gpuos sits below other windows only while a tab app is showing."""
        if self.tabsys and self.tabsys.ok:
            active = self.active_wid()
            self.tabsys.apply(active=active, rect=self.app_rect(), shell_below=bool(active), **kw)

    def push_tabs(self):
        self.wm()

    def front(self):
        """Show a gpuos page so dialogs aren't hidden behind an app window."""
        if self.active_wid():
            self.tabbar.setCurrentIndex(0)

    # ---- full-screen apps and the RUNNING strip ----
    def window_claimed(self, wid, label, caption, mode):
        if mode == "full":
            self.add_chip(wid, label, resume=lambda w=wid: self.wm(front=w),
                          close=lambda w=wid: self.wm(close=[w]))
            self.wm(front=wid)
            self.lib.last.setText(f"{label} is open full screen. Meta+Esc brings you back to gpuos.")
        else:
            self.app_claimed(wid, label, caption)

    def add_chip(self, key, label, resume, close, confirm=None):
        self.remove_chip(key)
        chip = QFrame(); chip.setObjectName("chip")
        h = QHBoxLayout(chip); h.setContentsMargins(10, 2, 2, 2); h.setSpacing(2)
        b = QPushButton(f"▶ {label.upper()}"); b.setObjectName("chipbtn"); b.setToolTip(f"Go back to {label}")
        b.clicked.connect(lambda _checked=False: resume())  # clicked() passes a bool; don't let it reach resume
        x = QPushButton("✕"); x.setObjectName("chipx"); x.setToolTip(f"Close {label}")

        def do_close():
            self.front()
            if confirm and QMessageBox.question(self, "BloodGPUOS", confirm) != QMessageBox.Yes:
                return
            close()
        x.clicked.connect(do_close)
        h.addWidget(b); h.addWidget(x)
        self.running[key] = chip
        self.running_box.addWidget(chip)

    def remove_chip(self, key):
        chip = self.running.pop(key, None)
        if chip:
            chip.hide(); chip.deleteLater()

    def app_left_fullscreen(self, wid):
        """F11 (or anything that ends full screen) in a full-screen app means: back to gpuos."""
        chip = self.running.get(wid)
        name = chip.findChild(QPushButton, "chipbtn").text()[2:].title() if chip else "The app"
        self.go_home()
        self.lib.last.setText(f"{name} is still open in RUNNING (top bar): click it to go back.")

    def go_home(self):
        """Meta+Esc: minimise full-screen apps and games and show gpuos."""
        pids = []
        if self.auto_game:
            pids = list(gx.play._steam_game_pids(self.auto_game[0]))
        for g in gx.play.running_steam_games().values():
            pids += list(g)
        self.wm(home=True, pids_min=pids)

    def app_claimed(self, wid, label, caption):
        i = self.tabbar.addTab(self.short(label, caption)); self.tabbar.setTabData(i, wid)
        self.tabbar.setTabToolTip(i, caption)
        pop = QPushButton("⧉"); pop.setObjectName("popout"); pop.setToolTip("Pop out into its own window")
        pop.setCursor(Qt.PointingHandCursor); pop.clicked.connect(lambda _=False, w=wid: self.tab_popout(w))
        self.tabbar.setTabButton(i, QTabBar.LeftSide, pop)
        self.tab_buttons[wid] = pop  # keep a Python reference, or PySide frees the button while the tab still uses it
        self.tabbar.setCurrentIndex(i)
        self.apphost.show_app(self.tabbar.tabText(i)); self.pages.setCurrentWidget(self.apphost)
        QTimer.singleShot(50, self.push_tabs)
        QTimer.singleShot(700, self.push_tabs)  # some apps resize themselves right after opening

    @staticmethod
    def short(label, caption):
        cap = caption.split(" — ")[0].split(" - ")[0].strip()
        return f"{label.upper()}  ·  {cap[:22]}" if cap and cap.lower() != label.lower() else label.upper()

    def app_gone(self, wid):
        self.remove_chip(wid)
        i = self.tab_index(wid)
        if i >= 0:
            self.tabbar.removeTab(i)
        btn = self.tab_buttons.pop(wid, None)
        if btn:
            btn.deleteLater()

    def app_retitled(self, wid, caption):
        i = self.tab_index(wid)
        if i >= 0:
            label = self.tabbar.tabText(i).split("  ·  ")[0]
            self.tabbar.setTabText(i, self.short(label, caption)); self.tabbar.setTabToolTip(i, caption)

    def tab_close(self, i):
        wid = self.tabbar.tabData(i)
        if wid in self.builtins:
            self.close_builtin(self.builtins[wid].widget); return
        if wid and wid not in ("LIBRARY", "GPU TUNING") and self.tabsys:
            still = self.active_wid() if self.active_wid() != wid else None
            self.tabsys.apply(active=still, rect=self.app_rect(), close=[wid], shell_below=bool(still))

    def tab_popout(self, wid):
        self.app_gone(wid)
        self.tabsys.release(wid)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "reapply"):
            self.reapply.start(150)

    def open_steam(self):
        if self.tabsys and self.tabsys.ok:
            self.tabsys.expect("Steam", ["steam"], mode="full")
        gx.steam_big_picture()

    def game_running(self):
        return "MODE ON" in self.mode.text()

    def game_launched(self):
        return any(w.isRunning() for w in self.lib.workers)

    # ---- automatic game mode ----
    def idle_label(self):
        if not hostos.FEATURES["game_mode"]:
            return "GAME MODE · SOON"
        return "GAME MODE · AUTO" if self.auto else "GAME MODE · OFF"

    def toggle_auto(self):
        if not hostos.FEATURES["game_mode"]:
            self.lib.last.setText(f"Game mode isn't available on {hostos.platform_name()} yet: games start normally.")
            return
        if self.game_launched() or self.auto_game:
            self.lib.last.setText("A game is running. Game mode turns off by itself when you quit it.")
            return
        self.auto = not self.auto
        if settings:
            cfg = settings.load(); cfg["game_mode_auto"] = self.auto; settings.save(cfg)
        self.set_mode(self.idle_label())
        self.lib.last.setText("Game mode will switch on by itself whenever a game is running." if self.auto
                              else "Game mode is off: games run without it until you switch back to AUTO.")

    def quit_game(self, appid):
        import signal
        for pid in gx.play._steam_game_pids(appid):
            try:
                os.kill(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass

    def watch_games(self):
        """Every few seconds: is a Steam game running that gpuos didn't launch? Apply or remove game mode."""
        if not hostos.FEATURES["game_mode"] or not self.auto or self.game_launched():
            return  # games launched from the gpuos library already run in game mode
        running = gx.play.running_steam_games()
        if self.auto_game:
            appid, name, dem = self.auto_game
            if appid in running:
                gx.play.pin_to_pcores(running[appid])  # pin any new game processes too
                return
            dem.restore(); self.auto_game = None
            self.remove_chip(f"game:{appid}")
            self.set_mode(self.idle_label())
            self.lib.last.setText(f"{name} closed. Game mode off, background apps restored.")
            return
        if running:
            appid, pids = next(iter(running.items()))
            name = next((g["name"] for g in gx.steam_games() if g.get("steam_appid") == appid), f"Steam app {appid}")
            dem = gx.play.Demotion()
            for unit, upids, why in gx.play.candidates(self.lib.demote_list()):
                if not why:
                    dem.apply(unit, upids)
            gx.play.pin_to_pcores(pids)
            self.auto_game = (appid, name, dem)
            self.add_chip(f"game:{appid}", name,
                          resume=lambda a=appid: self.tabsys and self.wm(
                                                                                   pids_front=list(gx.play._steam_game_pids(a))),
                          close=lambda a=appid: self.quit_game(a),
                          confirm=f"Quit {name}? Anything you haven't saved in the game may be lost.")
            self.set_mode(f"GAME MODE ON  ·  {name.upper()}")
            self.lib.last.setText(f"{name} is running: game mode switched on by itself.")

    def set_mode(self, text):
        if "OFF" in text and "·" not in text:  # a library game ended
            text = self.idle_label()
        on = "MODE ON" in text
        self.mode.setText(text)
        self.mode.setStyleSheet(f"color: {'#12060A' if on else G['muted']}; background: {G['lime'] if on else 'rgba(42,10,16,0.8)'};"
                                f"border-color: {G['lime'] if on else 'rgba(211,18,47,0.35)'};")
        self.bg.set_running(not on)  # never animate while a game is running

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange:
            self.bg.set_running(not self.isMinimized() and not self.game_running())
        super().changeEvent(e)

    def tick(self):
        self.clock.setText(time.strftime("%H:%M  ·  %a %d %b").upper())


    # name, command, window classes that identify its window (for opening it as a tab)
    BUILTIN = ("Terminal", "Browser", "Files", "Settings", "NVIDIA GPU")  # drawn by gpuos itself
    # outside apps, opened as KWin-managed tabs: name, command, window classes that identify its window
    if hostos.IS_WINDOWS:
        APPS = [(n, a, c) for n, a, c in (
            ("Google Chrome", CHROME, []),
            ("Windows Settings", ["explorer.exe", "ms-settings:"], []),
            (hostos.nvidia_settings_name(), hostos.nvidia_settings_argv(), []),
            ("File Explorer", ["explorer.exe"], [])) if a]
    else:
        APPS = [("Google Chrome", ["flatpak", "run", "com.google.Chrome"], ["google-chrome", "com.google.chrome"]),
                ("KDE System Settings", ["systemsettings"], ["systemsettings"]),
                ("NVIDIA X Server Settings", ["nvidia-settings"], ["nvidia-settings"]),
                ("Dolphin", ["dolphin"], ["org.kde.dolphin"])]

    def apps_menu(self, btn):
        import shutil
        m = QMenu(self)
        acts = {}
        avail = {"Terminal": term, "Browser": browser, "Files": files, "Settings": settings, "NVIDIA GPU": True}
        for name in self.BUILTIN:
            if avail.get(name):
                acts[m.addAction(name)] = name
        # outside programs aren't listed; the ADVANCED… buttons in Settings and NVIDIA GPU still open them
        a = m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        if a in acts:
            self.open_app(acts[a])

    def open_app(self, name):
        import subprocess
        low = name.lower()
        lib_app = next((g for g in gx.load_games() if g.get("type") in ("web", "app") and g["name"].lower() == low), None)
        if lib_app:
            self.open_library_app(lib_app); return True
        if low in ("nvidia", "nvidia gpu", "nvidia settings", "gpu tuning"):
            self.tabbar.setCurrentIndex(1); return True
        if low in ("files", "file manager") and files:
            f = files.Files()
            self.add_builtin("FILES", f)
            f.title_changed.connect(lambda title, f=f: self.builtin_title(f, "FILES", title))
            f.open_terminal.connect(self.open_terminal_at)
            return True
        if low in ("settings", "system settings") and settings:
            st = settings.Settings()
            self.add_builtin("SETTINGS", st, G["mint"])
            st.title_changed.connect(lambda title, st=st: self.builtin_title(st, "SETTINGS", title))
            st.open_external.connect(self.open_app)
            st.changed.connect(self.apply_settings)
            return True
        if name.lower() == "terminal" and term:
            t = term.Terminal()
            self.add_builtin("TERMINAL", t)
            t.title_changed.connect(lambda title, t=t: self.builtin_title(t, "TERMINAL", title))
            t.finished.connect(lambda t=t: self.close_builtin(t))
            return True
        if name.lower() in ("browser", "chrome") and browser:
            self.add_browser(browser.Browser())
            return True
        for n, argv, classes in self.APPS:
            if n.lower() == name.lower():
                if self.tabsys and self.tabsys.ok:
                    self.tabsys.expect(n, classes)
                hostos.spawn(argv)
                return True
        return False

    def open_terminal_at(self, path):
        if not term:
            return
        t = term.Terminal(cwd=path)
        self.add_builtin("TERMINAL", t)
        t.title_changed.connect(lambda title, t=t: self.builtin_title(t, "TERMINAL", title))
        t.finished.connect(lambda t=t: self.close_builtin(t))

    def apply_settings(self, cfg):
        """Apply gpuos Settings (also called at startup)."""
        gx.play.DEFAULT_DEMOTE[:] = cfg.get("demote") or gx.play.DEFAULT_DEMOTE
        self.lib.demote.setText(", ".join(cfg.get("demote") or []))
        self.bg.enabled = bool(cfg.get("animation", True))
        self.bg.set_running(self.bg.enabled and not self.game_running())
        if not self.bg.enabled:
            self.bg.update()
        model = cfg.get("ai_model", "auto")
        gx.MODELS[:] = [gx.PRIMARY, gx.FALLBACK] if model == "auto" else [model]
        gx.MODEL = gx.MODELS[0]

    # ---- built-in apps ----
    def add_builtin(self, label, widget, accent=None):
        self.n_builtin = getattr(self, "n_builtin", 0) + 1
        key = f"int-{self.n_builtin}"
        host = BuiltinHost(label, widget, accent)
        self.builtins[key] = host
        self.pages.addWidget(host)
        i = self.tabbar.addTab(label); self.tabbar.setTabData(i, key)
        self.tabbar.setCurrentIndex(i)
        return key

    def open_library_app(self, g):
        name = g["name"]
        for key, chip in self.running.items():  # already open: just go back to it
            if chip.findChild(QPushButton, "chipbtn").text() == f"▶ {name.upper()}":
                chip.findChild(QPushButton, "chipbtn").click(); return
        if g.get("type") == "web":  # Chrome's app mode: just the page, and protected video (Netflix etc.) plays
            if not CHROME:  # no Chrome/Edge: show it in the gpuos Browser instead
                if browser:
                    self.add_browser(browser.Browser(url=g["url"]), name.upper())
                return
            argv, classes = CHROME + [f"--app={g['url']}", "--start-fullscreen"], CHROME_CLASSES
        else:
            argv, classes = hostos.split_command(g["command"]), g.get("classes") or [name.lower()]
        if self.tabsys and self.tabsys.ok:
            self.tabsys.expect(name, classes, mode="full")
        hostos.spawn(argv)
        self.lib.last.setText(f"Opening {name}…")

    def add_browser(self, b, label="BROWSER"):
        self.add_builtin(label, b, G["mint"])
        b.title_changed.connect(lambda title, b=b, label=label: self.builtin_title(b, label, title))
        b.open_tab.connect(self.add_browser)

    def key_of(self, widget):
        for k, h in self.builtins.items():
            if h.widget is widget:
                return k
        return None

    def builtin_title(self, widget, label, title):
        import re
        title = re.sub(r"^[\w.-]+@[\w.-]+:\s*", "", title or "")  # "user@host: ~/dir" -> "~/dir"
        k = self.key_of(widget)
        i = self.tab_index(k) if k else -1
        if i >= 0:
            if title.lower().startswith(label.lower()) or label.lower().startswith(title.lower()):
                title = ""  # e.g. a YOUTUBE tab showing the page title "YouTube"
            short = title if len(title) <= 16 else title[:15] + "…"
            self.tabbar.setTabText(i, f"{label}  ·  {short}" if title else label); self.tabbar.setTabToolTip(i, title)
            h = self.builtins[k]; h.title = (f"{label}  ·  {title[:60]}" if title else label).upper(); h.update()

    def close_builtin(self, widget):
        k = self.key_of(widget)
        if not k:
            return
        h = self.builtins.pop(k)
        i = self.tab_index(k)
        if i >= 0:
            self.tabbar.removeTab(i)
        h.widget.shutdown()
        self.pages.removeWidget(h); h.deleteLater()

    def close_tab_named(self, name):
        for key, chip in list(self.running.items()):  # full-screen apps in the RUNNING strip
            if chip.findChild(QPushButton, "chipbtn").text()[2:].lower().startswith(name.lower()):
                if key.startswith("game:"):
                    self.quit_game(key[5:])
                else:
                    self.wm(close=[key])
                return
        for i in range(2, self.tabbar.count()):
            if self.tabbar.tabText(i).lower().startswith(name.lower()):
                self.tab_close(i); return

    def select_tab(self, name):
        for i in range(self.tabbar.count()):
            if self.tabbar.tabText(i).lower().startswith(name.lower()):
                self.tabbar.setCurrentIndex(i); return

    def power_menu(self, btn):
        import subprocess
        m = QMenu(self)
        if not SESSION:  # on the normal KDE desktop gpuos is just an app
            close = m.addAction("Close gpuos")
            if m.exec(btn.mapToGlobal(btn.rect().bottomLeft())) == close:
                self.close()
            return
        lo, rb, sd = m.addAction("Log out (back to login screen)"), m.addAction("Restart"), m.addAction("Shut down")
        a = m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        if a == lo:
            self.close()
        elif a in (rb, sd):
            self.front()
            what = "restart" if a == rb else "shut down"
            if QMessageBox.question(self, "BloodGPUOS", f"Do you want to {what} the PC now?") == QMessageBox.Yes:
                subprocess.Popen(hostos.power_argv("reboot" if a == rb else "poweroff"))

    def closeEvent(self, e):
        for h in list(getattr(self, "builtins", {}).values()):
            h.widget.shutdown()
        if self.tabsys:
            self.tabsys.shutdown()  # tabbed apps get their normal windows back
        if self.auto_game:
            self.auto_game[2].restore(); self.auto_game = None
        self.sw.requestInterruption(); self.sw.wait(2000); super().closeEvent(e)


def load_fonts():
    d = os.path.join(HERE, "fonts")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if f.endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(d, f))
    if hostos.IS_WINDOWS:
        # Linux gets the icon glyphs (⏻ ▶ ⟳ ◀ ✕ ...) from Noto Sans; Windows has Segoe UI Symbol.
        # Load it explicitly so it also works where Qt can't see system fonts (offscreen/CI).
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        fallback = []
        for file, family in (("seguisym.ttf", "Segoe UI Symbol"), ("seguiemj.ttf", "Segoe UI Emoji"), ("segoeui.ttf", "Segoe UI")):
            if os.path.exists(os.path.join(fonts, file)):
                QFontDatabase.addApplicationFont(os.path.join(fonts, file))
                fallback.append(family)
        for fam in (HEAD, BODY, "Hack"):
            QFont.insertSubstitutions(fam, fallback)


def main():
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)  # required by the built-in Browser (Qt WebEngine)
    app = QApplication(sys.argv); app.setApplicationName("gpuos"); app.setDesktopFileName("gpuos")
    load_fonts()
    f = QFont(BODY); f.setPixelSize(13); app.setFont(f)
    app.setStyleSheet(QSS)
    w = Shell()
    if "--screenshot" in sys.argv:
        out = sys.argv[sys.argv.index("--screenshot") + 1]
        for v in [3, 5, 12, 30, 55, 62, 48, 70, 81, 76, 64, 40, 22, 35, 58, 66, 71, 52, 30, 18]:
            w.stats.spark.push(v)
        w.stats.update_stats(gx.t_system_status({}))
        w.chat.add("you", "is my GPU running hot?")
        w.chat.add("gx", "Your GPU is 36 °C, and you have about 11.3 GB of VRAM free out of 12 GB.")
        w.chat.model.setText("NEMOTRON 3.5 SUPER")
        w.bg.t = 3.2
        if "--open" in sys.argv:
            for name in sys.argv[sys.argv.index("--open") + 1].split(","):
                w.open_app(name)
            for _ in range(40):
                app.processEvents(); time.sleep(0.05)
        if "--page" in sys.argv:
            w.show_page(int(sys.argv[sys.argv.index("--page") + 1]))
        w.show(); app.processEvents(); time.sleep(0.3); app.processEvents()
        w.grab().save(out); print("saved", out, "using", QT_BINDING)
        w.close(); app.processEvents()
        return
    import signal  # stopped from outside (kill, logout): close properly so tabbed apps get their windows back
    signal.signal(signal.SIGTERM, lambda *_: w.close())
    if hasattr(signal, "SIGHUP"):  # not on Windows
        signal.signal(signal.SIGHUP, lambda *_: w.close())
    pulse = QTimer(); pulse.timeout.connect(lambda: None); pulse.start(300)  # lets Python see signals while Qt runs
    w.showFullScreen()  # gpuos is always full screen
    QTimer.singleShot(800, w.push_tabs)  # tells KWin to keep gpuos below the apps it opens
    rc = app.exec()
    # Everything is cleaned up in closeEvent; skip Python's final teardown, where Qt WebEngine/DBus
    # objects being destroyed in the wrong order can crash on exit.
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(rc)


if __name__ == "__main__":
    main()
