"""One-shot probe: analog start trigger cfg-time refusal message (no capture
needed: anltrig.pcapng proved this path sends zero bulk traffic)."""
import nidaqmx
import nidaqmx.constants as C

t = nidaqmx.Task()
t.ai_channels.add_ai_voltage_chan("Dev1/ai0",
                                  terminal_config=C.TerminalConfiguration.RSE,
                                  min_val=-10, max_val=10)
t.timing.cfg_samp_clk_timing(1000.0, sample_mode=C.AcquisitionType.FINITE,
                             samps_per_chan=10)
try:
    t.triggers.start_trigger.cfg_anlg_edge_start_trig(
        "Dev1/ai0", trigger_slope=C.Slope.RISING, trigger_level=2.0)
    print("CFG OK (unexpected)")
except Exception as e:  # noqa: BLE001
    print("CFG ERR:", type(e).__name__, getattr(e, "error_code", None))
    print(str(e)[:600])
try:
    t.triggers.start_trigger.cfg_anlg_window_start_trig(
        3.0, 1.0, trigger_source="Dev1/ai0",
        trigger_when=C.WindowTriggerCondition1.ENTERING_WINDOW)
    print("WINDOW CFG OK (unexpected)")
except Exception as e:  # noqa: BLE001
    print("WINDOW CFG ERR:", type(e).__name__, getattr(e, "error_code", None))
    print(str(e)[:600])
t.close()
