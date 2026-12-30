"""gpuos Files — the file manager built into gpuos.

Places sidebar, grid or detail view, back/forward/up, path bar, filter, and the usual file actions
(open, rename, move to Trash, new folder, copy/cut/paste, open a gpuos Terminal here).
Deleting always goes to the Trash (gio trash on Linux, the Recycle Bin on Windows), never a permanent delete.
"""
import os
import shutil
import subprocess
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "layer"))
import hostos  # noqa: E402  (platform layer: Linux or Windows)

from PySide6.QtCore import QDir, QModelIndex, QSize, QStorageInfo, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFileSystemModel, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QStackedWidget, QTreeView, QVBoxLayout, QWidget)

from theme import G, section


def xdg(name, fallback):
    try:
        p = subprocess.run(["xdg-user-dir", name], capture_output=True, text=True, timeout=3).stdout.strip()
        if p and os.path.isdir(p):
            return p
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.expanduser(fallback)


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


class CopyWorker(QThread):
    done = Signal(str)

    def __init__(self, sources, dest, move):
        super().__init__(); self.sources, self.dest, self.move = sources, dest, move

    def run(self):
        n, errors = 0, []
        for src in self.sources:
            target = os.path.join(self.dest, os.path.basename(src.rstrip("/")))
            base, ext = os.path.splitext(target)
            k = 2
            while os.path.exists(target) and os.path.abspath(src) != os.path.abspath(target):
                target = f"{base} ({k}){ext}"; k += 1
            try:
                if os.path.abspath(src) == os.path.abspath(target):
                    continue
                if self.move:
                    shutil.move(src, target)
                elif os.path.isdir(src) and not os.path.islink(src):
                    shutil.copytree(src, target, symlinks=True)
                else:
                    shutil.copy2(src, target)
                n += 1
            except OSError as e:
                errors.append(f"{os.path.basename(src)}: {e.strerror or e}")
        verb = "Moved" if self.move else "Copied"
        self.done.emit(f"{verb} {n} item{'s' if n != 1 else ''}" + (f" · {len(errors)} failed: {errors[0]}" if errors else ""))


class Files(QWidget):
    title_changed = Signal(str)
    open_terminal = Signal(str)   # path: the shell opens a gpuos Terminal there

    def __init__(self, path=None, parent=None):
        super().__init__(parent)
        self.history, self.pos, self.clip, self.clip_move, self.workers = [], -1, [], False, []
        self.model = QFileSystemModel(self)
        self.model.setRootPath("")
        self.model.setReadOnly(False)
        self.model.setFilter(QDir.AllEntries | QDir.NoDotAndDotDot | QDir.AllDirs)
        self.model.setNameFilterDisables(False)

        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(14)
        side = QVBoxLayout(); side.setSpacing(8)
        side.addWidget(section("Places"))
        self.places = QListWidget(); self.places.setObjectName("places"); self.places.setFixedWidth(190)
        self.places.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.places.setTextElideMode(Qt.ElideRight)
        self.places.itemClicked.connect(lambda it: self.go(it.data(Qt.UserRole)))
        side.addWidget(self.places, 1)
        root.addLayout(side)

        main = QVBoxLayout(); main.setSpacing(8)
        bar = QHBoxLayout(); bar.setSpacing(6)
        self.b_back, self.b_fwd, self.b_up = QPushButton("◀"), QPushButton("▶"), QPushButton("▲")
        for b, tip in ((self.b_back, "Back (Alt+Left)"), (self.b_fwd, "Forward (Alt+Right)"), (self.b_up, "Up (Backspace)")):
            b.setObjectName("navbtn"); b.setFixedWidth(40); b.setToolTip(tip); bar.addWidget(b)
        self.path = QLineEdit(); self.path.setObjectName("address"); bar.addWidget(self.path, 1)
        self.filter = QLineEdit(); self.filter.setObjectName("address"); self.filter.setPlaceholderText("Filter…")
        self.filter.setFixedWidth(170); bar.addWidget(self.filter)
        self.b_view = QPushButton("☰ LIST"); self.b_view.setToolTip("Switch between grid and list"); bar.addWidget(self.b_view)
        main.addLayout(bar)

        self.grid = QListView(); self.grid.setObjectName("filegrid")
        self.grid.setViewMode(QListView.IconMode); self.grid.setResizeMode(QListView.Adjust)
        self.grid.setIconSize(QSize(56, 56)); self.grid.setGridSize(QSize(112, 100)); self.grid.setWordWrap(True)
        self.grid.setMovement(QListView.Static); self.grid.setUniformItemSizes(True)
        self.list = QTreeView(); self.list.setObjectName("filelist")
        self.list.setRootIsDecorated(False); self.list.setSortingEnabled(True); self.list.setUniformRowHeights(True)
        self.list.setIconSize(QSize(20, 20))
        for v in (self.grid, self.list):
            v.setModel(self.model)
            v.setSelectionMode(QAbstractItemView.ExtendedSelection)
            v.setEditTriggers(QAbstractItemView.EditKeyPressed)
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(self.menu)
            v.activated.connect(self.activate)
        self.list.sortByColumn(0, Qt.AscendingOrder)
        self.list.setColumnWidth(0, 320)
        self.views = QStackedWidget(); self.views.addWidget(self.grid); self.views.addWidget(self.list)
        main.addWidget(self.views, 1)
        self.status = QLabel(""); self.status.setObjectName("muted"); main.addWidget(self.status)
        root.addLayout(main, 1)

        self.b_back.clicked.connect(self.back); self.b_fwd.clicked.connect(self.forward); self.b_up.clicked.connect(self.up)
        self.path.returnPressed.connect(lambda: self.go(os.path.expanduser(self.path.text())))
        self.filter.textChanged.connect(self.apply_filter)
        self.b_view.clicked.connect(self.toggle_view)
        self.model.directoryLoaded.connect(lambda _p: self.update_status())
        for keys, fn in (("Alt+Left", self.back), ("Alt+Right", self.forward), ("Backspace", self.up),
                         ("F2", self.rename), ("Delete", self.trash), ("Ctrl+C", lambda: self.to_clip(False)),
                         ("Ctrl+X", lambda: self.to_clip(True)), ("Ctrl+V", self.paste), ("Ctrl+H", self.toggle_hidden),
                         ("Ctrl+L", lambda: (self.path.setFocus(), self.path.selectAll())), ("F5", self.refresh),
                         ("Ctrl+Shift+N", self.new_folder)):
            sc = QShortcut(QKeySequence(keys), self); sc.setContext(Qt.WidgetWithChildrenShortcut); sc.activated.connect(fn)
        self.fill_places()
        self.go(path or os.path.expanduser("~"))

    # ---- places ----
    def fill_places(self):
        home = os.path.expanduser("~")
        entries = [("⌂  Home", home), ("▣  Desktop", xdg("DESKTOP", "~/Desktop")), ("↓  Downloads", xdg("DOWNLOAD", "~/Downloads")),
                   ("▤  Documents", xdg("DOCUMENTS", "~/Documents")), ("◩  Pictures", xdg("PICTURES", "~/Pictures")),
                   ("♪  Music", xdg("MUSIC", "~/Music")), ("▶  Videos", xdg("VIDEOS", "~/Videos")),
                   ("◆  gpuos", os.path.join(home, "gpuos")),
                   ("🎮  Steam games", os.path.join(hostos.steam_root(), "steamapps", "common"))]
        if not hostos.IS_WINDOWS:  # the Windows Recycle Bin isn't a normal folder
            entries.append(("🗑  Trash", os.path.join(home, ".local/share/Trash/files")))
        for vol in QStorageInfo.mountedVolumes():
            r = vol.rootPath()
            if hostos.IS_WINDOWS:
                if vol.isValid() and vol.isReady():  # C:\, D:\ ...
                    entries.append((f"⛁  {vol.displayName() or r}  ·  {human(vol.bytesFree())}", r))
            elif vol.isValid() and vol.isReady() and (r == "/" or r.startswith(("/media", "/mnt", "/run/media"))):
                entries.append((f"⛁  {vol.displayName() if r != '/' else 'System'}  ·  {human(vol.bytesFree())}", r))
        self.places.clear()
        for name, p in entries:
            if os.path.isdir(p):
                it = QListWidgetItem(name); it.setData(Qt.UserRole, p); it.setToolTip(p); self.places.addItem(it)

    # ---- navigation ----
    def view(self):
        return self.views.currentWidget()

    def go(self, path, record=True):
        path = os.path.abspath(path)
        if not os.path.isdir(path):
            self.status.setText(f"Folder not found: {path}"); return
        idx = self.model.setRootPath(path)
        self.grid.setRootIndex(idx); self.list.setRootIndex(idx)
        self.cwd = path
        if record:
            self.history = self.history[: self.pos + 1] + [path]; self.pos = len(self.history) - 1
        self.path.setText(path.replace(os.path.expanduser("~"), "~", 1))
        self.b_back.setEnabled(self.pos > 0); self.b_fwd.setEnabled(self.pos < len(self.history) - 1)
        self.filter.blockSignals(True); self.filter.clear(); self.filter.blockSignals(False); self.apply_filter("")
        self.title_changed.emit(os.path.basename(path) or path)
        for i in range(self.places.count()):
            self.places.item(i).setSelected(self.places.item(i).data(Qt.UserRole) == path)
        self.update_status()

    def back(self):
        if self.pos > 0:
            self.pos -= 1; self.go(self.history[self.pos], record=False)

    def forward(self):
        if self.pos < len(self.history) - 1:
            self.pos += 1; self.go(self.history[self.pos], record=False)

    def up(self):
        parent = os.path.dirname(self.cwd)
        if parent != self.cwd:
            self.go(parent)

    def refresh(self):
        self.go(self.cwd, record=False)

    def activate(self, idx):
        p = self.model.filePath(idx)
        if os.path.isdir(p):
            self.go(p)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def apply_filter(self, text):
        self.model.setNameFilters([f"*{text}*"] if text else [])

    def toggle_view(self):
        grid = self.views.currentIndex() == 0
        self.views.setCurrentIndex(1 if grid else 0)
        self.b_view.setText("▦ GRID" if grid else "☰ LIST")

    def toggle_hidden(self):
        f = self.model.filter()
        self.model.setFilter(f ^ QDir.Hidden)
        self.status.setText("Hidden files shown" if not (f & QDir.Hidden) else "Hidden files hidden")

    def update_status(self):
        n = self.model.rowCount(self.model.index(self.cwd))
        try:
            free = shutil.disk_usage(self.cwd).free
            self.status.setText(f"{n} item{'s' if n != 1 else ''}   ·   {human(free)} free")
        except OSError:
            self.status.setText(f"{n} items")

    # ---- actions ----
    def selected(self):
        sel = self.view().selectionModel().selectedIndexes() if self.view().selectionModel() else []
        return sorted({self.model.filePath(i) for i in sel if i.column() == 0})

    def menu(self, pos):
        v = self.view(); idx = v.indexAt(pos)
        if idx.isValid() and not v.selectionModel().isSelected(idx):
            v.setCurrentIndex(idx)
        sel = self.selected() if idx.isValid() else []
        m = QMenu(self); acts = {}
        if sel:
            acts[m.addAction("Open")] = lambda: [self.activate(self.model.index(p)) for p in sel[:8]]
            if len(sel) == 1 and os.path.isdir(sel[0]):
                acts[m.addAction("Open gpuos Terminal here")] = lambda: self.open_terminal.emit(sel[0])
            m.addSeparator()
            acts[m.addAction("Copy")] = lambda: self.to_clip(False)
            acts[m.addAction("Cut")] = lambda: self.to_clip(True)
            if len(sel) == 1:
                acts[m.addAction("Rename")] = self.rename
            acts[m.addAction("Copy path")] = lambda: __import__("PySide6.QtGui", fromlist=["QGuiApplication"]).QGuiApplication.clipboard().setText("\n".join(sel))
            m.addSeparator()
            acts[m.addAction("Move to Trash")] = self.trash
        else:
            acts[m.addAction("New folder")] = self.new_folder
            p = m.addAction(f"Paste{f' ({len(self.clip)})' if self.clip else ''}"); p.setEnabled(bool(self.clip)); acts[p] = self.paste
            acts[m.addAction("Open gpuos Terminal here")] = lambda: self.open_terminal.emit(self.cwd)
            acts[m.addAction("Show hidden files  (Ctrl+H)")] = self.toggle_hidden
        a = m.exec(self.view().viewport().mapToGlobal(pos))
        if a in acts:
            acts[a]()

    def to_clip(self, move):
        self.clip, self.clip_move = self.selected(), move
        if self.clip:
            self.status.setText(f"{'Cut' if move else 'Copied'} {len(self.clip)} item(s) · paste with Ctrl+V")

    def paste(self):
        if not self.clip:
            return
        w = CopyWorker(list(self.clip), self.cwd, self.clip_move)
        w.done.connect(lambda msg: (self.status.setText(msg), self.refresh())); self.workers.append(w); w.start()
        self.status.setText("Working…")
        if self.clip_move:
            self.clip = []

    def rename(self):
        sel = self.selected()
        if len(sel) == 1:
            self.view().edit(self.model.index(sel[0]))

    def trash(self):
        sel = self.selected()
        if not sel:
            return
        names = ", ".join(os.path.basename(p) for p in sel[:3]) + (f" and {len(sel) - 3} more" if len(sel) > 3 else "")
        if QMessageBox.question(self, "Move to Trash", f"Move {names} to the Trash?") != QMessageBox.Yes:
            return
        if hostos.IS_WINDOWS:  # Qt moves files to the Recycle Bin
            from PySide6.QtCore import QFile
            failed = [p for p in sel if not QFile.moveToTrash(p)]
            self.status.setText("Moved to the Recycle Bin" if not failed
                                else f"Couldn't move {len(failed)} item(s) to the Recycle Bin")
            return
        r = subprocess.run(["gio", "trash", "--", *sel], capture_output=True, text=True)
        self.status.setText("Moved to Trash" if r.returncode == 0 else f"Couldn't move to Trash: {r.stderr.strip()[:120]}")

    def new_folder(self):
        name, ok = QInputDialog.getText(self, "New folder", "Folder name:", text="New folder")
        if ok and name.strip():
            try:
                os.mkdir(os.path.join(self.cwd, name.strip())); self.status.setText(f"Created {name.strip()}")
            except OSError as e:
                self.status.setText(f"Couldn't create folder: {e.strerror}")

    def focus(self):
        self.view().setFocus()

    def shutdown(self):
        for w in self.workers:
            w.wait(3000)
