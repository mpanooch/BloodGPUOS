#!/bin/sh
# Adds "gpuos" to the login screen's session list. Run with: sudo ./session/install.sh
set -e
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
GPUOS_DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
sed "s|@GPUOS_DIR@|$GPUOS_DIR|g" "$GPUOS_DIR/session/gpuos.desktop.in" > /usr/share/wayland-sessions/gpuos.desktop
chmod 644 /usr/share/wayland-sessions/gpuos.desktop
echo "Installed. Log out, pick 'gpuos' in the session menu on the login screen, and log in."
echo "To remove it: sudo $GPUOS_DIR/session/uninstall.sh"
