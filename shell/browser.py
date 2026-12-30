"""gpuos Browser — a web browser built into gpuos (Qt WebEngine, the Chromium engine).

Its own green toolbar; web pages use dark mode. Cookies and logins are kept in
the gpuos data folder (~/.local/share/gpuos/browser, or %LOCALAPPDATA%\\gpuos\\browser on Windows),
separate from Google Chrome's.
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "layer"))
import hostos  # noqa: E402  (platform layer: Linux or Windows)

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget

HOME = "https://www.google.com"
DATA = os.path.join(hostos.data_dir(), "browser")
_profile = None


def profile():
    global _profile
    if _profile is None:
        os.makedirs(DATA, exist_ok=True)
        _profile = QWebEngineProfile("gpuos")
        _profile.setPersistentStoragePath(os.path.join(DATA, "storage"))
        _profile.setCachePath(os.path.join(DATA, "cache"))
        _profile.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
        s = _profile.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.ForceDarkMode, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)
        _profile.downloadRequested.connect(_download)
    return _profile


def _download(item):
    item.setDownloadDirectory(os.path.expanduser("~/Downloads"))
    item.accept()


def to_url(text):
    t = text.strip()
    if not t:
        return QUrl(HOME)
    if "://" in t or t.startswith("about:"):
        return QUrl(t)
    if " " not in t and ("." in t or t.startswith("localhost")):
        return QUrl("https://" + t)
    return QUrl("https://www.google.com/search?q=" + QUrl.toPercentEncoding(t).data().decode())


class _Page(QWebEnginePage):
    def __init__(self, owner):
        super().__init__(profile(), owner); self.owner = owner

    def createWindow(self, _type):
        """Links that open a new window open a new gpuos Browser tab."""
        return self.owner.new_tab_requested()


class Browser(QWidget):
    title_changed = Signal(str)
    open_tab = Signal(object)  # a new Browser widget the shell should add as a tab

    def __init__(self, url=None, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(6)
        bar = QHBoxLayout(); bar.setSpacing(6)
        self.back, self.fwd, self.reload, self.home = (QPushButton(t) for t in ("◀", "▶", "⟳", "⌂"))
        for b, tip in ((self.back, "Back"), (self.fwd, "Forward"), (self.reload, "Reload"), (self.home, "Home")):
            b.setObjectName("navbtn"); b.setToolTip(tip); b.setFixedWidth(40); bar.addWidget(b)
        self.address = QLineEdit(); self.address.setObjectName("address")
        self.address.setPlaceholderText("Search Google or type a web address")
        bar.addWidget(self.address, 1)
        v.addLayout(bar)
        self.progress = QProgressBar(); self.progress.setObjectName("loadbar"); self.progress.setTextVisible(False)
        self.progress.setFixedHeight(2); self.progress.setRange(0, 100); v.addWidget(self.progress)
        self.view = QWebEngineView(); self.page = _Page(self); self.view.setPage(self.page)
        v.addWidget(self.view, 1)

        self.back.clicked.connect(self.view.back); self.fwd.clicked.connect(self.view.forward)
        self.reload.clicked.connect(self.view.reload); self.home.clicked.connect(lambda: self.view.load(QUrl(HOME)))
        self.address.returnPressed.connect(lambda: (self.view.load(to_url(self.address.text())), self.view.setFocus()))
        self.view.urlChanged.connect(lambda u: self.address.setText(u.toString()))
        self.view.titleChanged.connect(self.title_changed.emit)
        self.view.loadProgress.connect(self.progress.setValue)
        self.view.loadFinished.connect(lambda _ok: self.progress.setValue(0))
        self.page.fullScreenRequested.connect(lambda req: req.accept())
        if url is not False:
            self.view.load(to_url(url) if url else QUrl(HOME))

    def new_tab_requested(self):
        b = Browser(url=False)
        self.open_tab.emit(b)
        return b.page

    def focus(self):
        (self.address if not self.view.url().isValid() or self.view.url().isEmpty() else self.view).setFocus()

    def shutdown(self):
        self.view.stop()
        self.view.setPage(None)
        self.page.deleteLater(); self.view.deleteLater()


def shutdown_all():
    """Free the shared profile last, after every page is gone (avoids a crash at exit)."""
    global _profile
    if _profile is not None:
        _profile.deleteLater(); _profile = None
