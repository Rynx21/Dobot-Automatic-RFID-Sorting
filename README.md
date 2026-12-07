# Smart Automated Sorting System Using RFID

This workspace contains two independent applications:

- [smart_rfid_pc](./smart_rfid_pc) - Flask web dashboard, database, exports, analytics, simulation, and research collection.
- [smart_rfid_raspberry](./smart_rfid_raspberry) - Raspberry Pi API, RFID/HID interface, Dobot interface, safety controls, state machine, and event queue.

## PC setup

Requirements: Python 3.10+.

```powershell
cd smart_rfid_pc
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python run.py
```

Open `http://127.0.0.1:5000`.

## Raspberry Pi setup

Requirements: Raspberry Pi OS and Python 3.10+.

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
cd smart_rfid_pc
python -m pytest -q

cd ..\smart_rfid_raspberry
python -m pytest -q
```

## Verification status

- PC application: implemented and tested.
- Raspberry controller: implemented and tested in simulation.
- Network integration: implemented and tested with mocked network failures.
- Physical HID and Dobot boundaries: implemented and locked for preflight.
- Physical coordinates: not supplied or fabricated.
- Physical hardware: not claimed as verified.

## Run this project on your computer

### 1. Install prerequisites and get the project

Install Git and Python 3.10 or newer. Clone this repository, then enter its
folder:

```bash
git clone https://github.com/Rynx21/Dobot-Automatic-RFID-Sorting.git
cd Dobot-Automatic-RFID-Sorting
```

The PC web application runs on Windows, macOS, or Linux with Python. The
Raspberry Pi controller requires Raspberry Pi OS (or a compatible Linux
computer). The two applications can be run independently.

### 2. Run the PC web application

From the repository folder:

**Windows PowerShell**

```powershell
cd smart_rfid_pc
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

**macOS or Linux**

```bash
cd smart_rfid_pc
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python run.py
```

Open `http://127.0.0.1:5000` in a browser. The development login is
`admin` / `admin123`; change the credentials and secret values in `.env`
before normal use. Keep `.env` private and do not expose this development
server directly to the internet.

To run the PC application's tests, open another terminal, enter
`smart_rfid_pc`, activate its virtual environment, then run:

```bash
python -m pytest -q
```

### 3. Optional: run the Raspberry Pi controller

On Raspberry Pi OS, from the repository folder:

```bash
cd smart_rfid_raspberry
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python run.py
```

The controller API listens on port `5001`. Configure private API tokens in
`.env` before connecting it to the PC application. To run its tests:

```bash
python -m pytest -q
```

Simulation is the default. Do not enable physical hardware mode until you
have reviewed the hardware safety guidance above and completed the required
device verification, coordinate calibration, and supervised safety checks.
