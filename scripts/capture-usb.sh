#!/usr/bin/env bash
# Capture USB traffic between the host and the NI USB-6009.
# Usage: sudo scripts/capture-usb.sh BUS DEV [OUTPUT]
#   BUS/DEV can be read from `lsusb` or `riglol usb list --json`.
set -euo pipefail

bus=${1:?usage: capture-usb.sh BUS DEV [OUTPUT]}
dev=${2:?usage: capture-usb.sh BUS DEV [OUTPUT]}
out=${3:-artifacts/usb-6009.pcapng}

# Accept either capture backend; tcpdump may not be installed (dumpcap often is).
if command -v tcpdump >/dev/null 2>&1; then
    capture=(tcpdump -i "usbmon${bus}" -s 0 -w "$out")
elif command -v dumpcap >/dev/null 2>&1; then
    capture=(dumpcap -i "usbmon${bus}" -w "$out")
else
    echo "tcpdump or dumpcap is required" >&2
    exit 1
fi

# Best-effort: usbmon may already be loaded, and loading it needs root.
modprobe usbmon 2>/dev/null || echo "warning: could not modprobe usbmon (need root / already loaded?)" >&2
if [ ! -d /sys/kernel/debug/usb/usbmon ]; then
    echo "warning: /sys/kernel/debug/usb/usbmon not present; is debugfs mounted?" >&2
fi

mkdir -p "$(dirname "$out")"
echo "capturing all traffic on usbmon${bus} (device address ${dev}) -> ${out}"
echo "note: capture is unfiltered; narrow to usb.bus_id == ${bus} &&"
echo "      usb.device_address == ${dev} in Wireshark afterwards"
echo "exercise the device with nidaqmx-python, then press Ctrl-C"

exec "${capture[@]}"
