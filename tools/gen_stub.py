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
    if (task != NULL) {
        *task = (void *)0x4C524E49UL;  /* 'LRNI' sentinel */
    }
    return 0;
}""",
    "DAQmxClearTask": """EXPORT int32_t DAQmxClearTask(void *task)
{
    (void)task;
    log_call("DAQmxClearTask");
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
    case 0x1273:  /* channel names */
    case 0x230E: {  /* device names */
        int buffer_size;
        va_list args;
        const char *text = attribute == 0x1276 ? "librenidaq-task" : attribute == 0x230E ? "Dev1" : last_created_chan;
        va_start(args, value);
        buffer_size = va_arg(args, int);
        va_end(args);
        return write_string_attribute((char *)value, buffer_size, text);
    }
    case 0x2181:  /* number of channels */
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
    if (attribute == 0x187F) {  /* channel type */
        *(int32_t *)value = last_created_chan_type;
        return 0;
    }
    if (attribute == 0x695 && last_created_chan_type == 10100) {  /* AI measurement type */
        *(int32_t *)value = 10322;  /* UsageTypeAI.VOLTAGE */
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
        return write_string_attribute((char *)value, buffer_size, last_created_chan);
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
    (void)task;
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10102;  /* ChannelType.ANALOG_OUTPUT */
    (void)name;
    (void)min_val;
    (void)max_val;
    (void)units;
    (void)scale;
    log_call("DAQmxCreateAOVoltageChan");
    return 0;
}""",
    "DAQmxCreateAIVoltageChan": """EXPORT int32_t DAQmxCreateAIVoltageChan(
    void *task, const char *physical_channel, const char *name,
    double min_val, double max_val, int32_t units, const char *scale)
{
    (void)task;
    if (physical_channel != NULL) {
        snprintf(last_created_chan, sizeof(last_created_chan), "%s", physical_channel);
    }
    last_created_chan_type = 10100;  /* ChannelType.ANALOG_INPUT */
    (void)name;
    (void)min_val;
    (void)max_val;
    (void)units;
    (void)scale;
    log_call("DAQmxCreateAIVoltageChan");
    return 0;
}""",
    "DAQmxCfgSampClkTiming": """EXPORT int32_t DAQmxCfgSampClkTiming(
    void *task, const char *source, double rate, int32_t active_edge,
    int32_t sample_mode, uint64_t samples_per_channel)
{
    (void)task;
    (void)source;
    (void)rate;
    (void)active_edge;
    (void)sample_mode;
    (void)samples_per_channel;
    log_call("DAQmxCfgSampClkTiming");
    return 0;
}""",
    "DAQmxWriteAnalogF64": """EXPORT int32_t DAQmxWriteAnalogF64(
    void *task, int32_t samples_per_channel, uint32_t auto_start,
    double timeout, int32_t data_layout, const double *data,
    int32_t *written, uint32_t *reserved)
{
    (void)task;
    (void)auto_start;
    (void)timeout;
    (void)data_layout;
    (void)reserved;
    log_call("DAQmxWriteAnalogF64");
    if (usb_mode()) {
        if (data == NULL || samples_per_channel <= 0) {
            return -5001;  /* librenidaq: bad arguments */
        }
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        /* On-demand single-sample writes per captured frame template. */
        int32_t w = 0;
        for (int32_t i = 0; i < samples_per_channel; i++) {
            int rc = nidaq_usb6009_ao_write(dev, 0, data[i], NULL);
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
    if (usb_mode()) {
        nidaq_usb6009 *dev = usb_open();
        if (dev == NULL) {
            return -5002;  /* librenidaq: USB-6009 not available */
        }
        /* On-demand reads: one captured command template per sample.
         * Conversion: empirical ao0->ai0 loopback fit (see
         * docs/phase2-transport.md, loopback-sweep.txt). Set
         * LIBRENIDAQ_AI_RAW=1 to bypass it and return raw ADC codes,
         * or LIBRENIDAQ_AI_SCALE to replace the slope. */
        double slope = 1571.227;
        double intercept = -16677.86;
        int raw_mode = 0;
        const char *s = getenv("LIBRENIDAQ_AI_SCALE");
        if (s != NULL) {
            slope = strtod(s, NULL);
        }
        s = getenv("LIBRENIDAQ_AI_RAW");
        raw_mode = s != NULL && s[0] == '1';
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
            data[n] = raw_mode
                ? (double)(int16_t)code
                : ((double)(int16_t)code - intercept) / slope;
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
    "DAQmxStartTask": """EXPORT int32_t DAQmxStartTask(void *task)
{
    (void)task;
    log_call("DAQmxStartTask");
    return 0;
}""",
    "DAQmxStopTask": """EXPORT int32_t DAQmxStopTask(void *task)
{
    (void)task;
    log_call("DAQmxStopTask");
    return 0;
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
