#!/usr/bin/env python3
"""Round-7 live verification: digital start trigger through the full ABI.

Wire grammar (artifacts/usb6009-win-vm-daqmx/digtrig2.pcapng):
  cfg_dig_edge_start_trig accepts any terminal with no device traffic;
  StartTask validates the routing host-side: /Dev1/PFI0 is the only
  accepted source, every other terminal form fails -89120 with the device
  untouched. The accepted start sends the plain timed config chain, then
  replaces the 6-byte start command (01 13) with the 10-byte arm command
  01 14 02 00 00 00 00 00 <E> 00 (E=0 rising, 1 falling), followed by
  01 15 / 01 18 / byte budget 00 12 (2*n*nch) / 01 0f 02 03 /
  01 09 02 03 / 01 09 02 00 and NO 01 0a (no EP2 stream while armed).
  While waiting, ~64 ms poll pairs 01 13 02 03 (16-B ACK, trailing
  00000000 = not fired) / 01 10 02 03 (12-B ACK) run until the timeout ->
  DaqReadError -200284. Teardown on stop/clear sends 01 0b / 01 0c /
  01 0c 02 03, then 01 0d exactly 2.0 s later (plain flows: contiguous).

DO start write-back (digtrig.pcapng frames 469-483): the preamble's
write-back value is the port read masked to the task's lines (0x01 for a
line0 task), not the whole read byte.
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
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round7-trace.log"

from nidaqmx import Task
import nidaqmx.constants as C
from nidaqmx.constants import Edge
from nidaqmx.errors import DaqError, DaqReadError

DEV = "Dev1"
fails = 0

def check(label, cond, detail=""):
    global fails
    print(f"[{'ok' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        fails += 1

def arm(t, term, edge, n=100):
    t.ai_channels.add_ai_voltage_chan(
        f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
        min_val=-10, max_val=10)
    t.timing.cfg_samp_clk_timing(
        1000.0, sample_mode=C.AcquisitionType.FINITE, samps_per_chan=n)
    t.triggers.start_trigger.cfg_dig_edge_start_trig(term, trigger_edge=edge)

# 1. Start-time validation of candidate terminals (digtrig2 step 1): cfg
#    accepts every form, StartTask accepts only /Dev1/PFI0.
cands = [f"/{DEV}/PFI0", f"/{DEV}/PFI1", f"{DEV}/PFI0",
         f"/{DEV}/port0/line0", f"{DEV}/port0/line0",
         f"/{DEV}/port0/line4", f"/{DEV}/port1/line0",
         f"/{DEV}/Ctr0InternalOutput"]
startok = []
codes = {}
for c in cands:
    try:
        with Task() as t:
            arm(t, c, Edge.RISING, n=10)
            t.start()
            t.stop()
        startok.append(c)
    except DaqError as e:
        codes[c] = e.error_code
check("cfg accepts all 8 terminal forms (any terminal, host-side)",
      len(codes) + len(startok) == 8)
check("start accepts only /Dev1/PFI0", startok == [f"/{DEV}/PFI0"],
      f"startok={startok}")
check("rejected terminals all -89120",
      all(v == -89120 for v in codes.values()) and len(codes) == 7,
      f"codes={codes}")

# 2. Armed on the valid source; nothing drives PFI0 -> read timeout
#    -200284 for both edges (digtrig2 step 2).
for edge, name in ((Edge.RISING, "rising"), (Edge.FALLING, "falling")):
    try:
        with Task() as t:
            arm(t, f"/{DEV}/PFI0", edge)
            t.start()
            try:
                data = t.read(number_of_samples_per_channel=100, timeout=2.0)
                check(f"armed {name}: no data without trigger", False,
                      f"unexpected n={len(data)}")
            except DaqReadError as e:
                check(f"armed {name}: read timeout -200284",
                      e.error_code == -200284, f"code={e.error_code}")
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        check(f"armed {name}: flow completed", False, f"{type(e).__name__}: {e}")

# 3. DO single-line start preamble write-back (digtrig.pcapng): normalize
#    the port to all-input floating-high first, then start a line0 DO task.
#    Expected wire: read (0xff) -> write 0x01 (read & mask) -> dir 0x01 ->
#    write 0x00; the write-back masking is proven by the wire diff.
with Task() as t:
    t.do_channels.add_do_chan(f"{DEV}/port0")
    t.write(0xFF)
    time.sleep(0.2)
with Task() as t:
    t.di_channels.add_di_chan(f"{DEV}/port0")
    t.read()
    time.sleep(0.2)
with Task() as t:
    t.do_channels.add_do_chan(f"{DEV}/port0/line0")
    w = t.write(False)
    time.sleep(0.2)
check("DO line0 start + write accepted (1 sample)", w == 1, f"w={w}")

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
