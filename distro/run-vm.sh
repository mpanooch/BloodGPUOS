#!/bin/sh
# Boots the qcow2 test disk in a QEMU virtual machine (no NVIDIA GPU inside the VM).
set -eu
cd "$(dirname "$0")/output"
[ -f qcow2/disk.qcow2 ] || { echo "make it first: sudo distro/make-disk.sh qcow2"; exit 1; }
[ -f vars.fd ] || cp /usr/share/OVMF/OVMF_VARS_4M.fd vars.fd
exec qemu-system-x86_64 -enable-kvm -machine q35 -cpu host -smp 6 -m 8G \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive file=qcow2/disk.qcow2,if=virtio \
  -device virtio-vga,xres=1600,yres=900 -display gtk -nic user,model=virtio-net-pci \
  -device qemu-xhci -device usb-tablet "$@"
