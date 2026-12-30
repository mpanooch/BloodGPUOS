"""App tile artwork for gpuos library apps.

Installed apps: the icon the app ships with (Flatpak exports).
Web apps: the site's own app icon (apple-touch-icon / largest <link rel=icon>), falling back to
Google's favicon service. Downloaded once and cached in ~/.cache/gpuos/art/.
"""
import glob
import html
import os
import re
import shlex
import urllib.parse
import urllib.request
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "layer"))
import hostos  # noqa: E402  (platform layer: Linux or Windows)

CACHE = os.path.join(hostos.cache_dir(), "art")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
# Sites that don't link a large icon from their home page
KNOWN = {"netflix.": "https://assets.nflxext.com/en_us/layout/ecweb/netflix-app-icon_152.jpg"}
ICON_DIRS = ["/var/lib/flatpak/exports/share/icons/hicolor", os.path.expanduser("~/.local/share/flatpak/exports/share/icons/hicolor"),
             "/usr/share/icons/hicolor", "/usr/share/pixmaps"]


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"


def art_path(entry):
    """Cached artwork file for a library entry, or '' if there isn't one yet."""
    for ext in (".png", ".jpg", ".svg"):
        p = os.path.join(CACHE, slug(entry["name"]) + ext)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return p
    return ""


def _get(url, limit=3_000_000):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read(limit), r.geturl(), r.headers.get_content_type()


def _installed_icon(entry):
    try:
        parts = shlex.split(entry.get("command", ""))
    except ValueError:
        return ""
    app_id = parts[2] if len(parts) >= 3 and parts[:2] == ["flatpak", "run"] else (os.path.basename(parts[0]) if parts else "")
    if not app_id:
        return ""
    best, best_size = "", 0
    for d in ICON_DIRS:
        for p in glob.glob(f"{d}/*/apps/{app_id}.png") + glob.glob(f"{d}/{app_id}.png"):
            m = re.search(r"/(\d+)x\d+/", p)
            size = int(m.group(1)) if m else 64
            if size > best_size:
                best, best_size = p, size
        if not best:
            svg = glob.glob(f"{d}/scalable/apps/{app_id}.svg")
            if svg:
                best = svg[0]
    return best


def _site_icon(url):
    """Candidate icon URLs for a site: declared icons, its web-app manifest, apple-touch-icon, Google's service."""
    host = urllib.parse.urlparse(url).netloc
    root = f"https://{host}"
    urls = [u for k, u in KNOWN.items() if k in host]
    try:
        page, final, _ = _get(url, 800_000)
        text = page.decode("utf-8", "replace")
        for tag in re.findall(r"<link\b[^>]*>", text, re.I):
            rel = (re.search(r'rel=["\']([^"\']+)', tag, re.I) or [None, ""])[1].lower()
            href = (re.search(r'href=["\']([^"\']+)', tag, re.I) or [None, ""])[1]
            if not href:
                continue
            full = urllib.parse.urljoin(final, html.unescape(href))
            if "manifest" in rel:
                try:
                    import json
                    man, mfinal, _ = _get(full, 300_000)
                    for ic in json.loads(man.decode("utf-8", "replace")).get("icons", []):
                        if ic.get("src"):
                            urls.append(urllib.parse.urljoin(mfinal, ic["src"]))
                except Exception:
                    pass
            elif "icon" in rel and "mask" not in rel:
                urls.append(full)
    except Exception:
        pass
    urls += [root + "/apple-touch-icon.png", root + "/apple-touch-icon-precomposed.png",
             f"https://www.google.com/s2/favicons?domain={host}&sz=256"]
    return list(dict.fromkeys(urls))


def _pixels(data, ctype):
    """Image width in pixels (PNG/JPEG header), SVG counts as huge, unknown as 0."""
    if "svg" in ctype:
        return 10_000
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return int.from_bytes(data[16:20], "big")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                break
            marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC2):
                return int.from_bytes(data[i + 7:i + 9], "big")
            i += 2 + length
    return 0


def fetch(entry):
    """Get artwork for one entry into the cache. Returns the file path, or '' if none was found."""
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, slug(entry["name"]))
    if entry.get("type") == "app":
        src = _installed_icon(entry)
        if src:
            ext = os.path.splitext(src)[1]
            with open(src, "rb") as f, open(out + ext, "wb") as g:
                g.write(f.read())
            return out + ext
        return ""
    if entry.get("type") == "web":
        best = (0, None, None)
        for u in _site_icon(entry["url"])[:10]:  # try several, keep the biggest real image
            try:
                data, _final, ctype = _get(u)
            except Exception:
                continue
            if len(data) < 200 or not ctype.startswith("image/"):
                continue
            px = _pixels(data, ctype)
            if px > best[0]:
                best = (px, data, ctype)
            if px >= 512:
                break
        if best[1]:
            for ext in (".png", ".jpg", ".svg"):  # replace any older, smaller copy
                if os.path.exists(out + ext):
                    os.remove(out + ext)
            ext = ".svg" if "svg" in best[2] else ".jpg" if "jpeg" in best[2] else ".png"
            with open(out + ext, "wb") as g:
                g.write(best[1])
            return out + ext
    return ""
