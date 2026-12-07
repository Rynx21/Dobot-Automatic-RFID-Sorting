# Phase 4 Virtual Testing

Phase 4 runs only simulated RFID and Dobot behavior. It does not drive physical hardware and must not be used as proof of physical sorting accuracy.

## Run the workflow script

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_raspberry"
.venv\Scripts\Activate.ps1
python scripts\phase4_virtual_workflow.py
```

## Expected virtual scenarios

| Scenario | UID | Expected outcome | Destination |
|---|---|---|---|
| VIP | `04A1B2C3` | success | RIGHT |
| Standard | `04D4E5F6` | success | LEFT |
| Unregistered | `DEADBEEF` | fallback | SAFE |
| Failed read | No UID | failed | SAFE |

The report includes `"hardware_movement": false` and labels all events as `simulation`.

## Run automated tests

PC:

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_pc"
.venv\Scripts\Activate.ps1
pytest -q
```

Raspberry:

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\smart_rfid_raspberry"
.venv\Scripts\Activate.ps1
pytest -q
```

## Network recovery tests

Virtual tests cover:

- Queue deduplication
- Network-outage event retention
- Queue restoration after controller recreation
- PC duplicate event rejection
- Simulation and physical data-source separation
- API authentication

## Metrics

The PC analytics summary is source-aware:

- Total virtual events
- Successful virtual sorts
- Failed/fallback virtual sorts
- Success and failure percentages
- Average cycle time

Use the `source=simulation` filter before generating virtual reports.

## Research limitations

Passing virtual tests proves software behavior only. It does not verify:

- Real RFID reader protocol or UID retrieval
- RFID sticker placement
- Actual Dobot serial SDK
- Physical pickup or suction
- Scan height
- Calibrated coordinates
- Sorting destination accuracy
- Real cycle time
