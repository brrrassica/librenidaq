#!/usr/bin/env python3
"""Round-9 live verification: AI ranges, analog triggers, AO range/timing
surfaces through the full ABI.

Wire grammar (artifacts/usb6009-win-vm-daqmx/airange|anltrig|aorange|
aowrite.pcapng):
  AI min/max NEVER reaches the device: the 22-byte channel-config frame is
  byte-identical for +-1/+-2/+-5/+-10/+-0.5 requests (0x2710/0xd8f0 =
  +-10 V words; the device runs its only range and NI reports true volts
  host-side). Out-of-envelope requests are refused at create with zero
  traffic: values outside [-10, 10] -> -200077 (DAQmx_AI_Min/-Max),
  min >= max -> -200082. The accepted-range on-demand read flow is
  identical to the round-1 +-10 grammar (ai.pcapng).
  Analog start triggers do not exist on this device: DAQmx_StartTrig_Type
  offers only DigEdge/None, so cfg_anlg_edge/window_start_trig refuse
  -200077 at cfg time with zero bulk traffic (anltrig.pcapng: 6 EP0
  control frames, no data endpoints); hysteresis is unreachable.
  AO range is accepted at create with zero traffic (any values) and
  enforced LAZILY at the first write: AO_Max outside [0, 5] -> -200077
  (aowrite.pcapng; the +-10-range 2.5 V write fails on the property
  alone). In-range AO write grammar is unchanged: 2.5 V -> code 0x07e8,
  matching the round-2 empirical model (813.25*V - 9.25).
  An AO-only task refuses the sample clock at cfg time -200077
  (DAQmx_SampTimingType allows only OnDemand; ao.pcapng phase_ao attempt).
"""
import ctypes.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_real = ctypes.util.find_library

def _find(name):
    return ROOT + "/build/libnidaqmx.so" if name == "nidaqmx" else _real(name)

ctypes.util.find_library = _find
os.environ["LIBRENIDAQ_USB"] = "1"
os.environ["LIBRENIDAQ_LOG"] = "/tmp/opencode/round9-trace.log"

from nidaqmx import Task
from nidaqmx.constants import (AcquisitionType, Slope,
                               TerminalConfiguration,
                               WindowTriggerCondition1)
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

# 1. AI range create matrix (airange.pcapng): in-envelope accepted at
#    create with zero traffic, out-of-envelope refused.
accepted = [(-1.0, 1.0), (-2.0, 2.0), (-5.0, 5.0), (-10.0, 10.0),
            (-0.5, 0.5)]
codes = {}
for mn, mx in accepted:
    def mk(mn=mn, mx=mx):
        with Task() as t:
            t.ai_channels.add_ai_voltage_chan(
                f"{DEV}/ai0", terminal_config=TerminalConfiguration.RSE,
                min_val=mn, max_val=mx)
    codes[(mn, mx)] = code_of(mk)
check("AI range create matrix: in-envelope accepted",
      all(v == 0 for v in codes.values()), codes)

def ai20():
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", min_val=-20.0, max_val=20.0)
check("AI +-20 refused -200077", code_of(ai20) == -200077)

def ai_swap():
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", min_val=-1.0, max_val=-1.0)
check("AI min>=max refused -200082", code_of(ai_swap) == -200082)

# 2. On-demand reads under different ranges: device config identical, so
#    the same physical voltage (ao0 loopback at 0 V) comes back.
vals = []
for mn, mx in ((-10.0, 10.0), (-1.0, 1.0)):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", min_val=mn, max_val=mx)
        vals.append(t.read())
check("AI on-demand reads succeed under +-10 and +-1",
      all(v is not None for v in vals), vals)
check("loopback voltage range-independent (|diff| < 50 mV)",
      abs(vals[0] - vals[1]) < 0.05, f"{vals[0]:.4f} vs {vals[1]:.4f}")

# 3. Analog start triggers refused at cfg (anltrig.pcapng).
def anlg_edge(slope):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0", min_val=-10.0,
                                          max_val=10.0)
        t.triggers.start_trigger.cfg_anlg_edge_start_trig(
            f"{DEV}/ai0", trigger_slope=slope, trigger_level=2.0)
check("analog edge cfg (rising) refused -200077",
      code_of(lambda: anlg_edge(Slope.RISING)) == -200077)
check("analog edge cfg (falling) refused -200077",
      code_of(lambda: anlg_edge(Slope.FALLING)) == -200077)

def anlg_win(when):
    with Task() as t:
        t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0", min_val=-10.0,
                                          max_val=10.0)
        t.triggers.start_trigger.cfg_anlg_window_start_trig(
            3.0, 1.0, trigger_source=f"{DEV}/ai0", trigger_when=when)
check("analog window cfg (entering) refused -200077",
      code_of(lambda: anlg_win(
          WindowTriggerCondition1.ENTERING_WINDOW)) == -200077)
check("analog window cfg (leaving) refused -200077",
      code_of(lambda: anlg_win(
          WindowTriggerCondition1.LEAVING_WINDOW)) == -200077)

# 4. AO range: create accepts anything; the first write enforces [0, 5].
def ao_create(mn, mx):
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                          min_val=mn, max_val=mx)
ok = all(code_of(lambda mn=mn, mx=mx: ao_create(mn, mx)) == 0
         for mn, mx in ((-10.0, 10.0), (-5.0, 5.0), (0.0, 10.0)))
check("AO range create accepts anything (zero traffic)", ok)

def ao_write_pm10():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=-10.0,
                                          max_val=10.0)
        t.write(2.5)
check("AO write under +-10 range refused -200077 (lazy)",
      code_of(ao_write_pm10) == -200077)

def ao_write_010():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=0.0,
                                          max_val=10.0)
        t.write(2.5)
check("AO write under 0..10 range refused -200077 (lazy)",
      code_of(ao_write_010) == -200077)

def ao_write_ok():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=0.0,
                                          max_val=5.0)
        t.write(2.5)
check("AO write under 0..5 accepted (wire code 0x07e8)",
      code_of(ao_write_ok) == 0)

# 5. AO-only task refuses the sample clock at cfg (ao.pcapng).
def ao_timed():
    with Task() as t:
        t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=0.0,
                                          max_val=5.0)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=AcquisitionType.FINITE, samps_per_chan=10)
check("AO-only cfg_samp_clk_timing refused -200077 (OnDemand only)",
      code_of(ao_timed) == -200077)

print("FAILURES:", fails)
raise SystemExit(1 if fails else 0)
