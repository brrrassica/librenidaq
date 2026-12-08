#!/usr/bin/env python3
"""Round-5 live verification: continuous AI through the full ABI.

Wire grammar (artifacts/usb6009-win-vm-daqmx/aicont.pcapng): same config
chain as finite except the acquisition-mode word (P4 byte 7 = 02) and the
sample-count word (P6 = 0); arm budget 0x7fffffff; per-chunk FIFO credit
00 11 02 03 carrying 0x7fffffff - (i+1)*800; 800-byte EP2 chunks; captured
teardown 010b/010c/010c0203/010d.
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_USB"] = "1"
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round5-trace.log"

import numpy as np
from nidaqmx import Task, constants
from nidaqmx.errors import DaqError, DaqReadError

fails = 0

def check(label, cond, detail=""):
    global fails
    print(f"[{'ok' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        fails += 1

def cont_read_1ch(chan, rate, n, rng=(-10.0, 10.0)):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            f"Dev1/{chan}", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=rng[0], max_val=rng[1])
        t.timing.cfg_samp_clk_timing(
            rate, sample_mode=constants.AcquisitionType.CONTINUOUS,
            samps_per_chan=n)
        t.start()
        out = []
        for _ in range(3):  # three successive reads: session persists
            out.append(t.read(number_of_samples_per_channel=n))
        t.stop()
        return out

def cont_read_2ch(rate, n):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            "Dev1/ai0:1", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=-10.0, max_val=10.0)
        t.timing.cfg_samp_clk_timing(
            rate, sample_mode=constants.AcquisitionType.CONTINUOUS,
            samps_per_chan=n)
        t.start()
        d = t.read(number_of_samples_per_channel=n)
        t.stop()
        return d

# 1. Continuous ai0 1 kHz: 3 successive 1000-sample reads (chunks + credits)
reads = cont_read_1ch("ai0", 1000.0, 1000)
ok = all(len(r) == 1000 for r in reads)
means = [float(np.mean(r)) for r in reads]
check("cont ai0 1ch 1kS/s: 3x1000 reads", ok, f"ns={[len(r) for r in reads]}")
check("cont ai0 means ~0 V, stable across reads",
      all(-0.2 < m < 0.2 for m in means) and max(means) - min(means) < 0.05,
      f"means={['%+.4f' % m for m in means]}")

# 2. Continuous ai1: channel selector reaches the wire in continuous mode
r1 = cont_read_1ch("ai1", 1000.0, 500)[0]
check("cont ai1 1ch 1kS/s x500 ~1.4 V",
      len(r1) == 500 and 0.5 < float(np.mean(r1)) < 2.5,
      f"n={len(r1)} mean={np.mean(r1):+.4f} V")

# 3. Continuous 2-ch regression: ai1 channel ~1.4 V
d2 = cont_read_2ch(1000.0, 500)
check("cont 2ch ai0:1 x500", len(d2) == 2 and len(d2[0]) == 500,
      f"chans={len(d2)} n0={len(d2[0]) if len(d2) > 1 else 0}")
if len(d2) == 2:
    check("cont 2ch ai1 mean ~1.4 V (matches 1ch within 0.5 V)",
          0.5 < float(np.mean(d2[1])) < 2.5 and
          abs(float(np.mean(d2[1])) - float(np.mean(r1))) < 0.5,
          f"ai1={np.mean(d2[1]):+.4f} V")

# 4. No explicit start: read() auto-starts (lazy session start)
with Task() as t:
    t.ai_channels.add_ai_voltage_chan(
        "Dev1/ai0", terminal_config=constants.TerminalConfiguration.RSE,
        min_val=-10.0, max_val=10.0)
    t.timing.cfg_samp_clk_timing(
        1000.0, sample_mode=constants.AcquisitionType.CONTINUOUS,
        samps_per_chan=200)
    d = t.read(number_of_samples_per_channel=200)
    check("cont auto-start via read()", len(d) == 200 and
          -0.2 < float(np.mean(d)) < 0.2, f"n={len(d)}")

# 5. Honest refusal: continuous on un-captured channel sets
try:
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            "Dev1/ai0:2", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=-10.0, max_val=10.0)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=constants.AcquisitionType.CONTINUOUS,
            samps_per_chan=100)
        t.read(number_of_samples_per_channel=100)
    check("3-ch continuous refused", False, "no error raised")
except DaqReadError as e:
    check("3-ch continuous refused with -5005", e.error_code == -5005,
          f"code={e.error_code}")

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
