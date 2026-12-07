#!/usr/bin/env bash
# Host-side Phase-1 capture orchestrator.
# Captures usbmon1 (host bus 1) while the Windows guest drives the USB-6009
# through VMware passthrough via NI-DAQmx. Root via ssh localhost + sudo -S.
# Artifacts land in /var/tmp/usb6009-captures on the host (root-writable);
# copy them out with fetch_captures.sh.
set -u
KEY=~/.ssh/key.pem
GUEST=sales@172.16.25.128
OUT=/var/tmp/usb6009-captures
DUR=${DUR:-60}
SSHROOT() { ssh -i "$KEY" sam@localhost "cat ~/.ssh/pw.txt | sudo -S -p '' $*" 2>/dev/null; }
SSHG() { ssh -i "$KEY" "$GUEST" "$@" 2>/dev/null; }

SSHROOT "mkdir -p $OUT && chmod 777 $OUT"
LOGDIR=${LOGDIR:-/tmp/opencode/usb6009-captures}
mkdir -p "$LOGDIR"
for phase in "$@"; do
    echo "=== PHASE $phase ==="
    SSHROOT "tshark -q -i usbmon1 -a duration:$DUR -w $OUT/$phase.pcapng" &
    CAPPID=$!
    sleep 3
    SSHG "python C:\\Users\\sales\\cap-tools\\daqmx_driver.py $phase" \
        > "$LOGDIR/$phase.driver.log" 2>&1
    echo "--- driver log ($phase) ---"
    cat "$LOGDIR/$phase.driver.log"
    # let the duration autostop close the capture cleanly
    wait $CAPPID 2>/dev/null
    SSHROOT "chmod 644 $OUT/$phase.pcapng 2>/dev/null"
    SSHROOT "capinfos -c $OUT/$phase.pcapng 2>/dev/null"
done
echo "=== DONE ==="
