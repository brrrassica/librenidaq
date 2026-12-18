#!/usr/bin/env python3
"""Drive nidaqmx-python against librenidaq and record the DAQmx call order.

The shim is injected by monkeypatching ctypes.util.find_library before the
nidaqmx package is imported, so no system-wide library changes are needed.
"""

from __future__ import annotations

import ctypes.util
import os
import pathlib
import traceback

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIB = os.environ.get("LIBRENIDAQ_LIB", str(ROOT / "build" / "libnidaqmx.so"))
LOG = os.environ.get("LIBRENIDAQ_LOG", str(ROOT / "artifacts" / "abi-trace.log"))

_real_find_library = ctypes.util.find_library


def _find_library(name: str) -> str | None:
    if name == "nidaqmx":
        return LIB
    return _real_find_library(name)


ctypes.util.find_library = _find_library

pathlib.Path(LOG).parent.mkdir(parents=True, exist_ok=True)
pathlib.Path(LOG).write_text("")

with open(LOG, "a") as log:
    log.write(f"# librenidaq ABI trace\n# library: {LIB}\n")

# Point the shim at the same trace file the harness is filling in; the shim
# otherwise falls back to /tmp/librenidaq.log.
os.environ["LIBRENIDAQ_LOG"] = str(LOG)

import nidaqmx  # noqa: E402
from nidaqmx.system import System  # noqa: E402
from nidaqmx import Task  # noqa: E402


def probe(label: str, fn) -> None:
    try:
        result = fn()
        print(f"[ok]   {label}: {result!r}")
    except Exception as exc:  # noqa: BLE001 - this is an exploratory harness
        print(f"[fail] {label}: {type(exc).__name__}: {exc}")


probe("System.local()", lambda: System.local())
probe("driver_version", lambda: System.local().driver_version)
probe("device names", lambda: [d.name for d in System.local().devices])


def ao_sequence():
    with Task("librenidaq-ao") as task:
        task.ao_channels.add_ao_voltage_chan("Dev1/ao0", min_val=0.0, max_val=5.0)
        task.timing.cfg_samp_clk_timing(150.0, samps_per_chan=4)
        written = task.write([0.0, 1.25, 2.5, 3.75], auto_start=True)
        task.start()
        task.stop()
        return written


probe("AO write sequence", ao_sequence)


def ai_sequence():
    with Task("librenidaq-ai") as task:
        task.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
        task.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=8)
        data = task.read(number_of_samples_per_channel=8, timeout=1.0)
        return len(data)


probe("AI read sequence", ai_sequence)


def taskcontrol_start_stop():
    """Issue #29: task.control() must mirror StartTask/StopTask side effects.

    Offline this is observable through the shared validation surface: a
    start via TaskControl honours the trigger-source rule (-89120 for any
    terminal except /Dev1/PFI0, exactly like task.start()), and
    stop/abort/verify/commit/reserve/unreserve behave like their dedicated
    entry points. The USB wire side effects (CI stop frames, armed
    teardown) are covered by the hardware rounds; here the delegation
    itself is what gets exercised end to end through nidaqmx.
    """
    from nidaqmx.constants import TaskMode
    from nidaqmx.errors import DaqError
    codes: list[str] = []
    with Task("librenidaq-taskcontrol") as task:
        task.ai_channels.add_ai_voltage_chan("Dev1/ai0", min_val=-5.0, max_val=5.0)
        task.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=8)
        # Start via TaskControl, then stop and abort via TaskControl: all
        # three must succeed like task.start()/task.stop() would.
        task.control(TaskMode.TASK_START)
        codes.append("start-ok")
        task.control(TaskMode.TASK_STOP)
        codes.append("stop-ok")
        task.control(TaskMode.TASK_ABORT)
        codes.append("abort-ok")
        # The routing rule is shared with task.start(): a task with a
        # non-PFI0 source fails -89120 with no traffic, and
        # TaskControl(TASK_START) must match exactly. Fresh task per case:
        # the shim validates at start time and the shim does not implement
        # resetting an existing task's trigger type.
        for label, starter in (
            ("starttask", lambda t: t.start()),
            ("taskcontrol", lambda t: t.control(TaskMode.TASK_START)),
        ):
            with Task("librenidaq-taskcontrol-trig") as trig_task:
                trig_task.ai_channels.add_ai_voltage_chan(
                    "Dev1/ai0", min_val=-5.0, max_val=5.0)
                trig_task.timing.cfg_samp_clk_timing(1000.0, samps_per_chan=8)
                trig_task.triggers.start_trigger.cfg_dig_edge_start_trig(
                    "/Dev1/PFI7")
                try:
                    starter(trig_task)
                    codes.append(f"{label}=unexpected-success")
                except DaqError as exc:
                    codes.append(f"{label}={exc.error_code}")
        if "starttask=-89120" not in codes or "taskcontrol=-89120" not in codes:
            raise AssertionError(
                "TaskControl(TASK_START) must reject the same trigger "
                f"terminals as DAQmxStartTask (-89120), got {codes}")
    return ",".join(codes)


probe("TaskControl start/stop mirrors Start/Stop", taskcontrol_start_stop)

print(f"trace written to {LOG}")
