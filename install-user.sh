#!/bin/sh
# Sets gpuos up for the current user (no root needed):
#   * a Python environment in .venv with PySide6, Qt WebEngine and pyte
#   * the `gx` command in ~/.local/bin
#   * a "gpuos" entry in the app menu (and on the desktop)
#   * the open-licence fonts gpuos uses
set -e
GPUOS_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
PY="${PYTHON:-python3}"
if ! "$PY" -m venv --help >/dev/null 2>&1 || ! "$PY" -c "import ensurepip" 2>/dev/null; then
  for alt in python3.12 python3.11; do command -v $alt >/dev/null && "$alt" -c "import ensurepip" 2>/dev/null && PY=$alt && break; done
fi
echo "Using $PY"
[ -d "$GPUOS_DIR/.venv" ] || "$PY" -m venv "$GPUOS_DIR/.venv"
"$GPUOS_DIR/.venv/bin/pip" install -q --upgrade pip
"$GPUOS_DIR/.venv/bin/pip" install -q -r "$GPUOS_DIR/requirements.txt"
"$GPUOS_DIR/shell/fonts/get-fonts.sh"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
cat > "$HOME/.local/bin/gx" <<EOT
#!/bin/sh
exec python3 "$GPUOS_DIR/assistant/gx.py" "\$@"
EOT
chmod +x "$HOME/.local/bin/gx"
cat > "$HOME/.local/share/applications/gpuos.desktop" <<EOT
[Desktop Entry]
Type=Application
Name=gpuos
GenericName=Gaming shell
Comment=gpuos Shell: live hardware, game library with game mode, and the gx assistant
Exec=$GPUOS_DIR/.venv/bin/python $GPUOS_DIR/shell/gpuos_shell.py
Icon=$GPUOS_DIR/shell/gpuos.svg
Terminal=false
Categories=Game;
StartupWMClass=gpuos
EOT
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
[ -d "$DESK" ] && install -m 755 "$HOME/.local/share/applications/gpuos.desktop" "$DESK/gpuos.desktop"
echo "Done. Open gpuos from the app menu, or run: gx shell"
