# USB-6009 wire evidence — NI-DAQmx 26.8 on Windows 11 VM driving Dev1, captured on Linux host usbmon

Date: 2026-12-07. Clean-room evidence: captured with tshark on the Linux host's
`usbmon1` while a Windows 11 guest (NI-DAQmx 26.8, Python nidaqmx 1.7.0) drove the
USB-6009 (`3923:717b`, serial `0302BEF2`) through VMware USB passthrough.
No NI source/binaries involved in capture; captures are raw host-side usbmon pcaps.

## Files

| file | contents |
|---|---|
| `attach-descriptors.pcapng` | device attach: GET_DESCRIPTOR device/config exchanges to addr 7 (1.7.0) when VMware (re)enumerates it on the host bus |
| `enumerate.pcapng` + `enumerate.driver.log` | DAQmx metadata queries (product, channels, voltage ranges, cal properties) — **zero device traffic**: metadata comes from host caches |
| `reset.pcapng` + `reset.driver.log` | `DAQmxResetDevice` + task open: control descriptors + **bulk EP1 command/response protocol incl. EEPROM/cal-table readback sweep** |
| `ao.pcapng` + `ao.driver.log` | on-demand AO writes: 0.0/2.5/5.0/1.0/0.0 V on ao0, then [1.0, 4.0] V on ao0:1 |
| `ai.pcapng` + `ai.driver.log` + `ai.bulk-frames.txt` | on-demand AI reads + timed acquisitions: 1 kS/s ±10 V, 1 kS/s ±1 V, 100 S/s ±10 V, 24 kS/s ±10 V (2 ch, 2400 smp/ch) |
| `digtrig.pcapng` + `digtrig.driver.log` + `digtrig.frames.txt` | digital start trigger, phase 1: armed timed-AI attempt + single-line DO start task — the DO write-back evidence (start = port read, write read&mask 0x01, set dir 0x01, data write 0x00) |
| `digtrig2.pcapng` + `digtrig2.driver.log` + `digtrig2.frames.txt` | start-trigger validation + armed timed-AI grammar: 3 armed flows (validation n=10 budget 0x14, rising, falling budget 0xc8) — config chain, arm `0114 <edge>00`, `0115`, `0118`, budget `0012 0203`, Q1-Q3 (no `010a`), ~64 ms poll pairs `0113/0110 0203`, teardown `010b/010c/010c0203` then `010d` exactly ~2.0 s later; 7 rejected trigger terminals leave **zero traffic** |
| `digtrig3.pcapng` + `digtrig3.driver.log` + `digtrig3.frames.txt` | counter-output negative evidence: `add_co_pulse_chan_freq` on ctr0 refused -200430 host-side; the capture contains **zero bulk frames** (frames file intentionally empty) |
| `ci.pcapng` + `ci.driver.log` + `ci.frames.txt` | counter input grammar (round-8 capture): ctr0 edge count — create accepted only with edge=FALLING (+COUNT_UP; others -200077 host-side), start `010f 0220 0000 0000 0000` + `0109 0220 0000`, on-demand reads `010e 0220 0000` -> 16-B ACK (count word in the trailing 4 bytes), stop `010c 0220 0000`; explicit source terminals refused -200040 host-side (zero traffic); default source /Dev1/PFI0 |
| `ci-run.pcapng` + `ci-run.frames.txt` + `round8-abi.log` | round-8 live run of librenidaq through the full ABI under usbmon: all 6 wire exchanges byte-identical to `ci.pcapng` (arm+go, 3 reads with zero counts, single stop); the create matrix, source-setter and CO checks leave zero traffic, like the probes |
| `digtrig-run.pcapng` + `digtrig-run.frames.txt` + `round7-abi.log` | round-7 live run of librenidaq through the full ABI under usbmon: all 3 armed flows + the single-line DO flow byte-identical to the NI captures (poll-pair counts aside; teardown gap 2.001 s vs NI 2.003-2.008 s) |
| `SHA256SUMS` | hashes of all of the above |

Rounds 3-6 evidence files (`ai1ch.*`, `aicont.*`, `live-timed-lib.pcapng`,
`cont-run.pcapng`, `dio.*`, `dio-run.pcapng`, loopback/live probes,
`roundN-abi.log`) are described in `docs/parity.md` and hashed in
`SHA256SUMS`.

Device facts (DAQmx-reported): product_num 29051 (0x717B), serial 50511602
(0x0302BEF2, matches USB serial string), AI ranges ±1/1.25/2/2.5/4/5/10/20 V,
AO range 0–5 V, AI 8 ch / AO 2 ch / 1 counter.

## Protocol observations (from these captures only)

Frame header on bulk endpoints EP1 OUT (0x01) / EP1 IN (0x81), little-endian:
`u32 total_len, u16 payload_len, then command bytes` (first two 16-bit words
re-encode the same lengths, e.g. 16-byte OUT = `00010010 000c ...`).

- ACK (IN, 12 B): `0001000c 0008 01 00 00000002`
- AO write (OUT, 16 B): `00010010 000c 010e 0221 <u16 code> 0000`
  codes observed: 0 V→`fff7` (-9, offset-cal), 1 V→`0324` (804),
  2.5 V→`07e8` (2024), 5 V→`0fd9` (4057); ≈810 codes/V, 12-bit DAC + cal offset
  (both-channel write packs two codes: `0324 0000 0c99 0000` pattern in 20 B frame)
- AI on-demand: config OUT 16 B (`010f 0202 ...` / `010e 0202 ...`, includes
  range/gain select), result IN on EP2 (0x82), 2 B raw ADC code (e.g. `c784`)
- AI timed: config OUT 28 B with sample-interval word (0x2710 = 10000 → 1000 S/s
  at 10 MHz timebase), start (`0113 02`), stop (`0115 02`), stream IN on EP2
- Device open (after reset): OUT 20 B `00010014 0010 0114 02 04 ...<addr u32>`
  then IN 48 B `00010030 002c 0100 0000 0002 0022 <32 B data>` — memory read
  command sweeping addresses 0x0000→0x10000+ in 0x2000 steps; returns 32 B
  blocks containing float32-like cal data. This is the factory-calibration
  table being read from the device EEPROM. **No firmware download observed**
  (max OUT frame 28 B); USB-6009 firmware is flash-resident.
- Capabilities proven on wire: AO is OnDemand-only (SampClk rejected, -200077,
  "Possible Values: DAQmx_Val_OnDemand"); ±10 V default AO rejected (max 5 V);
  AI max rate 48 kS/s (50 kHz rejected); self_cal unsupported (-200445);
  cal_dev_temp unsupported (-200197).

## Calibration storage

- On-device: factory cal in EEPROM, read over the bulk protocol at task open
  (see reset.pcapng memory sweep). No firmware/image writes occurred.
- Host (Windows guest): no cal files under `C:\ProgramData\National Instruments`
  (only installer caches); device binding is registry-only:
  `HKLM\SYSTEM\CurrentControlSet\Enum\USB\VID_3923&PID_717B\0302BEF2` →
  service `niemrkw` (`niemrkw.sys` kernel driver, oem33.inf).

## Reproduction

Guest: `python C:\Users\sales\cap-tools\daqmx_driver.py <phase>` (driver in
`tools/win-guest/daqmx_driver.py`). Host: `tools/win-guest/run_capture.sh`
starts `tshark -i usbmon1 -a duration:N -w <phase>.pcapng` just before and
time-correlates via the `[HH:MM:SS.mmm]` driver markers (guest local time;
pcap in UTC).
