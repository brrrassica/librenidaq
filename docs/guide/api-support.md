# Supported API surface

librenidaq exports **268 DAQmx C symbols** (the full set `nidaqmx-python`
can call). They fall into three tiers:

| Tier | Meaning |
|---|---|
| **Real** | Drives the USB-6009 with grammar verified against captures of NI-DAQmx. |
| **State** | Served entirely host-side (task registry, attributes, read/write bookkeeping) — correct API behavior, no device traffic, matching NI. |
| **Canned / refused** | Recorded success (log-only) or an honest error, matching NI where NI refuses. |

## Real, live-verified

| Area | Calls | Notes |
|---|---|---|
| AO on-demand | `DAQmxCreateAOVoltageChan`, `DAQmxWriteAnalogF64` | 2 channels, NI-matching DAC codes |
| AI on-demand | `DAQmxCreateAIVoltageChan`, `DAQmxReadAnalogF64` | `ai0`, returns volts |
| AI timed, finite | `DAQmxCfgSampClkTiming` + read | 1–2 channel captured template |
| DIO read / write | `DAQmxCreateDIChan`/`DOChan`, reads, `DAQmxWriteDigital*` | port reads, direction switching |
| Digital start trigger | `DAQmxCfgDigEdgeStartTrig` | `/Dev1/PFI0` only, armed grammar |
| Counter input | `DAQmxCreateCICountEdgesChan`, `DAQmxReadCounterScalarU32` | `ctr0`, PFI0, falling/up only |

## Real, host-side surfaces (validated like NI, zero traffic)

- AI range envelope (`min`/`max` in create): `-200077` outside [-10, 10],
  `-200082` for min ≥ max.
- Analog start triggers: always `-200077` (the device has none).
- AO range: stored, enforced at first write (`AO_Max` ∈ [0, 5] else
  `-200077`); sample clock refused on AO-only tasks.
- Digital source validation (`/Dev1/PFI0`-only trigger source, counter
  refusals `-200430`).

## State/canned

Task lifecycle, attribute get/set across the attribute families, read/write
layout options (fill modes, `RelativeTo`, `OverWrite`, auto-start), error
string access, and the remaining bulk of the ABI. These behave correctly at
the API level without device traffic; each was placed by comparing
`nidaqmx-python` behavior through the shim and through NI.

The round-by-round tracker with the wire evidence for every "real" row:
[Parity tracker](../technical/parity.md).
