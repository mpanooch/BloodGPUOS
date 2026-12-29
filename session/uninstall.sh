#!/bin/sh
# Removes the gpuos login session. Run with: sudo ~/gpuos/session/uninstall.sh
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
rm -f /usr/share/wayland-sessions/gpuos.desktop && echo "Removed gpuos from the login screen."
