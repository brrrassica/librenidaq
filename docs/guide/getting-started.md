# Getting started

librenidaq is a drop-in replacement for `libnidaqmx.so` — the NI-DAQmx C
library — for one device: the **NI USB-6009** (USB ID `3923:717b`). You write
(or run) ordinary DAQmx code; the calls are served by a clean-room,
open-source stack with no NI software involved.

```
your program (C, or Python via nidaqmx-python)
        │  DAQmx C ABI (268 exported symbols)
        ▼
libnidaqmx.so  ── libusb-1.0 ──►  NI USB-6009
```

## Requirements

- Linux with **libusb-1.0** development files (`pkg-config libusb-1.0` must succeed).
- A C compiler and Python 3 (the stub generator is Python).
- Access to the device on the USB bus (see [Troubleshooting](troubleshooting.md#permission-denied)).

## Build

```sh
make
```

This produces `build/libnidaqmx.so` (268 exported DAQmx symbols; the analog
and digital I/O entry points are wired to the real device). Nothing is
installed system-wide.

## First program

With `ao0` at nothing connected, this writes 2.5 V:

```sh
LIBRENIDAQ_USB=1 ./your-program
```

```c
#include <nidaqmx.h>   /* the public NI header, or your own declarations */

TaskHandle task;
float64 value = 2.5;
int32 written;

DAQmxCreateTask("", &task);
DAQmxCreateAOVoltageChan(task, "Dev1/ao0", "", 0.0, 5.0,
                         DAQmx_Val_Volts, "");
DAQmxWriteAnalogF64(task, 1, TRUE, 10.0,
                    DAQmx_Val_GroupByChannel, &value, &written, NULL);
DAQmxStartTask(task);
DAQmxClearTask(task);
```

Compile and link:

```sh
cc my-program.c -I. -Lbuild -lnidaqmx -Wl,-rpath,$PWD/build -o my-program
```

The most important switch is the environment variable
**`LIBRENIDAQ_USB=1`**. Without it the library runs in *shim* mode: every
call is served with canned host-side behavior and the device is never
touched (useful for ABI experiments and tests). With it, analog I/O and
digital/counter entry points drive the real hardware. All environment
variables are listed in the [Python guide](python.md#environment-variables).

## From Python

If you use Python, you get the full `nidaqmx-python` experience without
writing C — see [Using with Python](python.md).

## Where to go next

- [Device guide](hardware.md) — what the USB-6009 can and cannot do here,
  wiring and quirks.
- [Supported API surface](api-support.md) — which calls are real, which are
  canned, which refuse.
- [Troubleshooting](troubleshooting.md) — device busy, permissions, error codes.
