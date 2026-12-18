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
| AI timed, finite | CfgSampClkTiming(FINITE) + ReadAnalogF64 | yes | **real** (1/2-ch finite, NI poll-flow) | ai.pcapng, ai1ch.pcapng, live-timed-lib.pcapng | 4 done |
| Read/write layout | fill modes, RelativeTo, OverWrite, auto_start | yes | canned | none needed (shim semantics) | 2 |
| Attribute layer | Get/Set{Task,Chan,Read,Write,Timing}Attribute | n/a | handful canned | none needed | 2 |
| Device info | DAQmxGetDev*ProductType/Serial/AIChans/... | n/a | **state** (descriptor-backed facts) | descriptors (enumerate.pcapng, live-probe-output.txt) | 3 done |
| Error surface | GetErrorString / GetExtendedErrorInfo, NI-style codes | n/a | partial (-5001..-5004) | none needed | 2 |
| AI timed, 1-channel | CfgSampClkTiming(1 ch) | yes | **real** (ai0/ai1 selector to the wire) | ai1ch.pcapng, round4-abi.log | 4 done |
| AI timed, continuous | CfgSampClkTiming(CONTINUOUS) + StopTask | yes | **real** (800-B chunks, FIFO credit, captured teardown) | aicont.pcapng, cont-run.pcapng, round5-abi.log | 5 done |
| DIO write | CreateDOChan + WriteDigitalU32/Lines | yes (12 lines) | **real** (port writes + start preamble + -200846 refusal) | dio.pcapng, dio-run.pcapng, round6-abi.log | 6 done |
| DIO read | CreateDIChan + ReadDigitalU32/Lines | yes | **real** (port reads, host-side line masking, dir changes) | dio.pcapng, dio-run.pcapng, round6-abi.log | 6 done |
| Digital start trigger | CfgDigEdgeStartTrig | yes | **real** (armed timed-AI grammar, /Dev1/PFI0-only validation, 2 s armed teardown) | digtrig.pcapng, digtrig2.pcapng, digtrig-run.pcapng, round7-abi.log | 7 done |
| Counters (CI edge count) | CreateCICountEdgesChan + ReadCounter* | yes (2 x 32-bit) | **real** (ctr0 on-demand edge count; FALLING+COUNT_UP only, /Dev1/PFI0 source, CO refused -200430) | ci.pcapng, ci-run.pcapng, round8-abi.log | 8 done |
| AO waveform (timed) | CfgSampClkTiming on AO task | **no** (OnDemand only: SampTimingType refusal) | refused (-200077 at cfg; -5006 honest refusal for buffered writes) | ao.pcapng (timed attempt), aorange/aowrite.pcapng | 9 done |
| Analog triggers | CfgAnlgEdge*/Window*StartTrig | **no** (StartTrig_Type = DigEdge/None only) | refused (-200077 at cfg, zero traffic) | anltrig.pcapng, anltrig_probe.py | 9 done |
| AI ranges ±1 V, ±20 V etc. | min/max in CreateAIVoltageChan | device runs ±10 V only (config frame constant) | **real host-side surface** (in-envelope accepted; outside [-10, 10] -> -200077, min>=max -> -200082, zero traffic) | airange.pcapng, round9-run.pcapng, round9-abi.log | 9 done |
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
- **Round 4 — 1-channel timed AI.** ✅ **done**: 1/2-channel finite timed AI
  streams through the transport with NI's captured flow — EP2 read posted
  (async) before the Q1-Q4 block, ~64 ms status-poll loop
  (`01 13 02 03` / `01 10 02 03`, 10-byte status ACKs accepted), data lands
  as one burst mid-polling, captured postamble `010b/010c/010c0203/010d`.
  Root cause of every prior timed failure found and fixed in the same round:
  P2/P3 were declared 6/16 bytes but 10/22 were written and sent
  (truncated wire commands; probe-fixed capture), and 1-ch P1 was sent
  14 B where the capture says 10 B (`ai1ch.pcapng` frames 309/1238).
  Live evidence: `round4-abi.log` (ai0 at 3 rates, ai1 selector honored
  ~1.404 V, 2-ch regression, GroupByScanNumber via DAQmxReadAnalogF64
  fillMode=1, honest -5005 refusals for 3-ch and continuous).
  Flow evidence: `timed-step-success.pcapng` (standalone probe),
  `live-timed-lib.pcapng` (library through the full ABI path).
- **Round 5 — continuous AI.** ✅ **done**: the captured continuous grammar
  (aicont.pcapng) implemented end-to-end: config chain identical to finite
  except acquisition-mode word (P4 byte 7 = 02) and sample count (P6 = 0);
  arm budget 0x7fffffff; first FIFO credit `00 11 02 03` right after Q4,
  one per consumed 800-byte EP2 chunk
  (0x7fffffff - (i+1)*800, no ACK); status polls run during streaming;
  captured teardown 01 0b/01 0c/01 0c 02 03/01 0d. Shim: continuous branch
  in DAQmxReadAnalogF64 (lazy start, whole-chunk reads, StopTask/ClearTask/
  TaskControl run the teardown). Live evidence: `round5-abi.log`
  (3x1000 successive reads stable at ~+0.017 V, ai1 ~1.404 V selector
  honored, 2-ch regression, read() auto-start, 3-ch refused -5005),
  `cont-run.pcapng` (usbmon of the live run).
- **Round 6 — DIO port write/read.** ✅ **done**: the captured DIO grammar
  (dio.pcapng) implemented end-to-end: port read 01 0e 02 10 -> 10-B
  extended ACK (value at byte 8), port write 01 0f 02 10 ... 03 <V8> 00 00
  -> 6-B ACK, direction 01 12 02 10 ... <M8> ...; DO task start = read,
  write the read value back, set DO lines output; a write to a started
  task is preceded by a port read; DI task start switches its lines to
  input (ff -> f0) and sends nothing when direction would not change;
  line masking of read values is host-side. Shim: CreateDIChan/CreateDOChan
  (CHAN_FOR_ALL_LINES grouping), WriteDigitalU32/ScalarU32/Lines with the
  NI on-demand refusal (-200846), ReadDigitalU32/ScalarU32/Lines, plus a
  fix to channel range expansion (16-B name truncation). Live evidence:
  `round6-abi.log` (5/5: writes 0x0f/0x00/0xaa, DI line0:3 = 15 both before
  and after driving 0x00 — direction switching proven, DI line0 = True,
  stopped-task write refused -200846), `dio-run.pcapng` (usbmon of the
  live run; first 11 exchanges byte-identical to the NI capture).
- **Round 7 — digital edge start trigger (armed timed AI).** ✅ **done**:
  the captured armed grammar (digtrig2.pcapng) implemented end-to-end.
  StartTask on a triggered finite timed-AI task sends the captured config
  chain (P1..P6), the arm frame `0114 0200 0000 0000 <edge>00` (rising
  0000 / falling 0100 at byte 8), `0115`, `0118`, the read budget
  `0012 0203 ... <2*n*nch>` and Q1-Q3 — no `010a`; armed reads poll
  `0113/0110 0203` pairs every ~64 ms and time out with NI's -200284 (the
  trigger never fires: no PFI0 loopback wiring and ctr0 cannot drive it,
  digtrig3.pcapng, so the firing path is validated by grammar parity
  only); armed teardown runs `010b/010c/010c0203` then `010d` ~2.0 s later
  (armed-only gap; plain tasks tear down contiguously). cfg accepts any
  terminal with zero traffic; StartTask validates host-side: only
  /Dev1/PFI0 proceeds, all 7 other terminal forms rejected -89120 with
  zero traffic. Shim: DAQmxCfgDigEdgeStartTrig (src/edge stored),
  armed branches in DAQmxStartTask / DAQmxReadAnalogF64 / StopTask /
  ClearTask. Two more fixes found by the round-7 harness: the DO start
  write-back is the port read masked to the task's lines (`v & mask`;
  digtrig.pcapng frames 469-483 — single-line DO start = read 0xff ->
  write 0x01 -> dir 0x01 -> write 0x00), and DAQmxWriteDigitalLines had a
  phantom array-size slot that swallowed the *written pointer (nidaqmx
  passes 8 args; first data write must not re-read after its own
  preamble). Live evidence: `round7-abi.log` (6/6: cfg 8/8 host-side,
  PFI0-only start with 7 rejections at -89120, rising + falling read
  timeout -200284, single-line DO write w=1), `digtrig-run.pcapng`
  (usbmon of the live run; all 3 armed flows and the DO flow
  byte-identical to the NI captures, teardown gap 2.001 s vs NI
  2.003-2.008 s).
- **Round 8 — counter input (ctr0 edge counting).** ✅ **done**: the
  captured CI grammar (ci.pcapng) implemented end-to-end. Create accepts
  only edge=FALLING + COUNT_UP — every other combination is refused
  -200077 at create with zero traffic (probe matrix in ci.driver.log:
  "Possible Values: DAQmx_Val_Falling" / "DAQmx_Val_CountUp"); creation
  itself sends nothing. StartTask sends the 10-byte arm
  `01 0f 02 20 00 00 00 00 00 00` then the 6-byte go `01 09 02 20 00 00`;
  each scalar read is `01 0e 02 20 00 00` -> 16-B extended ACK carrying
  the 32-bit count at payload bytes [6..9] (only the zero count is
  evidence-captured — PFI0 floated; no loopback wiring exists, so nonzero
  counts are unverified, and buffered n>1 reads are refused -5005 as
  uncaptured); stop is the single 6-byte `01 0c 02 20 00 00` (no 01 0b,
  no delayed 01 0d) and clear-after-stop sends nothing. Source terminal
  is host-side state: default /Dev1/PFI0 answered through
  GetChanAttribute 0x18c7, every other terminal refused -200040 at the
  setter with zero traffic (PFI4 / timebase probes). Counter output is
  refused -200430 at create (digtrig3.pcapng: ctr0 is CI-only, zero bulk
  frames in that capture). Shim: DAQmxCreateCICountEdgesChan,
  DAQmxSetChanAttribute (0x18c7), GetChanAttribute CI additions
  (type 10131, usage 10125, 0x18c7 string), DAQmxReadCounterScalarU32/F64
  + DAQmxReadCounterF64Ex (nidaqmx's Task.read() dispatches the Ex form,
  n=1), CI branches in StartTask/StopTask/ClearTask,
  DAQmxCreateCOPulseChanFreq -> -200430. Live evidence: `round8-abi.log`
  (5/5: create matrix, default terminal, setter surface, three zero
  reads, CO refusal), `ci-run.pcapng` (usbmon of the live run; all 6
  wire exchanges byte-identical to the NI capture, error checks leave
  zero traffic).
- **Round 9 — AI ranges, analog triggers, AO range/timing surfaces.** ✅
  **done**: three VM capture rounds (airange / anltrig / aorange+aowrite)
  settled all three round-9 questions, and every answer turned out to be
  host-side surface with zero new wire commands:
  - **AI min/max never reaches the device.** The 22-byte channel-config
    frame is byte-identical for ±1/±2/±5/±10/±0.5 requests
    (`0110 0202 … 2710 ffffd8f0 …` — ±10 V in mV; the device runs its
    only range and NI reports true volts regardless, which the driver
    log confirms: a floating input reads 0.0097 V under ±1 and 0.0148 V
    under ±10). Create-time validation only: outside [-10, 10] refused
    -200077 (DAQmx_AI_Min/-Max envelope), min >= max refused -200082;
    both with zero traffic. Shim: `DAQmxCreateAIVoltageChan` range check.
  - **Analog start triggers do not exist on this device.** Every
    candidate source (Dev1/ai0, /Dev1/ai0, Dev1/ai1, /Dev1/APFI0,
    /Dev1/PFI0) fails -200077 at cfg with zero bulk traffic; the probe
    (`anltrig_probe.py`) documents the reason: `DAQmx_StartTrig_Type`
    Possible Values = `DAQmx_Val_DigEdge, DAQmx_Val_None`. AnlgEdge and
    AnlgWin both refused; hysteresis (0x1395) is unreachable. Shim:
    `DAQmxCfgAnlgEdgeStartTrig`/`DAQmxCfgAnlgWindowStartTrig` -> -200077.
    (The parity matrix previously guessed "hw: yes (APFI0/1)" from the
    spec sheet — the capture corrects it.)
  - **AO range is lazy.** Create accepts ANY min/max with zero traffic
    (aorange.pcapng holds zero device frames — the old "±10 refused
    -200077" note in phase_ao was a misattributed SampTimingType
    refusal); the first WRITE enforces the envelope: AO_Max outside
    [0, 5] fails -200077 on `DAQmx_AO_Max` (aowrite.pcapng). The
    in-range wire grammar is unchanged: 2.5 V -> `010e 0221 0000 07e8`,
    code 2024 = the round-2 empirical model (813.25·V − 9.25). Shim:
    create stores the range, scalar/buffered writes check it lazily.
  - **AO timed** stays a cfg-time refusal (`DAQmx_SampTimingType`
    allows only OnDemand; ao.pcapng) — shim now refuses at
    `DAQmxCfgSampClkTiming` on AO-only tasks (-200077) and keeps the
    -5006 honest refusal for buffered writes.
  Live evidence: `round9-abi.log` (12/12: range create matrix, ±20 /
  swapped refusals, range-independent loopback volts, 4 analog-trigger
  refusals, AO create/lazy-write/timing surfaces), `round9-run.pcapng`
  (usbmon of the live run: 32-frame AI flow byte-identical to
  airange.pcapng, AO write byte-identical to aowrite.pcapng, error
  checks leave zero traffic).
- **Round 10 — omariglol DAQ bridge, phase 1: AO on-demand in Rust.** ✅
  **done**: the first slice of the [omariglol integration]
  (integration-omariglol.md) shipped. omariglol-core gained a
  feature-gated `daq` module whose `usb6009.rs` is a Rust port of
  librenidaq's AO on-demand path (open + 300 ms settle, the
  `[u16 flags][u16 total][u16 len][payload]` frame codec, the
  `01 0e 02 21 …` AO write template, the 813.25·V − 9.25 code model,
  lazy [0, 5] envelope, NI-compatible error codes), exposed through the
  new `riglol daq list` / `riglol daq set` CLI commands.
  Gate: `tools/conformance.py` (new round-10 oracle) drives a fixed
  six-write sequence through the C shim while the Rust backend drives
  the same sequence via `riglol daq set`, both under usbmon —
  `round10-riglol.pcapng` vs `round10-conformance.pcapng`: all 6 OUT
  frames and 6 ACKs **byte-identical**. The mismatch caught during the
  gate was in the oracle itself (a single-channel task routes an ao1
  write to channel 0; one task per physical channel is the unambiguous
  form). AI/digital/counter ports and discovery/driver/scripting bindings
  remain for later rounds.
- **Round 11 — omariglol DAQ bridge, phase 1: AI on-demand ported to
  Rust.** ✅ **done**: the Rust backend gained the captured 16-command
  on-demand AI template (`ai_read_raw` / `ai_read_volts` /
  `ai_volts_from_code` in omariglol's `daq/usb6009.rs`, exposed as
  `riglol daq read`), including the ARM-frame subtlety: `00 14 02 03`
  gets no EP1 ACK — its response is the 2-byte ADC result itself on
  EP2 IN. Gate: `tools/conformance.py --ai 3` (new AI oracle mode:
  hold the loopback setpoint through the shim's AO path, take N
  on-demand readings through the shim's AI path) vs `riglol daq set
  ao0 2.5` + three `riglol daq read` — all 95 EP1 frames byte-identical
  (`round11-riglol.pcapng` vs `round11-conformance.pcapng`), EP2 codes
  within 28 counts (~18 mV loopback noise). The gate caught a real
  omariglol-side bug in the CLI, not the port: `daq read` called the
  raw read and then the volts read, issuing the whole template twice
  per invocation; fixed by splitting the volts conversion out as
  `ai_volts_from_code`. The counter port and discovery/driver/scripting
  bindings remain for later rounds.
- **Round 12 — omariglol DAQ bridge, phase 1: digital I/O port ported to
  Rust.** ✅ **done**: the Rust backend gained `dio_read_port`,
  `dio_write_port` and `dio_set_dir` (omariglol's `daq/usb6009.rs`,
  exposed as `riglol daq dio read|write|dir`), ported from librenidaq's
  captured DIO primitives. The read command's response is the extended
  10-byte ACK `01 00 00 00 00 02 00 03 <V8> 00` (value at byte 8; line
  masking stays host-side), unlike the standard 6-byte ACK of write and
  direction. Gate: a new DIO oracle mode (`tools/conformance.py --dio`)
  drives direction `ff` → write `0f` → read → write `a5` → read →
  direction `f0` through the shim (all lines output during reads, so
  read-back is deterministic) vs the same sequence via `riglol daq dio`;
  all 12 EP1 frames byte-identical (`round12-riglol.pcapng` vs
  `round12-conformance.pcapng`), including the extended read ACK value
  bytes. Discovery/driver/scripting bindings remain for later rounds.
- **Round 13 — omariglol DAQ bridge, phase 1: counter input ported to
  Rust.** ✅ **done**: the Rust backend gained `ci_start`, `ci_read_count`
  and `ci_stop` (omariglol's `daq/usb6009.rs`, exposed as `riglol daq
  count --reads N`), ported from librenidaq's round-8 counter captures.
  Start is the arm + go pair; each scalar read's extended ACK carries the
  32-bit count little-endian at bytes 6..9; stop is a single command.
  Gate: a new counter oracle mode (`tools/conformance.py --counter N`)
  starts ctr0, takes N reads and stops through the shim vs the same
  sequence via `riglol daq count`; all 12 EP1 frames byte-identical
  (`round13-riglol.pcapng` vs `round13-conformance.pcapng`), the count
  ACKs included. PFI0 is unwired, so nonzero counts are not gated (the
  counts read 0 on both sides); the wiring-dependent count path stays in
  the backlog. Discovery/driver/scripting bindings remain for later
  rounds.

## Issue-driven fixes (offline-verifiable)

- **TaskControl mirrors Start/Stop (issue #29).** `DAQmxTaskControl`
  delegates TASK_START / TASK_STOP / TASK_ABORT to the same shared
  `task_start`/`task_stop` bodies as `DAQmxStartTask`/`DAQmxStopTask`:
  trigger-source validation (-89120, zero traffic), armed-AI
  configuration/arm, DO/DI preambles, CI start and stop (`ci_started`
  reset included), armed teardown and continuous stop all apply
  regardless of which entry point drove the transition. Offline the
  shared validation surface is exercised by `harness/dump_abi.py`
  (`TaskControl start/stop mirrors Start/Stop` probe, which fails
  against the pre-fix shim); the wire parity of the arm/teardown frames
  through `task.control()` is hardware-gated like rounds 7/8.
- **Continuous reads keep chunk tails (issue #27).** `DAQmxReadAnalogF64`
  continuous branch requests exactly `want*n_chan` codes, and
  `nidaq_usb6009_ai_cont_read` serves retained codes first and keeps the
  unasked-for tail of each 800-byte chunk in a per-device holding buffer
  (cleared at session start/stop), so reads of counts that are not
  multiples of the 400-code chunk size no longer consume-and-drop stream
  data. The wire grammar is unchanged (whole-chunk consumption, one
  credit per consumed chunk); the non-chunk-multiple read path is
  hardware-gated for verification like round 5.

## Current live-verified status

- AO on-demand: byte-identical DAC codes to NI's, both channels' fit within
  ~20 codes (per-channel cal parsing = backlog).
- AI on-demand ai0: loopback-verified volts fit, max deviation 6.4 mV.
- AI timed 2-ch finite: 1 kS/s x 200 samples verified live; divisor rule
  24 MHz/rate verified at 3 rates.
- AI timed 1-ch finite (ai0/ai1): round 4 — NI poll-flow transport, 9 live
  acquisitions clean (`round4-abi.log`).
- AI timed continuous: round 5 — 800-B chunk streaming with FIFO credits,
  persistent sessions, captured teardown (`round5-abi.log`).
- DIO port write/read: round 6 — byte-identical wire flow to the NI capture
  (start preamble read/write-back/direction, pre-read before subsequent
  writes, DI direction switch, host-side line masking); no loopback, so
  checks cover direction switching + floating-high inputs (`round6-abi.log`).
- Digital start trigger: round 7 — armed timed-AI grammar byte-identical to
  digtrig2.pcapng (config chain, arm + edge word, budget, poll pairs, 2.0 s
  armed teardown gap, no `010a`); /Dev1/PFI0-only start validation with zero
  traffic on rejection; single-line DO start flow byte-identical to
  digtrig.pcapng (`round7-abi.log`, `digtrig-run.pcapng`).
- Counter input (ctr0 edge count): round 8 — the full 6-exchange flow
  (arm + go, three zero reads, single-frame stop) byte-identical to
  ci.pcapng; FALLING+COUNT_UP-only create, /Dev1/PFI0-only source and
  CO refusal -200430 reproduce the probe surface with zero traffic
  (`round8-abi.log`, `ci-run.pcapng`).
- AI ranges / analog triggers / AO surfaces: round 9 — AI min/max is
  host-side only (device config frame constant ±10 V; NI reports true
  volts under every range); analog start triggers don't exist
  (StartTrig_Type = DigEdge/None only, cfg-time -200077, zero traffic);
  AO range enforced lazily at the first write (AO_Max ∈ [0, 5]),
  AO timed refused at cfg (OnDemand only). Live 12/12 with the 32-frame
  AI flow and the AO write byte-identical to NI (`round9-abi.log`,
  `round9-run.pcapng`).
