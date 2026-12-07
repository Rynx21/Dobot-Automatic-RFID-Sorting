from serial.tools import list_ports


def list_usb_devices():
    devices = []
    for item in list_ports.comports():
        devices.append({
            "device": item.device,
            "vid": item.vid,
            "pid": item.pid,
            "serial_number": item.serial_number,
            "manufacturer": item.manufacturer,
            "product": item.product,
            "description": item.description,
        })
    return devices
