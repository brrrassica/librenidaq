/* SPDX-License-Identifier: MIT */
/* Phase 2: real libusb transport for the NI USB-6009 (clean-room).
 *
 * This layer does NOT implement NI's wire protocol. It provides verified
 * USB transport: device discovery, descriptor reading, interface claim,
 * control/bulk transfer, re-enumeration. Protocol opcodes on top of this
 * require Phase-1 captures, which on this system are blocked because
 * NI-DAQmx cannot load its nipalk/nikal kernel driver (see docs/phase1-usb6009.md).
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

#ifdef __cplusplus
}
#endif

#endif
