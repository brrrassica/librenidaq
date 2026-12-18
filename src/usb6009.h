/* SPDX-License-Identifier: MIT */
/* Real libusb transport + verified protocol layer for the NI USB-6009 (clean-room).
 *
 * Phase 2: the framed command protocol below was derived exclusively from
 * host-side usbmon captures of NI-DAQmx driving the device
 * (artifacts/usb6009-win-vm-daqmx/). No NI code was disassembled; every
 * command template is a captured byte sequence with parameter words decoded
 * by differential comparison across captures (see tools/frame_trace.py).
 */
#ifndef LIBRENIDAQ_USB6009_H
#define LIBRENIDAQ_USB6009_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define NIDAQ_USB_VID 0x3923        /* National Instruments */
#define NIDAQ_USB6009_PID 0x717b    /* NI USB-6009 */
#define NIDAQ_USB6009_IFACE 0       /* single vendor interface */

/* Bulk endpoints observed in the USB-6009 configuration descriptor. */
#define NIDAQ_USB6009_EP1_IN  0x81  /* bulk IN  64B */
#define NIDAQ_USB6009_EP1_OUT 0x01  /* bulk OUT 64B */
#define NIDAQ_USB6009_EP2_IN  0x82  /* bulk IN  64B */
#define NIDAQ_USB6009_EP2_OUT 0x02  /* bulk OUT 64B */

typedef struct nidaq_usb6009 nidaq_usb6009;

typedef struct {
    uint16_t vid;
    uint16_t pid;
    uint16_t bcd_usb;
    uint16_t bcd_device;
    int speed;                  /* libusb_speed enum */
    uint8_t num_interfaces;
    uint8_t num_endpoints_iface0;
    char manufacturer[64];
    char product[64];
    char serial[64];
} nidaq_usb6009_info;

/* Find + open the USB-6009, claim interface 0. Returns 0 on success. */
int  nidaq_usb6009_open(nidaq_usb6009 **out);
/* Populate info from descriptors + string descriptors. */
int  nidaq_usb6009_get_info(nidaq_usb6009 *dev, nidaq_usb6009_info *info);
/* Synchronous control transfer. */
int  nidaq_usb6009_control(nidaq_usb6009 *dev, uint8_t request_type,
                           uint8_t request, uint16_t value, uint16_t index,
                           unsigned char *data, uint16_t length, unsigned timeout_ms);
/* Synchronous bulk transfer. Returns bytes transferred or <0. */
int  nidaq_usb6009_bulk(nidaq_usb6009 *dev, unsigned char endpoint,
                        unsigned char *data, int length,
                        int *transferred, unsigned timeout_ms);
/* Release interface, close, free. */
void nidaq_usb6009_close(nidaq_usb6009 *dev);

/* ---- Framed command layer (Phase 2) -------------------------------------
 * Wire format verified from host-usbmon captures of NI-DAQmx driving the
 * device (artifacts/usb6009-win-vm-daqmx/, tools/frame_trace.py):
 *
 *   bulk frame on EP1 OUT/IN = [u16 flags][u16 total][u16 total-4][payload]
 *   - all fields big-endian; flags observed 0x0001 on framed transfers and
 *     0x0000 on some IN status frames; total == actual frame length.
 *   - standard ACK on EP1 IN: 12-byte frame, payload 01 00 00 00 00 02.
 *
 * Command payloads used below (payload hex, verbatim templates from the
 * captures with parameter words marked):
 *   AO on-demand write, 10 B: 01 0e 02 21 [chan u16] [code u16 BE] 00 00
 *     observed codes (ao0): 0 V->0xfff7, 1 V->0x0324, 2.5 V->0x07e8,
 *     5 V->0x0fd9; ao1 at 4 V->0x0c99. Linear fit ao0 ~813.25 codes/V with
 *     -9.25 offset (per-channel cal differs slightly: exact scaling unknown,
 *     refine with a loopback measurement).
 *   AI on-demand read: the captured multi-command template in
 *     nidaq_usb6009_ai_on_demand_raw(), result = 2 raw bytes on EP2 IN.
 *   AI timed: preamble + rate config (sample divisor word, 0x2710 = 10000
 *     for 1 kS/s => 10 MHz timebase) + start 01 13 02 + stop 01 15 02,
 *     samples streamed raw 16-bit on EP2 IN.
 *   AI timed, armed start (digital start trigger, digtrig2.pcapng): the
 *     timed config chain, then arm 01 14 02 00 00 00 00 00 <E8> 00
 *     (E8 = 0 rising edge, 1 falling) instead of start 01 13 02; the
 *     stream-prep command 01 0a 02 00 00 00 is absent while armed. The
 *     teardown's 01 0d follows 01 0c 02 03 by 2.0 s on armed tasks
 *     (contiguous on plain ones).
 */

/* Send a framed command on EP1 OUT and read the ACK on EP1 IN.
 * payload: command bytes (without the 6-byte frame header).
 * Returns 0 on success (ACK received), negative on error. */
int nidaq_usb6009_cmd(nidaq_usb6009 *dev, const uint8_t *payload, size_t len);

/* AO on-demand write of a raw DAC code to channel (0 or 1). */
int nidaq_usb6009_ao_write_raw(nidaq_usb6009 *dev, unsigned channel, uint16_t code);

/* AO on-demand write in volts via the empirical codes/V model above.
 * Returns 0 and stores the raw code used if code_out != NULL. */
int nidaq_usb6009_ao_write(nidaq_usb6009 *dev, unsigned channel,
                           double volts, uint16_t *code_out);

/* AI on-demand read: replays the captured command template (task config,
 * convert programming, start/stop, fetch) and returns the raw 16-bit ADC
 * code read on EP2 IN. Scaling to volts is intentionally NOT implemented:
 * the observed codes do not yet map to a verified volts conversion
 * (floating input read ~0xc784..0xc76c at a DAQmx-reported ~1.40 V). */
int nidaq_usb6009_ai_on_demand_raw(nidaq_usb6009 *dev, uint16_t *code);

/* AI on-demand read -> volts, using the empirical ao0->ai0 loopback fit
 * (artifacts/usb6009-win-vm-daqmx/loopback-sweep.txt, 11 points 0..5 V,
 * max deviation 6.4 mV). Valid for the captured on-demand template on
 * ai0; other channels/ranges were not loopback-verified. */
int nidaq_usb6009_ai_on_demand_volts(nidaq_usb6009 *dev, double *volts);

/* AI timed acquisition: configure the sample clock (divisor = 24 MHz/rate,
 * 3-point verified: 24 kHz->1000, 1 kHz->24000, 100 Hz->240000), start,
 * stream raw 16-bit BE codes from EP2 IN (interleaved channels), stop.
 * Captured templates: 2-channel finite (ai0:ai1, ai.pcapng) and 1-channel
 * finite (ai0 or ai1, ai1ch.pcapng). The low channel index is programmed in
 * the 01 0f 02 02 preamble only; all other config words are channel-
 * independent (verified by differential comparison across the captures).
 * max_codes is the buffer capacity in codes; *got receives the number of
 * codes read. */
int nidaq_usb6009_ai_timed_raw(nidaq_usb6009 *dev, unsigned rate_hz,
                               unsigned n_chan, unsigned chan_lo,
                               unsigned n_samples, uint16_t *codes,
                               size_t max_codes, size_t *got);

/* AI continuous acquisition (aicont.pcapng grammar): same config chain as
 * finite except the acquisition-mode word (P4 byte 7: 02) and the sample
 * count word (P6: 0); the buffer arm carries the 0x7fffffff streaming
 * budget and each consumed 800-byte EP2 chunk is credited back with the
 * captured 00 11 02 03 command (no ACK) carrying
 * 0x7fffffff - (i+1)*800. Whole 800-byte chunks are what move on the
 * wire, but reads deliver up to max_codes codes: codes held back from a
 * previous read are served first and any unconsumed tail of a chunk is
 * retained for the next call (issue #27), so a caller may ask for any
 * nonzero count per call without losing stream data. */
int nidaq_usb6009_ai_cont_start(nidaq_usb6009 *dev, unsigned rate_hz,
                                unsigned n_chan, unsigned chan_lo);
int nidaq_usb6009_ai_cont_read(nidaq_usb6009 *dev, uint16_t *codes,
                               size_t max_codes, size_t *got);
int nidaq_usb6009_ai_cont_stop(nidaq_usb6009 *dev);
/* Nonzero while a continuous AI session is streaming (for shim-side
 * start/stop bookkeeping). */
int nidaq_usb6009_cont_active(nidaq_usb6009 *dev);

/* AI timed, armed with a digital edge start trigger (digtrig2.pcapng
 * grammar): sends the shared timed config chain, then the 10-byte arm
 * command (01 14 ... <edge>) instead of the 6-byte start (01 13), and
 * without the EP2 stream-prep command; the device waits for the PFI0
 * edge. falling_edge selects the captured edge word (0 rising, 1
 * falling). */
int  nidaq_usb6009_ai_timed_arm(nidaq_usb6009 *dev, unsigned rate_hz,
                                unsigned n_chan, unsigned chan_lo,
                                unsigned n_samples, int falling_edge);
/* Armed-wait status polls: the captured ~64 ms 01 13 02 03 / 01 10 02 03
 * pairs (no EP2 transfer posted) until timeout_ms elapses. */
int  nidaq_usb6009_ai_armed_poll(nidaq_usb6009 *dev, unsigned timeout_ms);
/* Teardown of an armed task: captured postamble 01 0b / 01 0c / 01 0c 02 03
 * with the armed-only 2.0 s gap before 01 0d; blocks until 01 0d is sent.
 * Clears the armed state; no-op when nothing is armed. */
int  nidaq_usb6009_ai_armed_teardown(nidaq_usb6009 *dev);
/* Nonzero while an armed start-trigger session is waiting (shim-side
 * stop/clear bookkeeping). */
int  nidaq_usb6009_ai_armed_active(nidaq_usb6009 *dev);

/* Digital I/O port primitives (dio.pcapng). Direction mask: bit i = line i
 * is output (0xff = all 8 port0 lines out, 0xf0 = lines 4-7 out / 0-3 in).
 * Read values are whole-port; line masking is host-side. */
int nidaq_usb6009_dio_read_port(nidaq_usb6009 *dev, uint8_t *value);
int nidaq_usb6009_dio_write_port(nidaq_usb6009 *dev, uint8_t value);
int nidaq_usb6009_dio_set_dir(nidaq_usb6009 *dev, uint8_t dirmask);

/* Counter input, on-demand ctr0 edge counting (ci.pcapng). Start = arm
 * 01 0f 02 20 + go 01 09 02 20; scalar read = 01 0e 02 20 -> 16-B ACK with
 * the 32-bit count at payload [6..9]; stop = single 01 0c 02 20. */
int nidaq_usb6009_ci_start(nidaq_usb6009 *dev);
int nidaq_usb6009_ci_read_count(nidaq_usb6009 *dev, uint32_t *count);
int nidaq_usb6009_ci_stop(nidaq_usb6009 *dev);

#ifdef __cplusplus
}
#endif

#endif
