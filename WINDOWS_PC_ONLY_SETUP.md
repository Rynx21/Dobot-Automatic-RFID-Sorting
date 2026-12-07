# Windows PC-Only Deployment

PC-only mode runs on the Windows laptop independently of a Raspberry Pi.

## What runs in PC-only mode

- Flask dashboard
- SQLite database
- Windows USB HID RFID listener
- UID registry and decimal/hex normalization
- Simulated Dobot pickup, scan, sorting, release, and Ready sequence
- Sorting history and research exports

No physical Dobot command or Raspberry Pi command is sent in PC-only mode.

## Windows prerequisites

1. Use Python 3.10 or newer.
2. Connect the 13.56 MHz USB RFID reader.
3. Verify its HID VID/PID:

```powershell
Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match "VID_34BF|PID_FF03" }
```

4. Install dependencies:

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_pc"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

The selected HID device is not a generic keyboard listener. The implementation enumerates HID devices and opens only VID `34BF`, PID `FF03`.

## Start

```powershell
python run.py
```

Open `http://127.0.0.1:5000`.

Default login:

- Username: `admin`
- Password: `admin123`

Change credentials in `.env`.

## Activate PC-only mode

1. Open **Deployment Mode**.
2. Confirm **Activate PC-Only Mode**.
3. Open the dashboard and verify **PC-ONLY MODE** is prominent.
4. Start the RFID listener if it is not running.
5. Scan a tag.

The scanned UID should appear immediately in the dashboard through Server-Sent Events.

## UID formats

The webapp accepts:

- 8-character hexadecimal UID: `04A1B2C3`
- 14-character hexadecimal UID
- Decimal UID: `2998621267`
- Explicit decimal: `DEC:2998621267`
- Explicit hex: `0xB2BB5453`

Decimal UIDs are converted to 4-byte or 7-byte hexadecimal format.

## Diagnostic routes

These routes require login:

- `/api/rfid/status`
- `/api/rfid/start`
- `/api/rfid/stop`
- `/api/rfid/latest`
- `/api/rfid/stream`
- `/api/pc-only/cycle`
- `/api/deployment/status`

## Testing

```powershell
pytest -q
```

Virtual PC-only cycle:

```powershell
curl.exe -X POST http://127.0.0.1:5000/api/pc-only/cycle `
  -H "Content-Type: application/json" `
  -d '{"uid":"04A1B2C3","cycle_time_ms":800}'
```

## Troubleshooting

- Confirm VID/PID with Device Manager or `Get-PnpDevice`.
- Keep other applications from exclusively opening the HID reader.
- Run as a standard user unless Windows HID access requires elevation.
- If no UID appears, verify the reader is configured to send Enter after each scan.
- If decimal and hexadecimal values disagree, verify reader byte order and sticker encoding.
- PC-only mode does not prove physical Dobot behavior.
