#!/usr/bin/env python3
"""Round-2 live verification: attribute layer backed by task state.

Run with LIBRENIDAQ_USB=1 on the host with the USB-6009 present.
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round2-trace.log"

from nidaqmx import Task
from nidaqmx.constants import AcquisitionType, OverwriteMode, ReadRelativeTo, WriteRelativeTo

fails = 0

def check(label, expect, got):
    global fails
    ok = expect == got
    print(f"[{'ok' if ok else 'FAIL'}] {label}: {got!r} (expect {expect!r})")
    if not ok:
        fails += 1

with Task() as t:
    t.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
    t.ai_channels.add_ai_voltage_chan("Dev1/ai1", min_val=-5.0, max_val=5.0)
    t.timing.cfg_samp_clk_timing(2000.0, samps_per_chan=50,
                                 sample_mode=AcquisitionType.FINITE)

    check("timing.samp_clk_rate round-trip", 2000.0, t.timing.samp_clk_rate)
    check("timing.samp_quant_samp_mode", AcquisitionType.FINITE,
          t.timing.samp_quant_samp_mode)
    check("task number of channels", 2, len(t.ai_channels))

    # Read attributes: defaults then set/get round-trip.
    check("read.relative_to default", ReadRelativeTo.MOST_RECENT_SAMPLE,
          t.in_stream.relative_to)
    t.in_stream.relative_to = ReadRelativeTo.FIRST_SAMPLE
    check("read.relative_to set/get", ReadRelativeTo.FIRST_SAMPLE,
          t.in_stream.relative_to)
    t.in_stream.overwrite = OverwriteMode.OVERWRITE_UNREAD_SAMPLES
    check("read.overwrite set/get", OverwriteMode.OVERWRITE_UNREAD_SAMPLES,
          t.in_stream.overwrite)

    # Timed read still works with the attributes touched.
    data = t.read(number_of_samples_per_channel=50, timeout=5.0)
    check("timed 2ch read shape", (2, 50), (len(data), len(data[0])))

with Task() as t:
    t.ao_channels.add_ao_voltage_chan("Dev1/ao0", min_val=0.0, max_val=5.0)
    t.out_stream.relative_to = ReadRelativeTo.FIRST_SAMPLE
    check("write.relative_to set/get", WriteRelativeTo.FIRST_SAMPLE,
          t.out_stream.relative_to)
    n = t.write([0.0, 2.0, 4.0], auto_start=True)
    check("AO write honors task chan + auto_start", 3, n)

with Task() as t:
    t.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
    check("chan type per channel", "ANALOG_INPUT",
          str(t.ai_channels[0].chan_type).split(".")[-1])

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
