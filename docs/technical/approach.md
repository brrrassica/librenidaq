# Reverse-engineering approach

## Why the C ABI

`libnidaqmx.so` *is* the NI-DAQmx C API on Linux. Higher-level consumers all funnel into it:

- C/C++ programs including `nidaqmx.h` and linking `-lnidaqmx`.
- `nidaqmx-python`, NI's MIT wrapper built with `ctypes`.
- Older `PyDAQmx`.
- LabVIEW, LabWindows/CVI, .NET, and MATLAB DAQ toolbox layers.

A compatible OSS library therefore has to export the C symbols. The Python wrapper gives us a
machine-readable map of the names and call shapes without inspecting NI binaries.

## Phase 0: ABI oracle (done)

`tools/gen_stub.py` turns `data/nidaqmx-symbols.txt` into `src/librenidaq_stub.c`. The
symbol list was extracted from `cdll.DAQmx*` / `windll.DAQmx*` references in `nidaqmx-python`
1.7.0 with:

```sh
make refresh-symbols
```

`harness/dump_abi.py` then exercises enumeration, AO, and AI paths. Observed call order:

```text
DAQmxSetRuntimeEnvironment
DAQmxGetSystemInfoAttribute ...          # driver version, device names
DAQmxCreateTask
DAQmxGetTaskAttribute                    # task name
DAQmxCreateAOVoltageChan
DAQmxInternalGetLastCreatedChan
DAQmxCfgSampClkTiming
DAQmxGetChanAttribute(0x187F)            # channel type
DAQmxWriteAnalogF64
DAQmxStartTask
DAQmxStopTask
DAQmxClearTask
```

AI adds `DAQmxGetReadAttribute(0x1823)` (channels to read) and
`DAQmxGetChanAttribute(0x695)` (AI measurement type) before `DAQmxReadAnalogF64`.

Useful IDs discovered from the Python source:

| ID | Meaning |
|---|---|
| `0x1272`, `0x1923`, `0x2f22` | driver major/minor/update |
| `0x193B` | system device names |
| `0x1276` | task name |
| `0x1273`, `0x230E` | task channel/device names |
| `0x187F` | channel type |
| `0x1823` | channels to read |
| `0x695` | AI measurement type |

## Phase 1: capture the wire protocol

Requires a machine or VM with the real NI-DAQmx runtime installed and the USB-6009 attached.

**Status: partially verified, then blocked on this host.** Real USB-6009 enumeration and an
`usbmon` pcapng capture were produced (`artifacts/usb6009-*/usb-6009.pcapng`, 62 packets, 0
dropped). NI-DAQmx Base 15.0.0 was installed, but it cannot load its `nipalk`/`nikal` kernel
driver on Omarchy kernel `7.2.15-4-omarchy`, so no NI-DAQmx-driven traffic (AO bulk-OUT, AI
bulk-IN, firmware download) or calibration extraction could be captured. See
[phase1-usb6009.md](phase1-usb6009.md).

```sh
sudo scripts/capture-usb.sh BUS DEV
```

Then exercise AO/AI from the normal `nidaqmx-python` API while capturing. Correlate host calls
with USB transfers by timestamp. The goal is to learn:

- control transfers used for enumeration/configuration;
- bulk OUT format for AO codes;
- bulk IN format for AI samples;
- firmware download transfers (NI refreshes C8051F320 firmware on connect);
- calibration data location and format.

## Phase 2: implement the transport

Implement the observed transfers with `libusb` behind the exported C symbols. Start with:

**Status: transport scaffold verified on hardware; NI wire protocol not yet implemented.**
`src/usb6009.c` provides real libusb transport (open/claim/descriptors/control/bulk/close) for
the USB-6009; `make usb-probe` builds `build/usb6009_probe`, which verifies enumeration, a
standard control transfer, and bulk-timeout behavior on the real device (run with `sudo`).
The Phase-0 logging shim is untouched. No NI wire opcodes are fabricated; wiring the 268
exported symbols to real transfers is gated on Phase-1 captures.

Building as `libnidaqmx_oss.so` first (then deciding on impersonating the exact SONAME) remains
the plan. The remaining exported-symbol goals are:

- `DAQmxGetSystemInfoAttribute` / device enumeration;
- task create/clear;
- AI/AO channel creation;
- timing config;
- `DAQmxWriteAnalogF64` and `DAQmxReadAnalogF64`;
- `DAQmxGetErrorString` and `DAQmxGetExtendedErrorInfo`.

Build as `libnidaqmx_oss.so` first and test with `LD_LIBRARY_PATH` or `librenidaq` injected
via the harness. Decide later whether to impersonate the exact SONAME.

## Phase 3: device firmware (optional)

The C8051F320 MCU is field-upgradable, but the DAC7512N AO chips are fixed-function. A custom
firmware path gives a clean protocol and avoids emulating decades of DAQmx state, at the cost of
bootloader/calibration/recovery work. See [programming.md](programming.md).

## Legal footing

Prefer clean-room work from public headers, documentation, and observed traffic over
disassembling NI's binary. Check the NI EULA before any RE of the distributed `.so`.
