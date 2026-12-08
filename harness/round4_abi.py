#!/usr/bin/env python3
"""Round-4 live verification: 1-channel finite timed AI through the full ABI.

Wire facts (artifacts/usb6009-win-vm-daqmx/ai1ch.pcapng + differential
analysis vs ai.pcapng): the low channel index is programmed in the
01 0f 02 02 preamble; P2/P3 length words scale with channel count; P3's
trailing word is n_chan-1 and is channel-INDEPENDENT (ai1-only block shows
0000). Arm byte budget = n_samples * n_chan * 2.
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_USB"] = "1"
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round4-trace.log"

import numpy as np
from nidaqmx import Task, constants
from nidaqmx.errors import DaqReadError

fails = 0

def check(label, cond, detail=""):
    global fails
    print(f"[{'ok' if cond else 'FAIL'}] {label} {detail}")
    if not cond:
        fails += 1

def timed_1ch(chan, rate, n, rng=(-10.0, 10.0)):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            f"Dev1/{chan}", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=rng[0], max_val=rng[1])
        t.timing.cfg_samp_clk_timing(
            rate, sample_mode=constants.AcquisitionType.FINITE, samps_per_chan=n)
        return t.read(number_of_samples_per_channel=n)

def timed_2ch(rate, n):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            "Dev1/ai0:1", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=-10.0, max_val=10.0)
        t.timing.cfg_samp_clk_timing(
            rate, sample_mode=constants.AcquisitionType.FINITE, samps_per_chan=n)
        return t.read(number_of_samples_per_channel=n)

# 1. ai0 1-channel timed at three rates (matches capture matrix 1000/10000/100)
d = timed_1ch("ai0", 1000.0, 1000)
check("ai0 1ch 1kS/s x1000", len(d) == 1000 and -0.2 < float(np.mean(d)) < 0.2,
      f"n={len(d)} mean={np.mean(d):+.4f} V sd={np.std(d):.4f}")
d = timed_1ch("ai0", 10000.0, 5000)
check("ai0 1ch 10kS/s x5000", len(d) == 5000 and -0.2 < float(np.mean(d)) < 0.2,
      f"n={len(d)} mean={np.mean(d):+.4f} V")
d = timed_1ch("ai0", 100.0, 200)
check("ai0 1ch 100S/s x200", len(d) == 200, f"n={len(d)}")

# 2. ai1 1-channel timed: proves the channel selector reaches the wire.
#    ai1 floats ~1.4 V (ai0 grounded internally); ai0 floats ~0.01 V.
d0 = timed_1ch("ai0", 1000.0, 500)
d1 = timed_1ch("ai1", 1000.0, 500)
check("ai1 1ch 1kS/s x500", len(d1) == 500 and 0.5 < float(np.mean(d1)) < 2.5,
      f"n={len(d1)} mean={np.mean(d1):+.4f} V (expect ~1.4 V floating)")
check("channels differ on the wire (selector honored)",
      abs(float(np.mean(d1)) - float(np.mean(d0))) > 0.5,
      f"ai0={np.mean(d0):+.3f} ai1={np.mean(d1):+.3f}")

# 3. 2-channel regression (round-1 template still intact)
d2 = timed_2ch(1000.0, 200)
check("2ch regression ai0:1 x200",
      len(d2) == 2 and len(d2[0]) == 200 and len(d2[1]) == 200,
      f"chans={len(d2)} n0={len(d2[0])} n1={len(d2[1])}")
check("2ch ai1 mean ~1.4 V matches 1ch ai1 within 0.5 V",
      abs(float(np.mean(d2[1])) - float(np.mean(d1))) < 0.5)

# 4. GroupByScanNumber fill mode on 1 channel. nidaqmx 1.7.0 hardcodes
#    GROUP_BY_CHANNEL in Task.read(), so exercise the C ABI's fillMode=1
#    branch through the library interpreter (DAQmxReadAnalogF64 parity).
with Task() as t:
    t.ai_channels.add_ai_voltage_chan(
        "Dev1/ai0", terminal_config=constants.TerminalConfiguration.RSE,
        min_val=-10.0, max_val=10.0)
    t.timing.cfg_samp_clk_timing(
        1000.0, sample_mode=constants.AcquisitionType.FINITE, samps_per_chan=100)
    data = np.zeros(100, dtype=np.float64)
    _, samples_read = t._interpreter.read_analog_f64(
        t._handle, 100, 10.0, constants.FillMode.GROUP_BY_SCAN_NUMBER.value, data)
    check("1ch GroupByScanNumber", samples_read == 100 and
          -0.2 < float(np.mean(data)) < 0.2,
          f"n={samples_read} mean={np.mean(data):+.4f} V")

# 5. Honest refusals: un-captured channel sets / continuous mode
try:
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            "Dev1/ai0:2", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=-10.0, max_val=10.0)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=constants.AcquisitionType.FINITE,
            samps_per_chan=100)
        t.read(number_of_samples_per_channel=100)
    check("3-ch timed refused", False, "no error raised")
except DaqReadError as e:
    check("3-ch timed refused with -5005", e.error_code == -5005,
          f"code={e.error_code}")

try:
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            "Dev1/ai0", terminal_config=constants.TerminalConfiguration.RSE,
            min_val=-10.0, max_val=10.0)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=constants.AcquisitionType.CONTINUOUS,
            samps_per_chan=100)
        t.start()
        t.read(number_of_samples_per_channel=100)
    check("continuous refused", False, "no error raised")
except DaqReadError as e:
    check("continuous refused with -5005 (round 5)", e.error_code == -5005,
          f"code={e.error_code}")

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
