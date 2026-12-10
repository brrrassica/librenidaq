# Using from C

librenidaq builds as a normal shared library named `libnidaqmx.so`, so C and
C++ programs that already use the NI-DAQmx headers can link against it
directly.

## Linking

```sh
cc my-program.c -L/path/to/librenidaq/build -lnidaqmx \
   -Wl,-rpath,/path/to/librenidaq/build -o my-program
```

Use the public NI header (`nidaqmx.h`) you already have, or the declarations
in `harness/usb6009_probe.c`, which exercises the full transport without any
NI headers. Remember `LIBRENIDAQ_USB=1` at run time — see
[Getting started](getting-started.md#first-program).

## SONAME note

The library is intentionally built as `libnidaqmx.so` (no versioned SONAME
impersonation). If you have genuine NI-DAQmx installed on the same machine,
do not install librenidaq over it — point specific programs at it via
rpath/`LD_LIBRARY_PATH`, or use the separate name if you rebuild. The
harness-side `ctypes.util.find_library` injection avoids the issue entirely
for Python users ([Python guide](python.md)).

## Driving the transport directly

For experiments below the DAQmx layer, `src/usb6009.c` exposes the raw
transport (`nidaq_usb6009_open`, frame send/receive, AO/AI primitives) and
`make usb-probe` builds `build/usb6009_probe`, a standalone demo that opens
the device, writes an AO voltage and reads an AI sample. This is the layer
the [omariglol integration](../technical/integration-omariglol.md) builds
on.
