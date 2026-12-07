# Smart Automated Sorting System Using RFID

This workspace contains two independent applications:

- [smart_rfid_pc](./smart_rfid_pc) - Flask web dashboard, database, exports, analytics, simulation, and research collection.
- [smart_rfid_raspberry](./smart_rfid_raspberry) - Raspberry Pi API, RFID/HID interface, Dobot interface, safety controls, state machine, and event queue.

## PC setup

Requirements: Python 3.10+.

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_pc"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python run.py
```

Open `http://127.0.0.1:5000`.

## Raspberry Pi setup

Requirements: Raspberry Pi OS, Python 3.10+ or a supported Raspberry Pi Python 3 release.

```bash
cd smart_rfid_raspberry
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python run.py
```

The controller API listens on port `5001`.

## Hardware safety

- Never enable `HARDWARE_MODE=physical` until the exact reader protocol and Dobot communication are verified.
- The VOTTAN reader is identified as USB HID keyboard emulation; `evdev` requires Raspberry Pi input-device permissions.
- All Dobot coordinates begin as `UNCALIBRATED`.
- Physical motion is blocked until calibrated positions are saved and operator confirmation is completed.
- Use an independently wired, normally closed, latching physical E-stop circuit.
- Software stop and network loss do not replace the physical safety circuit.

## Documentation

- [Network API](./smart_rfid_pc/NETWORK_API.md)
- [Virtual testing](./VIRTUAL_TESTING.md)
- [Physical integration](./PHYSICAL_INTEGRATION.md)
- [Research data collection](./RESEARCH_DATA_COLLECTION.md)
- [PC application README](./smart_rfid_pc/README.md)
- [Raspberry application README](./smart_rfid_raspberry/README.md)

## Test commands

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_pc"
.venv\Scripts\python.exe -m pytest -q

cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_raspberry"
.venv\Scripts\python.exe -m pytest -q
```

## Verification status

- PC application: implemented and tested.
- Raspberry controller: implemented and tested in simulation.
- Network integration: implemented and tested with mocked network failures.
- Physical HID and Dobot boundaries: implemented and locked for preflight.
- Physical coordinates: not supplied or fabricated.
- Physical hardware: not claimed as verified.
