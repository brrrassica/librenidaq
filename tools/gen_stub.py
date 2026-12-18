#!/usr/bin/env python3
"""Generate the logging shim from the observed nidaqmx-python ABI surface.

The symbol list is checked into data/nidaqmx-symbols.txt so the project is
reproducible without a NI installation.  Pass --from-install to regenerate the
list from an installed nidaqmx package.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SYMBOLS = ROOT / "data" / "nidaqmx-symbols.txt"
OUTPUT = ROOT / "src" / "librenidaq_stub.c"

SPECIAL = {
    "DAQmxCreateTask": """EXPORT int32_t DAQmxCreateTask(const char *name, void **task)
{
    (void)name;
    log_call("DAQmxCreateTask");
    if (task == NULL) {
        return -5001;  /* librenidaq: bad arguments */
    }
    for (int i = 0; i < LR_MAX_TASKS; i++) {
        if (!lr_tasks[i].used) {
            memset(&lr_tasks[i], 0, sizeof(lr_tasks[i]));
            lr_tasks[i].used = 1;
            lr_tasks[i].read_relative_to = 10428;  /* MOST_RECENT_SAMPLE */
            lr_tasks[i].read_overwrite = 10252;    /* OVERWRITE_UNREAD */
            lr_tasks[i].read_auto_start = 0;
            lr_tasks[i].write_relative_to = 10428;
            *task = (void *)(LR_TASK_BASE + (unsigned)i);
            return 0;
        }
    }
    return -5001;  /* librenidaq: task table full */
}""",
    "DAQmxCfgAnlgEdgeStartTrig": """EXPORT int32_t DAQmxCfgAnlgEdgeStartTrig(
    void *task, const char *trigger_source, int32_t trigger_slope,
    double trigger_level)
{
    (void)task;
    (void)trigger_source;
    (void)trigger_slope;
    (void)trigger_level;
    log_call("DAQmxCfgAnlgEdgeStartTrig");
    /* Round 9 (anltrig.pcapng + guest probe): the USB-6009 has no analog
     * start trigger. DAQmx_StartTrig_Type offers only
     * DAQmx_Val_DigEdge / DAQmx_Val_None, so AnlgEdge is refused -200077
     * at cfg time with zero bulk traffic (the capture shows 6 EP0
     * control frames and no data endpoints). */
    return -200077;
}""",
    "DAQmxCfgAnlgWindowStartTrig": """EXPORT int32_t DAQmxCfgAnlgWindowStartTrig(
    void *task, const char *trigger_source, int32_t trigger_when,
    double window_top, double window_bottom)
{
    (void)task;
    (void)trigger_source;
    (void)trigger_when;
    (void)window_top;
    (void)window_bottom;
    log_call("DAQmxCfgAnlgWindowStartTrig");
    /* Round 9: the same StartTrig_Type restriction as the edge variant
     * (AnlgWin refused -200077 like AnlgEdge, zero traffic). */
    return -200077;
}""",
    "DAQmxCfgDigEdgeStartTrig": """EXPORT int32_t DAQmxCfgDigEdgeStartTrig(
    void *task, const char *trigger_source, int32_t trigger_edge)
{
    log_call("DAQmxCfgDigEdgeStartTrig");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || trigger_source == NULL) {
        return -5001;  /* librenidaq: bad arguments */
    }
    /* digtrig.pcapng / digtrig2.pcapng: cfg accepts any terminal with no
     * device traffic; start-time routing validation (DAQmxStartTask)
     * rejects the unroutable ones. Store and defer. */
    snprintf(ts->trig_src, sizeof(ts->trig_src), "%s", trigger_source);
    ts->trig_edge = trigger_edge;
    ts->trig_set = 1;
    return 0;
}""",
    "DAQmxClearTask": """EXPORT int32_t DAQmxClearTask(void *task)
{
    log_call("DAQmxClearTask");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    if (usb_mode()) {
        nidaq_usb6009 *dev = usb_open();
        if (dev != NULL) {
            if (ts->ci_started) {
                /* Round 8 (ci.pcapng): clear of a started counter task
                 * sends the same single 01 0c 02 20 stop; a clear after
                 * an explicit stop sends nothing (captured).  Clearing a
                 * still-started task is uncaptured -- inferred stop. */
                nidaq_usb6009_ci_stop(dev);
            } else if (nidaq_usb6009_ai_armed_active(dev)) {
                /* Round 7: armed teardown = captured postamble with the
                 * 2.0 s gap before 01 0d (digtrig2.pcapng). */
                nidaq_usb6009_ai_armed_teardown(dev);
            } else if (nidaq_usb6009_cont_active(dev)) {
                nidaq_usb6009_ai_cont_stop(dev);
            }
        }
    }
    ts->used = 0;
    ts->started = 0;
    ts->armed = 0;
    ts->ci_started = 0;
    return 0;
}""",
    "DAQmxSetRuntimeEnvironment": """EXPORT int32_t DAQmxSetRuntimeEnvironment(
    const char *env, const char *version, const char *location, const char *extra)
{
    (void)env;
    (void)version;
    (void)location;
    (void)extra;
    log_call("DAQmxSetRuntimeEnvironment");
    return 0;
}""",
    "DAQmxGetErrorString": """EXPORT int32_t DAQmxGetErrorString(
    int32_t error_code, char *buffer, uint32_t buffer_size)
{
    (void)error_code;
    log_call("DAQmxGetErrorString");
    const char *msg = "librenidaq stub error";
    switch (error_code) {
    case -5001: msg = "librenidaq: bad arguments"; break;
    case -5002: msg = "librenidaq: USB-6009 not available (set LIBRENIDAQ_USB=1, check cabling/VMware passthrough)"; break;
    case -5003: msg = "librenidaq: AO transport error (framed write failed)"; break;
    case -5004: msg = "librenidaq: AI transport error (framed read failed)"; break;
    case -5005: msg = "librenidaq: timed AI limited to captured finite templates (1-ch ai0/ai1, 2-ch ai0:ai1); other channel sets / continuous mode are not captured yet"; break;
    case -5006: msg = "librenidaq: hardware-timed AO waveform not implemented (no capture evidence)"; break;
    case -5007: msg = "librenidaq: DIO transport error (framed port command failed)"; break;
    default: break;
    }
    return write_error_string(buffer, buffer_size, msg);
}""",
    "DAQmxGetExtendedErrorInfo": """EXPORT int32_t DAQmxGetExtendedErrorInfo(
    char *buffer, uint32_t buffer_size)
{
    char msg[512];
    log_call("DAQmxGetExtendedErrorInfo");
    snprintf(msg, sizeof(msg), "librenidaq stub: calls logged to %s", log_path());
    return write_error_string(buffer, buffer_size, msg);
}""",
    "DAQmxGetSystemInfoAttribute": """EXPORT int32_t DAQmxGetSystemInfoAttribute(
    int32_t attribute, void *value, ...)
{
    log_call("DAQmxGetSystemInfoAttribute");
    if (value == NULL) {
        return default_rc();
    }
    switch (attribute) {
    case 0x1272:  /* driver major */
        *(uint32_t *)value = 99;
        return 0;
    case 0x1923:  /* driver minor */
        *(uint32_t *)value = 9;
        return 0;
    case 0x2f22:  /* driver update */
        *(uint32_t *)value = 0;
        return 0;
    case 0x193B: {  /* device names, comma-flattened */
        int buffer_size;
        va_list args;
        va_start(args, value);
        buffer_size = va_arg(args, int);
        va_end(args);
        return write_string_attribute((char *)value, buffer_size, "Dev1");
    }
    default:
        return default_rc();
    }
}""",
    "DAQmxGetDeviceAttribute": """EXPORT int32_t DAQmxGetDeviceAttribute(
    const char *device_name, int32_t attribute, void *value, ...)
{
    (void)device_name;
    log_call_attr("DAQmxGetDeviceAttribute", attribute);
    if (value == NULL) {
        return default_rc();
    }
    switch (attribute) {
    case 0x631:  /* ProductType (descriptors: live-probe-output.txt) */
        STRING_ATTR_VA(value, "USB-6009");
    case 0x632:  /* SerialNum (USB iSerial "0302BEF2") */
        *(uint32_t *)value = 0x0302BEF2u;
        return 0;
    case 0x22CA:  /* IsSimulated: this is real hardware */
        *(int32_t *)value = 0;
        return 0;
    case 0x29A9:  /* ProductCategory */
        *(int32_t *)value = 14646;  /* ProductCategory.USBDAQ */
        return 0;
    case 0x231E:  /* AI physical chans (8 single-ended) */
        STRING_ATTR_VA(value,
            "Dev1/ai0,Dev1/ai1,Dev1/ai2,Dev1/ai3,"
            "Dev1/ai4,Dev1/ai5,Dev1/ai6,Dev1/ai7");
    case 0x231F:  /* AO physical chans */
        STRING_ATTR_VA(value, "Dev1/ao0,Dev1/ao1");
    case 0x2320:  /* DI lines */
    case 0x2322:  /* DO lines */
        STRING_ATTR_VA(value,
            "Dev1/port0/line0,Dev1/port0/line1,Dev1/port0/line2,"
            "Dev1/port0/line3,Dev1/port0/line4,Dev1/port0/line5,"
            "Dev1/port0/line6,Dev1/port0/line7,"
            "Dev1/port1/line0,Dev1/port1/line1,"
            "Dev1/port1/line2,Dev1/port1/line3");
    case 0x2321:  /* DI ports */
    case 0x2323:  /* DO ports */
        STRING_ATTR_VA(value, "Dev1/port0,Dev1/port1");
    default:
        return default_rc();
    }
}""",
    "DAQmxGetTaskAttribute": """EXPORT int32_t DAQmxGetTaskAttribute(
    void *task, int32_t attribute, void *value, ...)
{
    (void)task;
    log_call("DAQmxGetTaskAttribute");
    if (value == NULL) {
        return default_rc();
    }
    switch (attribute) {
    case 0x1276:  /* task name */
    case 0x230E: {  /* device names */
        int buffer_size;
        va_list args;
        const char *text = attribute == 0x1276 ? "librenidaq-task" : "Dev1";
        va_start(args, value);
        buffer_size = va_arg(args, int);
        va_end(args);
        return write_string_attribute((char *)value, buffer_size, text);
    }
    case 0x1273: {  /* channel names: real comma-flattened list */
        int buffer_size;
        va_list args;
        char joined[LR_MAX_CHANS * LR_CHAN_LEN];
        lr_task *ts = task_lookup(task);
        if (ts != NULL && (ts->n_ai + ts->n_ao) > 0) {
            joined[0] = '\\0';
            for (uint32_t i = 0; i < ts->n_ai; i++) {
                if (joined[0] != '\\0') {
                    strncat(joined, ",", sizeof(joined) - strlen(joined) - 1);
                }
                strncat(joined, "Dev1/", sizeof(joined) - strlen(joined) - 1);
                strncat(joined, ts->ai_chans[i],
                        sizeof(joined) - strlen(joined) - 1);
            }
            for (uint32_t i = 0; i < ts->n_ao; i++) {
                if (joined[0] != '\\0') {
                    strncat(joined, ",", sizeof(joined) - strlen(joined) - 1);
                }
                strncat(joined, "Dev1/", sizeof(joined) - strlen(joined) - 1);
                strncat(joined, ts->ao_chans[i],
                        sizeof(joined) - strlen(joined) - 1);
            }
            va_start(args, value);
            buffer_size = va_arg(args, int);
            va_end(args);
            return write_string_attribute((char *)value, buffer_size, joined);
        }
        va_start(args, value);
        buffer_size = va_arg(args, int);
        va_end(args);
        return write_string_attribute((char *)value, buffer_size, last_created_chan);
    }
    case 0x2181: {  /* number of channels: real count from task state */
        lr_task *ts = task_lookup(task);
        *(uint32_t *)value = ts ? (ts->n_ai + ts->n_ao) : 1;
        return 0;
    }
    case 0x29BA:  /* number of devices */
        *(uint32_t *)value = 1;
        return 0;
    default:
        return default_rc();
    }
}""",
    "DAQmxGetChanAttribute": """EXPORT int32_t DAQmxGetChanAttribute(
    void *task, const char *channel, int32_t attribute, void *value, ...)
{
    (void)task;
    (void)channel;
    log_call_attr("DAQmxGetChanAttribute", attribute);
    if (value == NULL) {
        return default_rc();
    }
    /* Per-channel type from task state; falls back to the last created
     * channel for tasks we do not know. */
    int32_t type = last_created_chan_type;
    lr_task *ts = task_lookup(task);
    char shortname[LR_CHAN_LEN];
    if (ts != NULL && channel != NULL) {
        chan_short_name(channel, shortname, sizeof(shortname));
        for (uint32_t i = 0; i < ts->n_ai; i++) {
            if (strcmp(ts->ai_chans[i], shortname) == 0) {
                type = 10100;
            }
        }
        for (uint32_t i = 0; i < ts->n_ao; i++) {
            if (strcmp(ts->ao_chans[i], shortname) == 0) {
                type = 10102;
            }
        }
        for (uint32_t i = 0; i < ts->n_di; i++) {
            if (strcmp(ts->di_chans[i], shortname) == 0) {
                type = 10151;  /* ChannelType.DIGITAL_INPUT */
            }
        }
        for (uint32_t i = 0; i < ts->n_do; i++) {
            if (strcmp(ts->do_chans[i], shortname) == 0) {
                type = 10153;  /* ChannelType.DIGITAL_OUTPUT */
            }
        }
        if (ts->ci_set && strcmp(ts->ci_chan, shortname) == 0) {
            type = 10131;  /* ChannelType.COUNTER_INPUT */
        }
    }
    if (attribute == 0x187F) {  /* channel type */
        *(int32_t *)value = type;
        return 0;
    }
    if (attribute == 0x695 && type == 10100) {  /* AI measurement type */
        *(int32_t *)value = 10322;  /* UsageTypeAI.VOLTAGE */
        return 0;
    }
    if (attribute == 0x18a0 && type == 10131) {  /* CI measurement type */
        *(int32_t *)value = 10125;  /* UsageTypeCI.COUNT_EDGES */
        return 0;
    }
    if (attribute == 0x18c7) {  /* CI.CountEdges.Term: source terminal */
        if (ts != NULL && ts->ci_set && strcmp(ts->ci_chan, shortname) == 0) {
            va_list args;
            va_start(args, value);
            uint32_t size = va_arg(args, uint32_t);
            va_end(args);
            return write_string_attribute((char *)value, (int)size,
                                          ts->ci_src);
        }
        return default_rc();
    }
    return default_rc();
}""",
    "DAQmxSetChanAttribute": """EXPORT int32_t DAQmxSetChanAttribute(
    void *task, const char *channel, int32_t attribute, ...)
{
    (void)channel;
    log_call_attr("DAQmxSetChanAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL || !ts->ci_set) {
        return default_rc();
    }
    if (attribute != 0x18c7) {  /* CI.CountEdges.Term: source terminal */
        return default_rc();
    }
    va_list args;
    va_start(args, attribute);
    const char *val = va_arg(args, const char *);
    va_end(args);
    /* ci.pcapng: the default source terminal is the only valid count
     * input; every other terminal is refused -200040 host-side with zero
     * traffic (PFI4 / 100kHzTimebase / 20MHzTimebase probes).  Setting
     * the default back is uncaptured but consistent. */
    if (val != NULL && strcmp(val, "/Dev1/PFI0") == 0) {
        snprintf(ts->ci_src, sizeof(ts->ci_src), "%s", val);
        return 0;
    }
    return -200040;
}""",
    "DAQmxGetTimingAttribute": """EXPORT int32_t DAQmxGetTimingAttribute(
    void *task, int32_t attribute, void *value)
{
    log_call_attr("DAQmxGetTimingAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL || value == NULL || !ts->timing_set) {
        return default_rc();
    }
    switch (attribute) {
    case 0x1344:  /* Timing.SampClk.Rate */
        *(double *)value = ts->rate;
        return 0;
    case 0x1300:  /* Timing.SampQuant.SampMode */
        *(int32_t *)value = ts->sample_mode;
        return 0;
    case 0x1303:  /* Timing.SampClk.Timebase.Rate: device timebase */
        *(double *)value = 24000000.0;  /* observed divisor timebase */
        return 0;
    default:
        return default_rc();
    }
}""",
    "DAQmxSetTimingAttribute": """EXPORT int32_t DAQmxSetTimingAttribute(
    void *task, int32_t attribute, ...)
{
    log_call_attr("DAQmxSetTimingAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    va_list args;
    va_start(args, attribute);
    switch (attribute) {
    case 0x1344:  /* Timing.SampClk.Rate */
        ts->rate = va_arg(args, double);
        va_end(args);
        return 0;
    case 0x1300:  /* Timing.SampQuant.SampMode */
        ts->sample_mode = va_arg(args, int32_t);
        va_end(args);
        return 0;
    default:
        va_end(args);
        return default_rc();
    }
}""",
    "DAQmxResetTimingAttribute": """EXPORT int32_t DAQmxResetTimingAttribute(
    void *task, int32_t attribute)
{
    log_call_attr("DAQmxResetTimingAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    if (attribute == 0x1344 || attribute == 0x1300) {
        ts->timing_set = 0;
        return 0;
    }
    return default_rc();
}""",
    "DAQmxGetReadAttribute": """EXPORT int32_t DAQmxGetReadAttribute(
    void *task, int32_t attribute, void *value, ...)
{
    (void)task;
    log_call_attr("DAQmxGetReadAttribute", attribute);
    if (value == NULL) {
        return default_rc();
    }
    if (attribute == 0x1823) {  /* channels to read */
        int buffer_size;
        va_list args;
        va_start(args, value);
        buffer_size = va_arg(args, int);
        va_end(args);
        /* Real channel list from the task state (comma-joined AI channels);
         * nidaqmx sizes its read arrays from this. */
        lr_task *ts = task_lookup(task);
        char joined[LR_MAX_CHANS * LR_CHAN_LEN];
        if (ts != NULL && ts->n_ai > 0) {
            joined[0] = '\\0';
            for (uint32_t i = 0; i < ts->n_ai; i++) {
                if (i > 0) {
                    strncat(joined, ",", sizeof(joined) - strlen(joined) - 1);
                }
                strncat(joined, ts->ai_chans[i],
                        sizeof(joined) - strlen(joined) - 1);
            }
            return write_string_attribute((char *)value, buffer_size, joined);
        }
        if (ts != NULL && ts->n_di > 0) {
            joined[0] = '\\0';
            for (uint32_t i = 0; i < ts->n_di; i++) {
                char one[LR_CHAN_LEN];
                lr_dio_report_name(ts->di_chans[i], one, sizeof(one));
                if (i > 0) {
                    strncat(joined, ",", sizeof(joined) - strlen(joined) - 1);
                }
                strncat(joined, one, sizeof(joined) - strlen(joined) - 1);
            }
            return write_string_attribute((char *)value, buffer_size, joined);
        }
        if (ts != NULL && ts->n_do > 0) {
            joined[0] = '\\0';
            for (uint32_t i = 0; i < ts->n_do; i++) {
                char one[LR_CHAN_LEN];
                lr_dio_report_name(ts->do_chans[i], one, sizeof(one));
                if (i > 0) {
                    strncat(joined, ",", sizeof(joined) - strlen(joined) - 1);
                }
                strncat(joined, one, sizeof(joined) - strlen(joined) - 1);
            }
            return write_string_attribute((char *)value, buffer_size, joined);
        }
        return write_string_attribute((char *)value, buffer_size, last_created_chan);
    }
    lr_task *ts = task_lookup(task);
    switch (attribute) {
    case 0x1211:  /* Read.Overwrite */
        *(int32_t *)value = ts ? ts->read_overwrite : 10252;
        return 0;
    case 0x190A:  /* Read.RelativeTo */
        *(int32_t *)value = ts ? ts->read_relative_to : 10428;
        return 0;
    case 0x1826:  /* Read.AutoStart */
        *(int32_t *)value = ts ? ts->read_auto_start : 0;
        return 0;
    case 0x217C:  /* Read.DI.NumBooleansPerChan */
        if (ts == NULL || ts->n_di == 0) {
            return default_rc();
        }
        *(uint32_t *)value = (uint32_t)__builtin_popcount(
            lr_dio_lines_mask(ts->di_chans, ts->n_di));
        return 0;
    default:
        return default_rc();
    }
}""",
    "DAQmxSetReadAttribute": """EXPORT int32_t DAQmxSetReadAttribute(
    void *task, int32_t attribute, ...)
{
    log_call_attr("DAQmxSetReadAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    va_list args;
    va_start(args, attribute);
    switch (attribute) {
    case 0x1211:  /* Read.Overwrite */
        ts->read_overwrite = va_arg(args, int32_t);
        va_end(args);
        return 0;
    case 0x190A:  /* Read.RelativeTo */
        ts->read_relative_to = va_arg(args, int32_t);
        va_end(args);
        return 0;
    case 0x1826:  /* Read.AutoStart */
        ts->read_auto_start = va_arg(args, int32_t);
        va_end(args);
        return 0;
    default:
        va_end(args);
        return default_rc();
    }
}""",
    "DAQmxResetReadAttribute": """EXPORT int32_t DAQmxResetReadAttribute(
    void *task, int32_t attribute)
{
    log_call_attr("DAQmxResetReadAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    switch (attribute) {
    case 0x1211:
        ts->read_overwrite = 10252;
        return 0;
    case 0x190A:
        ts->read_relative_to = 10428;
        return 0;
    case 0x1826:
        ts->read_auto_start = 0;
        return 0;
    default:
        return default_rc();
    }
}""",
    "DAQmxGetWriteAttribute": """EXPORT int32_t DAQmxGetWriteAttribute(
    void *task, int32_t attribute, void *value)
{
    log_call_attr("DAQmxGetWriteAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (value == NULL) {
        return default_rc();
    }
    if (attribute == 0x190C) {  /* Write.RelativeTo */
        *(int32_t *)value = ts ? ts->write_relative_to : 10428;
        return 0;
    }
    if (attribute == 0x217F) {  /* Write.DO.NumBooleansPerChan */
        lr_task *ts2 = task_lookup(task);
        if (ts2 == NULL || ts2->n_do == 0) {
            return default_rc();
        }
        uint8_t dm = lr_dio_lines_mask(ts2->do_chans, ts2->n_do);
        *(uint32_t *)value = (uint32_t)__builtin_popcount(dm);
        return 0;
    }
    return default_rc();
}""",
    "DAQmxSetWriteAttribute": """EXPORT int32_t DAQmxSetWriteAttribute(
    void *task, int32_t attribute, ...)
{
    log_call_attr("DAQmxSetWriteAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    va_list args;
    va_start(args, attribute);
    if (attribute == 0x190C) {  /* Write.RelativeTo */
        ts->write_relative_to = va_arg(args, int32_t);
        va_end(args);
        return 0;
    }
    va_end(args);
    return default_rc();
}""",
    "DAQmxResetWriteAttribute": """EXPORT int32_t DAQmxResetWriteAttribute(
    void *task, int32_t attribute)
{
    log_call_attr("DAQmxResetWriteAttribute", attribute);
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return default_rc();
    }
    if (attribute == 0x190C) {
        ts->write_relative_to = 10428;
        return 0;
    }
    return default_rc();
}""",
    "DAQmxInternalGetLastCreatedChan": """EXPORT int32_t DAQmxInternalGetLastCreatedChan(
    char *buffer, uint32_t buffer_size)
{
    log_call("DAQmxInternalGetLastCreatedChan");
    return write_string_attribute(buffer, (int)buffer_size, last_created_chan);
}""",
    "DAQmxCreateAOVoltageChan": """EXPORT int32_t DAQmxCreateAOVoltageChan(
    void *task, const char *physical_channel, const char *name,
    double min_val, double max_val, int32_t units, const char *scale)
{
    (void)name;
    (void)units;
    (void)scale;
    log_call("DAQmxCreateAOVoltageChan");
    lr_task *ts = task_lookup(task);
    /* Round 9 (aorange/aowrite.pcapng): range is accepted at create with
     * zero traffic; the envelope (AO_Max in [0, 5]) is enforced LAZILY at
     * the first write (-200077 there). Store it for the write check. */
    if (ts != NULL) {
        ts->ao_min = min_val;
        ts->ao_max = max_val;
        task_add_chan(physical_channel, ts->ao_chans, &ts->n_ao);
    }
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10102;  /* ChannelType.ANALOG_OUTPUT */
    return 0;
}""",
    "DAQmxCreateAIVoltageChan": """EXPORT int32_t DAQmxCreateAIVoltageChan(
    void *task, const char *physical_channel, const char *name,
    double min_val, double max_val, int32_t units, const char *scale)
{
    (void)name;
    (void)units;
    (void)scale;
    log_call("DAQmxCreateAIVoltageChan");
    lr_task *ts = task_lookup(task);
    /* Round 9 (airange.pcapng + driver log): the device AI range is
     * fixed +-10 V -- the wire channel-config frame is byte-identical
     * for +-1/+-2/+-5/+-10/+-0.5 requests (0x2710/0xd8f0 mV words) and
     * NI reports true volts regardless, so min/max is host-side only.
     * Out-of-envelope requests are refused -200077 at create with zero
     * traffic (DAQmx_AI_Min allows [-10, 10]); min >= max is -200082. */
    if (min_val < -10.0 || max_val > 10.0) {
        return -200077;
    }
    if (min_val >= max_val) {
        return -200082;
    }
    if (ts != NULL) {
        task_add_chan(physical_channel, ts->ai_chans, &ts->n_ai);
    }
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10100;  /* ChannelType.ANALOG_INPUT */
    return 0;
}""",
    "DAQmxCreateDIChan": """EXPORT int32_t DAQmxCreateDIChan(
    void *task, const char *physical_channel, const char *name,
    int32_t line_grouping)
{
    (void)name;
    (void)line_grouping;
    log_call("DAQmxCreateDIChan");
    lr_task *ts = task_lookup(task);
    if (ts != NULL && physical_channel != NULL) {
        if (line_grouping == 1) {  /* CHAN_FOR_ALL_LINES: one channel */
            chan_short_name(physical_channel,
                            ts->di_chans[ts->n_di < LR_MAX_CHANS
                                             ? ts->n_di : LR_MAX_CHANS - 1],
                            LR_CHAN_LEN);
            if (ts->n_di < LR_MAX_CHANS) {
                ts->n_di++;
            }
        } else {
            task_add_chan(physical_channel, ts->di_chans, &ts->n_di);
        }
    }
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10151;  /* ChannelType.DIGITAL_INPUT */
    return 0;
}""",
    "DAQmxCreateDOChan": """EXPORT int32_t DAQmxCreateDOChan(
    void *task, const char *physical_channel, const char *name,
    int32_t line_grouping)
{
    (void)name;
    (void)line_grouping;
    log_call("DAQmxCreateDOChan");
    lr_task *ts = task_lookup(task);
    if (ts != NULL && physical_channel != NULL) {
        if (line_grouping == 1) {  /* CHAN_FOR_ALL_LINES: one channel */
            chan_short_name(physical_channel,
                            ts->do_chans[ts->n_do < LR_MAX_CHANS
                                             ? ts->n_do : LR_MAX_CHANS - 1],
                            LR_CHAN_LEN);
            if (ts->n_do < LR_MAX_CHANS) {
                ts->n_do++;
            }
        } else {
            task_add_chan(physical_channel, ts->do_chans, &ts->n_do);
        }
    }
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10153;  /* ChannelType.DIGITAL_OUTPUT */
    return 0;
}""",
    "DAQmxCreateCICountEdgesChan": """EXPORT int32_t DAQmxCreateCICountEdgesChan(
    void *task, const char *counter, const char *name, int32_t edge,
    uint32_t initial_count, int32_t count_direction)
{
    (void)name;
    log_call("DAQmxCreateCICountEdgesChan");
    /* USB-6009 ctr0 edge counting accepts ONLY falling edges counting up:
     * probe evidence (ci.driver.log probes) shows every other combination
     * refused -200077 at create ("Possible Values: DAQmx_Val_Falling" /
     * "DAQmx_Val_CountUp"). Channel creation sends no traffic (ci.pcapng
     * starts at StartTask). */
    if (edge != 10171) {  /* Edge.FALLING */
        return -200077;
    }
    if (count_direction != 10128) {  /* CountDirection.COUNT_UP */
        return -200077;
    }
    lr_task *ts = task_lookup(task);
    if (ts != NULL && counter != NULL) {
        ts->ci_set = 1;
        chan_short_name(counter, ts->ci_chan, LR_CHAN_LEN);
        ts->ci_edge = edge;
        ts->ci_dir = count_direction;
        ts->ci_init = initial_count;
        snprintf(ts->ci_src, sizeof(ts->ci_src), "%s", "/Dev1/PFI0");
        ts->ci_started = 0;
    }
    if (counter != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", counter);
    }
    last_created_chan_type = 10131;  /* ChannelType.COUNTER_INPUT */
    return 0;
}""",
    "DAQmxCreateCOPulseChanFreq": """EXPORT int32_t DAQmxCreateCOPulseChanFreq(
    void *task, const char *counter, const char *name, int32_t units,
    int32_t idle_state, double initial_delay, double freq, double duty_cycle)
{
    (void)task;
    (void)counter;
    (void)name;
    (void)units;
    (void)idle_state;
    (void)initial_delay;
    (void)freq;
    (void)duty_cycle;
    log_call("DAQmxCreateCOPulseChanFreq");
    /* digtrig3.pcapng: ctr0 is CI-only on this device -- counter output
     * channel creation is refused -200430 with zero traffic. */
    return -200430;
}""",
    "DAQmxCfgSampClkTiming": """EXPORT int32_t DAQmxCfgSampClkTiming(
    void *task, const char *source, double rate, int32_t active_edge,
    int32_t sample_mode, uint64_t samples_per_channel)
{
    (void)source;
    log_call("DAQmxCfgSampClkTiming");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    if (ts->n_ai == 0 && ts->n_ao > 0) {
        /* Round 9 (ao.pcapng, phase_ao timed attempt): an AO-only task
         * refuses the sample clock at cfg time -- DAQmx_SampTimingType
         * allows only OnDemand on this device -- with zero traffic. */
        return -200077;
    }
    ts->timing_set = 1;
    ts->rate = rate;
    ts->active_edge = active_edge;
    ts->sample_mode = sample_mode;
    ts->samps_per_chan = samples_per_channel;
    return 0;
}""",
    "DAQmxWriteAnalogF64": """EXPORT int32_t DAQmxWriteAnalogF64(
    void *task, int32_t samples_per_channel, uint32_t auto_start,
    double timeout, int32_t data_layout, const double *data,
    int32_t *written, uint32_t *reserved)
{
    (void)auto_start;
    (void)timeout;
    (void)reserved;
    log_call("DAQmxWriteAnalogF64");
    lr_task *ts = task_lookup(task);
    unsigned ao_chan = 0;
    uint32_t n_ao = 1;
    if (ts != NULL && ts->n_ao > 0) {
        int idx = chan_index(ts->ao_chans[0]);
        ao_chan = idx < 0 ? 0u : (unsigned)idx;
        n_ao = ts->n_ao;
        /* Round 9 (aowrite.pcapng): lazy AO range envelope, as in the
         * scalar write -- refused before any traffic. */
        if (ts->ao_max > 5.0 || ts->ao_min < 0.0) {
            return -200077;
        }
    }
    if (usb_mode()) {
        if (ts != NULL && ts->timing_set
            && (ts->sample_mode == 10178 || ts->sample_mode == 10123)) {
            /* Hardware-timed AO waveform: the wire sequence was never
             * captured (docs/technical/parity.md round 9) -- honest refusal rather
             * than a silently wrong software-timed write. */
            return -5006;
        }
        if (data == NULL || samples_per_channel <= 0) {
            return -5001;  /* librenidaq: bad arguments */
        }
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        int32_t w = 0;
        if (n_ao >= 2) {
            if (n_ao > 2) {
                return -5001;  /* librenidaq: USB-6009 has only ao0/ao1 */
            }
            for (int32_t i = 0; i < samples_per_channel; i++) {
                for (uint32_t c = 0; c < n_ao; c++) {
                    double v = data_layout == 0
                        ? data[(size_t)c * samples_per_channel + i]
                        : data[(size_t)i * n_ao + c];
                    int idx = chan_index(ts->ao_chans[c]);
                    unsigned hw = idx < 0 ? c : (unsigned)idx;
                    if (hw > 1) {
                        return -5001;  /* librenidaq: bad physical AO channel */
                    }
                    if (nidaq_usb6009_ao_write(dev, hw, v, NULL) != 0) {
                        return -5003;  /* librenidaq: AO transport error */
                    }
                }
                w++;
            }
            if (written != NULL) {
                *written = w;
            }
            return 0;
        }
        for (int32_t i = 0; i < samples_per_channel; i++) {
            int rc = nidaq_usb6009_ao_write(dev, ao_chan, data[i], NULL);
            if (rc != 0) {
                return -5003;  /* librenidaq: AO transport error */
            }
            w++;
        }
        if (written != NULL) {
            *written = w;
        }
        return 0;
    }
    if (written != NULL) {
        *written = samples_per_channel;
    }
    return 0;
}""",
    "DAQmxReadAnalogF64": """EXPORT int32_t DAQmxReadAnalogF64(
    void *task, int32_t samples_per_channel, double timeout,
    int32_t fill_mode, double *data, uint32_t array_size,
    int32_t *read, uint32_t *reserved)
{
    (void)task;
    (void)timeout;
    (void)fill_mode;
    (void)reserved;
    log_call("DAQmxReadAnalogF64");
    lr_task *ts = task_lookup(task);
    if (usb_mode()) {
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        if (ts != NULL && ts->armed) {
            /* Round 7 (digtrig2.pcapng): an armed task that never sees its
             * trigger answers reads with the ~64 ms status-poll cadence
             * (01 13 02 03 / 01 10 02 03, no EP2 stream) until the timeout
             * expires -> DaqReadError -200284. The teardown runs at
             * Stop/ClearTask. */
            nidaq_usb6009_ai_armed_poll(
                dev, timeout > 0.0 ? (unsigned)(timeout * 1000.0) : 0u);
            if (read != NULL) {
                *read = 0;
            }
            return -200284;
        }
        if (ts != NULL && ts->n_ai > 0 && ts->timing_set
            && (ts->sample_mode == 10178 || ts->sample_mode == 10123)) {
            /* Timed acquisition: captured templates are 1-channel (ai0 or
             * ai1, ai1ch.pcapng) and 2-channel (ai0:ai1, ai.pcapng), finite
             * and continuous (aicont.pcapng); other channel sets are
             * honest errors. */
            if (!lr_timed_template_ok(ts)) {
                return -5005;
            }
            unsigned n_chan = ts->n_ai;
            unsigned chan_lo = 0;
            if (n_chan == 1) {
                chan_lo = (unsigned)(ts->ai_chans[0][2] - '0');
            }
            if (ts->sample_mode == 10123) {
                /* Continuous (aicont.pcapng): stream 800-byte EP2 chunks
                 * until the requested samples are filled. Lazily starts
                 * the session if StartTask hasn't armed it yet; StopTask/
                 * ClearTask run the captured teardown. */
                uint32_t want = samples_per_channel < 0
                    ? 1000u : (uint32_t)samples_per_channel;
                if ((size_t)want * n_chan > array_size) {
                    want = (uint32_t)(array_size / n_chan);
                }
                if (want == 0) {
                    return -5001;
                }
                if (!nidaq_usb6009_cont_active(dev)) {
                    int src = nidaq_usb6009_ai_cont_start(
                        dev, (unsigned)ts->rate, n_chan, chan_lo);
                    if (src != 0) {
                        return src == -6 ? -5004
                                         : (src == -2 ? -5005 : -5003);
                    }
                }
                /* Exact code budget: the transport retains the unasked-for
                 * tail of each 800-byte EP2 chunk for the next read (issue
                 * #27), so requesting exactly want*n_chan no longer
                 * consumes-and-drops stream codes when the count is not a
                 * multiple of the 400-code chunk size. */
                size_t need = (size_t)want * n_chan;
                uint16_t *codes = malloc(sizeof(uint16_t) * need);
                if (codes == NULL) {
                    return -5001;
                }
                size_t got = 0;
                int rc = nidaq_usb6009_ai_cont_read(dev, codes, need, &got);
                uint32_t samples = (uint32_t)(got / n_chan);
                for (uint32_t i = 0; i < samples; i++) {
                    for (unsigned c = 0; c < n_chan; c++) {
                        double v = lr_ai_code_to_volts(
                            (int16_t)codes[i * n_chan + c]);
                        if (fill_mode == 0) {  /* GroupByChannel */
                            data[(size_t)c * want + i] = v;
                        } else {               /* GroupByScanNumber */
                            data[(size_t)i * n_chan + c] = v;
                        }
                    }
                }
                free(codes);
                if (read != NULL) {
                    *read = (int32_t)samples;
                }
                if (rc != 0 || samples == 0) {
                    return -5004;  /* librenidaq: AI transport error */
                }
                return samples == want ? 0 : (int32_t)samples;  /* partial */
            }
            uint32_t want = samples_per_channel < 0
                ? (uint32_t)ts->samps_per_chan : (uint32_t)samples_per_channel;
            if ((size_t)want * n_chan > array_size) {
                want = (uint32_t)(array_size / n_chan);
            }
            uint16_t *codes = malloc(sizeof(uint16_t) * (size_t)want * n_chan);
            if (codes == NULL) {
                return -5001;
            }
            size_t got = 0;
            int rc = nidaq_usb6009_ai_timed_raw(dev, (unsigned)ts->rate,
                                                n_chan, chan_lo, want,
                                                codes,
                                                (size_t)want * n_chan, &got);
            uint32_t samples = (uint32_t)(got / n_chan);
            for (uint32_t i = 0; i < samples; i++) {
                for (unsigned c = 0; c < n_chan; c++) {
                    double v = lr_ai_code_to_volts((int16_t)codes[i * n_chan + c]);
                    if (fill_mode == 0) {  /* GroupByChannel */
                        data[(size_t)c * want + i] = v;
                    } else {               /* GroupByScanNumber */
                        data[(size_t)i * n_chan + c] = v;
                    }
                }
            }
            free(codes);
            if (read != NULL) {
                *read = (int32_t)samples;
            }
            if (rc != 0 || samples == 0) {
                return -5004;  /* librenidaq: AI transport error */
            }
            return samples == want ? 0 : (int32_t)samples;  /* partial */
        }
        /* On-demand reads: one captured command template per sample. */
        uint32_t want = samples_per_channel < 0
            ? array_size : (uint32_t)samples_per_channel;
        if (want > array_size) {
            want = array_size;
        }
        uint32_t n = 0;
        for (; n < want; n++) {
            uint16_t code = 0;
            if (nidaq_usb6009_ai_on_demand_raw(dev, &code) != 0) {
                break;
            }
            data[n] = lr_ai_code_to_volts((int16_t)code);
        }
        if (read != NULL) {
            *read = (int32_t)n;
        }
        return n == want ? 0 : -5004;  /* librenidaq: AI transport error */
    }
    if (data != NULL && array_size > 0) {
        memset(data, 0, (size_t)array_size * sizeof(*data));
    }
    if (read != NULL) {
        int32_t provided = (int32_t)array_size;  /* samples actually written */
        if (samples_per_channel < 0) {
            /* DAQmx_Val_Read_All_Available_Samples (-1): report what we
             * provided, not the sentinel. */
            *read = provided;
        } else {
            *read = samples_per_channel < provided ? samples_per_channel : provided;
        }
    }
    return 0;
}""",
    "DAQmxReadAnalogScalarF64": """EXPORT int32_t DAQmxReadAnalogScalarF64(
    void *task, double timeout, double *value, uint32_t *reserved)
{
    (void)task;
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadAnalogScalarF64");
    if (usb_mode()) {
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        uint16_t code = 0;
        if (nidaq_usb6009_ai_on_demand_raw(dev, &code) != 0) {
            return -5004;  /* librenidaq: AI transport error */
        }
        if (value != NULL) {
            *value = lr_ai_code_to_volts((int16_t)code);
        }
        return 0;
    }
    if (value != NULL) {
        *value = 0.0;
    }
    return 0;
}""",
    "DAQmxWriteAnalogScalarF64": """EXPORT int32_t DAQmxWriteAnalogScalarF64(
    void *task, uint32_t auto_start, double value, double timeout,
    uint32_t *reserved)
{
    (void)auto_start;
    (void)timeout;
    (void)reserved;
    log_call("DAQmxWriteAnalogScalarF64");
    lr_task *ts = task_lookup(task);
    unsigned ao_chan = 0;
    if (ts != NULL && ts->n_ao > 0) {
        int idx = chan_index(ts->ao_chans[0]);
        ao_chan = idx < 0 ? 0u : (unsigned)idx;
        if (ts->timing_set
            && (ts->sample_mode == 10178 || ts->sample_mode == 10123)) {
            return -5006;  /* hardware-timed AO: no capture evidence yet */
        }
        /* Round 9 (aowrite.pcapng): the AO range envelope is enforced at
         * the first write, not at create -- AO_Max outside [0, 5] fails
         * -200077 (DAQmx_AO_Max) with zero traffic; the value itself is
         * not range-checked against min/max (2.5 V under +-10 fails on
         * the property alone). */
        if (ts->ao_max > 5.0 || ts->ao_min < 0.0) {
            return -200077;
        }
    }
    if (usb_mode()) {
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        if (nidaq_usb6009_ao_write(dev, ao_chan, value, NULL) != 0) {
            return -5003;  /* librenidaq: AO transport error */
        }
        return 0;
    }
    return 0;
}""",
    "DAQmxStartTask": """EXPORT int32_t DAQmxStartTask(void *task)
{
    log_call("DAQmxStartTask");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    return task_start(ts);
}""",
    "DAQmxStopTask": """EXPORT int32_t DAQmxStopTask(void *task)
{
    log_call("DAQmxStopTask");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    task_stop(ts);
    return 0;
}""",
    "DAQmxWaitUntilTaskDone": """EXPORT int32_t DAQmxWaitUntilTaskDone(void *task, double time_to_wait)
{
    (void)time_to_wait;
    log_call("DAQmxWaitUntilTaskDone");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    /* Reads/writes through the transport are synchronous, so a task that was
     * driven to completion is done by the time this is called. */
    return 0;
}""",
    "DAQmxTaskControl": """EXPORT int32_t DAQmxTaskControl(void *task, int32_t action)
{
    log_call("DAQmxTaskControl");
    lr_task *ts = task_lookup(task);
    if (ts == NULL) {
        return -5001;  /* librenidaq: bad arguments (invalid task) */
    }
    switch (action) {
    case 0:  /* TaskMode.TASK_START */
        /* Issue #29: the nidaqmx task.control()/abort paths must mirror
         * DAQmxStartTask exactly -- trigger validation, armed-AI
         * configuration/arm, DO/DI preambles, CI start -- not just flip
         * ts->started, or host and device state diverge. */
        return task_start(ts);
    case 1:  /* TaskMode.TASK_STOP */
    case 6:  /* TaskMode.TASK_ABORT */
        /* Issue #29: mirror DAQmxStopTask -- ts->ci_started resets and the
         * CI stop frame goes out through this path too, the armed
         * postamble runs for a triggered task, and the continuous-AI stop
         * is the shared one (not the old cont-only special case). */
        task_stop(ts);
        return 0;
    case 2:  /* TASK_VERIFY */
    case 3:  /* TASK_COMMIT */
    case 4:  /* TASK_RESERVE */
    case 5:  /* TASK_UNRESERVE */
        return 0;
    default:
        return -5001;
    }
}""",
    "DAQmxWriteDigitalU32": """EXPORT int32_t DAQmxWriteDigitalU32(
    void *task, int32_t samples_per_channel, uint32_t auto_start,
    double timeout, int32_t data_layout, const uint32_t *data,
    int32_t *written, uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxWriteDigitalU32");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_do == 0 || data == NULL) {
        return -5001;  /* librenidaq: bad arguments (no DO channel) */
    }
    if (written != NULL) {
        *written = 0;
    }
    if (!usb_mode()) {
        if (written != NULL) {
            *written = samples_per_channel;
        }
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->do_chans, ts->n_do);
    int32_t n = samples_per_channel <= 0 ? 1 : samples_per_channel;
    if (!auto_start && !ts->started && !ts->timing_set) {
        /* NI refuses on-demand writes to a stopped task (-200846). */
        return -200846;
    }
    for (int32_t i = 0; i < n; i++) {
        /* One channel per port task in the captured grammar; per-sample
         * value is the packed port word (GROUP_BY_CHANNEL layout 0). */
        uint32_t v = data_layout == 0 || ts->n_do == 1
            ? data[(size_t)i]
            : data[(size_t)i * ts->n_do];
        int rc = lr_dio_scalar_write(dev, mask, v, ts->started);
        ts->started = 1;
        if (rc != 0) {
            return rc;
        }
    }
    if (written != NULL) {
        *written = n;
    }
    return 0;
}""",
    "DAQmxWriteDigitalScalarU32": """EXPORT int32_t DAQmxWriteDigitalScalarU32(
    void *task, uint32_t auto_start, double timeout, uint32_t value,
    uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxWriteDigitalScalarU32");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_do == 0) {
        return -5001;  /* librenidaq: bad arguments (no DO channel) */
    }
    if (!auto_start && !ts->started && !ts->timing_set) {
        return -200846;  /* NI: on-demand write to stopped task */
    }
    if (!usb_mode()) {
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->do_chans, ts->n_do);
    int rc = lr_dio_scalar_write(dev, mask, value, ts->started);
    ts->started = 1;
    return rc;
}""",
    "DAQmxReadDigitalScalarU32": """EXPORT int32_t DAQmxReadDigitalScalarU32(
    void *task, double timeout, uint32_t *value, uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadDigitalScalarU32");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_di == 0 || value == NULL) {
        return -5001;  /* librenidaq: bad arguments (no DI channel) */
    }
    if (!usb_mode()) {
        *value = 0;
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->di_chans, ts->n_di);
    if (!ts->started) {
        int rc = lr_dio_di_start(dev, mask);
        if (rc != 0) {
            return rc;
        }
        ts->started = 1;
    }
    uint8_t v = 0;
    if (nidaq_usb6009_dio_read_port(dev, &v) != 0) {
        return -5007;  /* librenidaq: DIO transport error */
    }
    /* Whole-port read; line masking is host-side (dio.pcapng frame 1654:
     * raw 0xaf, driver reported 15 = 0xaf & lines0:3). */
    *value = v & mask;
    return 0;
}""",
    "DAQmxReadCounterScalarU32": """EXPORT int32_t DAQmxReadCounterScalarU32(
    void *task, double timeout, uint32_t *value, uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadCounterScalarU32");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || !ts->ci_set || value == NULL) {
        return -5001;  /* librenidaq: bad arguments (no CI channel) */
    }
    if (!usb_mode()) {
        *value = 0;
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    if (!ts->ci_started) {
        /* Lazy start mirrors the DI read path; the capture always has an
         * explicit StartTask first (ci.pcapng). */
        if (nidaq_usb6009_ci_start(dev) != 0) {
            return -5007;  /* librenidaq: CI transport error */
        }
        ts->ci_started = 1;
    }
    uint32_t count = 0;
    if (nidaq_usb6009_ci_read_count(dev, &count) != 0) {
        return -5007;  /* librenidaq: CI transport error */
    }
    *value = count;
    return 0;
}""",
    "DAQmxReadCounterScalarF64": """EXPORT int32_t DAQmxReadCounterScalarF64(
    void *task, double timeout, double *value, uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadCounterScalarF64");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || !ts->ci_set || value == NULL) {
        return -5001;  /* librenidaq: bad arguments (no CI channel) */
    }
    if (!usb_mode()) {
        *value = 0.0;
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    if (!ts->ci_started) {
        if (nidaq_usb6009_ci_start(dev) != 0) {
            return -5007;  /* librenidaq: CI transport error */
        }
        ts->ci_started = 1;
    }
    uint32_t count = 0;
    if (nidaq_usb6009_ci_read_count(dev, &count) != 0) {
        return -5007;  /* librenidaq: CI transport error */
    }
    *value = (double)count;
    return 0;
}""",
    "DAQmxReadCounterF64Ex": """EXPORT int32_t DAQmxReadCounterF64Ex(
    void *task, int32_t samples_per_channel, double timeout,
    int32_t fill_mode, double *data, uint32_t array_size,
    int32_t *samps_per_chan_read, uint32_t *reserved)
{
    (void)timeout;
    (void)fill_mode;
    (void)reserved;
    log_call("DAQmxReadCounterF64Ex");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || !ts->ci_set || data == NULL) {
        return -5001;  /* librenidaq: bad arguments (no CI channel) */
    }
    if (samps_per_chan_read != NULL) {
        *samps_per_chan_read = 0;
    }
    int32_t n = samples_per_channel <= 0 ? 1 : samples_per_channel;
    if (n > 1) {
        /* Only the scalar read (n=1, the Task.read() path) is captured;
         * buffered counter reads have no grammar evidence. */
        return -5005;  /* librenidaq: uncaptured task template */
    }
    if (!usb_mode()) {
        if (array_size > 0) {
            data[0] = 0.0;
        }
        if (samps_per_chan_read != NULL) {
            *samps_per_chan_read = 1;
        }
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    if (!ts->ci_started) {
        if (nidaq_usb6009_ci_start(dev) != 0) {
            return -5007;  /* librenidaq: CI transport error */
        }
        ts->ci_started = 1;
    }
    uint32_t count = 0;
    if (nidaq_usb6009_ci_read_count(dev, &count) != 0) {
        return -5007;  /* librenidaq: CI transport error */
    }
    if (array_size > 0) {
        data[0] = (double)count;
    }
    if (samps_per_chan_read != NULL) {
        *samps_per_chan_read = 1;
    }
    return 0;
}""",
    "DAQmxReadDigitalU32": """EXPORT int32_t DAQmxReadDigitalU32(
    void *task, int32_t samples_per_channel, double timeout,
    int32_t fill_mode, uint32_t *data, uint32_t array_size,
    int32_t *read, uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadDigitalU32");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_di == 0 || data == NULL) {
        return -5001;  /* librenidaq: bad arguments (no DI channel) */
    }
    if (!usb_mode()) {
        if (data != NULL && array_size > 0) {
            memset(data, 0, (size_t)array_size * sizeof(*data));
        }
        if (read != NULL) {
            *read = 0;
        }
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->di_chans, ts->n_di);
    if (!ts->started) {
        int rc = lr_dio_di_start(dev, mask);
        if (rc != 0) {
            return rc;
        }
        ts->started = 1;
    }
    uint32_t want = samples_per_channel < 0
        ? 1u : (uint32_t)samples_per_channel;
    if (ts->n_di > 0 && (size_t)want * ts->n_di > array_size) {
        want = (uint32_t)(array_size / ts->n_di);
    }
    uint32_t n = 0;
    for (; n < want; n++) {
        uint8_t v = 0;
        if (nidaq_usb6009_dio_read_port(dev, &v) != 0) {
            break;
        }
        for (uint32_t c = 0; c < ts->n_di; c++) {
            uint8_t lm = lr_dio_lines_mask(&ts->di_chans[c], 1);
            if (fill_mode == 0) {          /* GROUP_BY_CHANNEL */
                data[(size_t)c * want + n] = v & lm;
            } else {                       /* GROUP_BY_SCAN_NUMBER */
                data[(size_t)n * ts->n_di + c] = v & lm;
            }
        }
    }
    if (read != NULL) {
        *read = (int32_t)n;
    }
    return n == want ? 0 : -5007;
}""",
    "DAQmxWriteDigitalLines": """EXPORT int32_t DAQmxWriteDigitalLines(
    void *task, int32_t samples_per_channel, uint32_t auto_start,
    double timeout, int32_t data_layout, const uint8_t *data,
    int32_t *written, uint32_t *reserved)
{
    /* ABI (nidaqmx-python write_digital_lines argtypes): no array-size
     * parameter -- the caller must supply n * lines_per_chan booleans
     * (real DAQmx contract). An earlier array_size slot here swallowed
     * the *written pointer (writes landed on the wire but reported 0,
     * found in round 7). */
    (void)timeout;
    (void)data_layout;
    (void)reserved;
    log_call("DAQmxWriteDigitalLines");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_do == 0 || data == NULL) {
        return -5001;  /* librenidaq: bad arguments (no DO channel) */
    }
    if (written != NULL) {
        *written = 0;
    }
    if (!usb_mode()) {
        if (written != NULL) {
            *written = samples_per_channel;
        }
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->do_chans, ts->n_do);
    uint32_t n_lines = 0;
    for (uint32_t c = 0; c < ts->n_do; c++) {
        n_lines += (uint32_t)__builtin_popcount(lr_dio_lines_mask(
            &ts->do_chans[c], 1));
    }
    if (n_lines == 0) {
        n_lines = 1;
    }
    int32_t n = samples_per_channel <= 0 ? 1 : samples_per_channel;
    size_t max_idx = (size_t)n * n_lines;  /* caller contract: n*n_lines */
    if (!auto_start && !ts->started && !ts->timing_set) {
        return -200846;  /* NI: on-demand write to stopped task */
    }
    for (int32_t i = 0; i < n; i++) {
        uint32_t packed = 0;
        uint32_t line = 0;
        for (uint32_t c = 0; c < ts->n_do; c++) {
            uint8_t lm = lr_dio_lines_mask(&ts->do_chans[c], 1);
            for (int b = 0; b < 8; b++) {
                if (!(lm & (1u << b))) {
                    continue;
                }
                /* Bool-lines layout: one bool per line per sample (nidaqmx
                 * passes exactly n * n_lines elements; identical for both
                 * data layouts within our single-channel captured scope). */
                size_t idx = (size_t)i * n_lines + line;
                if (idx < max_idx && data[idx]) {
                    packed |= 1u << b;
                }
                line++;
            }
        }
        if (lr_dio_scalar_write(dev, mask, packed, ts->started) != 0) {
            return -5007;  /* librenidaq: DIO transport error */
        }
        ts->started = 1;
    }
    if (written != NULL) {
        *written = n;
    }
    return 0;
}""",
    "DAQmxReadDigitalLines": """EXPORT int32_t DAQmxReadDigitalLines(
    void *task, int32_t samples_per_channel, double timeout,
    int32_t fill_mode, uint8_t *data, uint32_t array_size,
    int32_t *samps_per_chan_read, int32_t *num_bytes_per_samp,
    uint32_t *reserved)
{
    (void)timeout;
    (void)reserved;
    log_call("DAQmxReadDigitalLines");
    lr_task *ts = task_lookup(task);
    if (ts == NULL || ts->n_di == 0 || data == NULL) {
        return -5001;  /* librenidaq: bad arguments (no DI channel) */
    }
    if (data != NULL && array_size > 0) {
        memset(data, 0, (size_t)array_size);
    }
    if (num_bytes_per_samp != NULL) {
        *num_bytes_per_samp = (int32_t)ts->n_di;
    }
    if (samps_per_chan_read != NULL) {
        *samps_per_chan_read = 0;
    }
    if (!usb_mode()) {
        return 0;
    }
    nidaq_usb6009 *dev = usb_open();
    if (dev == NULL) {
        return -5002;  /* librenidaq: USB-6009 not available */
    }
    uint8_t mask = lr_dio_lines_mask(ts->di_chans, ts->n_di);
    if (!ts->started) {
        int rc = lr_dio_di_start(dev, mask);
        if (rc != 0) {
            return rc;
        }
        ts->started = 1;
    }
    uint32_t per = ts->n_di ? ts->n_di : 1u;
    uint32_t want = samples_per_channel < 0
        ? (uint32_t)(array_size / per) : (uint32_t)samples_per_channel;
    if ((size_t)want * per > array_size) {
        want = (uint32_t)(array_size / per);
    }
    if (want > (uint32_t)INT32_MAX) {
        want = (uint32_t)INT32_MAX;
    }
    int32_t n = (int32_t)want;
    int32_t done = 0;
    for (; done < n; done++) {
        uint8_t v = 0;
        if (nidaq_usb6009_dio_read_port(dev, &v) != 0) {
            break;
        }
        for (uint32_t c = 0; c < ts->n_di; c++) {
            uint8_t lm = lr_dio_lines_mask(&ts->di_chans[c], 1);
            if (fill_mode == 0) {          /* GROUP_BY_CHANNEL */
                data[(size_t)c * (uint32_t)n + (uint32_t)done] =
                    (uint8_t)((v & lm) != 0);
            } else {                       /* GROUP_BY_SCAN_NUMBER */
                data[(size_t)done * ts->n_di + c] =
                    (uint8_t)((v & lm) != 0);
            }
        }
    }
    if (samps_per_chan_read != NULL) {
        *samps_per_chan_read = done;
    }
    return done == n ? 0 : -5007;
}""",
}


def symbols_from_install() -> list[str]:
    try:
        import nidaqmx  # noqa: F401
    except ImportError:
        print("nidaqmx is not importable in this interpreter", file=sys.stderr)
        raise SystemExit(1)

    import inspect

    root = pathlib.Path(inspect.getfile(nidaqmx)).parent
    found: set[str] = set()
    pattern = re.compile(r"(?:cdll|windll)\.(DAQmx[A-Za-z0-9_]+)")
    for path in root.rglob("*.py"):
        found.update(pattern.findall(path.read_text(errors="replace")))
    return sorted(found)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-install", action="store_true",
                        help="regenerate data/nidaqmx-symbols.txt from an installed nidaqmx")
    args = parser.parse_args()

    if args.from_install:
        names = symbols_from_install()
        SYMBOLS.write_text("\n".join(names) + "\n")
        print(f"wrote {len(names)} symbols to {SYMBOLS}")
    else:
        names = [line.strip() for line in SYMBOLS.read_text().splitlines() if line.strip()]

    body = []
    for name in names:
        if name in SPECIAL:
            body.append(SPECIAL[name])
        else:
            body.append(
                f"EXPORT int32_t {name}(void)\n"
                f"{{\n"
                f'    log_call("{name}");\n'
                f"    return default_rc();\n"
                f"}}"
            )

    source = f"""// SPDX-License-Identifier: MIT
// Generated by tools/gen_stub.py -- do not edit by hand.
// Clean-room ABI logging shim for nidaqmx-python.  It exports the C symbol
// names referenced by the open-source Python wrapper and records call order.
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define EXPORT __attribute__((visibility("default")))

static char last_created_chan[256] = "Dev1/ao0";
static int32_t last_created_chan_type = 10102;  /* ChannelType.ANALOG_OUTPUT */

/* ---- Task state machine (docs/technical/parity.md round 1) -------------------------
 * Real per-task state: channels, sample-clock timing, started flag. Task
 * handles are unique ('LRNI' base + slot index) instead of one sentinel. */
#define LR_MAX_TASKS 8
#define LR_MAX_CHANS 8
#define LR_CHAN_LEN 16
#define LR_TASK_BASE 0x4C524E49UL  /* 'LRNI' */

typedef struct {{
    int used;
    int started;
    char ai_chans[LR_MAX_CHANS][LR_CHAN_LEN];  /* short names: "ai0", ... */
    uint32_t n_ai;
    char ao_chans[LR_MAX_CHANS][LR_CHAN_LEN];
    uint32_t n_ao;
    char di_chans[LR_MAX_CHANS][LR_CHAN_LEN];  /* "port0", "line0:3", ... */
    uint32_t n_di;
    char do_chans[LR_MAX_CHANS][LR_CHAN_LEN];
    uint32_t n_do;
    int timing_set;             /* DAQmxCfgSampClkTiming seen */
    double rate;
    int32_t active_edge;
    int32_t sample_mode;        /* 10178 finite, 10123 continuous */
    uint64_t samps_per_chan;
    int32_t read_relative_to;   /* default 10428 MOST_RECENT_SAMPLE */
    int32_t read_overwrite;     /* default 10252 OVERWRITE_UNREAD_SAMPLES */
    int32_t read_auto_start;
    int32_t write_relative_to;  /* default 10428 */
    int trig_set;               /* DAQmxCfgDigEdgeStartTrig seen */
    char trig_src[64];          /* trigger terminal, as passed */
    int32_t trig_edge;          /* 10280 Edge.RISING, 10171 Edge.FALLING */
    int armed;                  /* StartTask armed a triggered AI task */
    double ao_min;              /* requested AO range (host-side only) */
    double ao_max;              /* enforced lazily at the first write */
    int ci_set;                 /* DAQmxCreateCICountEdgesChan seen */
    char ci_chan[LR_CHAN_LEN];  /* short name: "ctr0" */
    int32_t ci_edge;            /* 10171 Edge.FALLING (device: only) */
    int32_t ci_dir;             /* 10128 CountDirection.COUNT_UP (only) */
    uint32_t ci_init;           /* initial count (host-stored) */
    char ci_src[64];            /* count source terminal, /Dev1/PFI0 */
    int ci_started;             /* start pair sent to the device */
}} lr_task;

static lr_task lr_tasks[LR_MAX_TASKS];

static lr_task *task_lookup(void *task)
{{
    uintptr_t v = (uintptr_t)task;
    if (v < LR_TASK_BASE || v >= LR_TASK_BASE + LR_MAX_TASKS) {{
        return NULL;
    }}
    lr_task *ts = &lr_tasks[v - LR_TASK_BASE];
    return ts->used ? ts : NULL;
}}

/* Physical channel "Dev1/ai3" -> "ai3". */
static void chan_short_name(const char *physical, char *out, size_t outlen)
{{
    const char *slash = physical != NULL ? strrchr(physical, '/') : NULL;
    snprintf(out, outlen, "%s", slash != NULL ? slash + 1
                                              : (physical ? physical : ""));
}}

/* Trailing numeric index of names like "ai3", or -1. */
static int chan_index(const char *chan)
{{
    size_t n = chan != NULL ? strlen(chan) : 0;
    while (n > 0 && chan[n - 1] >= '0' && chan[n - 1] <= '9') {{
        n--;
    }}
    if (n == 0 || chan[n] == '\\0') {{
        return -1;
    }}
    return atoi(chan + n);
}}

/* Expand a "DevX/ai0:2" colon range into successive channel entries.
 * Host-side state tracking only; descending ranges are not supported. */
static int add_range_token(const char *tok,
                           char chans[][LR_CHAN_LEN], uint32_t *count)
{{
    const char *slash = strrchr(tok, '/');
    const char *seg = slash != NULL ? slash + 1 : tok;
    const char *colon = strchr(seg, ':');
    if (colon == NULL) {{
        return 0;  /* not a range */
    }}
    const char *p = colon;                 /* digits before ':' */
    while (p > seg && p[-1] >= '0' && p[-1] <= '9') {{
        p--;
    }}
    if (p == colon) {{
        return 0;
    }}
    const char *q = colon + 1;             /* digits after ':' to end */
    while (*q >= '0' && *q <= '9') {{
        q++;
    }}
    if (*q != '\\0') {{
        return 0;
    }}
    int lo = atoi(p);
    int hi = atoi(colon + 1);
    if (lo > hi || hi - lo + 1 > 64) {{
        return 0;
    }}
    size_t base_len = (size_t)(p - seg);   /* short-name prefix length */
    for (int i = lo; i <= hi && *count < LR_MAX_CHANS; i++) {{
        char full[LR_CHAN_LEN];
        snprintf(full, sizeof(full), "%.*s%d", (int)base_len, seg, i);
        chan_short_name(full, chans[(*count)++], LR_CHAN_LEN);
    }}
    return 1;
}}

/* Virtual channel name for DI/DO "channels to read" output: nidaqmx's
 * unflatten expands colon ranges, so a CHAN_FOR_ALL_LINES group ("line0:3")
 * is reported as its first line ("line0") -- one channel, like real DAQmx. */
static void lr_dio_report_name(const char *c, char *out, size_t outlen)
{{
    const char *colon = c != NULL ? strchr(c, ':') : NULL;
    snprintf(out, outlen, "%.*s",
             colon != NULL ? (int)(colon - c) : (int)strlen(c ? c : ""),
             c != NULL ? c : "");
}}

/* Comma-separated physical channel list -> short-name entries. */
static void task_add_chan(const char *physical,
                          char chans[][LR_CHAN_LEN], uint32_t *count)
{{
    char copy[256];
    char *tok;
    if (physical == NULL) {{
        return;
    }}
    snprintf(copy, sizeof(copy), "%s", physical);
    for (tok = strtok(copy, ","); tok != NULL && *count < LR_MAX_CHANS;
         tok = strtok(NULL, ",")) {{
        while (*tok == ' ') {{
            tok++;
        }}
        if (!add_range_token(tok, chans, count)) {{
            chan_short_name(tok, chans[(*count)++], LR_CHAN_LEN);
        }}
    }}
}}

/* Empirical ai0 loopback fit (docs/technical/wire-protocol.md). LIBRENIDAQ_AI_RAW=1
 * returns raw codes; LIBRENIDAQ_AI_SCALE overrides the slope. */
static double lr_ai_code_to_volts(int16_t code)
{{
    double slope = 1571.227;
    double intercept = -16677.86;
    const char *s = getenv("LIBRENIDAQ_AI_SCALE");
    if (s != NULL) {{
        slope = strtod(s, NULL);
    }}
    s = getenv("LIBRENIDAQ_AI_RAW");
    if (s != NULL && s[0] == '1') {{
        return (double)code;
    }}
    return ((double)code - intercept) / slope;
}}

/* Timed AI runs only against the captured finite templates: 1-channel
 * (ai0 or ai1, ai1ch.pcapng) and 2-channel (ai0:ai1, ai.pcapng). */
static int lr_timed_template_ok(const lr_task *ts)
{{
    if (ts->n_ai == 1) {{
        return strcmp(ts->ai_chans[0], "ai0") == 0
            || strcmp(ts->ai_chans[0], "ai1") == 0;
    }}
    return ts->n_ai == 2
        && strcmp(ts->ai_chans[0], "ai0") == 0
        && strcmp(ts->ai_chans[1], "ai1") == 0;
}}

/* ---- Optional real transport (Phase 2), enabled by LIBRENIDAQ_USB=1 ------
 * Routes AO/AI calls through the clean-room libusb layer in usb6009.c using
 * the framed command templates verified in artifacts/usb6009-win-vm-daqmx. */
#include "usb6009.h"

static int usb_mode(void)
{{
    const char *s = getenv("LIBRENIDAQ_USB");
    return s != NULL && s[0] == '1';
}}

static nidaq_usb6009 *usb_open(void)
{{
    static nidaq_usb6009 *dev;
    static int tried;
    if (!tried) {{
        tried = 1;
        if (nidaq_usb6009_open(&dev) != 0) {{
            dev = NULL;
        }}
    }}
    return dev;
}}

/* ---- Digital I/O state (dio.pcapng) --------------------------------------
 * Direction and output-register state are host-side bookkeeping for the
 * single USB-6009 port0; the wire carries whole-port commands only. */
static uint8_t lr_dio_dir;   /* bit i = line i is an output */
static uint8_t lr_dio_out;   /* last written output register */

/* Short channel names ("port0", "line0:3") -> port0 line mask.  The
 * USB-6009 has one DIO port, so bare "portN" spans all 8 lines. */
static uint8_t lr_dio_lines_mask(char chans[][LR_CHAN_LEN], uint32_t n)
{{
    uint8_t mask = 0;
    for (uint32_t i = 0; i < n; i++) {{
        const char *c = chans[i];
        if (strncmp(c, "port", 4) == 0) {{
            return 0xff;
        }}
        if (strncmp(c, "line", 4) != 0) {{
            continue;
        }}
        int lo = atoi(c + 4);
        const char *colon = strchr(c + 4, ':');
        int hi = colon != NULL ? atoi(colon + 1) : lo;
        for (int b = lo; b <= hi && b < 8; b++) {{
            mask |= (uint8_t)(1u << b);
        }}
    }}
    return mask;
}}

/* DO task start preamble (dio.pcapng frames 1616-1626): read the port,
 * write the read value back (output register init), then set the DO lines
 * as outputs. */
static int lr_dio_do_start(nidaq_usb6009 *dev, uint8_t mask)
{{
    uint8_t v = 0;
    int rc = nidaq_usb6009_dio_read_port(dev, &v);
    if (rc != 0) {{
        return -5007;  /* librenidaq: DIO transport error */
    }}
    /* Round-7 fix (digtrig.pcapng frames 469-483): the preamble's
     * write-back is the port read masked to the task's lines (0x01 for a
     * line0 task, the whole byte for a port task), not the raw read. */
    rc = nidaq_usb6009_dio_write_port(dev, (uint8_t)(v & mask));
    if (rc != 0) {{
        return -5007;
    }}
    lr_dio_out = v & mask;
    uint8_t nd = lr_dio_dir | mask;
    if (nd != lr_dio_dir) {{
        rc = nidaq_usb6009_dio_set_dir(dev, nd);
        if (rc != 0) {{
            return -5007;
        }}
        lr_dio_dir = nd;
    }}
    return 0;
}}

/* DI task start: DI lines become inputs, everything else unchanged
 * (dio.pcapng frame 1648: dir ff -> f0 for lines 0:3; a start that would
 * not change the direction sends nothing, frame 1656). */
static int lr_dio_di_start(nidaq_usb6009 *dev, uint8_t mask)
{{
    uint8_t nd = lr_dio_dir & (uint8_t)~mask;
    if (nd == lr_dio_dir) {{
        return 0;
    }}
    int rc = nidaq_usb6009_dio_set_dir(dev, nd);
    if (rc != 0) {{
        return -5007;
    }}
    lr_dio_dir = nd;
    return 0;
}}

/* Captured scalar write flow (frames 1628-1644): a write to an already
 * started task is preceded by a port read; the starting write relies on
 * the preamble's read.  Line-scoped writes merge into the output
 * register host-side before the whole-port write command. */
static int lr_dio_scalar_write(nidaq_usb6009 *dev, uint8_t mask,
                               uint32_t value, int started_before)
{{
    if (!started_before) {{
        int rc = lr_dio_do_start(dev, mask);
        if (rc != 0) {{
            return rc;
        }}
    }} else {{
        uint8_t cur = 0;
        if (nidaq_usb6009_dio_read_port(dev, &cur) != 0) {{
            return -5007;
        }}
    }}
    uint8_t out = (uint8_t)((lr_dio_out & (uint8_t)~mask)
                            | (value & mask));
    if (nidaq_usb6009_dio_write_port(dev, out) != 0) {{
        return -5007;
    }}
    lr_dio_out = out;
    return 0;
}}

/* Shared task lifecycle bodies (issue #29): every entry point that starts or
 * stops a task must apply the same side effects -- DAQmxStartTask and
 * DAQmxTaskControl(TASK_START) alike run the trigger-source validation, the
 * armed-AI configuration/arm, the DO/DI start preambles, the CI start and
 * the continuous-AI start; DAQmxStopTask and DAQmxTaskControl(TASK_STOP or
 * TASK_ABORT) alike run the CI stop, the armed teardown, the continuous-AI
 * stop and the matching host-state resets. Host and device state must stay
 * in lockstep whichever API drives the transition. */
static int32_t task_start(lr_task *ts)
{{
    if (ts->trig_set && strcmp(ts->trig_src, "/Dev1/PFI0") != 0) {{
        /* digtrig2.pcapng: start-trigger routing is validated host-side;
         * every terminal except /Dev1/PFI0 fails with -89120 ("source
         * terminal to be routed could not be found") and the device sees
         * no traffic at all. */
        return -89120;
    }}
    int started_before = ts->started;
    ts->started = 1;
    if (usb_mode()) {{
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {{
            return -5002;
        }}
        if (!started_before && ts->trig_set) {{
            /* Round 7 (digtrig2.pcapng): an armed task starts by sending
             * the whole timed config chain, then the 10-byte arm command
             * (01 14 ... edge) instead of the 6-byte start (01 13), and
             * WITHOUT the EP2 stream-prep command (01 0a) -- the device
             * waits for the PFI0 edge. Only the finite timed-AI template
             * is captured. */
            if (ts->n_ai > 0 && ts->timing_set && ts->sample_mode == 10178
                && lr_timed_template_ok(ts)) {{
                unsigned chan_lo = 0;
                if (ts->n_ai == 1) {{
                    chan_lo = (unsigned)(ts->ai_chans[0][2] - '0');
                }}
                int src = nidaq_usb6009_ai_timed_arm(
                    dev, (unsigned)ts->rate, (unsigned)ts->n_ai, chan_lo,
                    (unsigned)ts->samps_per_chan,
                    ts->trig_edge == 10171 /* Edge.FALLING */);
                if (src != 0) {{
                    return src == -6 ? -5004 : (src == -2 ? -5005 : -5003);
                }}
                ts->armed = 1;
            }} else {{
                return -5005;  /* trigger on an uncaptured task template */
            }}
        }}
        if (!started_before && ts->n_do > 0) {{
            /* DO start preamble (dio.pcapng frames 1616-1626). */
            uint8_t mask = lr_dio_lines_mask(ts->do_chans, ts->n_do);
            int rc = lr_dio_do_start(dev, mask);
            if (rc != 0) {{
                return rc;
            }}
        }}
        if (!started_before && ts->n_di > 0) {{
            uint8_t mask = lr_dio_lines_mask(ts->di_chans, ts->n_di);
            int rc = lr_dio_di_start(dev, mask);
            if (rc != 0) {{
                return rc;
            }}
        }}
        if (ts->ci_set && !ts->ci_started) {{
            /* Round 8 (ci.pcapng): on-demand counter start = the 10-byte
             * arm 01 0f 02 20 ... then the 6-byte go 01 09 02 20. */
            if (nidaq_usb6009_ci_start(dev) != 0) {{
                return -5007;  /* librenidaq: CI transport error */
            }}
            ts->ci_started = 1;
        }}
        if (ts->timing_set && ts->sample_mode == 10123 &&
            ts->n_ai > 0 && lr_timed_template_ok(ts)) {{
            /* Continuous AI: arming happens at start (aicont.pcapng grammar);
             * ReadAnalogF64 lazily starts only if this didn't happen. */
            if (!nidaq_usb6009_cont_active(dev)) {{
                unsigned chan_lo = 0;
                if (ts->n_ai == 1) {{
                    chan_lo = (unsigned)(ts->ai_chans[0][2] - '0');
                }}
                int src = nidaq_usb6009_ai_cont_start(
                    dev, (unsigned)ts->rate, (unsigned)ts->n_ai, chan_lo);
                if (src != 0) {{
                    return src == -6 ? -5004 : (src == -2 ? -5005 : -5003);
                }}
            }}
        }}
    }}
    return 0;
}}

static void task_stop(lr_task *ts)
{{
    int ci_was = ts->ci_started;
    ts->started = 0;
    ts->armed = 0;
    ts->ci_started = 0;
    if (usb_mode()) {{
        nidaq_usb6009 *dev = usb_open();
        if (dev != NULL) {{
            if (ci_was) {{
                /* Round 8 (ci.pcapng): counter stop is the single 6-byte
                 * 01 0c 02 20 (no 01 0b, no delayed 01 0d). */
                nidaq_usb6009_ci_stop(dev);
            }} else if (nidaq_usb6009_ai_armed_active(dev)) {{
                /* Round 7: armed teardown = captured postamble with the
                 * 2.0 s gap before 01 0d (digtrig2.pcapng). */
                nidaq_usb6009_ai_armed_teardown(dev);
            }} else if (nidaq_usb6009_cont_active(dev)) {{
                nidaq_usb6009_ai_cont_stop(dev);
            }}
        }}
    }}
}}

static const char *log_path(void)
{{
    const char *p = getenv("LIBRENIDAQ_LOG");
    return p != NULL ? p : "/tmp/librenidaq.log";
}}

static void log_call(const char *name)
{{
    FILE *f = fopen(log_path(), "a");
    if (f == NULL) {{
        return;
    }}
    fprintf(f, "%s\\n", name);
    fclose(f);
}}

static void log_call_attr(const char *name, int32_t attribute)
{{
    FILE *f = fopen(log_path(), "a");
    if (f == NULL) {{
        return;
    }}
    fprintf(f, "%s(0x%X)\\n", name, (unsigned int)attribute);
    fclose(f);
}}

static int32_t default_rc(void)
{{
    const char *s = getenv("LIBRENIDAQ_RC");
    if (s != NULL) {{
        return (int32_t)strtol(s, NULL, 0);
    }}
    return -200077;  /* generic "unsupported in stub" status */
}}

static int32_t write_string_attribute(char *buffer, int buffer_size, const char *value)
{{
    uint32_t needed = (uint32_t)strlen(value) + 1;
    if (buffer == NULL || buffer_size <= 0) {{
        return (int32_t)needed;  /* size query: no write, report required size */
    }}
    if ((uint32_t)buffer_size < needed) {{
        return -200228;  /* BUFFER_TOO_SMALL_FOR_STRING */
    }}
    memcpy(buffer, value, needed);
    return 0;
}}

/* String device/channel attribute: buffer size arrives as the next vararg
 * after `value` in the caller's argument list. */
#define STRING_ATTR_VA(value, text) \\
    do {{ \\
        int lr_bufsz; \\
        va_list lr_args; \\
        va_start(lr_args, value); \\
        lr_bufsz = va_arg(lr_args, int); \\
        va_end(lr_args); \\
        return write_string_attribute((char *)(value), lr_bufsz, (text)); \\
    }} while (0)

/* NI-DAQmx error-string convention: a NULL buffer or size 0 queries the
 * required size (returned positively); a too-small buffer still receives a
 * truncated string but the call returns the required size. */
static int32_t write_error_string(char *buffer, uint32_t buffer_size,
                                  const char *value)
{{
    uint32_t needed = (uint32_t)strlen(value) + 1;
    if (buffer == NULL || buffer_size == 0) {{
        return (int32_t)needed;
    }}
    snprintf(buffer, buffer_size, "%s", value);
    if (buffer_size < needed) {{
        return (int32_t)needed;
    }}
    return 0;
}}

{chr(10).join(body)}
"""
    OUTPUT.write_text(source)
    print(f"wrote {len(names)} stubs to {OUTPUT}")


if __name__ == "__main__":
    main()
