# Smart RFID Sorting - PC Application

Phase 1 provides the independent PC/web application. It does not control physical hardware.

## Features

- Flask login and session authentication
- SQLite database
- RFID tag registration and activation
- VIP/Standard classification
- Simulation-only sorting events
- Sorting history and CSV export
- Research summary statistics
- Automatic SQLite backup
- Raspberry Pi status integration point
- Responsive desktop/mobile interface
- Responsive Three.js Dobot Magician visual approximation, joint preview controls, and queue-based virtual sorting at `/simulator/3d`

## Installation

Requirements: Python 3.10 or newer.

```powershell
cd "C:\Users\FSOS\Desktop\Research Web App\Webapp\smart_rfid_pc"
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
```

Change `.env` credentials before normal use.

## Run

```powershell
python run.py
```

Open `http://127.0.0.1:5000`.

## Windows RFID Reader

PC-only scanning uses a separate Windows Raw Input helper process. The helper
registers for the keyboard top-level collection (usage page `0x01`, usage
`0x06`), enumerates devices with `GetRawInputDeviceList` /
`GetRawInputDeviceInfo`, and accepts scan characters only when the event's
device path contains VID `34BF` and PID `FF03`. It does not open the HID
interface and does not depend on PyWinUSB's report access. The existing
PyWinUSB implementation in `app/windows_hid.py` is retained for diagnostics;
an access-denied result there does not block Raw Input.

The helper communicates with Flask over inherited stdin/stdout pipes, not a
network listener. Device presence is reported only after Raw Input enumerates
the matching keyboard device. Device arrival/removal notifications update
reader status. No administrator privileges, driver replacement, global
keyboard hook, `RIDEV_INPUTSINK`, or background capture are used.

Capture is foreground-only. Arm continuous scanning in the Flask page, activate the visible
**Smart RFID Raw Input** window, and scan while that window is in the
foreground; then return to the browser. The helper filters out the laptop
keyboard and other device paths. It accepts Enter or Tab if the scanner sends
one, and otherwise completes after 250 ms without a key event. This interval
is covered by simulated event tests, but the connected reader's actual
terminator and timing have not yet been verified with a physical tag scan.
Box-creation capture remains armed across consecutive scans until the user
disarms, the reader disconnects, or a critical helper error occurs. The short
same-UID duplicate cooldown defaults to 0.75 seconds and is configurable with
`RFID_DUPLICATE_SCAN_COOLDOWN_SECONDS`.
The dashboard's **Start Reader Monitor** control displays captured UIDs only;
it does not create sorting-success events. To create boxes and run visible
sorting, use **3D Robot Viewer** and arm continuous scanning there. A virtual
sorting event is recorded only after the Three.js motion sequence returns the
robot to Ready.

Default development login:

- Username: `admin`
- Password: `admin123`

Use `DEFAULT_ADMIN_USER` and `DEFAULT_ADMIN_PASSWORD` in `.env` to override them.

## Test

```powershell
pytest -q
```

## Testing the Features

1. Sign in.
2. Open **RFID Tags** and verify the example UID records.
3. Register a UID using 8 hexadecimal characters for a 4-byte UID or 14 characters for a 7-byte UID. In **PC + Raspberry Pi 3D Simulation** mode, use **Scan new tag with Raspberry Pi** to fill the UID from an unregistered Pi scan, then choose its category and label and submit the form yourself.
4. Open **Simulation** and run VIP, Standard, unregistered, and failed scenarios.
5. Open **Sorting History** and verify each event is marked `simulation`.
6. Filter analytics and export a CSV.
7. Create a database backup on **System Status**.

## Simulation Data

The example VIP UID is `04A1B2C3`; the example Standard UID is `04D4E5F6`. Both are clearly seeded for development and can be deleted or deactivated.

Simulated events must not be used as evidence of physical sorting performance.

## 3D Simulator Status and Limitations

The simulator currently has an articulated, parent-child visual model with eased
base, rear-arm, forearm, and end-effector preview controls. The control ranges
are from DOBOT's [Magician User Guide V2.3.1](https://download.dobot.cc/DobotStudio-pro/20230816/Dobot%20Magician%20V2%20User%20Guide%20%28DobotLab-based%29%20V2.3.1.pdf):
J1 base `-90°..+90°`, J2 rear arm `0°..85°`, J3 forearm `-10°..+90°`, and J4
end-effector rotation `-90°..+90°` (Table 2.2, printed p. 9). The guide states
that positive joint directions are counter-clockwise and documents a Z-up
Cartesian frame (printed p. 6). These sourced ranges are used only to bound
virtual controls; they are not safety limits for physical operation.

Figure 2.9 (printed p. 10) shows external reference dimensions of 147 mm,
135 mm, 138 mm, and 158 mm. They do not specify all motor-center offsets or
the tool mounting transform, so the current generated geometry and pivot
offsets remain provisional and configurable. No CAD/STP file was found in the
project; the official download center and product page did not respond during
this research attempt, so no official CAD was obtained.

The viewer's current provisional scene values are base rotation height `1.02`,
shoulder offset `0.34`, upper-arm pivot distance `1.55`, forearm pivot distance
`1.22`, link thickness `0.29`, and link depth `0.36` scene units. They are
visual placeholders, not dimensions inferred from Figure 2.9 or manufacturer
pivot coordinates.

Cartesian inputs remain disabled. The guide alone does not provide enough
joint-center and tool-transform data to validate physical FK/IK or a full
manufacturer-to-scene coordinate transform. The viewer does not claim physical
kinematics and cannot command a robot.

- The viewer does not send movement commands to Raspberry Pi or physical hardware; existing deployment and hardware-status features remain independent.
- The viewer does not define physical robot coordinates or an RFID protocol.
- Authentication is suitable for a local research server, not a public deployment.
- The 3D simulator is a visual approximation only; it is not CAD-accurate or connected to robot commands. Its displayed tool position is in scene units, not Dobot coordinates.
- Three.js and OrbitControls are loaded from jsDelivr, so the browser needs internet access to render the 3D viewer.

### Virtual Sorting Workflow

The 3D viewer adds a virtual loading arc, boxes with underside RFID stickers,
an upward-facing reader, Standard-left and VIP-right bins, and a separate
unknown-UID safe bin. A box can only be created from an armed Raw Input capture
whose originating device path matches the reader, after the existing registry
confirms an active VIP or Standard UID. UID text entry in the Boxes panel is
not available; unregistered and invalid categories are rejected. Active boxes
are stored in the database and restored when the page reloads. New scans are
accepted while boxes wait or the virtual robot is sorting; the queue processes
boxes sequentially. A successful sort releases that UID for a later box; an
unsorted box remains assigned.

Fit View, Reset Camera, Expand/Collapse Controls, Fullscreen, and Low / Medium
/ High / Ultra / Custom graphics quality are available in the viewer toolbar.
High is the default. The collapsible Graphics Rendering panel provides live
resolution, pixel ratio, FXAA, shadow, lighting, material, tone-mapping,
exposure, environment, post-processing, and scene-label controls. Settings are
saved locally; effective pixel ratio is capped at 2. ResizeObserver updates the
existing renderer and camera without recreating the robot or changing its joint
angles. Floating labels identify the robot, loading area, RFID station, and
sorting bins. Labels use cached, high-resolution CanvasTextures with mipmaps,
anisotropic filtering, and device-pixel-ratio scaling capped at 2; textures are
rerasterized only when the effective viewport pixel ratio changes.
Robot Simulation Speed adjusts eased, delta-time-based visual motion from 25%
to 200%, including pauses between sorting actions, and can be changed during a
cycle. It does not change or command physical hardware. In the sorting
panel, **Enable Auto Sorting** starts FIFO processing immediately and keeps
checking for boxes added during a run, including scans that arrive as the
current queue is becoming empty. Disabling it during a run lets the current box
finish and leaves the remaining boxes queued. With it off, **Start Automatic
Sorting** processes the waiting queue when requested. A **Remove** action is
available for waiting boxes; the next box about to be processed and any
processing box are protected from removal. A box being removed is temporarily
reserved so the queue cannot pick it up during the delete request, and scan
history is retained when a waiting box is removed. Pause/Resume and Stop control
the visual queue. Emergency Stop halts only the simulation and requires Reset
before sorting can resume.

In PC-only mode, an armed Raw Input capture from the VID/PID-matched device is
required to create each virtual box. The sorting cycle uses that already
validated box and does not request another scan during robot motion. The Flask
server accepts each capture through a unique scan ID and persistent arm token;
it retrieves the UID from its server-side Raw Input queue rather than trusting
a UID supplied by the browser. Accepted and rejected physical captures are
recorded separately in the simulator scan history. Manual simulated UID lookup
remains separate, cannot create a box or change its registry-derived
destination, and is recorded as `SIMULATED_UID_ENTRY`.

The automatic virtual queue animates the existing Three.js joint rig through
pickup approach/lowering, suction attachment, lift, destination placement, and
return to Ready. The box is attached with Three.js world-transform preservation.
Successful PC-only cycle records require a verified queued box, the frontend's
animation-complete signal, and at least 3000 ms of server-measured cycle time;
the dashboard reader monitor and backend-only cycle endpoint cannot create
sort-success records.

The browser queue workflow was exercised using a test-only simulated Raw Input
event injector: VIP and Standard examples completed successfully and were
routed RIGHT and LEFT. This was not a physical RFID-reader test; no physical
tag scan was performed.

In PC + Raspberry Pi mode, virtual sorting and laptop RFID controls are
disabled. The page polls the existing PC event database for physical Raspberry
Pi sorting events and displays hardware readiness; it sends no commands to
the Pi. Changing deployment mode is blocked while a virtual cycle is active.

Each completed virtual cycle is stored in the existing `sorting_events` table
with a unique event ID, `box_id`, UID, registry-derived category and
destination, `data_source=simulation`, `deployment_mode=PC_ONLY`, and
`robot_operation_type=SIMULATED`. The `scan_source` field distinguishes
`WINDOWS_RAW_INPUT`, simulated UID entry, and Raspberry Pi input without
mislabeling a simulated robot cycle as a physical trial. Cycle duration is
measured server-side with `time.perf_counter()`. SQLite startup
migrations add nullable event metadata columns to existing databases, and CSV
event exports include `scan_source`.
Physical research metrics continue to filter out simulation records.

All virtual path coordinates and scene geometry are provisional visual values.
The workflow is not physically calibrated and must not be used to validate
robot reach, collision clearance, cycle performance, or safety. The simulation
emergency stop does not stop or protect physical hardware.
