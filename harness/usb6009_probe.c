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

    /* NOTE: no stray EP1 IN read before timed AI. An EP1 IN read issued with
     * nothing pending preceded every failing timed attempt on 2026-12-07
     * (rc=-6 in the config chain); timed as the very first EP1 traffic
     * streams correctly (step-probe evidence, 2026-12-07). */

    /* Phase 2: framed-command layer derived from artifacts/usb6009-win-vm-daqmx. */
    printf("-- framed protocol probes (templates from committed captures) --\n");
    int rc2;
    /* Round-1 style: timed acquisition as the FIRST device traffic.
     * (AO writes / on-demand reads below run only if timed failed, so each
     * session tests exactly one ordering.) */
    {
        uint16_t stream[400];
        size_t got = 0;
        rc2 = nidaq_usb6009_ai_timed_raw(dev, 1000, 2, 0, 200, stream, 400, &got);
        printf("ai_timed FIRST 1kS/s 2ch n=200 rc=%d got=%zu first=%04x %04x %04x %04x\n",
               rc2, got,
               got > 0 ? stream[0] : 0, got > 1 ? stream[1] : 0,
               got > 2 ? stream[2] : 0, got > 3 ? stream[3] : 0);
        if (rc2 == 0) {
            /* Timed works: continue with the 1-channel variant (round 4). */
            uint16_t stream1[200];
            size_t got1 = 0;
            int rc3 = nidaq_usb6009_ai_timed_raw(dev, 1000, 1, 0, 200, stream1,
                                                 200, &got1);
            printf("ai_timed 1kS/s 1ch ai0 n=200 rc=%d got=%zu first=%04x %04x %04x %04x\n",
                   rc3, got1,
                   got1 > 0 ? stream1[0] : 0, got1 > 1 ? stream1[1] : 0,
                   got1 > 2 ? stream1[2] : 0, got1 > 3 ? stream1[3] : 0);
            nidaq_usb6009_close(dev);
            printf("OK closed.\n");
            return 0;
        }
        fflush(stdout);
    }

    uint16_t aocode = 0;
    int rc2b = nidaq_usb6009_ao_write(dev, 0, 0.0, &aocode);
    printf("ao_write ao0 0.0V rc=%d raw_code=0x%04x\n", rc2b, aocode);
    if (rc2b == 0) {
        uint16_t c2 = 0;
        nidaq_usb6009_ao_write(dev, 0, 2.5, &c2);
        printf("ao_write ao0 2.5V raw_code=0x%04x\n", c2);
        nidaq_usb6009_ao_write(dev, 0, 0.0, NULL);
    }
    uint16_t adc = 0;
    rc2b = nidaq_usb6009_ai_on_demand_raw(dev, &adc);
    printf("ai_on_demand_raw rc=%d code=0x%04x\n", rc2b, adc);
    if (rc2b == 0) {
        double volts = 0;
        if (nidaq_usb6009_ai_on_demand_volts(dev, &volts) == 0) {
            printf("ai_on_demand_volts rc=0 %.4f V (empirical loopback fit)\n",
                   volts);
        }
    }

    nidaq_usb6009_close(dev);
    printf("OK closed.\n");
    return 0;
}
