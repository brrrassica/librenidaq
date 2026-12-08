#!/usr/bin/env python3
"""Round-1 live verification: task state machine + timed AI through the ABI.

Run with LIBRENIDAQ_USB=1 on the host with the USB-6009 present (no jumper
needed; floating inputs). Uses the open-source nidaqmx package unmodified.
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round1-trace.log"

import nidaqmx
from nidaqmx import Task
from nidaqmx.constants import AcquisitionType

fails = 0

def check(label, fn, expect=None):
    global fails
    try:
        r = fn()
        ok = expect is None or r == expect
        print(f"[{'ok' if ok else 'FAIL'}] {label}: {r!r}")
        if not ok:
            fails += 1
    except Exception as exc:
        print(f"[FAIL] {label}: {type(exc).__name__}: {exc}")
        fails += 1

def timed_2ch():
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
        t.ai_channels.add_ai_voltage_chan("Dev1/ai1", min_val=-5.0, max_val=5.0)
        t.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=200,
                                     sample_mode=AcquisitionType.FINITE)
        data = t.read(number_of_samples_per_channel=200, timeout=5.0)
        assert isinstance(data, list) and len(data) == 2, type(data)
        assert all(len(ch) == 200 for ch in data)
        return (round(sum(data[0]) / len(data[0]), 3),
                round(sum(data[1]) / len(data[1]), 3))

check("timed AI 2ch 1kS/s x200 (volts)", timed_2ch)

def timed_1ch_honest():
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
        t.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=100,
                                     sample_mode=AcquisitionType.FINITE)
        t.read(number_of_samples_per_channel=100, timeout=5.0)

def timed_1ch_error_code():
    try:
        timed_1ch_honest()
        return "no error (WRONG)"
    except nidaqmx.DaqReadError as exc:
        return exc.error_code

check("timed AI 1ch -> honest -5005", timed_1ch_error_code, expect=-5005)

def ao_task_channel_routing():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan("Dev1/ao1", min_val=0.0, max_val=5.0)
        w = t.write(3.3, auto_start=True)   # scalar path -> ao1
        return w

check("AO scalar write routed to ao1", ao_task_channel_routing, expect=None)

def on_demand_ai():
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
        v = t.read()   # no timing -> on-demand
        return round(v, 3)

check("AI on-demand scalar read (volts)", on_demand_ai)

def task_lifecycle():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan("Dev1/ao0", min_val=0.0, max_val=5.0)
        t.start()
        t.stop()
        t.start()
        t.stop()
        return "start/stop x2 ok"

check("task lifecycle start/stop", task_lifecycle)

# Restore ao1 and ao0 to 0 V.
for ch in ("Dev1/ao1", "Dev1/ao0"):
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(ch, min_val=0.0, max_val=5.0)
        t.write(0.0, auto_start=True)

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
