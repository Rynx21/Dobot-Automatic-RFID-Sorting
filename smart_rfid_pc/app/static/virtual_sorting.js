const BOX_SIZE = Object.freeze({ width: 0.56, height: 0.6, depth: 0.56 });
const POSES = Object.freeze({
  pickup: { base: 0, shoulder: 0, elbow: 0, wrist: 0 },
  reader: { base: 45, shoulder: 0, elbow: 0, wrist: 0 },
  clearance: { base: 0, shoulder: 30, elbow: 30, wrist: 0 },
  standard: { base: -90, shoulder: 0, elbow: 0, wrist: 0 },
  vip: { base: 90, shoulder: 0, elbow: 0, wrist: 0 },
  unknown: { base: -45, shoulder: 0, elbow: 0, wrist: 0 },
});

const NEXT_STATES = Object.freeze({
  READY: ["SELECT_BOX"],
  SELECT_BOX: ["MOVE_TO_PICKUP", "BOX_NOT_FOUND"],
  MOVE_TO_PICKUP: ["PICKING", "PICKUP_FAILED"],
  PICKING: ["LIFTING", "PICKUP_FAILED"],
  LIFTING: ["MOVE_TO_DESTINATION"],
  MOVE_TO_DESTINATION: ["PLACING"],
  PLACING: ["RELEASING"],
  RELEASING: ["RETURN_TO_READY"],
  RETURN_TO_READY: ["COMPLETED"],
  COMPLETED: ["READY"],
  BOX_NOT_FOUND: ["READY"],
  PICKUP_FAILED: ["READY"],
  STOPPED: ["READY"],
  EMERGENCY_STOPPED: ["READY"],
  ERROR: ["READY"],
});
const WORKFLOW_STATES = Object.freeze([
  "READY",
  "SELECT_BOX",
  "MOVE_TO_PICKUP",
  "PICKING",
  "LIFTING",
  "MOVE_TO_DESTINATION",
  "PLACING",
  "RELEASING",
  "RETURN_TO_READY",
  "COMPLETED",
]);

export function initializeVirtualSorting(dependencies) {
  const root = document.getElementById("virtual-sorting");
  if (!root) return;

  const {
    THREE,
    scene,
    robot,
    jointAngles,
    homePose,
    readyPose,
    moveToPose,
    setPoseImmediately,
    toolPosition,
    createTextSprite,
    getSimulationSpeed,
    setWorkflowLocked,
    setWorkflowPaused,
    stopActiveMotion,
    setSuctionVisual,
  } = dependencies;
  const mode = root.dataset.deploymentMode;
  const pcOnly = mode === "PC_ONLY";
  const piSimulation = mode === "PC_PI_SIMULATION";
  const virtualMode = pcOnly || piSimulation;
  const elements = {
    boxSelect: document.getElementById("box-select"),
    boxList: document.getElementById("virtual-box-list"),
    boxDetails: document.getElementById("selected-box-details"),
    boxReaderStatus: document.getElementById("box-reader-status"),
    boxBrowserStatus: document.getElementById("box-browser-status"),
    boxLatestUid: document.getElementById("box-latest-uid"),
    boxClassification: document.getElementById("box-scan-classification"),
    boxCreationStatus: document.getElementById("box-creation-status"),
    boxSuccessfulScans: document.getElementById("box-successful-scans"),
    boxRejectedScans: document.getElementById("box-rejected-scans"),
    boxScanHistory: document.getElementById("box-scan-history"),
    manualUid: document.getElementById("manual-scan-uid"),
    scanButton: document.getElementById("simulate-rfid-scan"),
    keyboardArm: document.getElementById("arm-rfid-keyboard"),
    keyboardMessage: document.getElementById("rfid-keyboard-message"),
    suctionOn: document.getElementById("manual-suction-on"),
    suctionOff: document.getElementById("manual-suction-off"),
    scanStatus: document.getElementById("sim-rfid-status"),
    listenerError: document.getElementById("rfid-listener-error"),
    scannedUid: document.getElementById("sim-scanned-uid"),
    scanResult: document.getElementById("sim-scan-result"),
    scanMessage: document.getElementById("rfid-workflow-message"),
    start: document.getElementById("start-sorting"),
    pause: document.getElementById("pause-sorting"),
    resume: document.getElementById("resume-sorting"),
    stop: document.getElementById("stop-sorting"),
    reset: document.getElementById("reset-sorting"),
    emergency: document.getElementById("emergency-stop-sorting"),
    state: document.getElementById("sorting-state"),
    operation: document.getElementById("sorting-operation"),
    destination: document.getElementById("sorting-destination"),
    suction: document.getElementById("suction-status"),
    cycleTime: document.getElementById("sorting-cycle-time"),
    lastResult: document.getElementById("sorting-last-result"),
    progress: document.getElementById("sorting-progress"),
    progressLabel: document.getElementById("sorting-progress-label"),
    autoEnabled: document.getElementById("auto-sorting-enabled"),
    currentBox: document.getElementById("current-processing-box"),
    queueWaitingCount: document.getElementById("queue-waiting-count"),
    queueCompletedCount: document.getElementById("queue-completed-count"),
    queueFailedCount: document.getElementById("queue-failed-count"),
    queueList: document.getElementById("sorting-queue"),
    completedBoxes: document.getElementById("completed-boxes"),
    failedBoxes: document.getElementById("failed-boxes"),
    message: document.getElementById("sorting-message"),
    rows: document.getElementById("simulator-event-rows"),
    historyHeading: document.getElementById("simulator-history-heading"),
  };
  const csrfToken = document.getElementById("simulator-csrf-token")?.value || "";
  const boxes = [];
  const events = [];
  let boxSequence = 0;
  let selectedBox = null;
  let windowsReaderPresent = false;
  let piBoxSyncBusy = false;
  let rawScanPurpose = null;
  let rawScanToken = null;
  let rawScanArming = false;
  let boxCreationPending = false;
  let boxScanQueue = Promise.resolve();
  const handledCaptureIds = new Set();
  let currentState = "READY";
  let currentCycleId = null;
  let rawScanArmed = false;
  let cyclePromise = null;
  let running = false;
  let queueRunning = false;
  let queueStopRequested = false;
  let automaticQueueRun = false;
  let autoSortingEnabled = Boolean(elements.autoEnabled.checked);
  let queuePromise = null;
  let queueRestartRequested = false;
  let processingBox = null;
  let paused = false;
  let stopRequested = false;
  let emergencyStopped = false;
  let attachedBox = null;
  let readerLight = null;
  let readerFlash = null;
  let eventSource = null;

  const positions = calculateScenePositions();
  const workspace = buildWorkspace();

  function calculateScenePositions() {
    const originalPose = { ...jointAngles };
    const result = {};
    for (const [name, pose] of Object.entries(POSES)) {
      setPoseImmediately(pose);
      result[name] = toolPosition().clone();
    }
    setPoseImmediately(originalPose);
    return result;
  }

  function lockWorkflowInputs(locked) {
    elements.boxSelect.disabled = locked || !virtualMode;
    elements.manualUid.disabled = !virtualMode || locked;
    elements.suctionOn.disabled = locked || !virtualMode || Boolean(attachedBox);
    elements.suctionOff.disabled = locked || !virtualMode || !attachedBox;
  }

  function positionForPose(pose) {
    const originalPose = { ...jointAngles };
    setPoseImmediately(pose);
    const position = toolPosition().clone();
    setPoseImmediately(originalPose);
    return position;
  }

  function addTextLabel(text, color = "#26384d", sceneLabel = false) {
    const sprite = createTextSprite(text, color, sceneLabel);
    sprite.scale.set(2.6, 0.65, 1);
    return sprite;
  }

  function createZone(position, color, width = 1.8, depth = 1.55) {
    const pad = new THREE.Mesh(
      new THREE.PlaneGeometry(width, depth),
      new THREE.MeshStandardMaterial({
        color,
        transparent: true,
        opacity: 0.22,
        side: THREE.DoubleSide,
      }),
    );
    pad.rotation.x = -Math.PI / 2;
    pad.position.set(position.x, 0.012, position.z);
    pad.receiveShadow = true;
    scene.add(pad);
    return pad;
  }

  function makeBin(name, color, position) {
    const group = new THREE.Group();
    group.name = `${name.toLowerCase()}SortingBin`;
    const width = 1.18;
    const depth = 1.05;
    const wallHeight = 0.56;
    const floorY = 0.14;
    const wallMaterial = new THREE.MeshPhysicalMaterial({
      color,
      roughness: 0.56,
      metalness: 0.12,
      clearcoat: 0.18,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.88,
    });
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(width, 0.08, depth),
      wallMaterial,
    );
    floor.position.y = floorY;
    floor.castShadow = true;
    floor.receiveShadow = true;
    group.add(floor);
    const wallSpecs = [
      [width, wallHeight, 0.08, 0, floorY + wallHeight / 2, -depth / 2],
      [width, wallHeight, 0.08, 0, floorY + wallHeight / 2, depth / 2],
      [0.08, wallHeight, depth, -width / 2, floorY + wallHeight / 2, 0],
      [0.08, wallHeight, depth, width / 2, floorY + wallHeight / 2, 0],
    ];
    for (const [w, h, d, x, y, z] of wallSpecs) {
      const wall = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), wallMaterial);
      wall.position.set(x, y, z);
      wall.castShadow = true;
      wall.receiveShadow = true;
      group.add(wall);
    }
    group.position.set(position.x, 0, position.z);
    const label = addTextLabel(name, color, true);
    label.position.set(
      position.x + (name.startsWith("UNKNOWN") ? -0.7 : 0),
      name.startsWith("UNKNOWN") ? 1.5 : 1.38,
      position.z + (name.startsWith("UNKNOWN") ? 0.7 : 0),
    );
    scene.add(group, label);
    return group;
  }

  function buildWorkspace() {
    const load = positions.pickup;
    createZone(load, "#e8ac46", 5.2, 5.0);
    const loadLabel = addTextLabel("BOX LOADING", "#e39a2e", true);
    loadLabel.position.set(load.x, 1.15, load.z + 0.88);
    scene.add(loadLabel);

    const scanner = new THREE.Group();
    scanner.name = "upwardFacingVirtualRfidReader";
    const scannerTop = Math.max(0.28, load.y - BOX_SIZE.height + 0.025);
    const standHeight = scannerTop;
    const stand = new THREE.Mesh(
      new THREE.CylinderGeometry(0.38, 0.48, standHeight, 28),
      new THREE.MeshPhysicalMaterial({
        color: "#43556a",
        metalness: 0.38,
        roughness: 0.42,
        clearcoat: 0.22,
      }),
    );
    stand.position.y = standHeight / 2;
    stand.castShadow = true;
    scanner.add(stand);
    const readerPlate = new THREE.Mesh(
      new THREE.BoxGeometry(1.05, 0.06, 0.82),
      new THREE.MeshPhysicalMaterial({
        color: "#263442",
        metalness: 0.34,
        roughness: 0.38,
        clearcoat: 0.28,
      }),
    );
    readerPlate.position.y = scannerTop;
    readerPlate.castShadow = true;
    scanner.add(readerPlate);
    const readerFace = new THREE.Mesh(
      new THREE.PlaneGeometry(0.82, 0.62),
      new THREE.MeshPhysicalMaterial({
        color: "#253b4d",
        side: THREE.DoubleSide,
        metalness: 0.22,
        roughness: 0.34,
        clearcoat: 0.35,
      }),
    );
    readerFace.rotation.x = -Math.PI / 2;
    readerFace.position.y = scannerTop + 0.032;
    scanner.add(readerFace);
    readerLight = new THREE.Mesh(
      new THREE.SphereGeometry(0.08, 18, 12),
      new THREE.MeshStandardMaterial({ color: "#40bd85", emissive: "#0c311e", emissiveIntensity: 0.15 }),
    );
    readerLight.position.set(0.35, scannerTop + 0.075, 0.22);
    scanner.add(readerLight);
    scanner.position.set(positions.reader.x, 0, positions.reader.z);
    scene.add(scanner);
    const readerLabel = addTextLabel("RFID SCANNING STATION", "#31ad76", true);
    readerLabel.position.set(positions.reader.x, 1.32, positions.reader.z + 0.85);
    scene.add(readerLabel);
    createZone(positions.reader, "#56b5bc", 1.55, 1.3);

    makeBin("STANDARD BIN - LEFT", "#3b83c6", positions.standard);
    makeBin("VIP BIN - RIGHT", "#c43d43", positions.vip);
    makeBin("UNKNOWN / SAFE BIN", "#8d62b0", positions.unknown);
    return { scanner };
  }

  function normalizeBoxCategory(value) {
    const normalized = String(value || "").trim().toUpperCase().replaceAll("_", " ").replaceAll("-", " ");
    if (["VIP", "VIP TAG"].includes(normalized)) return "VIP";
    if (["STANDARD", "STANDARD TAG"].includes(normalized)) return "STANDARD";
    return null;
  }

  function animateBoxSpawn(box) {
    const target = box.assignedPosition.clone();
    const start = target.clone().add(new THREE.Vector3(0, 0.62, 0));
    const startedAt = performance.now();
    const duration = 360;
    box.mesh.position.copy(start);
    box.mesh.scale.setScalar(0.06);
    return new Promise((resolve) => {
      const frame = (now) => {
        const progress = Math.min((now - startedAt) / duration, 1);
        const eased = 1 - Math.pow(1 - progress, 3);
        box.mesh.position.lerpVectors(start, target, eased);
        box.mesh.scale.setScalar(0.06 + 0.94 * eased);
        if (progress < 1) requestAnimationFrame(frame);
        else resolve();
      };
      requestAnimationFrame(frame);
    });
  }

  function createVirtualBox(uid, categoryValue, label, boxId, scanSource, scanTimestamp, savedStatus) {
    const category = normalizeBoxCategory(categoryValue);
    if (!category) throw new Error(`Registry returned an unsupported classification: ${categoryValue || "empty"}. No box was spawned.`);
    boxSequence += 1;
    const activeBoxCount = boxes.filter((box) => box.status !== "SORTED").length;
    const pickupAngle = THREE.MathUtils.clamp((activeBoxCount - 2) * 20, -40, 40);
    const pickupPose = { ...POSES.pickup, base: pickupAngle };
    const pickupPosition = positionForPose(pickupPose);
    const group = new THREE.Group();
    group.name = `virtualBox${boxSequence}`;
    group.userData.boxId = boxId || `BOX-${crypto.randomUUID()}`;
    const bodyMaterial = new THREE.MeshPhysicalMaterial({
      color: category === "VIP" ? "#d8b15c" : category === "STANDARD" ? "#c99762" : "#b7a59a",
      roughness: 0.7,
      metalness: 0.025,
      clearcoat: 0.08,
    });
    const materialQuality = scene.userData.materialQuality || "high";
    const boxRoughnessScale = materialQuality === "low"
      ? 1.18
      : materialQuality === "medium"
        ? 1
        : 0.86;
    const boxMetalnessScale = materialQuality === "low" ? 0.58 : materialQuality === "medium" ? 0.82 : 1;
    bodyMaterial.userData.graphicsQualityBase = { roughness: 0.7, metalness: 0.025 };
    bodyMaterial.roughness = THREE.MathUtils.clamp(bodyMaterial.roughness * boxRoughnessScale, 0.05, 1);
    bodyMaterial.metalness *= boxMetalnessScale;
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(BOX_SIZE.width, BOX_SIZE.height, BOX_SIZE.depth),
      bodyMaterial,
    );
    body.name = "cardboardBox";
    body.castShadow = true;
    body.receiveShadow = true;
    group.add(body);
    const tapeMaterial = new THREE.MeshPhysicalMaterial({
      color: "#d9c99c",
      roughness: 0.48,
      metalness: 0.06,
      clearcoat: 0.14,
    });
    tapeMaterial.userData.graphicsQualityBase = { roughness: 0.48, metalness: 0.06 };
    tapeMaterial.roughness = THREE.MathUtils.clamp(tapeMaterial.roughness * boxRoughnessScale, 0.05, 1);
    tapeMaterial.metalness *= boxMetalnessScale;
    const tape = new THREE.Mesh(
      new THREE.BoxGeometry(0.1, BOX_SIZE.height + 0.006, BOX_SIZE.depth + 0.01),
      tapeMaterial,
    );
    group.add(tape);
    const sticker = new THREE.Mesh(
      new THREE.PlaneGeometry(0.28, 0.19),
      new THREE.MeshStandardMaterial({ color: "#16232f", side: THREE.DoubleSide }),
    );
    sticker.name = "undersideRfidSticker";
    sticker.rotation.x = Math.PI / 2;
    sticker.position.y = -BOX_SIZE.height / 2 - 0.004;
    group.add(sticker);
    const uidMark = addTextLabel(String(uid));
    uidMark.scale.set(0.82, 0.21, 1);
    uidMark.position.set(0, BOX_SIZE.height / 2 + 0.18, 0);
    group.add(uidMark);
    const box = {
      id: group.userData.boxId,
      uid,
      category,
      destination: category === "VIP" ? "RIGHT" : "LEFT",
      label: label || "",
      scanSource: scanSource || "",
      scanTimestamp: scanTimestamp || null,
      status: savedStatus || "WAITING",
      result: "",
      mesh: group,
      pickupPose,
      assignedPosition: new THREE.Vector3(
        pickupPosition.x,
        pickupPosition.y - BOX_SIZE.height / 2,
        pickupPosition.z,
      ),
    };
    group.position.copy(box.assignedPosition);
    scene.add(group);
    boxes.push(box);
    return box;
  }

  function updateBoxDetails() {
    if (!selectedBox) {
      elements.boxDetails.textContent = "No box selected";
      return;
    }
    elements.boxDetails.textContent =
      `${selectedBox.id} · UID ${selectedBox.uid} · ${selectedBox.category || "UNKNOWN"} → ${selectedBox.destination} · ${selectedBox.status}`;
  }

  function updateStartAvailability() {
    elements.start.disabled = !virtualMode || queueRunning || running || boxCreationPending || emergencyStopped ||
      currentState !== "READY" || !boxes.some((box) => box.status === "WAITING");
    elements.pause.disabled = !queueRunning || paused;
    elements.resume.disabled = !queueRunning || !paused || emergencyStopped;
    elements.stop.disabled = !queueRunning;
    elements.emergency.disabled = !virtualMode || emergencyStopped;
  }

  function updateBoxViews() {
    elements.boxSelect.replaceChildren();
    elements.boxList.replaceChildren();
    for (const box of boxes) {
      const option = document.createElement("option");
      option.value = box.id;
      option.textContent = `${box.id} · ${box.uid} · ${box.category || "UNKNOWN"} · ${box.status}`;
      option.selected = box === selectedBox;
      elements.boxSelect.appendChild(option);

      const item = document.createElement("li");
      item.textContent =
        `${box.id}: ${box.uid} (${box.category || "UNKNOWN"} → ${box.destination}) — ${box.status}`;
      if (box === selectedBox) item.classList.add("selected");
      elements.boxList.appendChild(item);
    }
    updateBoxDetails();
    updateStartAvailability();
    renderQueue();
  }

  function renderQueue() {
    const waiting = boxes.filter((box) =>
      ["WAITING", "QUEUED", "REMOVING"].includes(box.status),
    );
    const nextWaitingBox = boxes.find((box) => box.status === "WAITING") || null;
    const completedById = new Map(
      events.filter((event) => event.outcome === "success" && event.box_id)
        .map((event) => [event.box_id, event]),
    );
    const failedById = new Map(
      events.filter((event) => event.outcome !== "success" && event.box_id)
        .map((event) => [event.box_id, event]),
    );
    for (const box of boxes) {
      if (box.status === "SORTED") completedById.set(box.id, box);
      if (["FAILED", "ERROR", "STOPPED"].includes(box.status)) failedById.set(box.id, box);
    }

    elements.currentBox.textContent = processingBox
      ? `${processingBox.id} · ${processingBox.category} → ${processingBox.destination}`
      : "None";
    elements.queueWaitingCount.textContent = String(waiting.length);
    elements.queueCompletedCount.textContent = String(completedById.size);
    elements.queueFailedCount.textContent = String(failedById.size);

    elements.queueList.replaceChildren();
    if (!waiting.length) {
      const empty = document.createElement("li");
      empty.textContent = "No boxes waiting";
      elements.queueList.appendChild(empty);
    } else {
      for (const box of waiting) {
        const item = document.createElement("li");
        item.className = "sorting-queue-item";
        const description = document.createElement("span");
        description.textContent =
          `${box.id} · ${box.category} → ${box.destination} · ${box.status}`;
        item.appendChild(description);

        const removeButton = document.createElement("button");
        removeButton.type = "button";
        removeButton.className = "queue-remove-button";
        removeButton.textContent = "Remove";
        removeButton.setAttribute("aria-label", `Remove ${box.id} from the sorting queue`);
        removeButton.disabled = !virtualMode || box.status !== "WAITING" ||
          (queueRunning && box === nextWaitingBox);
        removeButton.addEventListener("click", () => removeQueuedBox(box));
        item.appendChild(removeButton);
        elements.queueList.appendChild(item);
      }
    }

    const renderResultList = (container, items, label) => {
      container.replaceChildren();
      if (!items.size) {
        const empty = document.createElement("li");
        empty.textContent = `No ${label.toLowerCase()} boxes`;
        container.appendChild(empty);
        return;
      }
      for (const [boxId, item] of items) {
        const entry = document.createElement("li");
        const category = item.category || "UNKNOWN";
        const destination = item.destination || (category === "VIP" ? "RIGHT" : "LEFT");
        entry.textContent = `${boxId} · ${category} → ${destination}`;
        if (label === "Failed") entry.classList.add("failed");
        container.appendChild(entry);
      }
    };
    renderResultList(elements.completedBoxes, completedById, "Completed");
    renderResultList(elements.failedBoxes, failedById, "Failed");
  }

  function setState(next, operation = next.replaceAll("_", " ")) {
    const emergencyTransition = next === "EMERGENCY_STOPPED" && emergencyStopped;
    if (
      next !== currentState &&
      !(NEXT_STATES[currentState] || []).includes(next) &&
      !emergencyTransition
    ) {
      const previousState = currentState;
      currentState = "ERROR";
      elements.state.textContent = currentState;
      elements.operation.textContent = `Invalid transition to ${next}`;
      throw new Error(`Invalid workflow transition from ${previousState} to ${next}`);
    }
    currentState = next;
    elements.state.textContent = next;
    elements.operation.textContent = operation;
    const progress = WORKFLOW_STATES.indexOf(next);
    if (progress >= 0) {
      elements.progress.value = progress;
      elements.progressLabel.textContent = `${progress} / ${WORKFLOW_STATES.length - 1}`;
    }
    updateKeyboardArmAvailability();
  }

  function setStatus(message, isError = false) {
    elements.message.textContent = message;
    elements.message.classList.toggle("error", isError);
  }

  function setScanStatus(message) {
    elements.scanMessage.textContent = message;
  }

  function getRawScanPurpose() {
    if (!pcOnly || !windowsReaderPresent || emergencyStopped || stopRequested) return null;
    return "BOX_CREATION";
  }

  function updateKeyboardArmAvailability() {
    if (piSimulation) {
      elements.keyboardArm.disabled = true;
      elements.keyboardArm.textContent = "PI RFID ACTIVE";
      elements.boxBrowserStatus.textContent = "PI RFID BRIDGE";
      return;
    }
    const purpose = getRawScanPurpose();
    elements.keyboardArm.disabled = rawScanArming ||
      (!rawScanArmed && !purpose);
    elements.keyboardArm.textContent = rawScanArmed
      ? "DISARM continuous scanning"
      : purpose === "SORTING"
        ? "Arm Raw Input to sort"
        : "ARM continuous scanning";
    elements.boxBrowserStatus.textContent = !windowsReaderPresent
      ? "DISCONNECTED"
      : rawScanArming
        ? "CONNECTING"
        : rawScanArmed && purpose
        ? boxCreationPending
          ? "PROCESSING SCAN"
          : "ARMED / WAITING FOR RFID"
        : "DISARMED";
  }

  function canArmRawScan() {
    return rawScanArmed &&
      getRawScanPurpose() === rawScanPurpose;
  }

  function clearRawScanArm(message) {
    rawScanToken = null;
    rawScanArmed = false;
    rawScanPurpose = null;
    rawScanArming = false;
    updateKeyboardArmAvailability();
    if (message) elements.keyboardMessage.textContent = message;
  }

  function revokeKeyboardScanToken(token, keepalive = false) {
    if (!token) return;
    fetchJson("/api/simulator/box-scan/disarm", {
      method: "POST",
      body: JSON.stringify({ scan_token: token }),
      keepalive,
    }).catch((error) => setStatus(`Unable to revoke RFID scan session: ${error.message}`, true));
  }

  function disarmKeyboardScan(message, keepalive = false) {
    const token = rawScanToken;
    clearRawScanArm(message);
    if (token) revokeKeyboardScanToken(token, keepalive);
  }

  async function armKeyboardScan() {
    const purpose = getRawScanPurpose();
    if (!purpose) return;
    rawScanArmed = true;
    rawScanPurpose = purpose;
    rawScanArming = true;
    updateKeyboardArmAvailability();
    elements.keyboardMessage.textContent =
      "Confirming the Raw Input reader and arming foreground capture.";
    try {
      const endpoint = purpose === "BOX_CREATION"
        ? "/api/simulator/box-scan/arm"
        : "/api/simulator/scan-arm";
      const result = await fetchJson(endpoint, {
        method: "POST",
        body: JSON.stringify({}),
      });
      if (!rawScanArmed || rawScanPurpose !== purpose) {
        revokeKeyboardScanToken(result.scan_token);
        return;
      }
      rawScanToken = result.scan_token;
      rawScanArming = false;
      elements.keyboardMessage.textContent =
        "Armed. Activate the Smart RFID Raw Input window, scan the tag there, then return to this page. Capture is foreground-only.";
      updateKeyboardArmAvailability();
    } catch (error) {
      disarmKeyboardScan(`Unable to arm RFID input: ${error.message}`);
      elements.boxCreationStatus.textContent = error.message;
      elements.boxCreationStatus.classList.add("error");
    }
  }

  function handleRawInputScan(capture) {
    if (
      !canArmRawScan() ||
      capture.scan_token !== rawScanToken ||
      capture.purpose !== rawScanPurpose
    ) return;
    const purpose = rawScanPurpose;
    const scanToken = rawScanToken;
    if (purpose === "BOX_CREATION") {
      if (handledCaptureIds.has(capture.capture_id)) return;
      handledCaptureIds.add(capture.capture_id);
      if (handledCaptureIds.size > 2000) {
        handledCaptureIds.delete(handledCaptureIds.values().next().value);
      }
      elements.boxLatestUid.textContent = capture.uid;
      elements.boxClassification.textContent = capture.event_type === "scan_error"
        ? "INVALID SCAN"
        : "CHECKING REGISTRY...";
      elements.boxCreationStatus.textContent = capture.event_type === "scan_error"
        ? "Rejecting incomplete input; continuous scanning remains armed."
        : "Processing physical scan; continuous scanning remains armed.";
      elements.boxCreationStatus.classList.remove("error");
      elements.scanStatus.textContent = "RFID DETECTED · PROCESSING SCAN";
      boxScanQueue = boxScanQueue
        .catch(() => {})
        .then(() => createBoxFromPhysicalScan(capture.capture_id, scanToken))
        .catch((error) => {
          elements.boxCreationStatus.textContent = `Unable to process scan: ${error.message}`;
          elements.boxCreationStatus.classList.add("error");
        });
      updateKeyboardArmAvailability();
    }
  }

  async function removeQueuedBox(box) {
    const nextWaitingBox = boxes.find((candidate) => candidate.status === "WAITING") || null;
    if (
      !virtualMode ||
      !box ||
      box.status !== "WAITING" ||
      (queueRunning && box === nextWaitingBox)
    ) {
      setStatus("Only a waiting box that is not next to be processed can be removed.", true);
      return;
    }
    box.status = "REMOVING";
    updateBoxViews();
    try {
      await fetchJson(`/api/simulator/boxes/${encodeURIComponent(box.id)}`, {
        method: "DELETE",
        body: JSON.stringify({}),
      });
      const index = boxes.indexOf(box);
      if (index < 0) return;
      if (selectedBox === box) {
        selectedBox = boxes.find((candidate) => candidate !== box && candidate.status === "WAITING") || null;
      }
      if (box.mesh.parent) box.mesh.parent.remove(box.mesh);
      box.mesh.traverse((node) => {
        if (node.geometry) node.geometry.dispose();
        if (node.material) {
          const materials = Array.isArray(node.material) ? node.material : [node.material];
          materials.forEach((material) => {
            if (material.map) material.map.dispose();
            material.dispose();
          });
        }
      });
      boxes.splice(index, 1);
      updateBoxViews();
      setStatus(`${box.id} was removed from the virtual sorting queue. Its scan history is preserved.`);
    } catch (error) {
      box.status = "WAITING";
      updateBoxViews();
      setStatus(`Unable to remove ${box.id}: ${error.message}`, true);
    }
  }

  function selectBox(boxId) {
    const box = boxes.find((item) => item.id === boxId);
    if (!box || (running && box !== selectedBox)) return;
    selectedBox = box;
    updateBoxViews();
  }

  async function fetchJson(url, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.method && options.method !== "GET") {
      headers["Content-Type"] = "application/json";
      headers["X-CSRFToken"] = csrfToken;
    }
    const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
    let payload = {};
    try {
      payload = await response.json();
    } catch (error) {
      throw new Error(`Server returned a non-JSON response (${response.status})`);
    }
    if (!response.ok) {
      throw new Error(payload.error || `Request failed (${response.status})`);
    }
    return payload;
  }

  async function createBoxFromPhysicalScan(captureId, scanToken) {
    boxCreationPending = true;
    updateKeyboardArmAvailability();
    try {
      const payload = await fetchJson("/api/simulator/boxes/from-scan", {
        method: "POST",
        body: JSON.stringify({
          capture_id: captureId,
          scan_token: scanToken,
        }),
      });
      const category = normalizeBoxCategory(payload.category);
      const expectedDestination = category === "VIP" ? "RIGHT" : category === "STANDARD" ? "LEFT" : null;
      if (!payload.registered || !category || payload.destination !== expectedDestination) {
        throw new Error(`RFID registry classification mismatch for ${payload.uid || "the scanned UID"}. Expected a verified VIP/RIGHT or Standard/LEFT result; no box was spawned.`);
      }
      const box = createVirtualBox(
        payload.uid,
        category,
        payload.label,
        payload.id,
        payload.scan_source,
        payload.scan_timestamp,
      );
      selectedBox = box;
      await animateBoxSpawn(box);
      setReaderScanning(true);
      elements.boxLatestUid.textContent = payload.uid;
      elements.boxClassification.textContent = `${category} → ${expectedDestination}`;
      elements.boxCreationStatus.textContent =
        `Created ${box.id} from the verified Windows Raw Input scan; queued for ${box.destination}.`;
      elements.boxCreationStatus.classList.remove("error");
      updateBoxViews();
      requestAutomaticQueueRun();
      await refreshScanHistory();
    } catch (error) {
      const unknownSafe = /not registered|invalid|no valid VIP or Standard/i.test(error.message);
      elements.boxClassification.textContent = unknownSafe
        ? "UNKNOWN → SAFE · NO MOTION"
        : "REJECTED";
      elements.boxCreationStatus.textContent = unknownSafe
        ? `${error.message}. Classified UNKNOWN/SAFE; no box or robot movement was created.`
        : `${error.message}. No box was created.`;
      elements.boxCreationStatus.classList.add("error");
      await refreshScanHistory();
    } finally {
      setReaderScanning(false);
      boxCreationPending = false;
      elements.scanStatus.textContent = windowsReaderPresent
        ? "ARMED / WAITING FOR RFID"
        : "READER DISCONNECTED";
      updateStartAvailability();
      updateKeyboardArmAvailability();
    }
  }

  async function refreshScanHistory() {
    if (!virtualMode) return;
    try {
      const payload = await fetchJson("/api/simulator/scans");
      elements.boxSuccessfulScans.textContent = String(payload.successful_count);
      elements.boxRejectedScans.textContent = String(payload.rejected_count);
      elements.boxScanHistory.replaceChildren();
      const latestEvent = payload.events[0];
      if (latestEvent) {
        elements.boxLatestUid.textContent = latestEvent.uid || "INVALID";
        elements.boxClassification.textContent = latestEvent.category || "UNKNOWN";
        if (piSimulation && latestEvent.scan_source === "RASPBERRY_PI_HID") {
          elements.boxCreationStatus.classList.toggle("error", latestEvent.outcome === "REJECTED");
          elements.boxCreationStatus.textContent = latestEvent.outcome === "REJECTED"
            ? `Pi RFID scan rejected: ${latestEvent.reason || "tag is not registered"}`
            : `Pi RFID scan accepted as ${latestEvent.category}; virtual box ${latestEvent.box_id} is queued.`;
        }
      }
      if (!payload.events.length) {
        const empty = document.createElement("li");
        empty.textContent = piSimulation
          ? "No Raspberry Pi RFID scan events recorded."
          : "No physical scan events recorded.";
        elements.boxScanHistory.appendChild(empty);
        return;
      }
      for (const event of payload.events) {
        const item = document.createElement("li");
        const time = event.scan_timestamp
          ? new Date(event.scan_timestamp).toLocaleTimeString()
          : "time unavailable";
        item.textContent = `${time} · ${event.outcome} · ${event.uid || "invalid UID"} · ${event.category || "UNKNOWN"}${event.reason ? ` · ${event.reason}` : ""}`;
        item.classList.toggle("error", event.outcome === "REJECTED");
        elements.boxScanHistory.appendChild(item);
      }
    } catch (error) {
      elements.boxCreationStatus.textContent = `Unable to refresh scan history: ${error.message}`;
      elements.boxCreationStatus.classList.add("error");
    }
  }

  function setReaderScanning(active) {
    if (readerFlash) {
      window.clearInterval(readerFlash);
      readerFlash = null;
    }
    if (!readerLight) return;
    if (!active) {
      readerLight.material.color.set("#40bd85");
      readerLight.material.emissiveIntensity = 0.15;
      return;
    }
    let on = false;
    readerFlash = window.setInterval(() => {
      on = !on;
      readerLight.material.color.set(on ? "#9affcb" : "#178b5b");
      readerLight.material.emissiveIntensity = on ? 1.1 : 0.25;
    }, 240);
  }

  function waitUntilResumed() {
    return new Promise((resolve) => {
      const poll = () => {
        if (stopRequested) {
          resolve(false);
          return;
        }
        if (!paused) {
          resolve(true);
          return;
        }
        window.setTimeout(poll, 80);
      };
      poll();
    });
  }

  async function delayActive(duration) {
    let remaining = duration;
    while (remaining > 0) {
      if (!(await waitUntilResumed())) return false;
      const startedAt = performance.now();
      await new Promise((resolve) => window.setTimeout(resolve, 16));
      if (!paused) remaining -= (performance.now() - startedAt) * getSimulationSpeed();
    }
    return !stopRequested;
  }

  async function motion(pose, label) {
    if (!(await waitUntilResumed())) return false;
    try {
      const completed = await moveToPose(pose, label);
      if (!completed && !stopRequested && !emergencyStopped) {
        throw new Error("joint motion did not complete");
      }
      return completed;
    } catch (error) {
      if (stopRequested || emergencyStopped) throw error;
      throw new Error(`Animation error during ${label}: ${error.message}`);
    }
  }

  async function recordCycle(
    scan,
    scanError,
    box = processingBox || selectedBox,
    animationCompleted = false,
  ) {
    if (!currentCycleId) return null;
    try {
      const event = await fetchJson("/api/simulator/cycles/finish", {
        method: "POST",
        body: JSON.stringify({
          cycle_id: currentCycleId,
          box_id: box ? box.id : "UNKNOWN",
          uid: scan ? scan.uid : "",
          scan_timestamp: scan ? scan.scanTimestamp : null,
          scan_source: scan ? scan.scanSource : null,
          scan_error: scanError || "",
          animation_completed: animationCompleted,
        }),
      });
      currentCycleId = null;
      elements.cycleTime.textContent = `${event.cycle_time_ms} ms`;
      elements.lastResult.textContent = `${event.outcome.toUpperCase()} · ${event.destination}`;
      events.unshift(event);
      renderEvents();
      return event;
    } catch (error) {
      try {
        await fetchJson("/api/simulator/cycles/cancel", {
          method: "POST",
          body: JSON.stringify({ cycle_id: currentCycleId }),
        });
      } catch (cancelError) {
        setStatus(`${error.message}; server cycle cleanup failed: ${cancelError.message}`, true);
      }
      currentCycleId = null;
      setStatus(`Sorting operation was not saved: ${error.message}`, true);
      return null;
    }
  }

  async function startCycle(box = selectedBox) {
    if (!virtualMode || running || emergencyStopped || currentState !== "READY") return;
    if (!box || box.status !== "WAITING" || attachedBox) {
      setStatus("Select a waiting, registry-verified box before starting.", true);
      return;
    }
    selectedBox = box;
    processingBox = box;
    box.status = "PROCESSING";
    updateBoxViews();
    const cycleId = crypto.randomUUID();
    try {
      await fetchJson("/api/simulator/cycles/start", {
        method: "POST",
        body: JSON.stringify({ cycle_id: cycleId, box_id: box.id }),
      });
    } catch (error) {
      box.status = "FAILED";
      processingBox = null;
      updateBoxViews();
      setStatus(error.message, true);
      return false;
    }
    if (queueStopRequested || emergencyStopped) {
      try {
        await fetchJson("/api/simulator/cycles/cancel", {
          method: "POST",
          body: JSON.stringify({ cycle_id: cycleId }),
        });
      } catch (error) {
        setStatus(`Unable to cancel the queued cycle: ${error.message}`, true);
      }
      box.status = "WAITING";
      processingBox = null;
      updateBoxViews();
      return false;
    }

    currentCycleId = cycleId;
    running = true;
    stopRequested = false;
    paused = false;
    elements.start.disabled = true;
    elements.pause.disabled = false;
    elements.resume.disabled = true;
    elements.stop.disabled = false;
    elements.emergency.disabled = false;
    lockWorkflowInputs(true);
    setWorkflowLocked(true);
    cyclePromise = executeCycle();
    await cyclePromise;
    cyclePromise = null;
    return box.status === "SORTED";
  }

  function requestAutomaticQueueRun() {
    if (!autoSortingEnabled || emergencyStopped) return;
    if (queueRunning || running) {
      queueRestartRequested = true;
      return;
    }
    if (currentState === "READY" && boxes.some((box) => box.status === "WAITING")) {
      queueRestartRequested = false;
      startQueue(true);
    } else {
      queueRestartRequested = true;
    }
  }

  async function startQueue(automatic = false) {
    if (!virtualMode || queueRunning || emergencyStopped || currentState !== "READY") return;
    if (automatic && !autoSortingEnabled) return;
    if (!boxes.some((box) => box.status === "WAITING")) {
      setStatus("No registry-verified boxes are waiting in the sorting queue.");
      return;
    }

    queueRunning = true;
    queueStopRequested = false;
    automaticQueueRun = automatic;
    setWorkflowLocked(true);
    lockWorkflowInputs(true);
    elements.pause.disabled = false;
    elements.stop.disabled = false;
    elements.start.disabled = true;
    setStatus(automatic
      ? "Automatic sorting started; boxes will be processed in scan order."
      : "Sorting queue started; boxes will be processed in scan order.");
    updateBoxViews();

    queuePromise = (async () => {
      while (!queueStopRequested && !emergencyStopped) {
        if (automaticQueueRun && !autoSortingEnabled) break;
        if (paused && !(await waitUntilResumed())) break;
        const nextBox = boxes.find((box) => box.status === "WAITING");
        if (!nextBox) break;
        selectedBox = nextBox;
        const completed = await startCycle(nextBox);
        if (!completed) break;
      }
    })();

    try {
      await queuePromise;
    } catch (error) {
      setStatus(`Automatic sorting stopped unexpectedly: ${error.message}`, true);
    } finally {
      queuePromise = null;
      queueRunning = false;
      automaticQueueRun = false;
      processingBox = null;
      const continueAutomatically = autoSortingEnabled &&
        queueRestartRequested &&
        !queueStopRequested &&
        !emergencyStopped &&
        currentState === "READY" &&
        boxes.some((box) => box.status === "WAITING");
      queueRestartRequested = false;
      if (!running && !emergencyStopped) {
        elements.pause.disabled = true;
        elements.resume.disabled = true;
        elements.stop.disabled = true;
        setWorkflowLocked(false);
        lockWorkflowInputs(false);
      }
      updateBoxViews();
      updateKeyboardArmAvailability();
      if (!emergencyStopped && !queueStopRequested) {
        setStatus(autoSortingEnabled
          ? "Sorting queue is idle. New verified RFID scans will start automatically."
          : "Sorting queue is idle. New registered boxes remain queued until sorting starts.");
      }
      queueStopRequested = false;
      if (continueAutomatically) {
        queueMicrotask(() => {
          if (autoSortingEnabled && !queueRunning && !emergencyStopped &&
              currentState === "READY" && boxes.some((box) => box.status === "WAITING")) {
            startQueue(true);
          }
        });
      }
    }
  }

  async function executeCycle() {
    const box = processingBox || selectedBox;
    const scan = box ? {
      uid: box.uid,
      category: box.category,
      registered: true,
      scanTimestamp: box.scanTimestamp,
      scanSource: box.scanSource,
    } : null;
    let scanError = "";
    let resultEvent = null;
    if (!box || !scan) throw new Error("No registry-verified box is selected");
    box.result = "";
    elements.destination.textContent = "—";
    elements.scannedUid.textContent = box.uid;
    elements.scanResult.textContent = `${box.category} · REGISTRY`;
    elements.cycleTime.textContent = "Running…";
    elements.suction.textContent = "OFF";
    setStatus("");

    try {
      setState("READY", "Moving to standby before pickup");
      if (!(await motion(readyPose, "Move to Ready / Standby"))) throw new Error("Motion interrupted");
      if (!(await delayActive(180))) throw new Error("Motion interrupted");

      setState("SELECT_BOX", `Selected ${box.id}`);
      if (!boxes.includes(box) || box.status !== "PROCESSING") {
        setState("BOX_NOT_FOUND", "Selected box no longer exists or is unavailable");
        throw new Error("Selected virtual box is not available");
      }
      if (!["VIP", "STANDARD"].includes(box.category)) {
        throw new Error("Box has no valid registry classification");
      }

      setState("MOVE_TO_PICKUP", "Moving above the box loading area");
      const pickupApproachPose = { ...POSES.clearance, base: box.pickupPose.base };
      if (!(await motion(pickupApproachPose, "Move above pickup"))) throw new Error("Motion interrupted");
      setState("PICKING", `Lowering the suction cup to ${box.id}`);
      if (!(await motion(box.pickupPose, "Lower to pickup"))) throw new Error("Motion interrupted");
      if (box.mesh.parent !== scene || box.status !== "PROCESSING") {
        setState("PICKUP_FAILED", "Box is not at the pickup area");
        throw new Error("Pickup failed: box is not available at the loading area");
      }
      if (!(await delayActive(350))) throw new Error("Motion interrupted");

      scene.updateMatrixWorld(true);
      robot.endEffector.attach(box.mesh);
      attachedBox = box;
      box.status = "PICKED";
      elements.suction.textContent = "ON · ATTACHED";
      setSuctionVisual(true);
      setState("PICKING", `Suction active · ${box.id} attached to the end effector`);
      updateBoxViews();
      if (!(await delayActive(260))) throw new Error("Motion interrupted");

      setState("LIFTING", `Lifting ${box.id} to provisional clearance`);
      const pickupClearance = { ...POSES.clearance, base: box.pickupPose.base };
      if (!(await motion(pickupClearance, "Lift to clearance"))) throw new Error("Motion interrupted");

      const destinationPose = box.category === "VIP" ? POSES.vip : POSES.standard;
      const destinationLabel = box.category === "VIP" ? "VIP · RIGHT" : "STANDARD · LEFT";
      elements.destination.textContent = destinationLabel;
      box.status = "MOVING";
      updateBoxViews();
      setState("MOVE_TO_DESTINATION", `Moving ${box.id} to ${destinationLabel}`);
      const destinationClearance = { ...POSES.clearance, base: destinationPose.base };
      if (!(await motion(destinationClearance, `Carry to ${destinationLabel}`))) {
        throw new Error("Motion interrupted");
      }

      setState("PLACING", `Lowering ${box.id} into ${destinationLabel}`);
      if (!(await motion(destinationPose, `Lower into ${destinationLabel}`))) {
        throw new Error("Motion interrupted");
      }
      setState("RELEASING", `Releasing ${box.id} into ${destinationLabel}`);
      releaseAttachedBox();
      box.status = "RETURNING";
      box.result = destinationLabel;
      elements.suction.textContent = "OFF";
      updateBoxViews();
      if (!(await delayActive(220))) throw new Error("Motion interrupted");

      setState("RETURN_TO_READY", "Returning to Visual Ready");
      if (!(await motion(readyPose, "Return to Visual Ready"))) throw new Error("Motion interrupted");
      resultEvent = await recordCycle(scan, scanError, box, true);
      if (!resultEvent) {
        box.status = "FAILED";
        box.result = "ANIMATION COMPLETED · RECORD FAILED";
        throw new Error("Virtual movement completed, but the sorting result could not be saved.");
      }
      elements.lastResult.textContent = `${resultEvent.outcome.toUpperCase()} · ${resultEvent.destination}`;
      if (resultEvent.outcome !== "success") {
        box.status = "FAILED";
        box.result = resultEvent.error_reason || "Registry validation failed";
        throw new Error(box.result);
      }
      box.status = "SORTED";
      box.result = destinationLabel;
      updateBoxViews();
      setStatus(`${box.id} successfully sorted to ${destinationLabel}.`);
      setState("COMPLETED", `${box.id} successfully sorted`);
      if (!(await delayActive(360))) throw new Error("Motion interrupted");
      setState("READY", "Ready for the next queued box");
    } catch (error) {
      stopActiveMotion();
      scanError = stopRequested
        ? (emergencyStopped ? "Simulation emergency stop" : "Simulation stopped")
        : error.message;
      if (box.status !== "SORTED") {
        box.status = stopRequested ? "STOPPED" : "FAILED";
        box.result = scanError;
      }
      if (currentCycleId) resultEvent = await recordCycle(scan, scanError, box);
      if (emergencyStopped) {
        currentState = "EMERGENCY_STOPPED";
        elements.state.textContent = currentState;
        elements.operation.textContent = "Emergency stop is latched";
      } else if (stopRequested) {
        currentState = "STOPPED";
        elements.state.textContent = currentState;
        elements.operation.textContent = "Stopped; reset required";
      } else if (!["BOX_NOT_FOUND", "PICKUP_FAILED", "ERROR"].includes(currentState)) {
        currentState = "ERROR";
        elements.state.textContent = currentState;
        elements.operation.textContent = "Workflow error";
      }
      setStatus(error.message, true);
      updateBoxViews();
    } finally {
      running = false;
      paused = false;
      stopRequested = false;
      setWorkflowPaused(false);
      setWorkflowLocked(queueRunning || emergencyStopped);
      elements.start.disabled = !virtualMode || emergencyStopped || queueRunning ||
        currentState !== "READY";
      elements.pause.disabled = !queueRunning;
      elements.resume.disabled = !queueRunning || !paused;
      elements.stop.disabled = !queueRunning;
      elements.emergency.disabled = emergencyStopped || !virtualMode;
      updateStartAvailability();
      lockWorkflowInputs(queueRunning || emergencyStopped || currentState === "STOPPED");
      updateKeyboardArmAvailability();
      if (resultEvent) refreshEvents();
    }
  }

  function releaseAttachedBox() {
    if (!attachedBox) return;
    scene.updateMatrixWorld(true);
    scene.attach(attachedBox.mesh);
    attachedBox = null;
    setSuctionVisual(false);
    elements.suction.textContent = "OFF";
  }

  function pauseCycle() {
    if (!queueRunning || paused) return;
    paused = true;
    setWorkflowPaused(true);
    elements.pause.disabled = true;
    elements.resume.disabled = false;
    if (running) elements.operation.textContent = `${elements.operation.textContent} · paused`;
    updateKeyboardArmAvailability();
    setStatus("Sorting paused; robot pose, queue order, and any box attachment are preserved.");
  }

  function resumeCycle() {
    if (!queueRunning || !paused || emergencyStopped) return;
    paused = false;
    setWorkflowPaused(false);
    elements.pause.disabled = false;
    elements.resume.disabled = true;
    elements.operation.textContent = elements.operation.textContent.replace(" · paused", "");
    updateKeyboardArmAvailability();
    setStatus("Cycle resumed.");
  }

  async function stopCycle(isEmergency) {
    queueStopRequested = true;
    queueRestartRequested = false;
    disarmKeyboardScan("Raw Input capture disarmed because the cycle stopped.");
    if (isEmergency) {
      emergencyStopped = true;
      autoSortingEnabled = false;
      elements.autoEnabled.checked = false;
      elements.emergency.disabled = true;
      lockWorkflowInputs(true);
      setStatus("SIMULATION EMERGENCY STOP — virtual movement stopped; explicit Reset is required.", true);
    } else {
      setStatus("Simulation stopped. The current pose and attachment are preserved; Reset is required.", true);
    }
    if (!running) {
      if (isEmergency) {
        stopActiveMotion();
        setWorkflowLocked(true);
      }
      paused = false;
      currentState = isEmergency ? "EMERGENCY_STOPPED" : "STOPPED";
      elements.state.textContent = currentState;
      elements.operation.textContent = isEmergency ? "Emergency stop is latched" : "Stopped; reset required";
      elements.start.disabled = true;
      updateKeyboardArmAvailability();
      if (queuePromise) await queuePromise;
      return;
    }
    stopRequested = true;
    paused = false;
    setWorkflowPaused(false);
    updateKeyboardArmAvailability();
    stopActiveMotion();
    if (cyclePromise) await cyclePromise;
    if (queuePromise) await queuePromise;
  }

  async function resetCycle() {
    disarmKeyboardScan("Raw Input capture disarmed by reset.");
    const resetAfterEmergency = emergencyStopped;
    if (queueRunning) {
      queueStopRequested = true;
      paused = false;
      if (running) await stopCycle(false);
      if (queuePromise) await queuePromise;
    }
    try {
      await fetchJson("/api/simulator/boxes/reset", {
        method: "POST",
        body: JSON.stringify({}),
      });
    } catch (error) {
      setStatus(`Unable to reset the server-side virtual queue: ${error.message}`, true);
      return;
    }
    emergencyStopped = false;
    stopRequested = false;
    paused = false;
    queueRestartRequested = false;
    if (resetAfterEmergency) {
      autoSortingEnabled = false;
      elements.autoEnabled.checked = false;
    }
    if (attachedBox) {
      const box = attachedBox;
      releaseAttachedBox();
      box.status = "WAITING";
      box.result = "";
      box.mesh.position.copy(box.assignedPosition);
    }
    for (const box of boxes) {
      if (box.status !== "SORTED") {
        if (box.mesh.parent !== scene) scene.attach(box.mesh);
        box.mesh.position.copy(box.assignedPosition);
        box.mesh.rotation.set(0, 0, 0);
        box.status = "WAITING";
        box.result = "";
      }
    }
    processingBox = null;
    elements.suction.textContent = "OFF";
    elements.destination.textContent = "—";
    elements.cycleTime.textContent = "—";
    elements.scannedUid.textContent = "—";
    elements.scanResult.textContent = "—";
    elements.progress.value = 0;
    elements.progress.max = WORKFLOW_STATES.length - 1;
    elements.progressLabel.textContent = `0 / ${WORKFLOW_STATES.length - 1}`;
    elements.progressLabel.textContent = `0 / ${WORKFLOW_STATES.length - 1}`;
    setSuctionVisual(false);
    stopActiveMotion();
    await moveToPose(readyPose, "Reset to Visual Ready");
    currentState = "READY";
    elements.state.textContent = currentState;
    elements.operation.textContent = "Ready";
    elements.start.disabled = !virtualMode;
    elements.pause.disabled = true;
    elements.resume.disabled = true;
    elements.stop.disabled = true;
    elements.emergency.disabled = !virtualMode;
    elements.suctionOn.disabled = !virtualMode;
    elements.suctionOff.disabled = true;
    elements.scanButton.disabled = !virtualMode;
    lockWorkflowInputs(false);
    setWorkflowLocked(false);
    setStatus("Virtual workspace reset. Previously recorded sorting events remain in history.");
    updateKeyboardArmAvailability();
    updateBoxViews();
    if (autoSortingEnabled) requestAutomaticQueueRun();
  }

  function renderEvents() {
    if (!events.length) {
      elements.rows.innerHTML = '<tr><td colspan="10">No simulator events recorded yet.</td></tr>';
      updateCounters([]);
      renderQueue();
      return;
    }
    elements.rows.replaceChildren();
    for (const event of events.slice(0, 50)) {
      const row = document.createElement("tr");
      const values = [
        event.completed_at ? new Date(event.completed_at).toLocaleString() : "—",
        event.box_id || "—",
        event.uid || "—",
        event.category || "UNKNOWN",
        event.destination || "SAFE",
        event.outcome.toUpperCase(),
        event.cycle_time_ms == null ? "—" : `${event.cycle_time_ms} ms`,
        event.robot_operation_type === "SIMULATED" ? "SIMULATED" : "PHYSICAL",
        event.scan_source || "—",
        event.error_reason || "—",
      ];
      for (const value of values) {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.appendChild(cell);
      }
      elements.rows.appendChild(row);
    }
    updateCounters(events);
    renderQueue();
  }

  function updateCounters(items) {
    const cycleEvents = items.filter((event) => virtualMode
      ? event.robot_operation_type === "SIMULATED"
      : event.robot_operation_type === "PHYSICAL");
    document.getElementById("count-processed").textContent = String(cycleEvents.length);
    document.getElementById("count-vip").textContent = String(
      cycleEvents.filter((event) => event.category === "VIP" && event.outcome === "success").length,
    );
    document.getElementById("count-standard").textContent = String(
      cycleEvents.filter((event) => event.category === "STANDARD" && event.outcome === "success").length,
    );
    document.getElementById("count-unknown").textContent = String(
      cycleEvents.filter((event) => event.outcome === "fallback").length,
    );
    document.getElementById("count-failed").textContent = String(
      cycleEvents.filter((event) => event.outcome === "failed").length,
    );
  }

  function manualSuctionOn() {
    if (!virtualMode || queueRunning || running || emergencyStopped || !selectedBox || selectedBox.status !== "WAITING") {
      setStatus("Select a waiting box and stop the automatic workflow before enabling suction.", true);
      return;
    }
    const aligned = Object.keys(homePose).every(
      (joint) => Math.abs(jointAngles[joint] - selectedBox.pickupPose[joint]) <= 1.5,
    );
    if (!aligned || attachedBox || selectedBox.mesh.parent !== scene) {
      setStatus("Move the visual tool to the selected box's pickup pose before suction ON.", true);
      return;
    }
    scene.updateMatrixWorld(true);
    robot.endEffector.attach(selectedBox.mesh);
    attachedBox = selectedBox;
    selectedBox.status = "PICKED";
    elements.suction.textContent = "ON · ATTACHED";
    elements.suctionOn.disabled = true;
    elements.suctionOff.disabled = false;
    setSuctionVisual(true);
    updateBoxViews();
    setStatus(`${selectedBox.id} attached to the simulated suction cup.`);
  }

  function manualSuctionOff() {
    if (!virtualMode || queueRunning || running || !attachedBox) return;
    const box = attachedBox;
    releaseAttachedBox();
    box.status = "WAITING";
    elements.suctionOn.disabled = false;
    elements.suctionOff.disabled = true;
    updateBoxViews();
    setStatus("Suction released. The virtual box remains at the current manual location.");
  }

  async function simulateRegistryLookup() {
    const uid = elements.manualUid.value.trim() || (selectedBox && selectedBox.uid);
    if (!uid) {
      setScanStatus("Enter a UID or select a box for the simulated registry lookup.");
      return;
    }
    elements.manualUid.value = "";
    elements.scannedUid.textContent = uid;
    elements.scanResult.textContent = "SIMULATED LOOKUP · CHECKING";
    try {
      const payload = await fetchJson("/api/simulator/uid", {
        method: "POST",
        body: JSON.stringify({ uid }),
      });
      elements.scannedUid.textContent = payload.uid || uid;
      elements.scanResult.textContent = payload.registered
        ? `${payload.category} · SIMULATED LOOKUP`
        : "UNREGISTERED · SIMULATED LOOKUP";
      setScanStatus(
        payload.registered
          ? "Simulated lookup only; no box was created and no sorting destination was changed."
          : "UID is not registered; simulated lookup only and no box was created.",
      );
    } catch (error) {
      elements.scanResult.textContent = "INVALID · SIMULATED LOOKUP";
      setScanStatus(`Simulated UID lookup failed: ${error.message}`);
    }
  }

  async function refreshEvents() {
    try {
      const payload = await fetchJson("/api/simulator/events");
      if (payload.deployment_mode !== root.dataset.deploymentMode) {
        setStatus("Deployment mode changed. Reload this page before continuing.", true);
      }
      events.splice(0, events.length, ...payload.events);
      renderEvents();
      if (payload.deployment_mode !== mode) {
        root.querySelectorAll("button, input, select").forEach((control) => {
          control.disabled = true;
        });
        document.getElementById("simulator-mode-label").textContent =
          payload.deployment_mode.replaceAll("_", " ");
        document.getElementById("physical-mode-notice").hidden =
          payload.deployment_mode !== "PC_RASPBERRY";
        document.getElementById("pi-simulation-notice").hidden =
          payload.deployment_mode !== "PC_PI_SIMULATION";
      }
      if (mode === "PC_RASPBERRY") {
        elements.historyHeading.textContent = "Raspberry Pi physical sorting events";
        elements.rows.setAttribute("aria-label", "Physical Raspberry Pi event history");
      } else if (piSimulation) {
        elements.historyHeading.textContent = "Raspberry Pi RFID → laptop 3D simulation events";
        elements.rows.setAttribute("aria-label", "Raspberry Pi RFID virtual sorting history");
      }
    } catch (error) {
      setStatus(`Unable to refresh event history: ${error.message}`, true);
    }
  }

  async function refreshHardwareStatus() {
    try {
      const payload = await fetchJson("/api/deployment/status");
      const checks = payload.hardware_checks || {};
      const status = checks.status || {};
      const rfid = status.rfid || {};
      if (pcOnly) {
        const readerStatus = checks.rfid || {};
        windowsReaderPresent = Boolean(readerStatus.connected);
        const statusLabels = {
          STOPPED: "HELPER STOPPED",
          STARTING: "RAW INPUT STARTING",
          UNSUPPORTED_PLATFORM: "WINDOWS ONLY",
          HELPER_START_ERROR: "RAW INPUT HELPER ERROR",
          HELPER_EXITED: "RAW INPUT HELPER STOPPED",
          RAW_INPUT_ERROR: "RAW INPUT ERROR",
          DEVICE_NOT_FOUND: "READER NOT ENUMERATED",
          DISCONNECTED: "READER DISCONNECTED",
          CONNECTED: "RAW INPUT CONNECTED",
        };
        const stateLabel = statusLabels[readerStatus.state] ||
          (readerStatus.connected ? "RAW INPUT CONNECTED" : "RAW INPUT UNAVAILABLE");
        elements.scanStatus.textContent =
          `${stateLabel} · ${readerStatus.capture_status || "DISARMED"}`;
        elements.listenerError.textContent = readerStatus.error || readerStatus.last_scan_error || "";
        elements.boxReaderStatus.textContent = windowsReaderPresent
          ? "CONNECTED · VID 34BF / PID FF03"
          : (readerStatus.running ? "NOT CONNECTED" : "HELPER STOPPED");
        if (!windowsReaderPresent && rawScanArmed) {
          disarmKeyboardScan("RFID reader disconnected; Raw Input capture disarmed.");
        }
      } else if (piSimulation) {
        windowsReaderPresent = false;
        const bridge = status.scan_bridge || {};
        elements.scanStatus.textContent = checks.ready
          ? "PI RFID CONNECTED · BRIDGE RUNNING"
          : "PI RFID SIMULATION NOT READY";
        elements.listenerError.textContent = bridge.last_error || checks.error || "";
        elements.boxReaderStatus.textContent = checks.rfid_connected
          ? "CONNECTED · PI RFID"
          : "PI RFID DISCONNECTED";
        elements.scanMessage.textContent = checks.ready
          ? "Scan an active registered VIP or Standard tag on the Pi reader to start virtual sorting."
          : "Pi RFID bridge is not ready. Check the deployment prerequisites and Pi bridge error.";
      } else {
        windowsReaderPresent = false;
        elements.scanStatus.textContent = checks.ready
          ? "PI HARDWARE CONNECTED"
          : "PI HARDWARE NOT READY";
        elements.listenerError.textContent = "";
        elements.boxReaderStatus.textContent = "DISABLED IN PI MODE";
      }
      updateKeyboardArmAvailability();
    } catch (error) {
      windowsReaderPresent = false;
      elements.scanStatus.textContent = `Status unavailable: ${error.message}`;
      elements.listenerError.textContent = error.message;
      elements.boxReaderStatus.textContent = "STATUS UNAVAILABLE";
      if (rawScanArmed) {
        disarmKeyboardScan("Reader status could not be verified; Raw Input capture disarmed.");
      }
      updateKeyboardArmAvailability();
    }
  }

  async function refreshPiSimulationBoxes() {
    if (!piSimulation || piBoxSyncBusy) return;
    piBoxSyncBusy = true;
    try {
      const { boxes: savedBoxes } = await fetchJson("/api/simulator/boxes");
      let addedBoxes = false;
      for (const savedBox of savedBoxes) {
        if (boxes.some((box) => box.id === savedBox.id)) continue;
        const box = createVirtualBox(
          savedBox.uid,
          savedBox.category,
          savedBox.label,
          savedBox.id,
          savedBox.scan_source,
          savedBox.scan_timestamp,
          savedBox.status,
        );
        if (savedBox.scan_source === "RASPBERRY_PI_HID" && savedBox.status === "WAITING") {
          await animateBoxSpawn(box);
          selectedBox = selectedBox || box;
          addedBoxes = true;
        }
      }
      if (addedBoxes) {
        updateBoxViews();
        requestAutomaticQueueRun();
      }
      await refreshScanHistory();
    } catch (error) {
      elements.listenerError.textContent = `Unable to sync Pi RFID scans: ${error.message}`;
      setStatus(`Unable to sync Raspberry Pi virtual boxes: ${error.message}`, true);
    } finally {
      piBoxSyncBusy = false;
    }
  }

  function startHidStream() {
    if (!pcOnly || !("EventSource" in window)) return;
    eventSource = new EventSource("/api/rfid/stream");
    eventSource.addEventListener("rfid_uid", (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch (error) {
        setScanStatus("Reader returned an invalid scan event.");
        return;
      }
      handleRawInputScan(payload);
    });
    eventSource.onerror = () => {
      elements.scanStatus.textContent = "Raw Input event stream reconnecting";
    };
  }

  elements.boxSelect.addEventListener("change", () => {
    elements.manualUid.value = "";
    selectBox(elements.boxSelect.value);
  });
  elements.keyboardArm.addEventListener("click", () => {
    if (rawScanArmed) {
      disarmKeyboardScan("Continuous RFID scanning disarmed.");
    } else {
      armKeyboardScan();
    }
  });
  elements.scanButton.addEventListener("click", simulateRegistryLookup);
  elements.autoEnabled.addEventListener("change", () => {
    autoSortingEnabled = elements.autoEnabled.checked;
    if (autoSortingEnabled) {
      if (queueRunning) {
        automaticQueueRun = true;
        requestAutomaticQueueRun();
      } else {
        requestAutomaticQueueRun();
      }
    } else {
      queueRestartRequested = false;
      setStatus("Auto Sorting disabled. Boxes already in the queue will wait after the current box finishes.");
    }
  });
  elements.suctionOn.addEventListener("click", manualSuctionOn);
  elements.suctionOff.addEventListener("click", manualSuctionOff);
  elements.start.addEventListener("click", () => startQueue(false));
  elements.pause.addEventListener("click", pauseCycle);
  elements.resume.addEventListener("click", resumeCycle);
  elements.stop.addEventListener("click", () => stopCycle(false));
  elements.emergency.addEventListener("click", () => stopCycle(true));
  elements.reset.addEventListener("click", resetCycle);
  window.addEventListener("pagehide", () => {
    disarmKeyboardScan("Raw Input capture disarmed because the page closed.", true);
    if (currentCycleId && navigator.sendBeacon) {
      const payload = new URLSearchParams({
        csrf_token: csrfToken,
        cycle_id: currentCycleId,
        box_id: processingBox ? processingBox.id : "UNKNOWN",
        uid: processingBox ? processingBox.uid : "",
        scan_timestamp: processingBox && processingBox.scanTimestamp
          ? String(processingBox.scanTimestamp)
          : "",
        scan_source: processingBox ? processingBox.scanSource : "",
        scan_error: "Simulator page closed during virtual sorting",
      });
      navigator.sendBeacon("/api/simulator/cycles/finish", payload);
    }
    if (eventSource) eventSource.close();
  });

  if (!virtualMode) {
    const controls = root.querySelectorAll("button, input, select");
    controls.forEach((control) => { control.disabled = true; });
  } else if (pcOnly) {
    startHidStream();
  } else {
    updateKeyboardArmAvailability();
  }
  elements.progress.max = WORKFLOW_STATES.length - 1;
  elements.scanButton.disabled = !virtualMode;
  elements.emergency.disabled = !virtualMode;
  elements.suctionOn.disabled = !virtualMode;
  elements.suctionOff.disabled = true;
  updateBoxViews();

  fetchJson("/api/simulator/boxes")
    .then(({ boxes: savedBoxes }) => {
      for (const savedBox of savedBoxes) {
        createVirtualBox(
          savedBox.uid,
          savedBox.category,
          savedBox.label,
          savedBox.id,
          savedBox.scan_source,
          savedBox.scan_timestamp,
          savedBox.status,
        );
      }
      selectedBox = boxes.find((box) => box.status === "WAITING") || null;
      updateBoxViews();
      if (piSimulation) requestAutomaticQueueRun();
    })
    .catch((error) => setStatus(`Unable to load active virtual boxes: ${error.message}`, true));

  refreshScanHistory().catch((error) => {
    elements.boxCreationStatus.textContent = `Unable to load RFID scan history: ${error.message}`;
    elements.boxCreationStatus.classList.add("error");
  });
  refreshEvents();
  refreshHardwareStatus();
  if (piSimulation) {
    refreshPiSimulationBoxes();
    window.setInterval(refreshPiSimulationBoxes, 2500);
  }
  window.setInterval(refreshHardwareStatus, 5000);
  window.setInterval(() => {
    if (!running) refreshEvents();
  }, 10000);
}
