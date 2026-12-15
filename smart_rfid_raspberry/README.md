# Smart RFID Sorting - Raspberry Pi Controller

Phase 2 provides an independent Raspberry Pi hardware controller. It does not mix PC data storage or web UI responsibilities into the controller.

## Features

- Flask REST API
- Simulation mode enabled by default
- RFID reader interface
- Dobot Magician interface
- Configurable UID registry
- Sorting state machine
- VIP, Standard, unknown UID, and read-failure handling
- Emergency stop
- SQLite-backed local event queue
- Network event synchronization
- Dynamic Dobot serial-port discovery
- USB/RFID detection information

## Installation

On a Raspberry Pi 4 with Raspberry Pi OS:

```bash
cd smart_rfid_raspberry
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

## Run

Simulation mode:

```bash
python run.py
```

The API starts on port `5001`.

Set `CONTROLLER_API_TOKEN` and the matching PC token when network authentication is required.

### Laptop 3D simulation with Pi RFID

To use the Pi's physical RFID reader while moving only the laptop's 3D robot, set these values in the Pi `.env`:

```dotenv
HARDWARE_MODE=simulation
RFID_MODE=physical
DOBOT_MODE=simulation
PI_TO_PC_SCAN_BRIDGE=true
PC_API_URL=http://192.168.10.1:5000
PC_API_TOKEN=<same value as PC PC_INGEST_TOKEN>
CONTROLLER_API_TOKEN=<same value as PC RASPBERRY_PI_TOKEN>
```

Set the PC `RASPBERRY_PI_URL` to `http://192.168.10.2:5001`, and configure the matching tokens in its `.env`. Restart both services and choose **PC + Raspberry Pi 3D Simulation** in the PC deployment page. The bridge forwards scans only; the Pi rejects sorting-cycle requests while it is active and uses a simulated Dobot. This does not enable physical robot movement or bypass physical-mode calibration.

## API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/status` | Controller, reader, Dobot, and queue status |
| POST | `/api/cycle` | Start a sorting cycle or simulated UID cycle |
| POST | `/api/emergency-stop` | Activate emergency stop |
| GET | `/api/coordinates` | Display coordinate configuration status |
| POST | `/api/tags` | Replace the UID registry |
| POST | `/api/events/sync` | Send pending events to the PC |
| GET | `/api/events` | Inspect pending event queue entries |

Example:

```bash
curl -H "Authorization: Bearer YOUR_TOKEN" http://127.0.0.1:5001/api/status
curl -X POST -H "Content-Type: application/json" \
  -d '{"uid":"04A1B2C3"}' \
  http://127.0.0.1:5001/api/cycle
```

## Tests

```bash
pytest -q
```

## Virtual Testing

Default simulation mode supports:

- VIP UID `04A1B2C3` → RIGHT
- Standard UID `04D4E5F6` → LEFT
- Unknown UID `DEADBEEF` → SAFE
- Empty UID or reader timeout → failed SAFE state

No physical movement occurs in simulation mode.

## Physical Integration Boundary

The physical reader implementation deliberately stops until the exact reader model and USB protocol are verified. The Dobot serial connection starts at 8-N-1 on 115200 baud, but no SDK movement or coordinates are assumed.

Before physical mode:

1. Run `lsusb`, serial and HID inspections, and `pcsc_scan`.
2. Confirm the reader VID/PID and actual communication protocol.
3. Install only the verified reader SDK or library.
4. Confirm Dobot SDK compatibility with Raspberry Pi OS.
5. Dynamically locate the Dobot serial device.
6. Calibrate all coordinates while the robot is supervised.
7. Store coordinates outside source code.
8. Validate suction and emergency-stop behavior.

Set `HARDWARE_MODE=physical` only after these checks.

## Limitations

- RFID protocol-specific code is not fabricated.
- Dobot SDK motion commands are not fabricated.
- Physical coordinates are not available.
- Actual RFID and robot hardware are not physically verified.
- The Phase 2 network queue retains events locally until acknowledged by the PC.

## Phase 5 Physical Preflight

Before physical mode:

- Confirm the VOTTAN reader uses HID keyboard emulation.
- VID `34BF`, PID `FF03` are the supplied USB identifiers.
- On Raspberry Pi OS, install `evdev` dependencies and grant `/dev/input` access.
- Verify each HID key and Enter suffix produces normalized 4-byte or 7-byte UID text.
- Open `/api/coordinates` and initialize all positions as `UNCALIBRATED`.
- Calibrate Home, Ready, Pickup, Scan, VIP Right, Standard Left, and Safe positions with X/Y/Z/R fields.
- Enable only supervised manual jog/test movements.
- Require a verified independent physical emergency-stop circuit.
- Use `/api/safety/reset` only after the physical E-stop is released and inspected.
- Automatic sorting is locked until every required coordinate is verified and the first physical test is confirmed.
