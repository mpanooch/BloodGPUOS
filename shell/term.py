"""gpuos Terminal — a terminal built into gpuos.

Runs your shell (bash) on a pseudo-terminal and draws it with gpuos's own green palette.
pyte interprets the terminal output (colours, cursor movement, full-screen apps like top/htop/nano).

Keys: Ctrl+Shift+C copy · Ctrl+Shift+V paste · Shift+PgUp/PgDn or mouse wheel to scroll back.
"""
import fcntl
import os
import pty
import signal
import struct
import termios

import pyte
from PySide6.QtCore import QEvent, QPoint, QRectF, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter
from PySide6.QtWidgets import QMenu, QWidget

BG = "#0E0306"
FG = "#F0C8CC"
CURSOR = "#FF4D5E"
SELECT = "#5A0E18"
# ANSI colours tuned to the gpuos greens; reds/yellows stay distinct so errors still stand out
ANSI = {
    "black": "#1A0A0E", "red": "#FF6B5A", "green": "#76B900", "brown": "#D9D24A",
    "blue": "#4FB3C4", "magenta": "#B98AE0", "cyan": "#39E6A0", "white": "#E6C8CC",
    "brightblack": "#6B4E55", "brightred": "#FF8A7A", "brightgreen": "#A8F03C", "brightbrown": "#F0E86A",
    "brightblue": "#6FD0E0", "brightmagenta": "#D4A8F0", "brightcyan": "#7AF5C0", "brightwhite": "#FFEFF1",
}
KEYS = {
    Qt.Key_Return: b"\r", Qt.Key_Enter: b"\r", Qt.Key_Backspace: b"\x7f", Qt.Key_Tab: b"\t",
    Qt.Key_Backtab: b"\x1b[Z", Qt.Key_Escape: b"\x1b", Qt.Key_Home: b"\x1b[H", Qt.Key_End: b"\x1b[F",
    Qt.Key_PageUp: b"\x1b[5~", Qt.Key_PageDown: b"\x1b[6~", Qt.Key_Insert: b"\x1b[2~", Qt.Key_Delete: b"\x1b[3~",
    Qt.Key_F1: b"\x1bOP", Qt.Key_F2: b"\x1bOQ", Qt.Key_F3: b"\x1bOR", Qt.Key_F4: b"\x1bOS",
    Qt.Key_F5: b"\x1b[15~", Qt.Key_F6: b"\x1b[17~", Qt.Key_F7: b"\x1b[18~", Qt.Key_F8: b"\x1b[19~",
    Qt.Key_F9: b"\x1b[20~", Qt.Key_F10: b"\x1b[21~", Qt.Key_F12: b"\x1b[24~",
}
ARROWS = {Qt.Key_Up: b"A", Qt.Key_Down: b"B", Qt.Key_Right: b"C", Qt.Key_Left: b"D"}
# programs that pick colours 0-15 by number (38;5;N) get pyte's xterm hex values; send those to the theme too
_ORDER = ["black", "red", "green", "brown", "blue", "magenta", "cyan", "white"]
XTERM16 = {pyte.graphics.FG_BG_256[i].lower(): (_ORDER[i] if i < 8 else "bright" + _ORDER[i - 8]) for i in range(16)}


class _Screen(pyte.HistoryScreen):
    """Sends pyte's replies (cursor-position reports etc.) back to the program."""

    def __init__(self, cols, rows, reply):
        super().__init__(cols, rows, history=5000, ratio=0.5)
        self._reply = reply

    def write_process_input(self, data):
        self._reply(data.encode())


class Terminal(QWidget):
    title_changed = Signal(str)
    finished = Signal()

    def __init__(self, cwd=None, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_InputMethodEnabled)
        self.font = QFont("Hack"); self.font.setPixelSize(15); self.font.setStyleHint(QFont.Monospace)
        self.bold = QFont(self.font); self.bold.setBold(True)
        fm = QFontMetricsF(self.font)
        self.cw, self.ch, self.asc = fm.horizontalAdvance("M"), fm.height(), fm.ascent()
        self.pad = 10
        self.cols, self.rows = 80, 24
        self.screen = _Screen(self.cols, self.rows, self.write)
        self.stream = pyte.ByteStream(self.screen)
        self.title = ""
        self.sel = None          # ((row, col), (row, col)) in screen coordinates
        self.blink_on = True
        self.alive = True

        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # child: become the shell
            env = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", GPUOS_TERMINAL="1")
            env.pop("COLUMNS", None); env.pop("LINES", None)
            try:
                os.chdir(cwd or os.path.expanduser("~"))
            except OSError:
                pass
            sh = env.get("SHELL", "/bin/bash")
            os.execvpe(sh, [sh, "-l"], env)
        self.notifier = QSocketNotifier(self.fd, QSocketNotifier.Read, self)
        self.notifier.activated.connect(self._read)
        self.repaint_timer = QTimer(self); self.repaint_timer.setSingleShot(True)
        self.repaint_timer.timeout.connect(self.update)
        self.blink = QTimer(self); self.blink.timeout.connect(self._blink); self.blink.start(530)

    # ---- pty ----
    def write(self, data):
        if self.alive:
            try:
                os.write(self.fd, data)
            except OSError:
                pass

    def _read(self):
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            data = b""
        if not data:
            self._ended(); return
        self.stream.feed(data)
        if self.screen.title != self.title:
            self.title = self.screen.title; self.title_changed.emit(self.title)
        if not self.repaint_timer.isActive():
            self.repaint_timer.start(8)

    def _ended(self):
        if not self.alive:
            return
        self.alive = False
        self.notifier.setEnabled(False)
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            pass
        self.finished.emit()

    def shutdown(self):
        """Close the shell (used when the tab is closed)."""
        if self.alive:
            try:
                os.killpg(os.getpgid(self.pid), signal.SIGHUP)
            except (ProcessLookupError, PermissionError):
                pass
            self.alive = False
            self.notifier.setEnabled(False)
        try:
            os.close(self.fd)
        except OSError:
            pass
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            pass

    # ---- geometry ----
    def resizeEvent(self, e):
        cols = max(20, int((self.width() - 2 * self.pad) // self.cw))
        rows = max(4, int((self.height() - 2 * self.pad) // self.ch))
        if (cols, rows) != (self.cols, self.rows):
            self.cols, self.rows = cols, rows
            self.screen.resize(rows, cols)
            try:
                fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            except OSError:
                pass
        super().resizeEvent(e)

    def cell_at(self, pos):
        c = int((pos.x() - self.pad) // self.cw); r = int((pos.y() - self.pad) // self.ch)
        return max(0, min(self.rows - 1, r)), max(0, min(self.cols - 1, c))

    # ---- drawing ----
    @staticmethod
    def _color(name, default, bold=False):
        if name == "default":
            return QColor(default)
        if bold and name in ANSI and not name.startswith("bright"):
            name = "bright" + name
        if name in ANSI:
            return QColor(ANSI[name])
        if name.lower() in XTERM16:
            return QColor(ANSI[XTERM16[name.lower()]])
        if len(name) == 6:
            return QColor("#" + name)
        return QColor(default)

    def _selected(self, r, c):
        if not self.sel:
            return False
        (r1, c1), (r2, c2) = sorted(self.sel)
        return (r1, c1) <= (r, c) <= (r2, c2)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        buf, cur = self.screen.buffer, self.screen.cursor
        for r in range(self.rows):
            line = buf[r]
            y = self.pad + r * self.ch
            c = 0
            while c < self.cols:  # draw runs of identical style together
                ch = line[c]
                fg, bg, bold, rev = ch.fg, ch.bg, ch.bold, ch.reverse
                sel = self._selected(r, c)
                start, text = c, []
                while c < self.cols:
                    k = line[c]
                    if (k.fg, k.bg, k.bold, k.reverse) != (fg, bg, bold, rev) or self._selected(r, c) != sel:
                        break
                    text.append(k.data or " "); c += 1
                fgc, bgc = self._color(fg, FG, bold), self._color(bg, BG)
                if rev:
                    fgc, bgc = bgc, fgc
                if sel:
                    bgc = QColor(SELECT)
                rect = QRectF(self.pad + start * self.cw, y, (c - start) * self.cw, self.ch)
                if bgc != QColor(BG):
                    p.fillRect(rect, bgc)
                s = "".join(text)
                if s.strip():
                    p.setFont(self.bold if bold else self.font); p.setPen(fgc)
                    p.drawText(QRectF(rect.x(), y, rect.width() + self.cw, self.ch), Qt.AlignLeft | Qt.AlignVCenter, s)
        scrolled = self.screen.history.position < self.screen.history.size
        if not cur.hidden and not scrolled:
            rect = QRectF(self.pad + cur.x * self.cw, self.pad + cur.y * self.ch, self.cw, self.ch)
            if self.hasFocus():
                if self.blink_on:
                    p.fillRect(rect, QColor(CURSOR))
                    ch = buf[cur.y][cur.x].data if cur.x < self.cols else " "
                    p.setFont(self.font); p.setPen(QColor(BG)); p.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, ch)
            else:
                p.setPen(QColor(CURSOR)); p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
        if scrolled:
            p.setFont(self.font); p.setPen(QColor(CURSOR))
            p.drawText(self.rect().adjusted(0, 4, -12, 0), Qt.AlignTop | Qt.AlignRight, "▲ SCROLLBACK  ·  type to return")
        p.end()

    def _blink(self):
        self.blink_on = not self.blink_on
        cur = self.screen.cursor
        self.update(int(self.pad + cur.x * self.cw) - 2, int(self.pad + cur.y * self.ch) - 2, int(self.cw) + 4, int(self.ch) + 4)

    # ---- scrollback ----
    def _to_bottom(self):
        h = self.screen.history
        guard = 0
        while h.position < h.size and guard < 500:
            self.screen.next_page(); h = self.screen.history; guard += 1

    def wheelEvent(self, e):
        steps = e.angleDelta().y() // 120
        for _ in range(abs(steps)):
            (self.screen.prev_page if steps > 0 else self.screen.next_page)()
        self.update()

    # ---- input ----
    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.keyPressEvent(e); return True  # Tab goes to the shell, not to focus switching
        return super().event(e)

    def keyPressEvent(self, e):
        mods, key = e.modifiers(), e.key()
        ctrl, shift, alt = bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier), bool(mods & Qt.AltModifier)
        if ctrl and shift and key == Qt.Key_C:
            self.copy(); return
        if ctrl and shift and key == Qt.Key_V:
            self.paste(); return
        if shift and key in (Qt.Key_PageUp, Qt.Key_PageDown):
            (self.screen.prev_page if key == Qt.Key_PageUp else self.screen.next_page)(); self.update(); return
        self._to_bottom(); self.sel = None
        if key in ARROWS:
            app = pyte.modes.DECCKM in self.screen.mode
            self.write((b"\x1bO" if app else b"\x1b[") + ARROWS[key])
        elif key in KEYS and not (ctrl and key in (Qt.Key_Return, Qt.Key_Enter)):
            self.write((b"\x1b" if alt else b"") + KEYS[key])
        elif ctrl and Qt.Key_A <= key <= Qt.Key_Z:
            self.write(bytes([key - Qt.Key_A + 1]))
        elif ctrl and key == Qt.Key_Space:
            self.write(b"\x00")
        elif e.text():
            self.write((b"\x1b" if alt else b"") + e.text().encode())
        self.blink_on = True
        self.update()

    def inputMethodEvent(self, e):
        if e.commitString():
            self.write(e.commitString().encode())

    def focusInEvent(self, e):
        self.update(); super().focusInEvent(e)

    def focusOutEvent(self, e):
        self.update(); super().focusOutEvent(e)

    # ---- selection, copy, paste ----
    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.LeftButton:
            cell = self.cell_at(e.position().toPoint()); self.sel = (cell, cell); self.update()
        elif e.button() == Qt.MiddleButton:
            self.paste(selection=True)

    def mouseMoveEvent(self, e):
        if self.sel and e.buttons() & Qt.LeftButton:
            self.sel = (self.sel[0], self.cell_at(e.position().toPoint())); self.update()

    def mouseReleaseEvent(self, e):
        if self.sel and self.sel[0] == self.sel[1]:
            self.sel = None; self.update()
        elif self.sel:
            QGuiApplication.clipboard().setText(self.selected_text(), QGuiApplication.clipboard().Mode.Selection)

    def selected_text(self):
        if not self.sel:
            return ""
        (r1, c1), (r2, c2) = sorted(self.sel)
        out = []
        for r in range(r1, r2 + 1):
            line = self.screen.buffer[r]
            a = c1 if r == r1 else 0
            b = c2 if r == r2 else self.cols - 1
            out.append("".join(line[c].data for c in range(a, b + 1)).rstrip())
        return "\n".join(out)

    def copy(self):
        if self.sel:
            QGuiApplication.clipboard().setText(self.selected_text())

    def paste(self, selection=False):
        cb = QGuiApplication.clipboard()
        text = cb.text(cb.Mode.Selection) if selection else cb.text()
        if text:
            self._to_bottom()
            if pyte.modes.DECCKM is not None and 2004 << 5 in self.screen.mode:  # bracketed paste
                self.write(b"\x1b[200~" + text.encode() + b"\x1b[201~")
            else:
                self.write(text.encode())

    def contextMenuEvent(self, e):
        m = QMenu(self)
        c = m.addAction("Copy"); c.setEnabled(bool(self.sel))
        v = m.addAction("Paste")
        a = m.exec(e.globalPos())
        if a == c:
            self.copy()
        elif a == v:
            self.paste()
