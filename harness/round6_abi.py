#!/usr/bin/env python3
"""Round-6 live verification: DIO port write/read through the full ABI.

Wire grammar (artifacts/usb6009-win-vm-daqmx/dio.pcapng):
  port read   01 0e 02 10 00 00 00 03 00 00
              -> extended ACK 01 00 00 00 00 02 00 03 <V8> 00 (10 B)
  port write  01 0f 02 10 00 00 00 03 00 00 03 <V8> 00 00 -> 6-B ACK
  direction   01 12 02 10 00 00 00 04 <M8> 00 00 04 00 00 -> 6-B ACK
DO task start = read port, write the read value back, set DO lines output
(frames 1616-1626); a write to an already started task is preceded by a
port read (frames 1628-1644); DI task start switches its lines to input
(ff -> f0, frame 1648; no command when direction would not change);
line masking of read values is host-side (raw 0xaf reported as 15).
No loopback jumper: input lines float high, driven outputs read back.
"""
import ctypes.util
import os
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_USB"] = "1"
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round6-trace.log"

from nidaqmx import Task
from nidaqmx.errors import DaqWriteError

fails = 0

def check(label, cond, detail=""):
    global fails
    print(f"[{'ok' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        fails += 1

# 1. DO port0 writes (dio.pcapng task-2 shape): 0x0f, 0x00, 0xaa; the first
#    write implicitly starts the task (start preamble + value on the wire).
with Task() as t:
    t.do_channels.add_do_chan("Dev1/port0")
    w = (t.write(0x0F), )
    time.sleep(0.2)
    w += (t.write(0x00), )
    time.sleep(0.2)
    w += (t.write(0xAA), )
    time.sleep(0.2)
check("DO port0 writes 0x0f/0x00/0xaa accepted (1 sample each)",
      w == (1, 1, 1), f"written={w}")

# 2. DI port0/line0:3 read: DI start switches lines 0-3 to input (dir f0),
#    lines 4-7 stay outputs driving 0xaa's high nibble; inputs float high
#    -> raw 0xaf, masked to lines0:3 = 15 (matches the guest run).
with Task() as t:
    t.di_channels.add_di_chan("Dev1/port0/line0:3")
    v = t.read()
    time.sleep(0.2)
check("DI line0:3 read == 15 (floating inputs, dir ff -> f0 applied)",
      v == 15, f"v={v}")

# 3. DI single line read (guest: True).
with Task() as t:
    t.di_channels.add_di_chan("Dev1/port0/line0")
    v = t.read()
check("DI line0 read == True", v is True or v == 1, f"v={v!r}")

# 4. Drive 0x00 on port0, then read line0:3 again: the DI start must switch
#    lines 0-3 to input (dir ff -> f0) so they float high -> 15.  If the
#    direction command did not reach the device, the outputs would still
#    drive 0x00 and the masked read would be 0.
with Task() as t:
    t.do_channels.add_do_chan("Dev1/port0")
    t.write(0x00)
    time.sleep(0.2)
with Task() as t:
    t.di_channels.add_di_chan("Dev1/port0/line0:3")
    v = t.read()
    time.sleep(0.2)
check("DI line0:3 read == 15 after driving 0x00 (dir applied, floats high)",
      v == 15, f"v={v}")

# 5. On-demand write to a stopped task is refused (-200846), matching the
#    guest driver's first task (write before start, no timing).
try:
    with Task() as t:
        t.do_channels.add_do_chan("Dev1/port0")
        t.write(0xFF, auto_start=False)
    check("stopped-task write refused", False, "no error raised")
except DaqWriteError as e:
    check("stopped-task write refused -200846", e.error_code == -200846,
          f"code={e.error_code}")

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
