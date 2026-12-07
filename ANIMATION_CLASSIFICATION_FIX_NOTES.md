# 3D Sorting Animation and RFID Classification Fixes

## Changes

- The 3D robot now starts in its visual Ready/standby pose. Each sorting cycle visibly moves from Ready to the loading/pickup pose, attaches the box with the suction visual, lifts it, carries it to the registry-derived destination, releases it, and returns to Ready.
- A newly validated RFID box now has a short drop-in spawn animation at the loading area. Automatic sorting waits for that spawn animation to finish before starting the robot cycle.
- Auto Sorting is enabled by default. It can still be turned off using the existing checkbox.
- The PC app canonicalizes registered categories (`VIP`, `VIP TAG`, `STANDARD`, `STANDARD TAG`) and active status case-insensitively before assigning a destination.
- The scan response now includes an explicit destination: VIP -> RIGHT; Standard -> LEFT.
- The browser refuses to create a box if the server response does not contain a recognized VIP/Standard category and its matching destination. Unknown or malformed classifications are rejected instead of being assigned to the safe bin as if they were registered.
- Cycle-start and cycle-finish validation use the same canonical category rules, preventing case/spacing differences in registry values from changing a valid registered box into a SAFE result.
- Added regression assertions for VIP/RIGHT, Standard/LEFT, and legacy category/status casing.

## Important registry observation in the supplied database snapshot

The database included with this project contains two physical-looking `B2BB...` UIDs registered as VIP (`B2BB7753` and `B2BB5453`). The Standard example currently present is `04D4E5F6`. Several other `B2BB...` scans in the saved scan history are marked REJECTED because those exact UIDs are not registered in the database snapshot. The app intentionally does not create boxes for unregistered UIDs. If the physical Standard sticker has a different UID, register that exact UID as Standard before testing it.

## Validation

- Python source compilation: passed.
- JavaScript syntax checks: passed.
- Full pytest suite: not run successfully in this environment because Flask and PyWinUSB are not installed (`ModuleNotFoundError`). Run `pip install -r requirements.txt` in the PC app virtual environment, then `python -m pytest -q`.
- Browser animation and physical RFID/Dobot operation still require verification on the user's Windows PC. The Dobot remains a visual-only simulation in PC_ONLY mode.
