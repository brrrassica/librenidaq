/* SPDX-License-Identifier: MIT */
/* Phase-2 hardware probe: open a real NI USB-6009 via libusb, dump verified
 * descriptor info, exercise a control transfer, probe a bulk endpoint.
 * Honest: no NI wire protocol is assumed; bulk read is expected to time out
 * without Phase-1 protocol captures.
 */
#include "usb6009.h"

#include <stdio.h>

static const char *speed_name(int s)
{
    switch (s) {
    case 1: return "low (1.5Mbps)";
    case 2: return "full (12Mbps)";
    case 3: return "high (480Mbps)";
    case 4: return "super (5Gbps)";
    default: return "unknown";
    }
}

int main(void)
{
    nidaq_usb6009 *dev = NULL;
    int rc = nidaq_usb6009_open(&dev);
    if (rc != 0 || dev == NULL) {
        printf("FAIL nidaq_usb6009_open rc=%d (device 3923:717b not found / cannot open)\n", rc);
        return 1;
    }

    nidaq_usb6009_info info;
    rc = nidaq_usb6009_get_info(dev, &info);
    if (rc != 0) {
        printf("FAIL nidaq_usb6009_get_info rc=%d\n", rc);
        nidaq_usb6009_close(dev);
        return 1;
    }

    printf("USB6009 opened via libusb\n");
    printf("  vid=0x%04x pid=0x%04x bcdUSB=0x%04x bcdDevice=0x%04x speed=%s\n",
           info.vid, info.pid, info.bcd_usb, info.bcd_device, speed_name(info.speed));
    printf("  manufacturer='%s' product='%s' serial='%s'\n",
           info.manufacturer, info.product, info.serial);
    printf("  numInterfaces=%u endpoints_iface0=%u\n",
           info.num_interfaces, info.num_endpoints_iface0);

    /* Verified standard control transfer: GET_DESCRIPTOR(STRING, langid list). */
    unsigned char buf[255];
    int n = nidaq_usb6009_control(dev, 0x80 /* IN|STANDARD|DEVICE */, 0x06 /* GET_DESCRIPTOR */,
                                  0x0300 /* STRING, index 0 */, 0, buf, sizeof(buf), 1000);
    printf("control GET_DESCRIPTOR string0 rc=%d%s\n", n, n > 0 ? " (ok)" : " (failed)");

    /* Probe bulk IN on EP1: honest, no protocol -> expect timeout/empty. */
    unsigned char bulk[64];
    int xferred = 0;
    int br = nidaq_usb6009_bulk(dev, NIDAQ_USB6009_EP1_IN, bulk, (int)sizeof(bulk), &xferred, 200);
    printf("bulk IN EP1_IN probe rc=%d transferred=%d (no NI protocol; timeout expected)\n", br, xferred);

    nidaq_usb6009_close(dev);
    printf("OK closed.\n");
    return 0;
}
