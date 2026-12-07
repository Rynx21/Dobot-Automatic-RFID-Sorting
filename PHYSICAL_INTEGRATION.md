# Phase 5 Physical Hardware Integration

Phase 5 introduces the physical hardware boundaries but does not authorize motion. Motion remains disabled until the operator completes supervised calibration and confirmation.

## VOTTAN USB HID RFID Reader

Confirmed USB identifiers:

- Model: VOTTAN
- VID: `34BF`
- PID: `FF03`
- Interface: USB HID keyboard emulation

The Raspberry Pi HID reader is implemented with Linux `evdev`.

Installation:

```bash
sudo apt-get update
sudo apt-get install -y python3-dev libevdev-dev
sudo usermod -aG input "$USER"
```

Install the Python dependencies and reboot or log out:

```bash
cd smart_rfid_raspberry
source .venv/bin/activate
pip install -r requirements.txt
```

Verify device access:

```bash
lsusb
ls -l /dev/input/by-id/
python3 -c "import evdev; print(evdev.list_devices())"
```

UID text must end with Enter. Supported normalized UID lengths are 8 hexadecimal characters for a 4-byte tag and 14 hexadecimal characters for a 7-byte tag.

## Dobot Magician

The physical serial driver dynamically discovers serial ports and initially uses 115200 baud, 8-N-1. It uses packet framing for communication and can be replaced with the verified official SDK module on ARM.

Do not enable physical sorting until:

1. Raspberry Pi OS architecture is verified.
2. The Dobot serial device is discovered.
3. The communication response is verified with non-motion commands.
4. The official protocol packet behavior is confirmed.
5. Home, Ready, Pickup, Scan, Right, Left, and Safe positions are calibrated.
6. The independent physical E-stop circuit is tested.
7. Suction and release behavior are tested with the workspace clear.
8. The operator confirms the first supervised physical test.

No numerical coordinate is supplied by this implementation.

## Coordinate Calibration

On the PC System Status page:

1. Set operator-verified X, Y, Z, and R values.
2. Save each required position.
3. Mark it verified only after observing the physical result.
4. Perform supervised manual jog operations.
5. Confirm the first physical test explicitly.

Automatic sorting remains disabled when any required position is missing or uncalibrated.

## API Preflight Routes

- `GET /api/status`
- `GET /api/coordinates`
- `POST /api/coordinates`
- `POST /api/coordinates/test`
- `POST /api/coordinates/confirm`
- `POST /api/manual/jog`
- `POST /api/emergency-stop`
- `POST /api/safety/reset`

## Safety Reset

Software reset requires:

```json
{"physical_estop_released": true}
```

This only confirms software reset; it does not replace the physical E-stop circuit or prove that it is safe.

## Remaining Hardware Verification

The following must be completed on actual equipment:

- HID UID keyboard suffix behavior
- HID device permissions
- EVDEV duplicate-enter behavior
- Dobot serial response packet verification
- Dobot SDK ARM architecture
- Official command IDs and queued-command behavior
- Absolute or linear PTP motion mode
- Suction command and acknowledgment
- Workspace limits
- Physical E-stop wiring
- Real X/Y/Z/R values
- RFID scan distance
- Real sorting-cycle test sequence
