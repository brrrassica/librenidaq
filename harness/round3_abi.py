#!/usr/bin/env python3
"""Round-3 live verification: device info from USB-descriptor-backed facts.

Run with LIBRENIDAQ_USB=1 (device info does not touch the transport, but we
keep one transport call to prove the library stays healthy).
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round3-trace.log"

from nidaqmx.system import System
from nidaqmx import Task

fails = 0

def check(label, expect, got):
    global fails
    ok = expect == got
    print(f"[{'ok' if ok else 'FAIL'}] {label}: {got!r} (expect {expect!r})")
    if not ok:
        fails += 1

dev = System.local().devices[0]
check("device name", "Dev1", dev.name)
check("product type", "USB-6009", dev.product_type)
check("serial number", 0x0302BEF2, dev.serial_num)
check("is simulated", False, dev.is_simulated)
check("ai physical chans", 8, len(dev.ai_physical_chans.channel_names))
check("ao physical chans", 2, len(dev.ao_physical_chans.channel_names))
check("di lines", 12, len(dev.di_lines.channel_names))
check("do lines", 12, len(dev.do_lines.channel_names))
check("first ai chan", "Dev1/ai0", dev.ai_physical_chans.channel_names[0])
check("last di line", "Dev1/port1/line3", dev.di_lines.channel_names[-1])

# Task creation from device-reported physical channel names still works.
with Task() as t:
    t.ai_channels.add_ai_voltage_chan(
        dev.ai_physical_chans.channel_names[0], min_val=-5.0, max_val=5.0)
    v = t.read()
    check("on-demand read via device-reported chan", True, -5.0 < v < 5.0)

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
