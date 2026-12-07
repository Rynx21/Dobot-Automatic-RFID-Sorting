# Update Notes

## Changes in this build

### 3D simulation graphics
- Added Medium, High, and Ultra graphics presets, with High selected by default.
- Improved tone mapping, exposure, directional lighting, and soft-shadow quality.
- Added device-capability-aware shadow-map sizing and capped render pixel ratio.
- Adjusted viewport height rules so the viewer uses more of the available laptop screen without forcing a 420 px minimum height.

### Automatic sorting
- Fixed a queue handoff race where a verified RFID scan could create a new box just as the current queue was finishing. The new box could remain waiting because the queue was still marked as running when the scan callback checked it.
- Added a restart request flag so a scan arriving during that handoff is picked up automatically when Auto Sorting remains enabled.
- Auto Sorting still uses the existing FIFO workflow and the existing virtual robot animation. VIP remains RIGHT and Standard remains LEFT.
- Resetting after a normal Stop restarts waiting work if Auto Sorting is still enabled. Emergency Stop reset keeps Auto Sorting disabled.

### Remove a box from the queue
- Added a Remove button for waiting boxes in the Sorting Queue.
- The next box about to be processed and the currently processing box are protected while sorting is active.
- A box being removed is temporarily reserved in the browser so the queue cannot select it while the delete request is in progress.
- The server only deletes boxes whose status is WAITING. Scan history is retained.

## Preserved
- Continuous RFID arming and Windows Raw Input files were not rewritten.
- PC_ONLY and PC + Raspberry Pi deployment separation remains in place.
- No physical Dobot movement commands were added. This work changes the PC-only visual simulator and its queue management only.
- Raspberry Pi application source files were not changed.

## Validation
- JavaScript syntax check: passed for `dobot_simulator_3d.js` and `virtual_sorting.js`.
- Python syntax compilation: passed for all 21 Python source files.
- Added backend tests for removing a waiting box while preserving scan history and rejecting removal of a processing box.
- The pytest suite could not be executed in this environment because the runtime did not have compatible Flask/SQLAlchemy dependencies available and network access was unavailable for installing them.
- Physical RFID reader and Dobot hardware tests were not performed. The graphics and sorting workflow remain simulation-only; the procedural robot geometry is still an approximation, not official CAD or calibrated physical kinematics.

## Local setup note
The PC application's `.env` file was not included in this ZIP to avoid repackaging local secrets. Copy `smart_rfid_pc/.env.example` to `smart_rfid_pc/.env` and enter your own local credentials and tokens before running the application. The existing SQLite database files were preserved.
