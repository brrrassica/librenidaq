/* SPDX-License-Identifier: MIT */
#include "usb6009.h"

#include <libusb-1.0/libusb.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct nidaq_usb6009 {
    libusb_context *ctx;
    libusb_device_handle *handle;
    int claimed;
    int detached;
};

int nidaq_usb6009_open(nidaq_usb6009 **out)
{
    if (out == NULL) {
        return -1;
    }
    *out = NULL;

    nidaq_usb6009 *dev = (nidaq_usb6009 *)calloc(1, sizeof(*dev));
    if (dev == NULL) {
        return -1;
    }

    int rc = libusb_init(&dev->ctx);
    if (rc != 0) {
        free(dev);
        return rc;
    }

    dev->handle = libusb_open_device_with_vid_pid(dev->ctx, NIDAQ_USB_VID, NIDAQ_USB6009_PID);
    if (dev->handle == NULL) {
        libusb_exit(dev->ctx);
        free(dev);
        return -100;  /* device not found / cannot open */
    }

    if (libusb_kernel_driver_active(dev->handle, NIDAQ_USB6009_IFACE) == 1) {
        if (libusb_detach_kernel_driver(dev->handle, NIDAQ_USB6009_IFACE) == 0) {
            dev->detached = 1;
        }
    }

    rc = libusb_claim_interface(dev->handle, NIDAQ_USB6009_IFACE);
    if (rc == 0) {
        dev->claimed = 1;
    } else {
        /* Read-only operations (descriptors) still work without the claim. */
        dev->claimed = 0;
    }

    /* Empirically (loopback experiments 2026-12-07): an AO on-demand write
     * issued immediately after interface claim is ignored by the device
     * (ai0 loopback still reads ~0 V); either a >=300 ms settle after open
     * or a second write makes writes take effect. NI's driver masks this
     * with its multi-second EEPROM calibration sweep at open. Settle here. */
    usleep(300000);

    *out = dev;
    return 0;
}

int nidaq_usb6009_get_info(nidaq_usb6009 *dev, nidaq_usb6009_info *info)
{
    if (dev == NULL || info == NULL || dev->handle == NULL) {
        return -1;
    }
    memset(info, 0, sizeof(*info));

    libusb_device *usb_dev = libusb_get_device(dev->handle);
    struct libusb_device_descriptor d;
    if (libusb_get_device_descriptor(usb_dev, &d) != 0) {
        return -2;
    }

    info->vid = d.idVendor;
    info->pid = d.idProduct;
    info->bcd_usb = d.bcdUSB;
    info->bcd_device = d.bcdDevice;
    info->speed = libusb_get_device_speed(usb_dev);

    struct libusb_config_descriptor *cfg = NULL;
    if (libusb_get_active_config_descriptor(usb_dev, &cfg) == 0 && cfg != NULL) {
        info->num_interfaces = cfg->bNumInterfaces;
        if (cfg->bNumInterfaces > NIDAQ_USB6009_IFACE) {
            info->num_endpoints_iface0 = cfg->interface[NIDAQ_USB6009_IFACE].altsetting[0].bNumEndpoints;
        }
        libusb_free_config_descriptor(cfg);
    }

    unsigned char s[256];
    int n;
    if (d.iManufacturer &&
        (n = libusb_get_string_descriptor_ascii(dev->handle, d.iManufacturer, s, sizeof(s))) > 0) {
        snprintf(info->manufacturer, sizeof(info->manufacturer), "%.*s", n, (char *)s);
    }
    if (d.iProduct &&
        (n = libusb_get_string_descriptor_ascii(dev->handle, d.iProduct, s, sizeof(s))) > 0) {
        snprintf(info->product, sizeof(info->product), "%.*s", n, (char *)s);
    }
    if (d.iSerialNumber &&
        (n = libusb_get_string_descriptor_ascii(dev->handle, d.iSerialNumber, s, sizeof(s))) > 0) {
        snprintf(info->serial, sizeof(info->serial), "%.*s", n, (char *)s);
    }
    return 0;
}

int nidaq_usb6009_control(nidaq_usb6009 *dev, uint8_t request_type, uint8_t request,
                          uint16_t value, uint16_t index, unsigned char *data,
                          uint16_t length, unsigned timeout_ms)
{
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    return libusb_control_transfer(dev->handle, request_type, request, value, index,
                                   data, length, timeout_ms);
}

int nidaq_usb6009_bulk(nidaq_usb6009 *dev, unsigned char endpoint, unsigned char *data,
                       int length, int *transferred, unsigned timeout_ms)
{
    if (dev == NULL || dev->handle == NULL || data == NULL) {
        return -1;
    }
    int xferred = 0;
    int rc = libusb_bulk_transfer(dev->handle, endpoint, data, length, &xferred, timeout_ms);
    if (transferred != NULL) {
        *transferred = xferred;
    }
    return rc == 0 ? xferred : rc;
}

void nidaq_usb6009_close(nidaq_usb6009 *dev)
{
    if (dev == NULL) {
        return;
    }
    if (dev->handle != NULL) {
        if (dev->claimed) {
            libusb_release_interface(dev->handle, NIDAQ_USB6009_IFACE);
        }
        if (dev->detached) {
            libusb_attach_kernel_driver(dev->handle, NIDAQ_USB6009_IFACE);
        }
        libusb_close(dev->handle);
    }
    if (dev->ctx != NULL) {
        libusb_exit(dev->ctx);
    }
    free(dev);
}

/* ---- Framed command layer (Phase 2) ------------------------------------ */

/* Wire timeout observed well above any device latency in captures. */
#define CMD_TIMEOUT_MS 1000
/* EP1 bulk max packet size (64 B, full-speed device). */
#define EP1_MAX_PACKET 64

/* Build and send a framed command: [u16 flags=1][u16 total][u16 total-4] +
 * payload. Payload must include the trailing status/param words as captured. */
static int send_framed(nidaq_usb6009 *dev, const uint8_t *payload, size_t len)
{
    if (dev == NULL || payload == NULL || len == 0 ||
        6 + len > EP1_MAX_PACKET) {
        return -1;
    }
    uint16_t total = (uint16_t)(6 + len);
    uint8_t frame[EP1_MAX_PACKET];
    frame[0] = 0x00; frame[1] = 0x01;                       /* flags */
    frame[2] = (uint8_t)(total >> 8); frame[3] = (uint8_t)total;
    frame[4] = (uint8_t)((total - 4) >> 8); frame[5] = (uint8_t)(total - 4);
    memcpy(frame + 6, payload, len);

    int transferred = 0;
    int rc = libusb_bulk_transfer(dev->handle, NIDAQ_USB6009_EP1_OUT, frame,
                                  (int)total, &transferred, CMD_TIMEOUT_MS);
    if (rc != 0 || transferred != (int)total) {
        return rc != 0 ? rc : -2;
    }
    return 0;
}

/* Read a framed response on EP1 IN. Verifies the length header; returns the
 * payload length or <0. payload buffer must hold len bytes. */
static int recv_framed(nidaq_usb6009 *dev, uint8_t *payload, size_t len)
{
    uint8_t frame[EP1_MAX_PACKET];
    int transferred = 0;
    int rc = libusb_bulk_transfer(dev->handle, NIDAQ_USB6009_EP1_IN, frame,
                                  sizeof(frame), &transferred, CMD_TIMEOUT_MS);
    if (rc != 0 || transferred < 6) {
        return rc != 0 ? rc : -2;
    }
    uint16_t flags = (uint16_t)((frame[0] << 8) | frame[1]);
    uint16_t total = (uint16_t)((frame[2] << 8) | frame[3]);
    uint16_t len2 = (uint16_t)((frame[4] << 8) | frame[5]);
    (void)flags;
    if (total != (uint16_t)transferred || len2 != (uint16_t)(total - 4)) {
        return -3;  /* header mismatch: not the verified frame grammar */
    }
    size_t plen = (size_t)total - 6;
    if (plen > len) {
        return -4;
    }
    memcpy(payload, frame + 6, plen);
    return (int)plen;
}

/* Standard ACK payload from the captures: 01 00 00 00 00 02. */
static const uint8_t ACK_PAYLOAD[6] = { 0x01, 0x00, 0x00, 0x00, 0x00, 0x02 };

int nidaq_usb6009_cmd(nidaq_usb6009 *dev, const uint8_t *payload, size_t len)
{
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    int rc = send_framed(dev, payload, len);
    if (rc != 0) {
        return rc;
    }
    uint8_t ack[EP1_MAX_PACKET];
    int n = recv_framed(dev, ack, sizeof(ack));
    if (n < 0) {
        return n;
    }
    if ((size_t)n != sizeof(ACK_PAYLOAD) ||
        memcmp(ack, ACK_PAYLOAD, sizeof(ACK_PAYLOAD)) != 0) {
        return -5;  /* unexpected ACK */
    }
    return 0;
}

int nidaq_usb6009_ao_write_raw(nidaq_usb6009 *dev, unsigned channel, uint16_t code)
{
    if (channel > 1) {
        return -1;
    }
    /* Captured template: 01 0e 02 21 [chan u16 BE] [code u16 BE] 00 00 */
    uint8_t payload[10] = { 0x01, 0x0e, 0x02, 0x21, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 };
    payload[4] = (uint8_t)(channel >> 8);
    payload[5] = (uint8_t)channel;
    payload[6] = (uint8_t)(code >> 8);
    payload[7] = (uint8_t)(code & 0xff);
    return nidaq_usb6009_cmd(dev, payload, sizeof(payload));
}

int nidaq_usb6009_ao_write(nidaq_usb6009 *dev, unsigned channel,
                           double volts, uint16_t *code_out)
{
    /* Empirical model from the captures (artifacts README): the observed
     * ao0 pairs fit code = 813.25*V - 9.25 (0 V -> -9, i.e. 0xfff7 with
     * offset calibration applied). Per-channel cal differs slightly
     * (ao1 @ 4 V -> 0x0c99 vs 3244 predicted): exact per-channel scaling
     * is NOT yet verified - refine with a loopback measurement. */
    static const double SLOPE = 813.25;
    static const double OFFSET = -9.25;
    double c = SLOPE * volts + OFFSET;
    if (c < -32768.0) {
        c = -32768.0;
    }
    if (c > 32767.0) {
        c = 32767.0;
    }
    uint16_t code = (uint16_t)(int16_t)(int)(c < 0 ? c - 0.5 : c + 0.5);
    int rc = nidaq_usb6009_ao_write_raw(dev, channel, code);
    if (rc == 0 && code_out != NULL) {
        *code_out = code;
    }
    return rc;
}

int nidaq_usb6009_ai_on_demand_raw(nidaq_usb6009 *dev, uint16_t *code)
{
    if (dev == NULL || dev->handle == NULL || code == NULL) {
        return -1;
    }
    /* Verbatim per-read command template from the captures
     * (ai.pcapng, first on-demand read at 12:07:30.998): task config
     * preamble, convert programming, start/stop, arm + fetch. */
    static const uint8_t TPL[][8] = {
        { 0x01, 0x0f, 0x02, 0x02, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x0e, 0x02, 0x02, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x10, 0x02, 0x02 },                             /* start of 22 B */
        { 0x01, 0x0e, 0x02, 0x00 },                             /* start of 10 B */
        { 0x01, 0x0f, 0x02, 0x00 },                             /* start of 10 B */
        { 0x01, 0x13, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B start */
        { 0x01, 0x15, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B stop */
        { 0x01, 0x18, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x0f, 0x02, 0x03, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x09, 0x02, 0x03, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x09, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B */
        { 0x00, 0x14, 0x02, 0x03, 0x00, 0x00 },                 /* start of 10 B arm */
        { 0x01, 0x0b, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x0c, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x0c, 0x02, 0x03, 0x00, 0x00 },                 /* 6 B */
        { 0x01, 0x0d, 0x02, 0x00, 0x00, 0x00 },                 /* 6 B */
    };
    /* Full payloads with captured parameter words: */
    static const uint8_t CFG1[] = { 0x01,0x0f,0x02,0x02, 0x00,0x00,0x00,0x04,0x00,0x00 };
    static const uint8_t CFG2[] = { 0x01,0x0e,0x02,0x02, 0x00,0x00,0x00,0x03,0x02,0x00 };
    static const uint8_t CFG3[] = { 0x01,0x10,0x02,0x02, 0x00,0x00,0x00,0x00,
                                    0x27,0x10, 0xff,0xff, 0xd8,0xf0, 0xfd,0xfd,
                                    0x00,0x04, 0x00,0x00, 0x00,0x00 };
    static const uint8_t CFG4[] = { 0x01,0x0e,0x02,0x00, 0x00,0x00,0x00,0x00,0x00,0x00 };
    static const uint8_t CFG5[] = { 0x01,0x0f,0x02,0x00, 0x00,0x00,0x00,0x00,0x00,0x01 };
    static const uint8_t ARM[]  = { 0x00,0x14,0x02,0x03, 0x00,0x00,0x00,0x00,0x00,0x01 };

    if (nidaq_usb6009_cmd(dev, CFG1, sizeof(CFG1)) != 0 ||
        nidaq_usb6009_cmd(dev, CFG2, sizeof(CFG2)) != 0 ||
        nidaq_usb6009_cmd(dev, CFG3, sizeof(CFG3)) != 0 ||
        nidaq_usb6009_cmd(dev, CFG4, sizeof(CFG4)) != 0 ||
        nidaq_usb6009_cmd(dev, CFG5, sizeof(CFG5)) != 0 ||
        nidaq_usb6009_cmd(dev, TPL[5], 6) != 0 ||   /* 0113 start */
        nidaq_usb6009_cmd(dev, TPL[6], 6) != 0 ||   /* 0115 stop */
        nidaq_usb6009_cmd(dev, TPL[7], 6) != 0 ||   /* 0118 */
        nidaq_usb6009_cmd(dev, TPL[8], 6) != 0 ||   /* 010f 0203 */
        nidaq_usb6009_cmd(dev, TPL[9], 6) != 0 ||   /* 0109 0203 */
        nidaq_usb6009_cmd(dev, TPL[10], 6) != 0) {  /* 0109 0200 */
        return -6;
    }
    /* Arm (00 14 02 03): the device does NOT ack this on EP1 - the response
     * is the 2-byte ADC result itself on EP2 IN (verified in captures:
     * ARM OUT -> EP82 IN 2 B, no EP1 frame in between). */
    if (send_framed(dev, ARM, sizeof(ARM)) != 0) {
        return -6;
    }
    /* Result: 2 raw bytes on EP2 IN. */
    uint8_t raw[2];
    int transferred = 0;
    int rc = libusb_bulk_transfer(dev->handle, NIDAQ_USB6009_EP2_IN, raw,
                                  sizeof(raw), &transferred, CMD_TIMEOUT_MS);
    if (rc != 0 || transferred != 2) {
        return rc != 0 ? rc : -7;
    }
    *code = (uint16_t)((raw[0] << 8) | raw[1]);
    /* Post-read commands from the template. */
    (void)nidaq_usb6009_cmd(dev, TPL[12], 6);
    (void)nidaq_usb6009_cmd(dev, TPL[13], 6);
    (void)nidaq_usb6009_cmd(dev, TPL[14], 6);
    (void)nidaq_usb6009_cmd(dev, TPL[15], 6);
    return 0;
}

/* Empirical code->volts fit for the captured on-demand template, measured
 * by driving ao0 through this same transport and reading ai0 through the
 * jumpered loopback (artifacts/usb6009-win-vm-daqmx/loopback-sweep.txt):
 * 11 points 0..5 V, least-squares fit, max deviation 6.4 mV. These are
 * OUR measured constants, not NI's. */
#define AI_ONDEMAND_SLOPE     1571.227
#define AI_ONDEMAND_INTERCEPT (-16677.86)

int nidaq_usb6009_ai_on_demand_volts(nidaq_usb6009 *dev, double *volts)
{
    if (volts == NULL) {
        return -1;
    }
    uint16_t code = 0;
    int rc = nidaq_usb6009_ai_on_demand_raw(dev, &code);
    if (rc != 0) {
        return rc;
    }
    *volts = ((int16_t)code - AI_ONDEMAND_INTERCEPT) / AI_ONDEMAND_SLOPE;
    return 0;
}

int nidaq_usb6009_ai_timed_raw(nidaq_usb6009 *dev, unsigned rate_hz,
                               unsigned n_samples, uint16_t *codes,
                               size_t max_codes, size_t *got)
{
    if (dev == NULL || dev->handle == NULL || codes == NULL || got == NULL) {
        return -1;
    }
    /* Only the captured 2-channel (ai0:1) timed template is implemented;
     * a 1-channel timed capture was not taken (honest limitation). */
    *got = 0;
    if (rate_hz == 0 || rate_hz > 24000000u || n_samples == 0 ||
        (size_t)n_samples * 2 > max_codes) {
        return -1;
    }
    uint32_t div24 = 24000000u / rate_hz;
    if (div24 < 500u || div24 > 0xfffff0u) {  /* 48 kS/s max, 24-bit field */
        return -1;                            /* observed range: 1000..240000 */
    }
    unsigned nbytes = n_samples * 2 * 2;      /* 2 ch, 2 B per code */

    /* Captured 2-channel timed config (ai.pcapng 12:07:33 / :34 / :36 / :37). */
    static const uint8_t P1[] = { 0x01,0x0f,0x02,0x02, 0x00,0x00,0x00,0x06, 0x00,0x00,0x00,0x01,0x00,0x00 };
    static const uint8_t P2[] = { 0x01,0x0e,0x02,0x02, 0x00,0x00,0x00,0x04,0x02,0x02 };
    static const uint8_t P3[] = { 0x01,0x10,0x02,0x02, 0x00,0x00,0x00,0x00,
                                  0x27,0x10, 0xff,0xff, 0xd8,0xf0, 0xfd,0xfd,
                                  0x00,0x06, 0x00,0x00, 0x00,0x01 };
    static const uint8_t P4[] = { 0x01,0x0e,0x02,0x00, 0x00,0x00,0x01,0x00,0x00,0x00 };
    uint8_t P5[] = { 0x01,0x16,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P5[6] = (uint8_t)(div24 >> 24); P5[7] = (uint8_t)(div24 >> 16);
    P5[8] = (uint8_t)(div24 >> 8);  P5[9] = (uint8_t)div24;
    uint8_t P6[] = { 0x01,0x0f,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P6[8] = (uint8_t)(n_samples >> 8); P6[9] = (uint8_t)n_samples;
    static const uint8_t START[] = { 0x01,0x13,0x02,0x00,0x00,0x00 };
    static const uint8_t STOP[]  = { 0x01,0x15,0x02,0x00,0x00,0x00 };
    static const uint8_t C118[]  = { 0x01,0x18,0x02,0x00,0x00,0x00 };
    uint8_t P10[] = { 0x00,0x12,0x02,0x03, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P10[8] = (uint8_t)(nbytes >> 8); P10[9] = (uint8_t)nbytes;
    static const uint8_t Q1[] = { 0x01,0x0f,0x02,0x03,0x00,0x00 };
    static const uint8_t Q2[] = { 0x01,0x09,0x02,0x03,0x00,0x00 };
    static const uint8_t Q3[] = { 0x01,0x09,0x02,0x00,0x00,0x00 };
    static const uint8_t Q4[] = { 0x01,0x0a,0x02,0x00,0x00,0x00 };
    static const uint8_t POLL[] = { 0x01,0x13,0x02,0x03,0x00,0x00 };
    static const uint8_t POLL2[] = { 0x01,0x10,0x02,0x03,0x00,0x00 };

    if (nidaq_usb6009_cmd(dev, P1, sizeof(P1)) != 0 ||
        nidaq_usb6009_cmd(dev, P2, sizeof(P2)) != 0 ||
        nidaq_usb6009_cmd(dev, P3, sizeof(P3)) != 0 ||
        nidaq_usb6009_cmd(dev, P4, sizeof(P4)) != 0 ||
        nidaq_usb6009_cmd(dev, P5, sizeof(P5)) != 0 ||
        nidaq_usb6009_cmd(dev, P6, sizeof(P6)) != 0 ||
        nidaq_usb6009_cmd(dev, START, sizeof(START)) != 0 ||
        nidaq_usb6009_cmd(dev, STOP, sizeof(STOP)) != 0 ||
        nidaq_usb6009_cmd(dev, C118, sizeof(C118)) != 0) {
        return -6;
    }
    /* Buffer-size programming: captured with no EP1 ACK (next frame follows
     * immediately). Send bare, ignore any late frame. */
    (void)send_framed(dev, P10, sizeof(P10));
    (void)nidaq_usb6009_cmd(dev, Q1, sizeof(Q1));
    (void)nidaq_usb6009_cmd(dev, Q2, sizeof(Q2));
    (void)nidaq_usb6009_cmd(dev, Q3, sizeof(Q3));
    (void)nidaq_usb6009_cmd(dev, Q4, sizeof(Q4));

    /* Stream: raw 16-bit BE codes on EP2 IN. The capture shows the host
     * posting the EP2 read during polling and the device delivering the
     * full buffer when the acquisition completes; a blocking read with a
     * duration-scaled timeout reproduces this without the 64 ms status
     * poll loop. */
    uint8_t *buf = (uint8_t *)malloc(nbytes);
    if (buf == NULL) {
        return -8;
    }
    int transferred = 0;
    unsigned timeout_ms = (nbytes * 1000u) / (rate_hz * 2u * 2u) + 5000u;
    int rc = libusb_bulk_transfer(dev->handle, NIDAQ_USB6009_EP2_IN, buf,
                                  (int)nbytes, &transferred, timeout_ms);
    if (rc == 0 && transferred > 0) {
        /* Final status poll (device reports done) + postamble, as captured. */
        (void)nidaq_usb6009_cmd(dev, POLL, sizeof(POLL));
        (void)nidaq_usb6009_cmd(dev, POLL2, sizeof(POLL2));
        (void)nidaq_usb6009_cmd(dev, STOP, sizeof(STOP));
        *got = (size_t)transferred / 2;
        for (size_t i = 0; i < *got; i++) {
            codes[i] = (uint16_t)((buf[2 * i] << 8) | buf[2 * i + 1]);
        }
    }
    free(buf);
    return transferred > 0 ? 0 : (rc != 0 ? rc : -9);
}
