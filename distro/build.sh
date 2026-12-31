#!/bin/sh
# Builds the BloodGPUOS image with Podman (no root needed). Run from anywhere.
set -eu
cd "$(dirname "$0")/.."
podman build -f distro/Containerfile -t localhost/bloodgpuos:latest .
echo "built localhost/bloodgpuos:latest"
