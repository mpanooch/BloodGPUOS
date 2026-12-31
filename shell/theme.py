"""BloodGPUOS theme (blood red) — the palette and fonts every gpuos app shares."""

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
