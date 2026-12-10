# Device guide (USB-6009)

Everything in this page is measured behavior of **this library on this
device** — verified against captures of real NI-DAQmx driving the same
hardware, and re-verified live through the full ABI. Where NI's spec sheet
says one thing and the captures say another, this page reports the captures.

## The device

NI USB-6009: 8 single-ended / 4 differential AI inputs, 2 analog outputs
(12-bit), 12 digital lines on one port, and one 32-bit counter. USB ID
`3923:717b`. No analog start trigger hardware (despite what some spec
summaries claim — see below).

## Analog input

- **On-demand reads** on `ai0` (RSE): verified, returning volts. The
  conversion is librenidaq's own loopback-measured linear fit, good to
  ~6 mV on `ai0`; other channels are unverified.
- **Timed, finite acquisitions** at 1–2 channels: verified (the captured
  NI template covers up to 2 channels). Sample clock up to 48 kS/s
  device rating; the implemented grammar was verified at 1 kS/s.
- **Ranges (`min`/`max` at channel create)**: the device runs its only
  range regardless. Any value pair inside the ±10 V envelope is accepted;
  outside it NI refuses with `-200077` and `min ≥ max` with `-200082`.
  **Neither reaches the device** — the USB config frame is byte-identical
  for ±0.5 through ±10, and reported volts are always true values. This
  is a host-side validation surface.

## Analog output

- **On-demand writes** on `ao0`/`ao1`, verified against NI byte-for-byte
  (e.g. 2.5 V → DAC code `07e8` on ao0).
- **Ranges**: create accepts *any* min/max (zero traffic). The envelope
  **[0, 5] on AO_Max** is enforced lazily at the *first write* — an
  out-of-range write fails with `-200077` on `DAQmx_AO_Max`, matching NI.
- **Timed AO is not possible** on this device via DAQmx: the sample clock
  is refused at configure time (`-200077`, `DAQmx_SampTimingType` allows
  only on-demand).
- After opening, the transport settles 300 ms because the first write
  issued immediately after interface claim is otherwise swallowed by the
  device (NI's driver masks the same quirk with a multi-second calibration
  sweep at open).

## Digital

- **Port reads and line reads** on `port0` (12 lines), with line-direction
  switching.
- **Digital outputs**, including a start flow byte-identical to NI's
  captured grammar.
- **Digital start trigger** (`DAQmxCfgDigEdgeStartTrig`) for timed
  acquisitions: implemented with NI's armed grammar, source must be
  `/Dev1/PFI0`.

## Counters

`ctr0` counts edges on `/Dev1/PFI0`, falling edge + count-up only — the
device refuses rising/count-down and counter-output (`-200430`). Reads
return the 32-bit count.

## Triggers

- Digital edge start trigger: yes (above).
- **Analog edge / window start triggers: do not exist** on the USB-6009.
  `DAQmx_StartTrig_Type` offers only digital-edge and none; both analog
  forms are refused at configure time with `-200077` and zero bus traffic.
  (NI spec sheets mentioning APFI0/APFI1 trigger inputs describe other
  devices.)

## Wiring for loopback experiments

The live verification wiring is simple: a jumper from **ao0 to ai0** lets
you write a voltage and read it back — that is how the AI volts fit and the
AO code model were validated. PFI0 loopback (digital-out → PFI0) enables
the nonzero-count and trigger-fire paths that are still pending
([parity tracker](../technical/parity.md)).

## What is *not* supported here

- Continuous acquisition, analog triggers, timed AO (device or capture
  limits — see above).
- All other DAQmx features outside the captured grammar: dynamic device
  enumeration beyond the single 6009, TEDS, specialized AI channels
  (RTD/thermocouple), scales, and the rest of the 268-symbol surface,
  which is served canned.
- NI error *text* beyond librenidaq's own messages; extended error info is
  librenidaq's.

The [parity tracker](../technical/parity.md) is the authoritative,
round-by-round status of every feature area.
