#!/usr/bin/env bash
# Phase 1 probe: inspect a connected NI USB-6009, enable usbmon, capture traffic.
# Persists capture artifacts under artifacts/usb6009-<stamp>/ and makes
# staged commits for easy rollback. Safe to run without hardware.
set -u

REPO="${REPO:-$HOME/projects/librenidaq}"
cd "$REPO" 2>/dev/null || { echo "repo not found at $REPO"; exit 0; }

# Pull latest upstream before doing any work.
git pull --ff-only origin master 2>&1 || echo "(git pull --ff-only failed; continuing)"

STAMP="$(date +%Y%m%d-%H%M%S)"
CAP="$REPO/artifacts/usb6009-$STAMP"
mkdir -p "$CAP"
SUMMARY="$CAP/summary.txt"
exec > >(tee "$SUMMARY") 2>&1

hr() { echo; echo "===== $* ====="; }

commit_stage() {
    local msg="$1"; shift
    git add "$@" 2>/dev/null || true
    git commit -m "$msg" 2>&1 || echo "(nothing to commit for: $msg)"
}

hr "tooling"
for t in lsusb usbmon tcpdump tshark modprobe usbreset python3; do
    printf '%-12s %s\n' "$t" "$(command -v "$t" 2>/dev/null || echo MISSING)"
done

hr "existing repo capture script"
cat scripts/capture-usb.sh 2>/dev/null || echo "(no scripts/capture-usb.sh)"

hr "USB tree"
lsusb 2>&1 || true
lsusb -t 2>&1 || true

hr "dmesg (usb tail)"
(dmesg 2>/dev/null || sudo dmesg 2>/dev/null || true) | grep -iE 'usb|ni-|national' | tail -n 25

hr "loaded USB/NI modules"
lsmod 2>/dev/null | grep -iE 'usb|ni' || echo "(none listed)"

hr "find NI vendor 3923 device in sysfs"
DEV=""
BUS="0"
for d in /sys/bus/usb/devices/*; do
    [ -f "$d/idVendor" ] || continue
    if [ "$(cat "$d/idVendor" 2>/dev/null)" = "3923" ]; then
        DEV="$d"
        BUS="$(cat "$d/busnum" 2>/dev/null || echo 0)"
        echo "found: $d"
        echo "  idVendor  = $(cat "$d/idVendor" 2>/dev/null)"
        echo "  idProduct = $(cat "$d/idProduct" 2>/dev/null)"
        echo "  bcdUSB    = $(cat "$d/version" 2>/dev/null)"
        echo "  busnum    = $BUS   devnum = $(cat "$d/devnum" 2>/dev/null)"
        echo "  manufacturer = $(cat "$d/manufacturer" 2>/dev/null || echo '?')"
        echo "  product      = $(cat "$d/product" 2>/dev/null || echo '?')"
        echo "  serial       = $(cat "$d/serial" 2>/dev/null || echo '?')"
        echo "  speed        = $(cat "$d/speed" 2>/dev/null || echo '?') Mbps"
        break
    fi
done
[ -n "$DEV" ] || echo "WARNING: no NI vendor (0x3923) USB device found in sysfs"

hr "full descriptors (lsusb -v)"
if [ -n "$DEV" ]; then
    DEVNUM="$(cat "$DEV/devnum" 2>/dev/null || echo 0)"
    (sudo lsusb -v -s "${BUS}:${DEVNUM}" || lsusb -v -s "${BUS}:${DEVNUM}" || true) \
        | tee "$CAP/descriptors.txt"
    echo "--- key descriptor lines ---"
    grep -E 'idVendor|idProduct|bcdUSB|MaxPower|bNumConfigurations|bEndpointAddress|bmAttributes|wMaxPacketSize|bInterfaceClass|iManufacturer|iProduct|iSerial' \
        "$CAP/descriptors.txt" 2>/dev/null | head -n 60 || true
else
    echo "(skipped: no device)"
fi

hr "NI-DAQmx runtime detection"
ldconfig -p 2>/dev/null | grep -i nidaqmx || echo "ldconfig: no libnidaqmx"
ls -d /usr/local/natinst* /opt/natinst* /var/lib/natinst* 2>/dev/null || echo "no /usr/local/natinst or /opt/natinst"
REAL_LIB="$(ldconfig -p 2>/dev/null | grep -m1 -i 'libnidaqmx\.so' | awk '{print $NF}')"
[ -n "$REAL_LIB" ] && echo "real NI library: $REAL_LIB" || echo "no real NI-DAQmx library on system"
command -v nidaqmx-config >/dev/null 2>&1 && nidaqmx-config --version 2>&1 || true
PYBIN=python3
[ -x /tmp/opencode/qamviz-venv/bin/python ] && PYBIN=/tmp/opencode/qamviz-venv/bin/python
"$PYBIN" - <<'PY' 2>&1 || true
try:
    import nidaqmx  # noqa
    print("nidaqmx-python importable (wrapper only; needs NI driver for hardware)")
except Exception as e:
    print("nidaqmx-python not importable here:", e)
PY

hr "enable usbmon"
sudo modprobe usbmon 2>&1 || echo "modprobe usbmon failed"
sudo mount -t debugfs none /sys/kernel/debug 2>/dev/null || true
ls -ld /sys/kernel/debug/usb/usbmon 2>/dev/null || echo "no /sys/kernel/debug/usb/usbmon"
ls /sys/kernel/debug/usb/usbmon/ 2>/dev/null || true
ls /dev/usbmon* 2>/dev/null || echo "no /dev/usbmon* nodes"

MON=""
if [ -r "/sys/kernel/debug/usb/usbmon/${BUS}u" ]; then
    MON="/sys/kernel/debug/usb/usbmon/${BUS}u"
elif [ -r /sys/kernel/debug/usb/usbmon/0u ]; then
    MON="/sys/kernel/debug/usb/usbmon/0u"
fi

hr "capture: re-enumeration traffic"
CAPFILE="$CAP/usbmon-enumeration.txt"
if [ -n "$MON" ]; then
    echo "usbmon source: $MON"
    ( sudo sh -c "timeout 8 cat '$MON' > '$CAPFILE'" || true ) &
    CAPPID=$!
    sleep 1
    if [ -n "$DEV" ] && [ -w "$DEV/authorized" ]; then
        echo "re-enumerating $DEV (authorized 0 -> 1)"
        echo 0 | sudo tee "$DEV/authorized" >/dev/null 2>&1 || echo "authorized=0 write failed"
        sleep 1
        echo 1 | sudo tee "$DEV/authorized" >/dev/null 2>&1 || echo "authorized=1 write failed"
    else
        echo "(cannot toggle authorized; capturing passive traffic window)"
    fi
    wait "$CAPPID" 2>/dev/null || true
    echo "captured lines: $(wc -l < "$CAPFILE" 2>/dev/null || echo 0)"
    echo "--- capture head ---"
    head -n 20 "$CAPFILE" 2>/dev/null || true
elif [ -e "/dev/usbmon$BUS" ] || [ -e /dev/usbmon0 ]; then
    NODE="/dev/usbmon$BUS"; [ -e "$NODE" ] || NODE=/dev/usbmon0
    echo "falling back to binary node $NODE"
    ( sudo sh -c "timeout 8 cat '$NODE' > '$CAP/usbmon-enumeration.bin'" || true ) &
    CAPPID=$!
    sleep 1
    if [ -n "$DEV" ]; then
        echo 0 | sudo tee "$DEV/authorized" >/dev/null 2>&1
        sleep 1
        echo 1 | sudo tee "$DEV/authorized" >/dev/null 2>&1
    fi
    wait "$CAPPID" 2>/dev/null || true
    echo "binary capture bytes: $(wc -c < "$CAP/usbmon-enumeration.bin" 2>/dev/null || echo 0)"
else
    echo "no usbmon source available; cannot capture wire traffic"
fi

hr "capture: DAQmx-driven traffic (if real NI-DAQmx present)"
if [ -n "$REAL_LIB" ] && [ -n "$MON" ]; then
    TRAFFIC="$CAP/usbmon-daqmx.txt"
    ( sudo sh -c "timeout 12 cat '$MON' > '$TRAFFIC'" || true ) &
    CAPPID=$!
    sleep 1
    "$PYBIN" - <<'PY' 2>&1 || echo "(DAQmx driving snippet failed)"
import nidaqmx
from nidaqmx.constants import TerminalConfiguration
print("devices:", nidaqmx.system.System.local().devices.device_names)
with nidaqmx.Task() as task:
    task.ai_channels.add_ai_voltage_chan("Dev1/ai0",
        terminal_config=TerminalConfiguration.RSE, min_val=-10.0, max_val=10.0)
    task.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=100)
    data = task.read(number_of_samples_per_channel=100, timeout=5.0)
    print("read", len(data), "samples; first3:", data[:3])
with nidaqmx.Task() as task:
    task.ao_channels.add_ao_voltage_chan("Dev1/ao0", min_val=-10.0, max_val=10.0)
    task.write([0.0, 1.0, 0.0, -1.0], auto_start=True, timeout=5.0)
    print("AO write ok")
PY
    wait "$CAPPID" 2>/dev/null || true
    echo "DAQmx traffic lines: $(wc -l < "$TRAFFIC" 2>/dev/null || echo 0)"
    head -n 15 "$TRAFFIC" 2>/dev/null || true
else
    echo "real NI-DAQmx runtime not present -> cannot observe DAQmx-triggered traffic;"
    echo "enumeration + descriptors above are still real captured wire data."
fi

hr "artifacts"
find "$CAP" -type f -printf '%p (%s bytes)\n' 2>/dev/null | sort
echo "capture dir: $CAP"

hr "staged commits"
# Commit 1: the persisted helper script itself.
commit_stage "Add Phase-1 USB-6009 probe helper (scripts/phase1-probe.sh)" \
    scripts/phase1-probe.sh
# Commit 2: captured artifacts (separate commit for easy rollback).
git add -f "$CAP" 2>/dev/null || true
git commit -m "Capture USB-6009 Phase-1 artifacts ($STAMP)" 2>&1 || echo "(no artifacts to commit)"

git log --oneline -n 5
echo "DONE"
