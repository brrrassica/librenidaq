/* SPDX-License-Identifier: MIT */
#include "usb6009.h"

#include <libusb-1.0/libusb.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
