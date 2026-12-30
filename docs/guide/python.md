# Using with Python

NI's MIT-licensed [`nidaqmx-python`](https://github.com/ni/nidaqmx-python)
package is the most convenient client: it loads the DAQmx C library with
`ctypes` and presents a friendly object API. librenidaq exports the exact C
symbols it looks for, so the wrapper runs unmodified and no NI install is needed.

## Setup

```sh
pip install nidaqmx            # 1.7.0 is what librenidaq is verified against
make                           # in the librenidaq repo
```

Point `nidaqmx-python` at the built library by overriding
`ctypes.util.find_library` before creating a task:

```python
import ctypes.util

REAL = ctypes.util.find_library
ctypes.util.find_library = lambda n: (
    "/path/to/librenidaq/build/libnidaqmx.so" if n == "nidaqmx" else REAL(n)
)

import nidaqmx
from nidaqmx.constants import AcquisitionType

with nidaqmx.Task() as task:
    task.ao_channels.add_ao_voltage_chan("Dev1/ao0")
    task.write(2.5)            # sets ao0 to 2.5 V

with nidaqmx.Task() as task:
    task.ai_channels.add_ai_voltage_chan("Dev1/ai0")
    print(task.read())         # volts
```

The repository harnesses (`harness/round*.py`) all use this exact injection,
so they double as examples: `harness/round1_abi.py` (AO/AI basics) through
`harness/round9_abi.py` (ranges, triggers, AO surfaces).

## Environment variables

| Variable | Meaning |
|---|---|
| `LIBRENIDAQ_USB` | Set to `1` to route I/O through the real USB transport. Without it the library never touches hardware (hermetic shim mode). |
| `LIBRENIDAQ_LOG` | Call trace path (default `/tmp/librenidaq.log`). |
| `LIBRENIDAQ_AI_RAW` | `1` returns raw ADC codes instead of converted volts. |
| `LIBRENIDAQ_AI_SCALE` | Override the AI volts conversion slope. |
| `LIBRENIDAQ_RC` | Default return code for unimplemented calls. |

## What works from Python today

- Tasks: create/clear/start/stop, attribute get/set, error strings.
- **AO**: on-demand writes on `ao0`/`ao1`, volts→DAC-code conversion.
- **AI**: on-demand reads and finite timed acquisitions (1–2 channels),
  returning volts.
- **DIO**: port reads, line reads, digital outputs.
- **Counters**: `ctr0` edge counting (PFI0 source).
- Range/trigger validation surfaces matching NI behavior
  ([device guide](hardware.md)).

Everything else in the 268-symbol ABI is served by the shim (canned
successes or honest refusals). Details: [Supported API
surface](api-support.md).

## Errors

`nidaqmx-python` maps the DAQmx error codes to `DaqError` exceptions, and
librenidaq returns the same codes NI does for the surfaces it implements
(e.g. `-200077` for invalid range values, `-200082` for min ≥ max). Codes
librenidaq invented for its own conditions are negative 5000-range values
with plain-text messages (see
[Troubleshooting](troubleshooting.md#error-codes)).
