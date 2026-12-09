#!/usr/bin/env python3
"""Round-8 live verification: counter input (ctr0 edge counting) through the
full ABI.

Wire grammar (artifacts/usb6009-win-vm-daqmx/ci.pcapng):
  add_ci_count_edges_chan accepts ONLY edge=FALLING + COUNT_UP (probe
  evidence: every other combination is refused -200077 at create with
  "Possible Values: DAQmx_Val_Falling" / "DAQmx_Val_CountUp"); channel
  creation sends no traffic. StartTask sends the 10-byte arm
  01 0f 02 20 00 00 00 00 00 00 then the 6-byte go 01 09 02 20 00 00.
  Each scalar read is 01 0e 02 20 00 00 -> 16-B extended ACK carrying the
  32-bit count (only the zero count is evidence-captured: PFI0 floated).
  Stop is the single 6-byte 01 0c 02 20 00 00; clear after the stop sends
  nothing. Explicit source terminals (PFI4 / 100kHzTimebase /
  20MHzTimebase) are refused -200040 host-side with zero traffic; counter
  output is refused -200430 (digtrig3.pcapng: ctr0 is CI-only).

No PFI0 loopback wiring exists, so nonzero counts are not verifiable:
verification is flow parity + zero-count reads + the error surface, as
in round 7.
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
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round8-trace.log"

from nidaqmx import Task
from nidaqmx.constants import CountDirection, Edge
from nidaqmx.errors import DaqError

DEV = "Dev1"
fails = 0

def check(label, cond, detail=""):
    global fails
    print(f"[{'ok' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        fails += 1

def code_of(fn):
    try:
        fn()
        return 0
    except DaqError as e:
        return getattr(e, "error_code", None)

# 1. Create matrix (probe evidence): only FALLING + COUNT_UP accepted,
#    zero device traffic (checked in the pcap diff).
mats = [
    ("rising", dict(edge=Edge.RISING), -200077),
    ("count_down", dict(count_direction=CountDirection.COUNT_DOWN), -200077),
    ("rising+down", dict(edge=Edge.RISING,
                         count_direction=CountDirection.COUNT_DOWN), -200077),
    ("falling+up", dict(edge=Edge.FALLING,
                        count_direction=CountDirection.COUNT_UP), 0),
]
codes = {}
for label, kw, want in mats:
    def mk(kw=kw):
        with Task() as t:
            t.ci_channels.add_ci_count_edges_chan(f"{DEV}/ctr0", **kw)
    codes[label] = code_of(mk)
check("create matrix: only FALLING+COUNT_UP",
      all(v == w for (_, _, w), v in zip(mats, codes.values())), codes)

# 2. Default source terminal answered host-side (the getter sent no
#    traffic in the capture: the value comes from host state).
with Task() as t:
    ch = t.ci_channels.add_ci_count_edges_chan(f"{DEV}/ctr0",
                                               edge=Edge.FALLING)
    term = ch.ci_count_edges_term
check("default ci_count_edges_term", term == f"/{DEV}/PFI0", repr(term))

# 3. Source setter surface: other terminals -200040, zero traffic;
#    the default accepted.
codes = {}
for t_ in (f"/{DEV}/PFI4", f"/{DEV}/100kHzTimebase", f"/{DEV}/20MHzTimebase"):
    def setsrc(term=t_):
        with Task() as t:
            t.ci_channels.add_ci_count_edges_chan(f"{DEV}/ctr0",
                                                  edge=Edge.FALLING)
            t.ci_channels[0].ci_count_edges_term = term
    codes[t_] = code_of(setsrc)
check("source setter: others -200040",
      all(v == -200040 for v in codes.values()), codes)

# 4. Happy path = exactly the captured flow: create -> start -> read x3
#    (0.3 s apart) -> stop -> clear. PFI0 floats, so counts stay 0.
counts = []
with Task() as t:
    t.ci_channels.add_ci_count_edges_chan(f"{DEV}/ctr0", edge=Edge.FALLING)
    t.start()
    for _ in range(3):
        counts.append(t.read(timeout=1.0))
        time.sleep(0.3)
    t.stop()
check("counter reads (floating PFI0): three zero counts",
      counts == [0.0, 0.0, 0.0], counts)

# 5. Counter output refused like the device does (digtrig3.pcapng).
def co():
    with Task() as t:
        t.co_channels.add_co_pulse_chan_freq(f"{DEV}/ctr0", freq=100.0)
check("CO pulse on ctr0 refused -200430", code_of(co) == -200430)

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
