#!/usr/bin/env python3
"""Phase 1 evidence driver: exercises NI-DAQmx over the USB-6009 in marked phases.

Run inside the Windows guest (Python + nidaqmx package, NI-DAQmx installed).
Each phase prints timestamped BEGIN/END markers; the accompanying tshark capture
is time-correlated with these markers to attribute wire traffic to API calls.

Phases:
  enumerate  - device discovery + metadata queries (incl. calibration info)
  reset      - DAQmxResetDevice (reveals any init/firmware handshake)
  ao         - bulk-OUT analog output: on-demand writes of known values, then
               a timed (internal sample clock) write burst
  ai         - bulk-IN analog input: on-demand reads, then timed acquisitions at
               several rates and voltage ranges
  all        - enumerate, reset, ao, ai with gaps for capture slicing

Usage: python daqmx_driver.py <phase>
"""
import sys
import time

import nidaqmx
import nidaqmx.system

DEV = "Dev1"


def ts():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t * 1000) % 1000:03d}"


def log(msg):
    print(f"[{ts()}] {msg}", flush=True)


def safe(desc, fn):
    try:
        val = fn()
        log(f"OK   {desc} = {val!r}")
        return val
    except Exception as e:  # noqa: BLE001 - log every failure honestly
        log(f"ERR  {desc}: {type(e).__name__}: {e}")
        return None


def phase_enumerate():
    log("PHASE enumerate BEGIN")
    sysd = nidaqmx.system.System.local()
    log(f"system.devices={[d.name for d in sysd.devices]}")
    d = sysd.devices[DEV] if any(x.name == DEV for x in sysd.devices) else None
    if d is None:
        log(f"NO DEVICE {DEV} - enumeration only")
        log("PHASE enumerate END")
        return
    # Metadata that may touch the device / reflect EEPROM contents.
    safe("product_type", lambda: d.product_type)
    safe("product_num", lambda: d.product_num)
    safe("serial_num", lambda: d.dev_serial_num)
    safe("ai_chans", lambda: list(d.ai_physical_chans))
    safe("ao_chans", lambda: list(d.ao_physical_chans))
    safe("ai_min_rng", lambda: d.ai_voltage_rngs)
    safe("ao_min_rng", lambda: d.ao_voltage_rngs)
    safe("cal_acc_gain", lambda: d.cal_acc_gain)
    safe("cal_acc_offset", lambda: d.cal_acc_offset)
    safe("cal_exp_date", lambda: d.cal_exp_date)
    safe("cal_last_date", lambda: d.cal_last_date)
    safe("cal_last_temp", lambda: d.cal_last_temp)
    safe("cal_dev_temp", lambda: d.cal_dev_temp)
    safe("usb_pid", lambda: getattr(d, "usb_pid", None))
    log("PHASE enumerate END")


def phase_reset():
    log("PHASE reset BEGIN")
    d = nidaqmx.system.device.Device(DEV)
    safe("reset_device", lambda: d.reset_device())
    safe("self_test", lambda: d.self_test())
    safe("self_cal", lambda: d.self_cal())
    safe("prop product_type", lambda: d.product_type)
    safe("prop product_num", lambda: d.product_num)
    safe("prop serial_num", lambda: d.dev_serial_num)
    safe("prop device_is_locked", lambda: d.device_is_locked)
    safe("prop cal_last_date", lambda: d.cal_last_date)
    safe("prop cal_exp_date", lambda: d.cal_exp_date)
    safe("prop cal_dev_temp", lambda: d.cal_dev_temp)
    # Re-open after reset: reveals post-reset handshake.
    time.sleep(2)
    with nidaqmx.Task() as t:
        safe("post-reset task.close", lambda: t.close())
    log("PHASE reset END")


def phase_ao():
    log("PHASE ao BEGIN")
    # 1) On-demand DC writes of known values (clean per-write command frames).
    #    NOTE: USB-6009 AO range is 0..5 V (confirmed on-wire evidence 2026-12-07:
    #    ±10 V default rejected with -200077), and AO supports OnDemand only
    #    (no sample clock) - also confirmed via -200077.
    with nidaqmx.Task() as t:
        safe("add_ao ao0", lambda: t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=0.0, max_val=5.0))
        for v in (0.0, 2.5, 5.0, 1.0, 0.0):
            safe(f"write_ondemand {v}", lambda v=v: t.write(v))
            time.sleep(0.2)
    # 2) Both channels.
    with nidaqmx.Task() as t:
        safe("add_ao ao0:1", lambda: t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0:1", min_val=0.0, max_val=5.0))
        safe("write_ondemand both [1.0,4.0]", lambda: t.write([1.0, 4.0]))
        time.sleep(0.2)
    # 3) Timed AO attempt: EXPECTED to fail (OnDemand only) - kept as honest
    #    negative evidence of the no-sample-clock capability.
    try:
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0", min_val=0.0, max_val=5.0)
            t.timing.cfg_samp_clk_timing(1000.0, sample_mode=nidaqmx.constants.AcquisitionType.FINITE, samps_per_chan=100)
            safe("ao timed write 100 samples", lambda: t.write([0.0] * 100, auto_start=True))
            time.sleep(0.5)
            t.wait_until_done()
    except Exception as e:  # noqa: BLE001
        log(f"ERR  ao timed (expected: AO is OnDemand-only): {type(e).__name__}: {e}")
    log("PHASE ao END")


def phase_ai():
    log("PHASE ai BEGIN")
    # 1) On-demand single reads.
    with nidaqmx.Task() as t:
        safe("add_ai ai0", lambda: t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0", terminal_config=nidaqmx.constants.TerminalConfiguration.RSE, min_val=-10, max_val=10))
        for _ in range(5):
            safe("read_ondemand ai0", lambda: t.read())
            time.sleep(0.2)
    # 2) Timed acquisition, several rates and ranges (range programming on wire).
    #    NOTE: 48 kS/s is the device max aggregate rate (50 kHz rejected with
    #    -200077 max 48.0e3 - confirmed on-wire evidence 2026-12-07).
    for rate, rng, n in ((1000.0, 10.0, 1000), (1000.0, 1.0, 1000), (100.0, 10.0, 200), (24000.0, 10.0, 2400)):
        try:
            with nidaqmx.Task() as t:
                t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0:1", terminal_config=nidaqmx.constants.TerminalConfiguration.RSE, min_val=-rng, max_val=rng)
                t.timing.cfg_samp_clk_timing(rate, sample_mode=nidaqmx.constants.AcquisitionType.FINITE, samps_per_chan=n)
                data = safe(f"ai timed read rate={rate} rng={rng} n={n}", lambda: t.read(number_of_samples_per_channel=n))
                if data:
                    flat = [v for ch in data for v in ch]
                    log(f"ai data n={len(flat)} min={min(flat):.5f} max={max(flat):.5f} first5={flat[:5]}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  ai timed rate={rate}: {type(e).__name__}: {e}")
    log("PHASE ai END")


def phase_ai1ch():
    """1-channel timed AI: diff against the 2-channel ai.pcapng isolates the
    channel-count/config words (parity round 4)."""
    log("PHASE ai1ch BEGIN")
    for rate, n in ((1000.0, 1000), (10000.0, 5000), (100.0, 200)):
        try:
            with nidaqmx.Task() as t:
                t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0", terminal_config=nidaqmx.constants.TerminalConfiguration.RSE, min_val=-10, max_val=10)
                t.timing.cfg_samp_clk_timing(rate, sample_mode=nidaqmx.constants.AcquisitionType.FINITE, samps_per_chan=n)
                data = safe(f"ai 1ch timed read rate={rate} n={n}", lambda: t.read(number_of_samples_per_channel=n))
                if data:
                    log(f"ai 1ch data n={len(data)} first5={data[:5]}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  ai 1ch timed rate={rate}: {type(e).__name__}: {e}")
    # Also ai1-only (is channel index programmed on the wire?)
    try:
        with nidaqmx.Task() as t:
            t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai1", terminal_config=nidaqmx.constants.TerminalConfiguration.RSE, min_val=-10, max_val=10)
            t.timing.cfg_samp_clk_timing(1000.0, sample_mode=nidaqmx.constants.AcquisitionType.FINITE, samps_per_chan=500)
            data = safe("ai 1ch timed read ai1 n=500", lambda: t.read(number_of_samples_per_channel=500))
            if data:
                log(f"ai1 data n={len(data)} first5={data[:5]}")
    except Exception as e:  # noqa: BLE001
        log(f"ERR  ai1 timed: {type(e).__name__}: {e}")
    log("PHASE ai1ch END")


def phase_aicont():
    """Continuous AI: cfg CONTINUOUS, chunked reads, stop (parity round 5)."""
    log("PHASE aicont BEGIN")
    try:
        with nidaqmx.Task() as t:
            t.ai_channels.add_ai_voltage_chan(f"{DEV}/ai0:1", terminal_config=nidaqmx.constants.TerminalConfiguration.RSE, min_val=-10, max_val=10)
            t.timing.cfg_samp_clk_timing(1000.0, sample_mode=nidaqmx.constants.AcquisitionType.CONTINUOUS, samps_per_chan=1000)
            safe("start continuous", lambda: t.start())
            for i in range(5):
                data = safe(f"cont read chunk {i}", lambda: t.read(number_of_samples_per_channel=200, timeout=2.0))
                if data:
                    flat = [v for ch in data for v in ch]
                    log(f"cont chunk {i}: n={len(flat)} first3={flat[:3]}")
                time.sleep(0.1)
            safe("stop continuous", lambda: t.stop())
    except Exception as e:  # noqa: BLE001
        log(f"ERR  aicont: {type(e).__name__}: {e}")
    time.sleep(0.5)
    log("PHASE aicont END")


def phase_dio():
    """DIO write + read wire traffic (parity round 6)."""
    log("PHASE dio BEGIN")
    # 1) Line writes: set port0/line0..3 high then low.
    with nidaqmx.Task() as t:
        safe("add_do port0/line0:3", lambda: t.do_channels.add_do_chan(f"{DEV}/port0/line0:3"))
        for pat in ([True, True, True, True], [False, False, False, False], [True, False, True, False]):
            safe(f"write_do {pat}", lambda pat=pat: t.write(pat))
            time.sleep(0.2)
    # 2) Port write.
    with nidaqmx.Task() as t:
        safe("add_do port0", lambda: t.do_channels.add_do_chan(f"{DEV}/port0"))
        for v in (0x0F, 0x00, 0xAA):
            safe(f"write_do port0 {v:#x}", lambda v=v: t.write(v))
            time.sleep(0.2)
    # 3) DI read (software-timed, single sample).
    with nidaqmx.Task() as t:
        safe("add_di port0/line0:3", lambda: t.di_channels.add_di_chan(f"{DEV}/port0/line0:3"))
        safe("read_di", lambda: t.read())
        time.sleep(0.2)
    # 4) On-demand DI single line read.
    with nidaqmx.Task() as t:
        safe("add_di port0/line0", lambda: t.di_channels.add_di_chan(f"{DEV}/port0/line0"))
        safe("read_di line0", lambda: t.read())
    log("PHASE dio END")


def phase_digtrig():
    """Digital edge start trigger on timed AI (parity round 7).

    Probes which terminals DAQmx accepts as start-trigger sources, then arms
    a finite acquisition: rising-edge and falling-edge variants (no signal ->
    read timeout, expected).  If any accepted source is a DIO port line, a DO
    task fires the trigger so the post-trigger acquisition is captured too.
    """
    log("PHASE digtrig BEGIN")
    import nidaqmx.constants as C

    def arm_ai(t, term, edge, n=100):
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
            min_val=-10, max_val=10)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=C.AcquisitionType.FINITE, samps_per_chan=n)
        t.triggers.start_trigger.cfg_dig_edge_start_trig(term, trigger_edge=edge)

    # 0) Metadata: which trigger terminals does the device expose?
    dev = nidaqmx.system.device.Device(DEV)
    for prop in ("pfi_physical_chans", "digital_trig_support",
                 "ai_trig_usage", "di_trig_usage"):
        safe(f"prop {prop}", lambda prop=prop: getattr(dev, prop, "<absent>"))

    # 1) Probe trigger-source terminals (cfg + immediate clear, no arm).
    cands = [f"{DEV}/PFI0", f"{DEV}/PFI1", f"{DEV}/port0/line0",
             f"{DEV}/port0/line4", f"{DEV}/port1/line0"]
    accepted = []
    for c in cands:
        try:
            with nidaqmx.Task() as t:
                arm_ai(t, c, C.Edge.RISING, n=10)
            accepted.append(c)
            log(f"OK   trig source accepted: {c}")
        except Exception as e:  # noqa: BLE001
            log(f"ERR  trig source {c}: {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)}")
    if not accepted:
        log("NO accepted trigger source")
        log("PHASE digtrig END")
        return
    src = accepted[0]

    # 2) Finite armed on rising edge; nothing drives the line -> read times out.
    try:
        with nidaqmx.Task() as t:
            arm_ai(t, src, C.Edge.RISING)
            safe("trig term", lambda: t.triggers.start_trigger.term)
            try:
                data = t.read(number_of_samples_per_channel=100, timeout=2.0)
                log(f"UNEXPECTED data without trigger: n={len(data)}")
            except Exception as e:  # noqa: BLE001
                log(f"read timeout rising (expected): {type(e).__name__}: "
                    f"code={getattr(e, 'error_code', None)}")
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  digtrig rising arm: {type(e).__name__}: {e}")

    # 3) Falling edge variant (is the edge encoded on the wire?).
    try:
        with nidaqmx.Task() as t:
            arm_ai(t, src, C.Edge.FALLING)
            try:
                t.read(number_of_samples_per_channel=100, timeout=2.0)
                log("UNEXPECTED data without trigger (falling)")
            except Exception as e:  # noqa: BLE001
                log(f"read timeout falling (expected): {type(e).__name__}: "
                    f"code={getattr(e, 'error_code', None)}")
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  digtrig falling arm: {type(e).__name__}: {e}")

    # 4) Fire the trigger from a DO task on an accepted DIO terminal.
    fire_ch = next((c for c in accepted if "/port" in c), None)
    if fire_ch is None:
        log("no DIO terminal accepted as trigger source - skip fire test")
    else:
        try:
            with nidaqmx.Task() as dot:
                dot.do_channels.add_do_chan(fire_ch)
                safe(f"drive {fire_ch} low", lambda: dot.write(False))
                time.sleep(0.3)
                with nidaqmx.Task() as t:
                    arm_ai(t, src, C.Edge.RISING)
                    t.start()
                    log(f"armed on {src} rising; firing via {fire_ch} 0->1")
                    time.sleep(0.3)
                    safe(f"drive {fire_ch} high", lambda: dot.write(True))
                    data = safe("post-trigger read",
                                lambda: t.read(number_of_samples_per_channel=100,
                                               timeout=3.0))
                    if data:
                        log(f"post-trigger data n={len(data)} first5={data[:5]}")
                    time.sleep(0.2)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  digtrig fire: {type(e).__name__}: {e}")
    log("PHASE digtrig END")


def phase_digtrig2():
    """Start-time trigger-source validation + armed grammar (parity round 7).

    digtrig.pcapng showed cfg accepts any terminal but StartTask raises -89120
    ("source terminal could not be found") for Dev1/PFI0 before any config
    reaches the device.  Trigger sources are terminals (leading slash), so
    probe both forms at START time, then arm on the first valid source:
    rising/falling read-timeout, and fire via a DO task on a valid port line
    (also captures single-line DO start: write-back masked to task lines).
    """
    log("PHASE digtrig2 BEGIN")
    import nidaqmx.constants as C

    def arm_ai(t, term, edge, n=100):
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
            min_val=-10, max_val=10)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=C.AcquisitionType.FINITE, samps_per_chan=n)
        t.triggers.start_trigger.cfg_dig_edge_start_trig(term, trigger_edge=edge)

    # 1) Start-time validation of candidate terminals.
    cands = [f"/{DEV}/PFI0", f"/{DEV}/PFI1", f"{DEV}/PFI0",
             f"/{DEV}/port0/line0", f"{DEV}/port0/line0",
             f"/{DEV}/port0/line4", f"/{DEV}/port1/line0",
             f"/{DEV}/Ctr0InternalOutput"]
    startok = []
    for c in cands:
        try:
            with nidaqmx.Task() as t:
                arm_ai(t, c, C.Edge.RISING, n=10)
                t.start()
                t.stop()
            startok.append(c)
            log(f"OK   start accepted: {c}")
        except Exception as e:  # noqa: BLE001
            log(f"ERR  start {c}: {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)}")
    if not startok:
        log("NO start-valid trigger source")
        log("PHASE digtrig2 END")
        return
    src = startok[0]

    # 2) Armed on first valid source; nothing drives it -> read timeout.
    for edge, name in ((C.Edge.RISING, "rising"), (C.Edge.FALLING, "falling")):
        try:
            with nidaqmx.Task() as t:
                arm_ai(t, src, edge)
                try:
                    data = t.read(number_of_samples_per_channel=100, timeout=2.0)
                    log(f"UNEXPECTED data without trigger ({name}): n={len(data)}")
                except Exception as e:  # noqa: BLE001
                    log(f"read timeout {name} (expected): {type(e).__name__}: "
                        f"code={getattr(e, 'error_code', None)}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  digtrig2 {name} arm: {type(e).__name__}: {e}")

    # 3) Fire the trigger from DO tasks on valid port lines (write-back
    #    masking evidence: single-line task write-back = read & line mask).
    fire_chs = [c for c in startok if "/port" in c][:2]
    for fire_ch in fire_chs:
        try:
            with nidaqmx.Task() as dot:
                dot.do_channels.add_do_chan(fire_ch)
                safe(f"drive {fire_ch} low", lambda fc=fire_ch: dot.write(False))
                time.sleep(0.3)
                with nidaqmx.Task() as t:
                    arm_ai(t, src, C.Edge.RISING)
                    t.start()
                    log(f"armed on {src} rising; firing via {fire_ch} 0->1")
                    time.sleep(0.3)
                    safe(f"drive {fire_ch} high", lambda fc=fire_ch: dot.write(True))
                    data = safe("post-trigger read",
                                lambda: t.read(number_of_samples_per_channel=100,
                                               timeout=3.0))
                    if data:
                        log(f"post-trigger data n={len(data)} first5={data[:5]}")
                    time.sleep(0.2)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  digtrig2 fire {fire_ch}: {type(e).__name__}: {e}")
    log("PHASE digtrig2 END")


def phase_digtrig3():
    """Fire the /Dev1/PFI0 start trigger using the counter pulse output.

    digtrig2.pcapng proved /Dev1/PFI0 is the only start-valid trigger source
    (armed + read timeout -200284).  No loopback wiring exists, so fire PFI0
    electrically from ctr0: a CO pulse task's output terminal may route to
    PFI0.  Also captures counter-output task grammar for parity round 8.
    """
    log("PHASE digtrig3 BEGIN")
    import nidaqmx.constants as C

    def arm_ai(t, term, edge, n=100):
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
            min_val=-10, max_val=10)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=C.AcquisitionType.FINITE, samps_per_chan=n)
        t.triggers.start_trigger.cfg_dig_edge_start_trig(term, trigger_edge=edge)

    try:
        with nidaqmx.Task() as cot:
            cot.co_channels.add_co_pulse_chan_freq(
                f"{DEV}/ctr0", freq=5.0, duty_cycle=0.5)
            with nidaqmx.Task() as t:
                arm_ai(t, f"/{DEV}/PFI0", C.Edge.RISING)
                t.start()
                log("AI armed on /Dev1/PFI0 rising; starting CO pulse train 5 Hz")
                cot.start()
                try:
                    data = t.read(number_of_samples_per_channel=100, timeout=3.0)
                    log(f"post-trigger data n={len(data)} first5={data[:5]}")
                except Exception as e:  # noqa: BLE001
                    log(f"read after CO start: {type(e).__name__}: "
                        f"code={getattr(e, 'error_code', None)}")
                safe("CO stop", lambda: cot.stop())
                time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  digtrig3: {type(e).__name__}: {e}")
    log("PHASE digtrig3 END")


def phase_ci():
    """Counter input grammar (parity round 8): on-demand CI edge counting
    on ctr0.  digtrig3.pcapng already holds the negative CO evidence
    (add_co_pulse_chan_freq -> -200430: ctr0 is CI-only).

    Probed on this device (ci-probe2/3 logs): the edge counter accepts ONLY
    edge=FALLING + count_direction=COUNT_UP -- every other combination is
    rejected -200077 at create ("Possible Values: DAQmx_Val_Falling" /
    "DAQmx_Val_CountUp"); the default source terminal is /Dev1/PFI0 (the
    same terminal as the AI digital start trigger).
    """
    log("PHASE ci BEGIN")
    import nidaqmx.constants as C

    # 1) Default-source falling count-up: create -> start -> read x3 -> stop.
    try:
        with nidaqmx.Task() as t:
            ch = t.ci_channels.add_ci_count_edges_chan(
                f"{DEV}/ctr0", edge=C.Edge.FALLING)
            try:
                log(f"default ci_count_edges_term: {ch.ci_count_edges_term}")
            except Exception as e:  # noqa: BLE001
                log(f"default ci_count_edges_term: read failed "
                    f"{type(e).__name__}: code={getattr(e, 'error_code', None)}")
            t.start()
            for i in range(3):
                v = t.read(timeout=1.0)
                log(f"count[{i}]={v}")
                time.sleep(0.3)
            t.stop()
    except Exception as e:  # noqa: BLE001
        log(f"ERR  ci default-source: {type(e).__name__}: "
            f"code={getattr(e, 'error_code', None)}")

    # 2) Explicit-source matrix (initial_count=1000): setter + start/read
    #    for accepted terminals, honest errors for the rest.
    for term in (f"/{DEV}/PFI4", f"/{DEV}/100kHzTimebase",
                 f"/{DEV}/20MHzTimebase"):
        try:
            with nidaqmx.Task() as t:
                t.ci_channels.add_ci_count_edges_chan(
                    f"{DEV}/ctr0", edge=C.Edge.FALLING, initial_count=1000)
                t.ci_channels[0].ci_count_edges_term = term
                t.start()
                v = t.read(timeout=1.0)
                time.sleep(0.3)
                v2 = t.read(timeout=1.0)
                log(f"src {term}: counts {v} -> {v2}")
                t.stop()
        except Exception as e:  # noqa: BLE001
            log(f"src {term}: ERR {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)}")
    log("PHASE ci END")


def phase_airange():
    """AI voltage-range grammar (parity round 9).

    All prior AI captures used the +-10 V default.  Probe the full range
    set on-demand (zero risk: on-demand reads never wedge the device) and
    one out-of-set probe: create config words on the wire are expected to
    encode min/max; invalid combos are refused host-side (Possible
    Values) with no traffic.
    """
    log("PHASE airange BEGIN")
    import nidaqmx.constants as C
    ranges = [
        (-1.0, 1.0, "pm1"), (-2.0, 2.0, "pm2"), (-5.0, 5.0, "pm5"),
        (-10.0, 10.0, "pm10"), (-20.0, 20.0, "pm20"),
        (-1.0, -1.0, "invalid-swapped"), (-0.5, 0.5, "out-of-set"),
    ]
    for mn, mx, name in ranges:
        try:
            with nidaqmx.Task() as t:
                t.ai_channels.add_ai_voltage_chan(
                    f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
                    min_val=mn, max_val=mx)
                data = safe(f"airange {name} read", lambda: t.read())
                if data is not None:
                    log(f"airange {name}: mn={mn} mx={mx} -> {data:.4f}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  airange {name}: {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)}")
    log("PHASE airange END")


def phase_anltrig():
    """Analog start triggers, armed grammar + fire path (parity round 9).

    AO0 is wired to AI0 (loopback-sweep.txt), so the fire path is
    capturable: arm an AI task with an analog edge trigger sourced from
    ai0, then drive ao0 across the level.  Also probe the analog window
    trigger (ENTERING/LEAVING) and hysteresis (SetTrigAttribute 0x1395).
    """
    log("PHASE anltrig BEGIN")
    import nidaqmx.constants as C

    def arm_anlg(t, src, slope, level, n=100):
        t.ai_channels.add_ai_voltage_chan(
            f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
            min_val=-10, max_val=10)
        t.timing.cfg_samp_clk_timing(
            1000.0, sample_mode=C.AcquisitionType.FINITE, samps_per_chan=n)
        t.triggers.start_trigger.cfg_anlg_edge_start_trig(
            src, trigger_slope=slope, trigger_level=level)

    # 1) Start-time validation of candidate sources (cfg accepts anything;
    #    StartTask validates - expect ai-channel sources only).
    cands = [f"{DEV}/ai0", f"/{DEV}/ai0", f"{DEV}/ai1", f"/{DEV}/APFI0",
             f"/{DEV}/PFI0"]
    startok = []
    for c in cands:
        try:
            with nidaqmx.Task() as t:
                arm_anlg(t, c, C.Slope.RISING, 2.0, n=10)
                t.start()
                t.stop()
            startok.append(c)
            log(f"OK   anlg start accepted: {c}")
        except Exception as e:  # noqa: BLE001
            log(f"ERR  anlg start {c}: {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)}")
    if not startok:
        log("NO start-valid analog trigger source")
        log("PHASE anltrig END")
        return
    src = startok[0]

    # 2) Armed, nothing drives -> read timeout (captures the armed config
    #    chain + arm word for both slopes).
    for slope, name in ((C.Slope.RISING, "rising"), (C.Slope.FALLING, "falling")):
        try:
            with nidaqmx.Task() as t:
                arm_anlg(t, src, slope, 2.0)
                try:
                    data = t.read(number_of_samples_per_channel=100, timeout=2.0)
                    log(f"UNEXPECTED anlg data ({name}): n={len(data)}")
                except Exception as e:  # noqa: BLE001
                    log(f"anlg read timeout {name} (expected): "
                        f"{type(e).__name__}: code={getattr(e, 'error_code', None)}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  anltrig arm {name}: {type(e).__name__}: {e}")

    # 3) Hysteresis variant (set_trig_attribute_double 0x1395 after cfg).
    try:
        with nidaqmx.Task() as t:
            arm_anlg(t, src, C.Slope.RISING, 2.0)
            t.triggers.start_trigger.anlg_edge_hyst = 0.5
            try:
                t.read(number_of_samples_per_channel=100, timeout=2.0)
            except Exception as e:  # noqa: BLE001
                log(f"hyst read timeout (expected): {type(e).__name__}: "
                    f"code={getattr(e, 'error_code', None)}")
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  anltrig hyst: {type(e).__name__}: {e}")

    # 4) Window trigger variants (ENTERING + LEAVING), armed timeout.
    for when, name in ((C.WindowTriggerCondition1.ENTERING_WINDOW, "entering"),
                       (C.WindowTriggerCondition1.LEAVING_WINDOW, "leaving")):
        try:
            with nidaqmx.Task() as t:
                t.ai_channels.add_ai_voltage_chan(
                    f"{DEV}/ai0", terminal_config=C.TerminalConfiguration.RSE,
                    min_val=-10, max_val=10)
                t.timing.cfg_samp_clk_timing(
                    1000.0, sample_mode=C.AcquisitionType.FINITE,
                    samps_per_chan=100)
                t.triggers.start_trigger.cfg_anlg_window_start_trig(
                    3.0, 1.0, trigger_source=src, trigger_when=when)
                try:
                    t.read(number_of_samples_per_channel=100, timeout=2.0)
                except Exception as e:  # noqa: BLE001
                    log(f"window {name} read timeout (expected): "
                        f"{type(e).__name__}: code={getattr(e, 'error_code', None)}")
                time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            log(f"ERR  anltrig window {name}: {type(e).__name__}: {e}")

    # 5) Fire path: drive ao0 across the level while armed on ai0.
    try:
        with nidaqmx.Task() as ao:
            ao.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                               min_val=0.0, max_val=5.0)
            safe("ao0 baseline 0.0 V", lambda: ao.write(0.0))
            time.sleep(0.3)
            with nidaqmx.Task() as t:
                arm_anlg(t, src, C.Slope.RISING, 2.5)
                t.start()
                log(f"armed anlg rising 2.5 V on {src}; firing ao0 0->4 V")
                time.sleep(0.3)
                safe("ao0 fire 4.0 V", lambda: ao.write(4.0))
                data = safe("post-trigger read",
                            lambda: t.read(number_of_samples_per_channel=100,
                                           timeout=3.0))
                if data:
                    log(f"post-trigger data n={len(data)} first5={data[:5]}")
                time.sleep(0.2)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  anltrig fire rising: {type(e).__name__}: {e}")
    try:
        with nidaqmx.Task() as ao:
            ao.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                               min_val=0.0, max_val=5.0)
            safe("ao0 baseline 4.0 V", lambda: ao.write(4.0))
            time.sleep(0.3)
            with nidaqmx.Task() as t:
                arm_anlg(t, src, C.Slope.FALLING, 2.5)
                t.start()
                log(f"armed anlg falling 2.5 V on {src}; firing ao0 4->0.5 V")
                time.sleep(0.3)
                safe("ao0 fire 0.5 V", lambda: ao.write(0.5))
                data = safe("post-trigger read",
                            lambda: t.read(number_of_samples_per_channel=100,
                                           timeout=3.0))
                if data:
                    log(f"post-trigger data n={len(data)} first5={data[:5]}")
                time.sleep(0.2)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  anltrig fire falling: {type(e).__name__}: {e}")
    log("PHASE anltrig END")


def phase_aorange():
    """AO voltage-range grammar (parity round 9).

    phase_ao evidence says AO is 0..5 V only, with +-10 V defaults refused
    -200077 (probe evidence, device-safe: host-side property validation).
    Capture the refusal message + confirm zero traffic.
    """
    log("PHASE aorange BEGIN")
    import nidaqmx.constants as C
    ranges = [
        (-10.0, 10.0, "ao-pm10-default"),
        (-10.0, 10.0, "ao-pm10-explicit"),
        (-5.0, 5.0, "ao-pm5"),
        (0.0, 5.0, "ao-0-5-baseline"),
        (0.0, 10.0, "ao-0-10"),
    ]
    for mn, mx, name in ranges:
        try:
            with nidaqmx.Task() as t:
                t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                                  min_val=mn, max_val=mx)
                log(f"OK   aorange {name}: mn={mn} mx={mx} accepted")
        except Exception as e:  # noqa: BLE001
            log(f"ERR  aorange {name}: {type(e).__name__}: "
                f"code={getattr(e, 'error_code', None)} "
                f"msg={str(e).splitlines()[0] if str(e) else ''}")
            props = [ln for ln in str(e).splitlines()
                     if "Property:" in ln or "Possible Values:" in ln
                     or "Requested Value:" in ln]
            for p in props:
                log(f"     {p.strip()}")
            time.sleep(0.2)
    log("PHASE aorange END")


def phase_aowrite():
    """AO on-demand write with a +-10 V range (parity round 9 follow-up).

    aorange showed range is accepted on create (the old 'AO 0..5 only,
    -200077' note was a misattributed SampTimingType refusal).  One 2.5 V
    write under +-10 range reveals whether NI's DAC code depends on the
    requested range (device DAC is physically 0..5 V).
    """
    log("PHASE aowrite BEGIN")
    import nidaqmx.constants as C
    try:
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                              min_val=-10.0, max_val=10.0)
            safe("aowrite pm10 2.5 V", lambda: t.write(2.5))
            time.sleep(0.3)
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(f"{DEV}/ao0",
                                              min_val=0.0, max_val=5.0)
            safe("aowrite 0-5 2.5 V (comparison)", lambda: t.write(2.5))
            time.sleep(0.3)
    except Exception as e:  # noqa: BLE001
        log(f"ERR  aowrite: {type(e).__name__}: {e}")
    log("PHASE aowrite END")


PHASES = {
    "enumerate": phase_enumerate,
    "reset": phase_reset,
    "ao": phase_ao,
    "ai": phase_ai,
    "ai1ch": phase_ai1ch,
    "aicont": phase_aicont,
    "dio": phase_dio,
    "digtrig": phase_digtrig,
    "digtrig2": phase_digtrig2,
    "digtrig3": phase_digtrig3,
    "ci": phase_ci,
    "airange": phase_airange,
    "anltrig": phase_anltrig,
    "aorange": phase_aorange,
    "aowrite": phase_aowrite,
}


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which == "all":
        for name, fn in PHASES.items():
            fn()
            time.sleep(2)
        return
    PHASES[which]()


if __name__ == "__main__":
    main()
