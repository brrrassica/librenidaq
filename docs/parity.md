# Feature parity: librenidaq vs NI-DAQmx (scoped to the USB-6009)

Status legend:

- **real** — goes to the device through the clean-room transport (`LIBRENIDAQ_USB=1`)
- **state** — real task/state handling in the shim, no device traffic involved
- **canned** — logs the call and returns success (or `default_rc()`); no effect
- **absent** — falls through to `default_rc()` = -200077 (unsupported)

"hw" = does the NI USB-6009 itself support the feature. "evidence" = what wire
captures back the implementation (clean-room rule: nothing ships in the
transport without committed capture evidence; shim-side state tracking needs no
wire facts).

## Matrix

| Feature area | Representative NI-DAQmx API | hw | librenidaq | evidence | round |
|---|---|---|---|---|---|
| Task lifecycle | CreateTask / ClearTask / StartTask / StopTask / WaitUntilTaskDone | n/a | **state** (round 1: registry, unique handles, channel/timing state) | none needed | 1 |
| AO on-demand | CreateAOVoltageChan + WriteAnalogF64 | yes (2 ch, 12-bit) | **real** (ao0; per-channel routing in round 1) | ao.pcapng | done |
| AI on-demand | CreateAIVoltageChan + ReadAnalogF64 | yes (8 SE / 4 Diff) | **real** (ai0 only, volts fit loopback-verified) | ai.pcapng, loopback-sweep.txt | done |
| AI timed, finite | CfgSampClkTiming(FINITE) + ReadAnalogF64 | yes | **real** in transport, **not routed via ABI** -> round 1 (2-ch template only) | ai.pcapng (1 kHz/100 Hz/24 kHz) | 1 |
| Read/write layout | fill modes, RelativeTo, OverWrite, auto_start | yes | canned | none needed (shim semantics) | 2 |
| Attribute layer | Get/Set{Task,Chan,Read,Write,Timing}Attribute | n/a | handful canned | none needed | 2 |
| Device info | DAQmxGetDev*ProductType/Serial/AIChans/... | n/a | **state** (descriptor-backed facts) | descriptors (enumerate.pcapng, live-probe-output.txt) | 3 done |
| Error surface | GetErrorString / GetExtendedErrorInfo, NI-style codes | n/a | partial (-5001..-5004) | none needed | 2 |
| AI timed, 1-channel | CfgSampClkTiming(1 ch) | yes | absent | **no capture** -> needs VM | 4 |
| AI timed, continuous | CfgSampClkTiming(CONTINUOUS) + StopTask | yes | absent | **no capture** -> needs VM | 5 |
| DIO write | CreateDOChan + WriteDigitalLines | yes (12 lines) | absent | **no capture** -> needs VM | 6 |
| DIO read | CreateDIChan + ReadDigitalLines | yes | absent | **no capture** -> needs VM | 6 |
| Digital start trigger | CfgDigEdgeStartTrig | yes | absent | **no capture** -> needs VM | 7 |
| Counters | CreateCI*/CO*, Read/WriteCtr* | yes (2 x 32-bit) | absent | **no capture** -> needs VM | 8 |
| AO waveform (timed) | CfgSampClkTiming on AO task | yes (150 S/s max) | absent | **no capture** -> needs VM | 9 |
| Analog triggers | CfgAnlgEdge*/Window*StartTrig | yes (APFI0/1) | absent | **no capture** -> needs VM | 9 |
| AI ranges ±1 V, ±20 V etc. | min/max in CreateAIVoltageChan | yes | ignored (±5 V template only) | **no capture** -> needs VM | 9 |
| Multi-unit scales | CreateLinScale, Scale* APIs | n/a | absent | none needed (host math) | backlog |
| Specialized AI (RTD, TC, bridge...) | CreateAI{Rtd,Thrmcpl,...}Chan | no (needs external hardware) | canned name-recording | n/a | out of scope |
| TEDS, watchdogs, network devices, CDAQ sync, self-cal | DAQmxConfigureTEDS, ControlWatchdogTask, ... | no | canned/absent | n/a | out of scope |

## Rounds (one commit each)

- **Round 1 — task state machine + timed AI through the ABI.** ✅ **done**
  (commit `task-state`): unique task handles with a real state table (channels,
  timing config, started flag); `CfgSampClkTiming` stores rate/mode/samples;
  `ReadAnalogF64` on a finite 2-channel AI task runs the verified timed
  transport (de-interleaved, volts-converted); `StartTask`/`StopTask`/
  `WaitUntilTaskDone`/`TaskControl`/`ClearTask` real; `WriteAnalogF64` honors
  the task's AO physical channel and fill mode; scalar read/write real.
  Live evidence: `round1-abi.log` (timed 2ch x200 -> volts; 1ch honest -5005).
- **Round 2 — attribute layer + honest errors.** ✅ **done**:
  `Get/Set/ResetTimingAttribute` (samp clk rate/mode/timebase rate, backed by
  task state), `Get/Set/ResetReadAttribute` (RelativeTo, Overwrite, AutoStart),
  `Get/Set/ResetWriteAttribute` (RelativeTo), real channel count + per-channel
  type + comma-flattened channel names from task state. Live evidence:
  `round2-abi.log`.
- **Round 3 — device info.** ✅ **done**: `DAQmxGetDeviceAttribute` answers
  ProductType (`USB-6009`), SerialNum (`0x0302BEF2`, from the USB iSerial
  descriptor), IsSimulated (0 — real hardware), ProductCategory (USBDAQ), and
  AI/AO/DI/DO physical-channel lists (USB-6009 pin facts) from committed
  descriptor evidence (`live-probe-output.txt`, `enumerate.pcapng`). Live
  evidence: `round3-abi.log`.
- **Rounds 4-9 — need new wire captures** (VM boot + Phase-1 rig): 1-channel
  timed AI, continuous AI, DIO write/read, digital start trigger, counters,
  AO waveform / analog triggers / AI ranges.

## Current live-verified status

- AO on-demand: byte-identical DAC codes to NI's, both channels' fit within
  ~20 codes (per-channel cal parsing = backlog).
- AI on-demand ai0: loopback-verified volts fit, max deviation 6.4 mV.
- AI timed 2-ch finite: 1 kS/s x 200 samples verified live; divisor rule
  24 MHz/rate verified at 3 rates.
