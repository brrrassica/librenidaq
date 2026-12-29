/* SPDX-License-Identifier: MIT */
#include "usb6009.h"

#include <libusb-1.0/libusb.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* One EP2 chunk: the device streams continuous AI in fixed 800-byte
 * (400-code) units, so this sizes both transfer buffers and the
 * host-side holding buffer. */
#define CONT_CHUNK_BYTES 800u

struct nidaq_usb6009 {
    libusb_context *ctx;
    libusb_device_handle *handle;
    int claimed;
    int detached;
    /* Continuous AI session (aicont.pcapng): one 800-byte EP2 chunk in
     * flight, FIFO credit accounting between chunks. */
    int cont_active;
    unsigned cont_rate;
    unsigned cont_nchan;
    unsigned cont_credit_k;     /* credit commands sent so far */
    int cont_done;              /* current chunk completed */
    struct libusb_transfer *cont_t;
    /* Host-side holding buffer for codes received but not yet delivered
     * (issue #27): the wire only moves whole 800-byte chunks, so a caller
     * asking for fewer codes than one chunk would otherwise lose the
     * remainder of the stream. Codes retained here are served by the next
     * read before a new transfer is posted. */
    uint16_t cont_hold[CONT_CHUNK_BYTES / 2u];
    size_t cont_hold_len;
    /* Armed start-trigger session (digtrig2.pcapng): config chain sent,
     * device waiting for the PFI0 edge; no EP2 stream while armed. */
    int armed;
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
    if (rc != 0) {
        if (dev->detached) {
            /* Claim failed after a successful detach: restore the kernel
             * driver so the device stays usable for its original owner
             * (mirrors the nidaq_usb6009_close teardown). */
            libusb_attach_kernel_driver(dev->handle, NIDAQ_USB6009_IFACE);
            dev->detached = 0;
        }
        /* Hard-fail: issuing bulk traffic against an interface claimed by
         * another host (e.g. VMware passthrough) races the other driver on
         * the wire and can leave the device wedged (observed 2026-12-07:
         * timed config issued while vmware-vmx held the claim stopped the
         * device enumerating). Report unavailability instead. */
        libusb_close(dev->handle);
        libusb_exit(dev->ctx);
        free(dev);
        return rc == LIBUSB_ERROR_BUSY ? -103 : rc;
    }
    dev->claimed = 1;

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
    if (!dev->claimed) {
        return -103;  /* no exclusive interface claim: never touch the wire */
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

/* Command whose ACK may carry the 4-byte trailing status word: the capture
 * shows the acquisition status poll (01 13 02 03) answering with the 10-byte
 * frame 01 00 00 00 00 02 00 00 00 00 (ai.pcapng, ai1ch.pcapng poll loop).
 * Accepts either the plain 6-byte ACK or the 6-byte ACK + status. */
static int cmd_status_ack(nidaq_usb6009 *dev, const uint8_t *payload, size_t len)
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
    if ((size_t)n < sizeof(ACK_PAYLOAD) ||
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

/* Map a terminal (non-COMPLETED) transfer status to a transport error so
 * wait loops report the real failure instead of a generic stream timeout. */
static int ep2_status_error(enum libusb_transfer_status status)
{
    switch (status) {
    case LIBUSB_TRANSFER_NO_DEVICE: return LIBUSB_ERROR_NO_DEVICE;
    case LIBUSB_TRANSFER_TIMED_OUT: return LIBUSB_ERROR_TIMEOUT;
    case LIBUSB_TRANSFER_STALL:     return LIBUSB_ERROR_PIPE;
    case LIBUSB_TRANSFER_OVERFLOW:  return LIBUSB_ERROR_OVERFLOW;
    default:                        return LIBUSB_ERROR_IO;
    }
}

/* EP2 completion callback: flags the poll loop that the burst has landed.
 * Every terminal status (COMPLETED, ERROR, TIMED_OUT, STALL, NO_DEVICE,
 * OVERFLOW, CANCELLED) ends the wait; the loop then reads t->status to
 * distinguish success from a real transport error. */
static void LIBUSB_CALL ep2_done_cb(struct libusb_transfer *t)
{
    /* Any status that reaches a completion callback is terminal. */
    *(int *)t->user_data = 1;
}

/* Captured post-timed postamble (ai.pcapng frames after the EP2 burst,
 * aicont.pcapng teardown): 01 0b / 01 0c / 01 0c 02 03 / 01 0d. */
static const uint8_t POST1[] = { 0x01,0x0b,0x02,0x00,0x00,0x00 };
static const uint8_t POST2[] = { 0x01,0x0c,0x02,0x00,0x00,0x00 };
static const uint8_t POST3[] = { 0x01,0x0c,0x02,0x03,0x00,0x00 };
static const uint8_t POST4[] = { 0x01,0x0d,0x02,0x00,0x00,0x00 };
/* Streaming status polls (timed + continuous, captures both). */
static const uint8_t POLL_C[]  = { 0x01,0x13,0x02,0x03,0x00,0x00 };
static const uint8_t POLL2_C[] = { 0x01,0x10,0x02,0x03,0x00,0x00 };

/* Shared timed-AI config chain (rounds 4/7: ai.pcapng, ai1ch.pcapng,
 * digtrig2.pcapng): argument validation, the ~310 ms transition settle and
 * the P1..P6 config commands. Returns 0 or <0; on success the device is
 * configured and waits for the start (01 13) or arm (01 14) command. */
static int ai_timed_config(nidaq_usb6009 *dev, unsigned rate_hz,
                           unsigned n_chan, unsigned chan_lo,
                           unsigned n_samples)
{
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    /* Captured templates: 2-channel finite (ai0:ai1, ai.pcapng) and
     * 1-channel finite ai0 / ai1 (ai1ch.pcapng). */
    if ((n_chan != 1 && n_chan != 2) || (n_chan == 2 && chan_lo != 0) ||
        (n_chan == 1 && chan_lo > 1)) {
        return -1;  /* only captured channel sets */
    }
    /* P6 carries n_samples as a 16-bit wire word: larger requests would be
     * silently truncated on the wire and program a different acquisition
     * than requested. */
    if (rate_hz == 0 || rate_hz > 24000000u ||
        n_samples == 0 || n_samples > 0xFFFFu) {
        return -1;
    }
    uint32_t div24 = 24000000u / rate_hz;
    if (div24 < 500u || div24 > 0xfffff0u) {  /* 48 kS/s max, 24-bit field */
        return -1;                            /* observed range: 1000..240000 */
    }

    /* Transition settle (ai.pcapng): after an on-demand session's postamble
     * (t=8.947), NI's own driver waits ~310 ms before the first timed config
     * command (t=9.256). Issuing timed config immediately after on-demand
     * reads leaves the device not ACKing the config commands (observed
     * 2026-12-07: -6/-1002 ACK timeouts without this settle). */
    usleep(300000);

    /* Captured 2-channel timed config (ai.pcapng 12:07:33 / :34 / :36 / :37)
     * and 1-channel variant (ai1ch.pcapng): the length words in P1/P2/P3
     * scale with channel count (0004/0003/0004 for 1 ch, 0006/0004/0006 for
     * 2 ch) and P1 carries the low channel index; P3's trailing word is
     * n_chan-1 (0000 for both ai0-only and ai1-only). */
    uint8_t P1[14] = { 0x01,0x0f,0x02,0x02, 0x00,0x00 };
    /* P2 is 10 bytes on the wire for both channel counts (ai.pcapng frame
     * 1082, ai1ch.pcapng frame 1241); declared with full size -- writing
     * P2[6..9] on a 6-element array sent a truncated 6-byte command and
     * derailed the config chain (probe-fixed capture, 2026-12-07). */
    uint8_t P2[10] = { 0x01,0x0e,0x02,0x02, 0x00,0x00 };
    /* P3 is always 22 bytes (ai.pcapng frame 1086, ai1ch.pcapng frame
     * 1245) -- same OOB hazard as P2. */
    uint8_t P3[22] = { 0x01,0x10,0x02,0x02, 0x00,0x00,0x00,0x00,
                       0x27,0x10, 0xff,0xff, 0xd8,0xf0, 0xfd,0xfd };
    size_t p1_len;
    P1[6] = 0x00; P1[7] = (uint8_t)(2 + 2 * n_chan);
    P2[6] = 0x00; P2[7] = (uint8_t)(2 + n_chan);
    P2[8] = 0x02; P2[9] = (uint8_t)(n_chan == 2 ? 0x02 : 0x00);
    if (n_chan == 1) {
        /* 1-ch P1 is 10 bytes on the wire (ai1ch.pcapng frames 309/1238). */
        P1[8] = (uint8_t)(chan_lo >> 8);
        P1[9] = (uint8_t)chan_lo;
        p1_len = 10;
    } else {
        P1[8] = 0x00; P1[9] = 0x00;   /* low channel */
        P1[10] = 0x00; P1[11] = 0x01; /* high channel */
        P1[12] = 0x00; P1[13] = 0x00;
        p1_len = 14;
    }
    P3[16] = 0x00; P3[17] = (uint8_t)(2 + 2 * n_chan);
    P3[18] = 0x00; P3[19] = 0x00;
    P3[20] = 0x00; P3[21] = (uint8_t)(n_chan - 1);
    static const uint8_t P4[] = { 0x01,0x0e,0x02,0x00, 0x00,0x00,0x01,0x00,0x00,0x00 };
    uint8_t P5[] = { 0x01,0x16,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P5[6] = (uint8_t)(div24 >> 24); P5[7] = (uint8_t)(div24 >> 16);
    P5[8] = (uint8_t)(div24 >> 8);  P5[9] = (uint8_t)div24;
    uint8_t P6[] = { 0x01,0x0f,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P6[8] = (uint8_t)(n_samples >> 8); P6[9] = (uint8_t)n_samples;

    if (nidaq_usb6009_cmd(dev, P1, p1_len) != 0 ||
        nidaq_usb6009_cmd(dev, P2, sizeof(P2)) != 0 ||
        nidaq_usb6009_cmd(dev, P3, sizeof(P3)) != 0 ||
        nidaq_usb6009_cmd(dev, P4, sizeof(P4)) != 0 ||
        nidaq_usb6009_cmd(dev, P5, sizeof(P5)) != 0 ||
        nidaq_usb6009_cmd(dev, P6, sizeof(P6)) != 0) {
        return -6;
    }
    return 0;
}

int nidaq_usb6009_ai_timed_raw(nidaq_usb6009 *dev, unsigned rate_hz,
                               unsigned n_chan, unsigned chan_lo,
                               unsigned n_samples, uint16_t *codes,
                               size_t max_codes, size_t *got)
{
    if (dev == NULL || dev->handle == NULL || codes == NULL || got == NULL) {
        return -1;
    }
    *got = 0;
    if (n_samples == 0 || (size_t)n_samples * n_chan > max_codes) {
        return -1;
    }
    /* Byte budget is a u32 wire field (P10): size it wide and reject wrap. */
    size_t nbytes = (size_t)n_samples * n_chan * 2u;
    if (nbytes > 0xFFFFFFFFu) {
        return -1;
    }
    int rc = ai_timed_config(dev, rate_hz, n_chan, chan_lo, n_samples);
    if (rc != 0) {
        return rc;
    }
    static const uint8_t START[] = { 0x01,0x13,0x02,0x00,0x00,0x00 };
    static const uint8_t STOP[]  = { 0x01,0x15,0x02,0x00,0x00,0x00 };
    static const uint8_t C118[]  = { 0x01,0x18,0x02,0x00,0x00,0x00 };
    uint8_t P10[] = { 0x00,0x12,0x02,0x03, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    /* Byte budget is a u32 at offset 6 (captures: finite nbytes; continuous
     * arms 0x7fffffff). */
    P10[6] = (uint8_t)(nbytes >> 24); P10[7] = (uint8_t)(nbytes >> 16);
    P10[8] = (uint8_t)(nbytes >> 8);  P10[9] = (uint8_t)nbytes;
    static const uint8_t Q1[] = { 0x01,0x0f,0x02,0x03,0x00,0x00 };
    static const uint8_t Q2[] = { 0x01,0x09,0x02,0x03,0x00,0x00 };
    static const uint8_t Q3[] = { 0x01,0x09,0x02,0x00,0x00,0x00 };
    static const uint8_t Q4[] = { 0x01,0x0a,0x02,0x00,0x00,0x00 };

    if (nidaq_usb6009_cmd(dev, START, sizeof(START)) != 0 ||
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

    /* Stream: raw 16-bit BE codes on EP2 IN. Captured flow (ai.pcapng
     * 9.256-9.366, ai1ch.pcapng): the host posts the EP2 read while the
     * status polls (01 13 02 03 / 01 10 02 03, ~64 ms apart) are running and
     * the device delivers the whole buffer as one transfer when done. The
     * poll loop is required: issuing the EP2 read as one blocking call
     * without polls left the device un-streaming and un-enumerating
     * (observed 2026-12-07); the poll-loop form reproduced the capture and
     * streamed data on the first try (probe evidence, 2026-12-07). */
    uint8_t *buf = (uint8_t *)malloc(nbytes);
    if (buf == NULL) {
        return -8;
    }
    struct libusb_transfer *t = libusb_alloc_transfer(0);
    if (t == NULL) {
        free(buf);
        return -8;
    }
    int done = 0;
    libusb_fill_bulk_transfer(t, dev->handle, NIDAQ_USB6009_EP2_IN, buf,
                              (int)nbytes, ep2_done_cb, &done, 0);
    int src = libusb_submit_transfer(t);
    if (src != 0) {
        libusb_free_transfer(t);
        free(buf);
        return src;
    }

    /* ~64 ms poll cadence as captured (3.447 -> 3.511 -> 3.575 ...). */
    unsigned duration_ms = (unsigned)(n_samples * 1000u / rate_hz) + 1u;
    unsigned budget_ms = duration_ms + 5000u;
    unsigned waited = 0;
    while (!done && waited <= budget_ms) {
        usleep(64000);
        waited += 64;
        struct timeval tv = { 0, 0 };
        libusb_handle_events_timeout(dev->ctx, &tv);
        if (done) {
            break;
        }
        (void)cmd_status_ack(dev, POLL_C, sizeof(POLL_C));
        (void)cmd_status_ack(dev, POLL2_C, sizeof(POLL2_C));
    }
    if (!done) {
        libusb_cancel_transfer(t);
        /* libusb contract: the transfer may only be freed after its
         * completion callback has run. Cancellation is asynchronous and one
         * event-handling call does not guarantee the CANCELLED callback is
         * processed (event backlog), so drain events until the callback
         * fires (ep2_done_cb sets done), bounded so a wedged event loop
         * still returns. */
        for (int i = 0; !done && i < 10; i++) {
            struct timeval tv = { 1, 0 };
            libusb_handle_events_timeout(dev->ctx, &tv);
        }
        libusb_free_transfer(t);
        free(buf);
        return -7;  /* no EP2 stream: acquisition never completed */
    }
    if (t->status != LIBUSB_TRANSFER_COMPLETED) {
        /* Terminal transport failure (e.g. NO_DEVICE on unplug): report it
         * instead of stalling out the budget and falling through to -7. */
        int rc = ep2_status_error(t->status);
        libusb_free_transfer(t);
        free(buf);
        return rc;
    }
    int transferred = (int)t->actual_length;
    libusb_free_transfer(t);

    if (transferred > 0) {
        /* Postamble exactly as captured (ai.pcapng frames after the EP2
         * burst: 01 0b / 01 0c / 01 0c 02 03 / 01 0d). */
        (void)nidaq_usb6009_cmd(dev, POST1, sizeof(POST1));
        (void)nidaq_usb6009_cmd(dev, POST2, sizeof(POST2));
        (void)nidaq_usb6009_cmd(dev, POST3, sizeof(POST3));
        (void)nidaq_usb6009_cmd(dev, POST4, sizeof(POST4));
        *got = (size_t)transferred / 2;
        for (size_t i = 0; i < *got; i++) {
            codes[i] = (uint16_t)((buf[2 * i] << 8) | buf[2 * i + 1]);
        }
    }
    free(buf);
    return transferred > 0 ? 0 : -9;
}

/* ---- Round 7: digital start trigger (digtrig2.pcapng) ------------------- */

/* Captured armed start (digtrig2.pcapng frames 503-555): the plain timed
 * config chain, then the 6-byte start command (01 13 02 00 00 00) REPLACED
 * by the 10-byte arm command
 *   01 14 02 00 00 00 00 00 <E> 00   (E = 0 rising edge, 1 falling)
 * followed by the same 01 15 / 01 18 pair, the byte-budget frame
 * 00 12 02 03 00 00 00 00 <2*n*nch> and 01 0f 02 03 / 01 09 02 03 /
 * 01 09 02 00 -- but WITHOUT Q4 (01 0a 02 00 00 00): no EP2 stream exists
 * until the trigger fires. */
int nidaq_usb6009_ai_timed_arm(nidaq_usb6009 *dev, unsigned rate_hz,
                               unsigned n_chan, unsigned chan_lo,
                               unsigned n_samples, int falling_edge)
{
    int rc = ai_timed_config(dev, rate_hz, n_chan, chan_lo, n_samples);
    if (rc != 0) {
        return rc;
    }
    static const uint8_t STOP[] = { 0x01,0x15,0x02,0x00,0x00,0x00 };
    static const uint8_t C118[] = { 0x01,0x18,0x02,0x00,0x00,0x00 };
    uint8_t ARM[] = { 0x01,0x14,0x02,0x00, 0x00,0x00, 0x00,0x00, 0x00,0x00 };
    ARM[8] = falling_edge ? 0x01 : 0x00;
    /* Byte budget is a u32 wire field (P10): size it wide and reject wrap. */
    size_t nbytes = (size_t)n_samples * n_chan * 2u;
    if (nbytes > 0xFFFFFFFFu) {
        return -1;
    }
    uint8_t P10[] = { 0x00,0x12,0x02,0x03, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P10[6] = (uint8_t)(nbytes >> 24); P10[7] = (uint8_t)(nbytes >> 16);
    P10[8] = (uint8_t)(nbytes >> 8);  P10[9] = (uint8_t)nbytes;
    static const uint8_t Q1[] = { 0x01,0x0f,0x02,0x03,0x00,0x00 };
    static const uint8_t Q2[] = { 0x01,0x09,0x02,0x03,0x00,0x00 };
    static const uint8_t Q3[] = { 0x01,0x09,0x02,0x00,0x00,0x00 };

    if (nidaq_usb6009_cmd(dev, ARM, sizeof(ARM)) != 0 ||
        nidaq_usb6009_cmd(dev, STOP, sizeof(STOP)) != 0 ||
        nidaq_usb6009_cmd(dev, C118, sizeof(C118)) != 0) {
        return -6;
    }
    (void)send_framed(dev, P10, sizeof(P10));
    (void)nidaq_usb6009_cmd(dev, Q1, sizeof(Q1));
    (void)nidaq_usb6009_cmd(dev, Q2, sizeof(Q2));
    (void)nidaq_usb6009_cmd(dev, Q3, sizeof(Q3));
    dev->armed = 1;
    return 0;
}

/* Armed wait (digtrig2.pcapng frames 799-1941): while an armed task waits
 * for its trigger, the host runs the same ~64 ms status-poll pairs as the
 * streaming wait -- 01 13 02 03 (16-B ACK, trailing 00000000 = trigger not
 * fired) and 01 10 02 03 (standard 12-B ACK) -- with no EP2 transfer
 * posted. Runs until timeout_ms elapses; the caller turns the timeout into
 * the read error. */
int nidaq_usb6009_ai_armed_poll(nidaq_usb6009 *dev, unsigned timeout_ms)
{
    if (dev == NULL || dev->handle == NULL || !dev->armed) {
        return -1;
    }
    unsigned waited = 0;
    while (waited < timeout_ms) {
        usleep(64000);
        waited += 64;
        (void)cmd_status_ack(dev, POLL_C, sizeof(POLL_C));
        (void)cmd_status_ack(dev, POLL2_C, sizeof(POLL2_C));
    }
    return 0;
}

/* Armed teardown (digtrig2.pcapng): 01 0b / 01 0c / 01 0c 02 03 run at
 * stop/clear time, but 01 0d follows exactly 2.0 s later (5.247 -> 7.252,
 * 9.849 -> 11.851, 14.322 -> 16.324); the plain-flow postamble is
 * contiguous, so the gap is armed-only. Blocks until 01 0d is sent. */
int nidaq_usb6009_ai_armed_teardown(nidaq_usb6009 *dev)
{
    if (dev == NULL || !dev->armed) {
        return 0;
    }
    (void)cmd_status_ack(dev, POST1, sizeof(POST1));
    (void)cmd_status_ack(dev, POST2, sizeof(POST2));
    (void)cmd_status_ack(dev, POST3, sizeof(POST3));
    usleep(2000000);
    (void)cmd_status_ack(dev, POST4, sizeof(POST4));
    dev->armed = 0;
    return 0;
}

int nidaq_usb6009_ai_armed_active(nidaq_usb6009 *dev)
{
    return dev != NULL && dev->armed;
}

/* ---- Continuous AI (aicont.pcapng) -------------------------------------- */

/* Captured continuous config: P4 byte 7 is 02 (finite: 01) and P6's sample
 * word is 0 (ai.pcapng finite: n_samples). Everything else matches the
 * finite chain; the arm carries the 0x7fffffff streaming budget. */
int nidaq_usb6009_ai_cont_start(nidaq_usb6009 *dev, unsigned rate_hz,
                                unsigned n_chan, unsigned chan_lo)
{
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    if ((n_chan != 1 && n_chan != 2) || (n_chan == 2 && chan_lo != 0) ||
        (n_chan == 1 && chan_lo > 1)) {
        return -1; /* only captured channel sets */
    }
    if (rate_hz == 0 || rate_hz > 24000000u) {
        return -1;
    }
    uint32_t div24 = 24000000u / rate_hz;
    if (div24 < 500u || div24 > 0xfffff0u) {
        return -1; /* observed range */
    }
    if (dev->cont_active) {
        return -2; /* session already running */
    }

    /* Transition settle, same as finite (ai.pcapng). */
    usleep(300000);

    uint8_t P1[14] = { 0x01,0x0f,0x02,0x02, 0x00,0x00 };
    uint8_t P2[10] = { 0x01,0x0e,0x02,0x02, 0x00,0x00 };
    uint8_t P3[22] = { 0x01,0x10,0x02,0x02, 0x00,0x00,0x00,0x00,
                       0x27,0x10, 0xff,0xff, 0xd8,0xf0, 0xfd,0xfd };
    size_t p1_len;
    P1[6] = 0x00; P1[7] = (uint8_t)(2 + 2 * n_chan);
    P2[6] = 0x00; P2[7] = (uint8_t)(2 + n_chan);
    P2[8] = 0x02; P2[9] = (uint8_t)(n_chan == 2 ? 0x02 : 0x00);
    if (n_chan == 1) {
        P1[8] = (uint8_t)(chan_lo >> 8);
        P1[9] = (uint8_t)chan_lo;
        p1_len = 10;
    } else {
        P1[8] = 0x00; P1[9] = 0x00;
        P1[10] = 0x00; P1[11] = 0x01;
        P1[12] = 0x00; P1[13] = 0x00;
        p1_len = 14;
    }
    P3[16] = 0x00; P3[17] = (uint8_t)(2 + 2 * n_chan);
    P3[18] = 0x00; P3[19] = 0x00;
    P3[20] = 0x00; P3[21] = (uint8_t)(n_chan - 1);
    /* Acquisition-mode word: continuous (aicont.pcapng frame 506). */
    static const uint8_t P4[] = { 0x01,0x0e,0x02,0x00, 0x00,0x00,0x02,0x00,0x00,0x00 };
    uint8_t P5[] = { 0x01,0x16,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    P5[6] = (uint8_t)(div24 >> 24); P5[7] = (uint8_t)(div24 >> 16);
    P5[8] = (uint8_t)(div24 >> 8); P5[9] = (uint8_t)div24;
    /* Sample count: 0 for continuous (aicont.pcapng frame 514). */
    static const uint8_t P6[] = { 0x01,0x0f,0x02,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    static const uint8_t START[] = { 0x01,0x13,0x02,0x00,0x00,0x00 };
    static const uint8_t STOP[]  = { 0x01,0x15,0x02,0x00,0x00,0x00 };
    static const uint8_t C118[]  = { 0x01,0x18,0x02,0x00,0x00,0x00 };
    /* Streaming budget: 0x7fffffff (aicont.pcapng frame 531). */
    static const uint8_t ARM[] = { 0x00,0x12,0x02,0x03, 0x00,0x00,
                                   0x7f,0xff,0xff,0xff };
    static const uint8_t Q1[] = { 0x01,0x0f,0x02,0x03,0x00,0x00 };
    static const uint8_t Q2[] = { 0x01,0x09,0x02,0x03,0x00,0x00 };
    static const uint8_t Q3[] = { 0x01,0x09,0x02,0x00,0x00,0x00 };
    static const uint8_t Q4[] = { 0x01,0x0a,0x02,0x00,0x00,0x00 };

    if (nidaq_usb6009_cmd(dev, P1, p1_len) != 0 ||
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
    (void)send_framed(dev, ARM, sizeof(ARM));
    (void)nidaq_usb6009_cmd(dev, Q1, sizeof(Q1));
    (void)nidaq_usb6009_cmd(dev, Q2, sizeof(Q2));
    (void)nidaq_usb6009_cmd(dev, Q3, sizeof(Q3));
    (void)nidaq_usb6009_cmd(dev, Q4, sizeof(Q4));

    /* First FIFO credit right after Q4, before the first chunk arrives
     * (aicont.pcapng frames 548-550). No ACK (next frame follows). */
    uint8_t CREDIT[] = { 0x00,0x11,0x02,0x03, 0x00,0x00, 0x00,0x00,0x00,0x00 };
    uint32_t rem = 0x7fffffffu - CONT_CHUNK_BYTES;
    CREDIT[6] = (uint8_t)(rem >> 24); CREDIT[7] = (uint8_t)(rem >> 16);
    CREDIT[8] = (uint8_t)(rem >> 8); CREDIT[9] = (uint8_t)rem;
    (void)send_framed(dev, CREDIT, sizeof(CREDIT));

    dev->cont_active = 1;
    dev->cont_rate = rate_hz;
    dev->cont_nchan = n_chan;
    dev->cont_credit_k = 1;
    dev->cont_done = 0;
    dev->cont_t = NULL;
    dev->cont_hold_len = 0;  /* fresh session: no stale codes */
    return 0;
}

/* Continuous-stream EP2 completion callback: flags the poll loop that the
 * chunk has landed. Every terminal status ends the wait; the loop then
 * reads t->status to distinguish success from a real transport error. */
static void LIBUSB_CALL cont_done_cb(struct libusb_transfer *t)
{
    /* Any status that reaches a completion callback is terminal. */
    *(int *)t->user_data = 1;
}

/* Consume whole 800-byte chunks as they arrive, crediting each consumed chunk
 * with the captured 00 11 02 03 command (aicont.pcapng: credit #1 right
 * after Q4, then one per full chunk; the final partial chunk gets none).
 * Deliver up to max_codes codes: codes retained from a previous call are
 * served first, and the unconsumed tail of a chunk is held for the next
 * call (issue #27) instead of being dropped, so a caller asking for fewer
 * codes than one chunk does not silently skip stream data. */
int nidaq_usb6009_ai_cont_read(nidaq_usb6009 *dev, uint16_t *codes,
                               size_t max_codes, size_t *got)
{
    if (dev == NULL || codes == NULL || got == NULL || !dev->cont_active) {
        return -1;
    }
    *got = 0;
    size_t total = 0;
    /* Serve previously retained codes first, in stream order (issue #27:
     * FIFO -- the oldest undelivered code is the oldest sample). */
    while (total < max_codes && dev->cont_hold_len > 0) {
        codes[total++] = dev->cont_hold[0];
        dev->cont_hold_len--;
        if (dev->cont_hold_len > 0) {
            memmove(dev->cont_hold, dev->cont_hold + 1,
                    dev->cont_hold_len * sizeof(dev->cont_hold[0]));
        }
    }
    /* Chunk cadence: 800 bytes = 400/n_chan samples. Budget ~3 chunks +
     * headroom, at least 2 s. */
    unsigned chunk_ms = CONT_CHUNK_BYTES * 1000u /
                        (dev->cont_nchan * 2u * dev->cont_rate);
    unsigned budget_ms = 3u * chunk_ms + 1000u;
    if (budget_ms < 2000u) {
        budget_ms = 2000u;
    }

    while (total < max_codes) {
        uint8_t *chunk = (uint8_t *)malloc(CONT_CHUNK_BYTES);
        if (chunk == NULL) {
            *got = total;  /* hold-buffer codes already served above */
            return -8;
        }
        struct libusb_transfer *t = libusb_alloc_transfer(0);
        if (t == NULL) {
            free(chunk);
            *got = total;  /* hold-buffer codes already served above */
            return -8;
        }
        int done = 0;
        libusb_fill_bulk_transfer(t, dev->handle, NIDAQ_USB6009_EP2_IN,
                                  chunk, CONT_CHUNK_BYTES, cont_done_cb,
                                  &done, 0);
        int src = libusb_submit_transfer(t);
        if (src != 0) {
            libusb_free_transfer(t);
            free(chunk);
            *got = total;  /* hold-buffer codes already served above */
            return src;
        }

        unsigned waited = 0;
        while (!done && waited <= budget_ms) {
            usleep(64000);
            waited += 64;
            struct timeval tv = { 0, 0 };
            libusb_handle_events_timeout(dev->ctx, &tv);
            if (done) {
                break;
            }
            /* Status polls run during continuous streaming too
             * (aicont.pcapng: 01 13 02 03 -> 10-B ACK, 01 10 02 03 -> 6-B). */
            (void)cmd_status_ack(dev, POLL_C, sizeof(POLL_C));
            (void)cmd_status_ack(dev, POLL2_C, sizeof(POLL2_C));
        }
        if (!done) {
            libusb_cancel_transfer(t);
            /* libusb contract: the transfer may only be freed after its
             * completion callback has run. Cancellation is asynchronous and
             * one event-handling call does not guarantee the CANCELLED
             * callback is processed (event backlog), so drain events until
             * the callback fires (cont_done_cb sets done), bounded so a
             * wedged event loop still returns. */
            for (int i = 0; !done && i < 10; i++) {
                struct timeval tv = { 1, 0 };
                libusb_handle_events_timeout(dev->ctx, &tv);
            }
            *got = total;  /* hold-buffer codes already served above */
            libusb_free_transfer(t);
            free(chunk);
            return total > 0 ? 0 : -7;  /* stream stalled */
        }
        if (t->status != LIBUSB_TRANSFER_COMPLETED) {
            /* Terminal transport failure (e.g. NO_DEVICE on unplug): report
             * it instead of timing out the budget and falling through -7. */
            int rc = ep2_status_error(t->status);
            /* Codes served from the hold buffer above were already written
             * to the caller's buffer; report them even on the failed read. */
            *got = total;
            libusb_free_transfer(t);
            free(chunk);
            return rc;
        }
        int nbytes = (int)t->actual_length;
        libusb_free_transfer(t);

        size_t n_codes = (size_t)nbytes / 2u;
        size_t copied = 0;
        for (size_t i = 0; i < n_codes && total < max_codes; i++) {
            codes[total++] = (uint16_t)((chunk[2 * i] << 8) | chunk[2 * i + 1]);
            copied++;
        }
        /* Retain the codes this call did not ask for (issue #27): with the
         * shim requesting exact counts, the tail of a chunk (up to 399
         * codes) waits here for the next read instead of being dropped
         * from the stream. The buffer cannot overflow: hold is always
         * empty when a new chunk is consumed (the serve loop drains it
         * and the caller-satisfied case exits before posting), so at most
         * one chunk's tail is ever stored; the cap only guards memory. */
        size_t rest = n_codes - copied;
        size_t room = sizeof(dev->cont_hold) / sizeof(dev->cont_hold[0])
                      - dev->cont_hold_len;
        if (rest > room) {
            rest = room;
        }
        for (size_t i = 0; i < rest; i++) {
            dev->cont_hold[dev->cont_hold_len++] =
                (uint16_t)((chunk[2 * (copied + i)] << 8)
                           | chunk[2 * (copied + i) + 1]);
        }
        free(chunk);

        if ((size_t)nbytes == CONT_CHUNK_BYTES) {
            /* Credit the consumed chunk (no ACK per capture). */
            if (dev->cont_credit_k < 0x7fffffffu / CONT_CHUNK_BYTES) {
                dev->cont_credit_k++;
                uint32_t rem = 0x7fffffffu -
                               dev->cont_credit_k * CONT_CHUNK_BYTES;
                uint8_t CREDIT[] = { 0x00,0x11,0x02,0x03, 0x00,0x00,
                                     0x00,0x00,0x00,0x00 };
                CREDIT[6] = (uint8_t)(rem >> 24);
                CREDIT[7] = (uint8_t)(rem >> 16);
                CREDIT[8] = (uint8_t)(rem >> 8);
                CREDIT[9] = (uint8_t)rem;
                (void)send_framed(dev, CREDIT, sizeof(CREDIT));
            }
        } else {
            /* Partial chunk: device flushed on teardown; stop reading. */
            break;
        }
    }
    *got = total;
    return 0;
}

int nidaq_usb6009_cont_active(nidaq_usb6009 *dev)
{
    return dev != NULL && dev->cont_active;
}

/* ---- Digital I/O (dio.pcapng) ------------------------------------------- */

/* Captured forms (dio.pcapng frames 1616-1658):
 *   port read   01 0e 02 10 00 00 00 03 00 00
 *               -> extended ACK 01 00 00 00 00 02 00 03 <V8> 00 (10 B)
 *   port write  01 0f 02 10 00 00 00 03 00 00 03 <V8> 00 00 -> 6-B ACK
 *   direction   01 12 02 10 00 00 00 04 <M8> 00 00 04 00 00 -> 6-B ACK
 *               (M8: ff = port0 lines 0-7 output at DO task start; f0 =
 *               lines 4-7 output / 0-3 input at DI lines0:3 task start).
 * Line masking of read values is host-side (driver read 15 = 0xaf & 0x0f). */
int nidaq_usb6009_dio_read_port(nidaq_usb6009 *dev, uint8_t *value)
{
    static const uint8_t CMD[] = { 0x01,0x0e,0x02,0x10, 0x00,0x00,
                                   0x00,0x03, 0x00,0x00 };
    if (dev == NULL || dev->handle == NULL || value == NULL) {
        return -1;
    }
    int rc = send_framed(dev, CMD, sizeof(CMD));
    if (rc != 0) {
        return rc;
    }
    uint8_t ack[EP1_MAX_PACKET];
    int n = recv_framed(dev, ack, sizeof(ack));
    if (n < 0) {
        return n;
    }
    /* Extended ACK: standard 6-B ACK + status 00 03 + value byte. */
    if (n < 9 || memcmp(ack, ACK_PAYLOAD, sizeof(ACK_PAYLOAD)) != 0 ||
        ack[6] != 0x00 || ack[7] != 0x03) {
        return -5;
    }
    *value = ack[8];
    return 0;
}

int nidaq_usb6009_dio_write_port(nidaq_usb6009 *dev, uint8_t value)
{
    uint8_t CMD[] = { 0x01,0x0f,0x02,0x10, 0x00,0x00, 0x00,0x03,
                      0x00,0x00, 0x03,0x00, 0x00,0x00 };
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    CMD[11] = value;
    return nidaq_usb6009_cmd(dev, CMD, sizeof(CMD));
}

int nidaq_usb6009_dio_set_dir(nidaq_usb6009 *dev, uint8_t dirmask)
{
    uint8_t CMD[] = { 0x01,0x12,0x02,0x10, 0x00,0x00, 0x00,0x04,
                      0x00,0x00, 0x00,0x04, 0x00,0x00 };
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    CMD[8] = dirmask;
    return nidaq_usb6009_cmd(dev, CMD, sizeof(CMD));
}

/* ---- Counter input (ci.pcapng, round 8) ----------------------------------
 * On-demand ctr0 edge counting: start sends the 10-byte arm
 * 01 0f 02 20 00 00 00 00 00 00 then the 6-byte go 01 09 02 20 00 00;
 * each scalar read is 01 0e 02 20 00 00 -> 16-B extended ACK carrying the
 * 32-bit count at payload bytes [6..9] (only the zero count is
 * evidence-captured: PFI0 floated during capture; the request carries no
 * [6..7] word for the ACK to echo, unlike the 10-B DIO read); stop is the
 * single 6-byte 01 0c 02 20 00 00 (no 01 0b, no delayed 01 0d), and a
 * clear after the stop sends nothing. */

int nidaq_usb6009_ci_start(nidaq_usb6009 *dev)
{
    static const uint8_t ARM[] = { 0x01,0x0f,0x02,0x20,
                                   0x00,0x00,0x00,0x00,0x00,0x00 };
    static const uint8_t GO[] = { 0x01,0x09,0x02,0x20,0x00,0x00 };
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    int rc = nidaq_usb6009_cmd(dev, ARM, sizeof(ARM));
    if (rc != 0) {
        return rc;
    }
    return nidaq_usb6009_cmd(dev, GO, sizeof(GO));
}

int nidaq_usb6009_ci_read_count(nidaq_usb6009 *dev, uint32_t *count)
{
    static const uint8_t CMD[] = { 0x01,0x0e,0x02,0x20,0x00,0x00 };
    if (dev == NULL || dev->handle == NULL || count == NULL) {
        return -1;
    }
    int rc = send_framed(dev, CMD, sizeof(CMD));
    if (rc != 0) {
        return rc;
    }
    uint8_t ack[EP1_MAX_PACKET];
    int n = recv_framed(dev, ack, sizeof(ack));
    if (n < 0) {
        return n;
    }
    if (n < 10 || memcmp(ack, ACK_PAYLOAD, sizeof(ACK_PAYLOAD)) != 0) {
        return -5;  /* unexpected ACK */
    }
    *count = (uint32_t)ack[6] | ((uint32_t)ack[7] << 8)
           | ((uint32_t)ack[8] << 16) | ((uint32_t)ack[9] << 24);
    return 0;
}

int nidaq_usb6009_ci_stop(nidaq_usb6009 *dev)
{
    static const uint8_t CMD[] = { 0x01,0x0c,0x02,0x20,0x00,0x00 };
    if (dev == NULL || dev->handle == NULL) {
        return -1;
    }
    return nidaq_usb6009_cmd(dev, CMD, sizeof(CMD));
}

/* Teardown exactly as captured: 01 0b / 01 0c / 01 0c 02 03, then (after
 * the device flushes its FIFO remainder) 01 0d. */
int nidaq_usb6009_ai_cont_stop(nidaq_usb6009 *dev)
{
    if (dev == NULL || !dev->cont_active) {
        return 0;
    }
    (void)cmd_status_ack(dev, POST1, sizeof(POST1));
    (void)cmd_status_ack(dev, POST2, sizeof(POST2));
    (void)cmd_status_ack(dev, POST3, sizeof(POST3));
    /* Give the device a moment to flush the FIFO remainder (capture: the
     * partial chunk lands between POST3 and POST4); any pending read is
     * cancelled and dropped. */
    struct timeval tv = { 0, 200 * 1000 };
    libusb_handle_events_timeout(dev->ctx, &tv);
    (void)cmd_status_ack(dev, POST4, sizeof(POST4));
    dev->cont_active = 0;
    dev->cont_credit_k = 0;
    dev->cont_hold_len = 0;  /* session over: no codes carry across */
    return 0;
}
