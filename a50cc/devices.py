"""Read-only USB discovery for ASTRO A50 base stations.

Known IDs are deliberately limited to IDs backed by public Linux project
references. Unknown ASTRO/Logitech USB devices are shown as unverified rather
than being sent guessed commands.
"""
from dataclasses import dataclass
import usb.core

KNOWN = {
    (0x9886, 0x002C): ("ASTRO A50 Gen 4", "Gen 4 base station; protocol library exists"),
    (0x046D, 0x0B1C): ("ASTRO A50 Gen 5", "Gen 5 base station; read-only detection verified"),
}

@dataclass
class DeviceInfo:
    vendor_id: int
    product_id: int
    name: str
    detail: str
    manufacturer: str = ""
    product: str = ""

    @property
    def usb_id(self):
        return f"{self.vendor_id:04x}:{self.product_id:04x}"

def discover():
    found = []
    for dev in usb.core.find(find_all=True) or []:
        vid, pid = int(dev.idVendor), int(dev.idProduct)
        manufacturer = product = ""
        try:
            manufacturer = usb.util.get_string(dev, dev.iManufacturer) if dev.iManufacturer else ""
            product = usb.util.get_string(dev, dev.iProduct) if dev.iProduct else ""
        except Exception:
            pass
        if (vid, pid) in KNOWN:
            name, detail = KNOWN[(vid, pid)]
            found.append(DeviceInfo(vid, pid, name, detail, manufacturer or "", product or ""))
        elif any(s and ("astro" in s.lower() or "logitech" in s.lower())
                 for s in (manufacturer, product)):
            label = product or manufacturer or "ASTRO/Logitech USB device"
            found.append(DeviceInfo(vid, pid, f"{label} (unverified)", 
                                    "Detected by USB descriptor; model/protocol not yet verified",
                                    manufacturer or "", product or ""))
    return found

def usb_error_text(exc):
    return str(exc)
