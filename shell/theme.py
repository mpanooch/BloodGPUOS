"""gpuos theme — the palette and fonts every gpuos app shares."""

G = {
    "void": "#030805",     # window ground
    "deep": "#071309",
    "nv": "#76B900",       # NVIDIA green: primary accent, borders, active state
    "lime": "#A8F03C",     # highlights, hover, peaks
    "mint": "#39E6A0",     # cool green: assistant, secondary data
    "forest": "#2E5A12",   # gradient starts, tracks
    "moss": "#15290D",     # quiet fills
    "ink": "#E8F5E1",
    "muted": "#86A38A",
    "warn": "#E8D35A", "bad": "#FF6B5A",
}
TILE_HUES = [("#1F4A0A", "#76B900"), ("#0B3D2C", "#39E6A0"), ("#2C4A06", "#A8F03C"),
             ("#123A1A", "#5FD068"), ("#24400C", "#9AD62A"), ("#0E3326", "#2FC48A")]
HEAD = "Rajdhani"
BODY = "Exo 2"
MONO = "Hack"


def head_font(px, bold=True, spacing=0.0):
    from PySide6.QtGui import QFont
    f = QFont(HEAD); f.setPixelSize(px); f.setWeight(QFont.Bold if bold else QFont.DemiBold)
    if spacing:
        f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


def section(text):
    """A small uppercase section heading used inside gpuos apps."""
    from PySide6.QtWidgets import QLabel
    l = QLabel(text.upper()); l.setFont(head_font(13, True, 2.5)); l.setStyleSheet(f"color: {G['muted']};")
    return l
