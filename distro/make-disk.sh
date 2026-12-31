#!/bin/sh
# Turns the built image into a bootable disk (qcow2, for a VM) or installer (iso). Needs root:
#   sudo distro/make-disk.sh qcow2     or     sudo distro/make-disk.sh iso
set -eu
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
TYPE=${1:-qcow2}; [ "$TYPE" = iso ] && TYPE=anaconda-iso
cd "$(dirname "$0")"
OWNER=$(stat -c %U ..)
mkdir -p output && rm -rf "output/$TYPE" output/manifest-*.json
# copy the image from the user's (rootless) storage into root's, where the builder reads it
OWNER_UID=$(id -u "$OWNER")
runuser -u "$OWNER" -- env XDG_RUNTIME_DIR="/run/user/$OWNER_UID" podman save localhost/bloodgpuos:latest | podman load
podman run --rm --privileged --pull=newer --security-opt label=type:unconfined_t \
  -v ./config.toml:/config.toml:ro -v ./output:/output \
  -v /var/lib/containers/storage:/var/lib/containers/storage \
  quay.io/centos-bootc/bootc-image-builder:latest \
  --type "$TYPE" --rootfs btrfs --use-librepo=True --local localhost/bloodgpuos:latest
chown -R "$OWNER": output
echo "done: $(ls -d output/*/)"
