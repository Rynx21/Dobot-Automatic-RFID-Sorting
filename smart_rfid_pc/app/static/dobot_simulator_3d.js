import * as THREE from "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js";
import { OrbitControls } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/controls/OrbitControls.js";
import { EffectComposer } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/postprocessing/RenderPass.js";
import { ShaderPass } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/postprocessing/ShaderPass.js";
import { OutputPass } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/postprocessing/OutputPass.js";
import { FXAAShader } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/shaders/FXAAShader.js";
import { RoomEnvironment } from "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/environments/RoomEnvironment.js";
import { initializeVirtualSorting } from "./virtual_sorting.js";

const viewport = document.getElementById("dobot-viewport");
const message = document.getElementById("viewer-message");
const motionStatus = document.getElementById("motion-status");
const simulatorShell = document.getElementById("simulator-shell");

if (!viewport) {
  throw new Error("Dobot 3D viewport container is missing");
}

const VISUAL_ONLY_CONFIG = Object.freeze({
  baseRotationHeight: 1.02,
  shoulderPivotOffset: 0.34,
  upperArmPivotDistance: 1.55,
  forearmPivotDistance: 1.22,
  linkThickness: 0.29,
  linkDepth: 0.36,
});
const HOME_POSE = Object.freeze({ base: 0, shoulder: 0, elbow: 0, wrist: 0 });
const READY_POSE = Object.freeze({ base: 0, shoulder: 30, elbow: 30, wrist: 0 });
const JOINTS = Object.freeze({
  base: { axis: "y", label: "J1 base" },
  shoulder: { axis: "z", label: "J2 rear arm" },
  elbow: { axis: "z", label: "J3 forearm" },
  wrist: { axis: "y", label: "J4 end-effector" },
});

const scene = new THREE.Scene();
scene.background = new THREE.Color("#eef3f8");

const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
const initialCameraTarget = new THREE.Vector3(0, 1.15, 0);
const initialCamera = new THREE.Vector3(7.5, 6.2, 8.5);
const initialCameraDirection = initialCamera.clone().sub(initialCameraTarget).normalize();
camera.position.copy(initialCamera);

const renderer = new THREE.WebGLRenderer({
  antialias: false,
  alpha: false,
  powerPreference: "high-performance",
});
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.12;
renderer.shadowMap.enabled = false;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.setClearColor("#eef3f8");
renderer.domElement.setAttribute("aria-label", "Interactive high-quality Dobot Magician 3D simulation");
viewport.appendChild(renderer.domElement);

const roomEnvironment = new RoomEnvironment();
const environmentGenerator = new THREE.PMREMGenerator(renderer);
const environmentTarget = environmentGenerator.fromScene(roomEnvironment);
scene.environment = environmentTarget.texture;
roomEnvironment.dispose?.();
environmentGenerator.dispose();

const composer = new EffectComposer(renderer);
const fxaaPass = new ShaderPass(FXAAShader);
composer.addPass(new RenderPass(scene, camera));
composer.addPass(fxaaPass);
composer.addPass(new OutputPass());

const controls = new OrbitControls(camera, renderer.domElement);
controls.target.copy(initialCameraTarget);
controls.enableDamping = true;
controls.dampingFactor = 0.07;
controls.minDistance = 3.2;
controls.maxDistance = 20;
controls.maxPolarAngle = Math.PI * 0.49;

const ambientLight = new THREE.HemisphereLight("#ffffff", "#8293a8", 2.1);
scene.add(ambientLight);

const keyLight = new THREE.DirectionalLight("#fff5e8", 3.2);
keyLight.position.set(5, 10, 6);
keyLight.castShadow = true;
keyLight.shadow.camera.left = -8;
keyLight.shadow.camera.right = 8;
keyLight.shadow.camera.top = 8;
keyLight.shadow.camera.bottom = -8;
keyLight.shadow.camera.near = 0.5;
keyLight.shadow.camera.far = 30;
keyLight.shadow.bias = -0.00018;
keyLight.shadow.normalBias = 0.025;
keyLight.shadow.radius = 4;
scene.add(keyLight);

const fillLight = new THREE.DirectionalLight("#b5d8ff", 1.15);
fillLight.position.set(-6, 4, -5);
scene.add(fillLight);

const rimLight = new THREE.DirectionalLight("#ffffff", 1.25);
rimLight.position.set(1, 5, -8);
scene.add(rimLight);

const DEFAULT_GRAPHICS_SETTINGS = Object.freeze({
  preset: "high",
  resolutionScale: 1,
  pixelRatioMode: "auto",
  pixelRatio: 2,
  antialias: true,
  shadows: "high",
  shadowQuality: 2048,
  ambientIntensity: 2.1,
  directionalIntensity: 3.2,
  materialQuality: "high",
  toneMapping: "aces",
  exposure: 1.12,
  environmentQuality: "high",
  postProcessing: true,
  showLabels: true,
});
const GRAPHICS_STORAGE_KEY = "dobot-simulator-graphics-v1";
const SHADOW_SIZE_BY_QUALITY = Object.freeze({
  low: 512,
  medium: 1024,
  high: 2048,
});
const TONE_MAPPING_MODES = Object.freeze({
  none: THREE.NoToneMapping,
  linear: THREE.LinearToneMapping,
  reinhard: THREE.ReinhardToneMapping,
  cineon: THREE.CineonToneMapping,
  aces: THREE.ACESFilmicToneMapping,
  agx: THREE.AgXToneMapping,
  neutral: THREE.NeutralToneMapping,
});
const ENVIRONMENT_INTENSITY = Object.freeze({
  low: 0.45,
  medium: 0.72,
  high: 1,
});

function loadGraphicsSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem(GRAPHICS_STORAGE_KEY) || "null");
    if (!stored || typeof stored !== "object" || Array.isArray(stored)) {
      return { ...DEFAULT_GRAPHICS_SETTINGS };
    }
    const numberOrDefault = (key, minimum, maximum) => {
      const value = Number(stored[key]);
      return Number.isFinite(value)
        ? THREE.MathUtils.clamp(value, minimum, maximum)
        : DEFAULT_GRAPHICS_SETTINGS[key];
    };
    const choiceOrDefault = (key, allowed) =>
      allowed.includes(stored[key]) ? stored[key] : DEFAULT_GRAPHICS_SETTINGS[key];
    return {
      preset: ["low", "medium", "high", "ultra", "custom"].includes(stored.preset)
        ? stored.preset
        : DEFAULT_GRAPHICS_SETTINGS.preset,
      resolutionScale: [0.5, 0.75, 1, 1.5, 2].includes(Number(stored.resolutionScale))
        ? Number(stored.resolutionScale)
        : DEFAULT_GRAPHICS_SETTINGS.resolutionScale,
      pixelRatioMode: choiceOrDefault("pixelRatioMode", ["auto", "manual"]),
      pixelRatio: numberOrDefault("pixelRatio", 0.5, 2),
      antialias: typeof stored.antialias === "boolean"
        ? stored.antialias
        : DEFAULT_GRAPHICS_SETTINGS.antialias,
      shadows: choiceOrDefault("shadows", ["off", "low", "medium", "high"]),
      shadowQuality: Math.round(numberOrDefault("shadowQuality", 256, 4096) / 256) * 256,
      ambientIntensity: numberOrDefault("ambientIntensity", 0, 3),
      directionalIntensity: numberOrDefault("directionalIntensity", 0, 5),
      materialQuality: choiceOrDefault("materialQuality", ["low", "medium", "high"]),
      toneMapping: choiceOrDefault("toneMapping", Object.keys(TONE_MAPPING_MODES)),
      exposure: numberOrDefault("exposure", 0.5, 2),
      environmentQuality: choiceOrDefault("environmentQuality", ["low", "medium", "high"]),
      postProcessing: typeof stored.postProcessing === "boolean"
        ? stored.postProcessing
        : DEFAULT_GRAPHICS_SETTINGS.postProcessing,
      showLabels: typeof stored.showLabels === "boolean"
        ? stored.showLabels
        : DEFAULT_GRAPHICS_SETTINGS.showLabels,
    };
  } catch (error) {
    showMessage(`Saved graphics settings could not be loaded: ${error.message}`);
    return { ...DEFAULT_GRAPHICS_SETTINGS };
  }
}

const graphicsSettings = loadGraphicsSettings();
const graphicsControls = {
  preset: document.getElementById("render-quality"),
  resolutionScale: document.getElementById("graphics-resolution"),
  pixelRatioMode: document.getElementById("graphics-pixel-ratio-mode"),
  pixelRatio: document.getElementById("graphics-pixel-ratio"),
  antialias: document.getElementById("graphics-antialias"),
  shadows: document.getElementById("graphics-shadows"),
  shadowQuality: document.getElementById("graphics-shadow-quality"),
  ambientIntensity: document.getElementById("graphics-ambient-light"),
  directionalIntensity: document.getElementById("graphics-directional-light"),
  materialQuality: document.getElementById("graphics-material-quality"),
  toneMapping: document.getElementById("graphics-tone-mapping"),
  exposure: document.getElementById("graphics-exposure"),
  environmentQuality: document.getElementById("graphics-environment-quality"),
  postProcessing: document.getElementById("graphics-post-processing"),
  showLabels: document.getElementById("show-scene-labels"),
};
const materialBaseProperties = new WeakMap();
let appliedMaterialQuality = null;
let appliedShadowConfiguration = "";
let effectivePixelRatio = 1;
let animationFrameId = 0;
let framesSinceFpsUpdate = 0;
let lastFpsUpdate = performance.now();
let disposed = false;

const floor = new THREE.Mesh(
  new THREE.PlaneGeometry(30, 30),
  new THREE.MeshStandardMaterial({ color: "#e8edf3", roughness: 0.86, metalness: 0.04 }),
);
floor.rotation.x = -Math.PI / 2;
floor.position.y = -0.035;
floor.receiveShadow = true;
scene.add(floor);

const grid = new THREE.GridHelper(16, 32, "#60758d", "#c5d0dc");
grid.position.y = -0.02;
scene.add(grid);
const axes = new THREE.AxesHelper(2.4);
scene.add(axes);

const robot = createRobotApproximation();
scene.add(robot.root);

const LABEL_TEXTURE_SIZES = Object.freeze({
  scene: { width: 1536, height: 384, fontSize: 54 },
  uid: { width: 512, height: 128, fontSize: 34 },
});
const labelTextureCache = new Map();
let labelTexturePixelRatio = 0;

function redrawLabelTexture(record, pixelRatio) {
  const scale = THREE.MathUtils.clamp(
    Number(pixelRatio) || 1,
    1,
    record.maxPixelRatio,
  );
  record.canvas.width = Math.round(record.width * scale);
  record.canvas.height = Math.round(record.height * scale);
  record.context.setTransform(scale, 0, 0, scale, 0, 0);
  record.context.clearRect(0, 0, record.width, record.height);
  record.context.fillStyle = "rgba(14, 30, 48, 0.97)";
  record.context.strokeStyle = record.color;
  record.context.lineWidth = 5;
  record.context.beginPath();
  record.context.roundRect(4, 4, record.width - 8, record.height - 8, 18);
  record.context.fill();
  record.context.stroke();
  record.context.fillStyle = "#ffffff";
  record.context.font = `700 ${record.fontSize}px "Segoe UI", Arial, sans-serif`;
  record.context.textAlign = "center";
  record.context.textBaseline = "middle";
  record.context.fillText(record.text, record.width / 2, record.height / 2, record.width - 72);
  record.texture.needsUpdate = true;
  record.pixelRatio = scale;
}

function createSceneLabelSprite(text, color = "#26384d", sceneLabel = true) {
  const size = sceneLabel ? LABEL_TEXTURE_SIZES.scene : LABEL_TEXTURE_SIZES.uid;
  const key = `${sceneLabel}:${color}:${text}`;
  let record = labelTextureCache.get(key);
  if (!record) {
    const canvas = document.createElement("canvas");
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.minFilter = THREE.LinearMipmapLinearFilter;
    texture.magFilter = THREE.LinearFilter;
    texture.anisotropy = Math.min(renderer.capabilities.getMaxAnisotropy(), 8);
    record = {
      canvas,
      context: canvas.getContext("2d"),
      texture,
      text,
      color,
      width: size.width,
      height: size.height,
      fontSize: size.fontSize,
      maxPixelRatio: Math.min(
        sceneLabel ? 2 : 1.5,
        (renderer.capabilities.maxTextureSize || 4096) / size.width,
        (renderer.capabilities.maxTextureSize || 4096) / size.height,
      ),
      pixelRatio: 0,
    };
    labelTextureCache.set(key, record);
    redrawLabelTexture(record, Math.min(window.devicePixelRatio || 1, 2));
  }
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
    map: record.texture,
    transparent: true,
    depthWrite: false,
  }));
  sprite.name = `sceneLabel:${text}`;
  sprite.userData.sceneLabel = sceneLabel;
  return sprite;
}

function updateSceneLabelResolution(pixelRatio) {
  const scale = THREE.MathUtils.clamp(Number(pixelRatio) || 1, 1, 2);
  if (scale === labelTexturePixelRatio) return;
  labelTexturePixelRatio = scale;
  for (const record of labelTextureCache.values()) {
    if (record.pixelRatio !== scale) redrawLabelTexture(record, scale);
  }
}

function createRobotSceneLabel() {
  const sprite = createSceneLabelSprite("DOBOT MAGICIAN", "#d93a37", true);
  sprite.position.set(0, 3.45, 0);
  sprite.scale.set(2.25, 0.56, 1);
  scene.add(sprite);
  return sprite;
}

const robotSceneLabel = createRobotSceneLabel();
const jointAngles = { ...HOME_POSE };
const jointInputs = new Map();
const SIMULATION_SPEED_MIN = 25;
const SIMULATION_SPEED_MAX = 200;
const simulationSpeedSlider = document.getElementById("simulation-speed-range");
const simulationSpeedValue = document.getElementById("simulation-speed-value");
const simulationSpeedPresets = [...document.querySelectorAll("[data-simulation-speed]")];
let simulationSpeed = 1;
let activeMotion = null;
let workflowLocked = false;

function setSimulationSpeed(percent) {
  const value = THREE.MathUtils.clamp(Number(percent), SIMULATION_SPEED_MIN, SIMULATION_SPEED_MAX);
  simulationSpeed = value / 100;
  simulationSpeedSlider.value = String(value);
  simulationSpeedValue.textContent = `${value}% · ${simulationSpeed.toFixed(2)}×`;
  for (const preset of simulationSpeedPresets) {
    preset.setAttribute("aria-pressed", String(Number(preset.dataset.simulationSpeed) === value));
  }
}

simulationSpeedSlider.addEventListener("input", () => {
  setSimulationSpeed(simulationSpeedSlider.value);
});
for (const preset of simulationSpeedPresets) {
  preset.addEventListener("click", () => setSimulationSpeed(preset.dataset.simulationSpeed));
}
setSimulationSpeed(100);

for (const [name, joint] of Object.entries(JOINTS)) {
  const slider = document.querySelector(`[data-joint-slider="${name}"]`);
  const number = document.querySelector(`[data-joint-number="${name}"]`);
  if (!slider || !number) {
    throw new Error(`Controls for the ${joint.label.toLowerCase()} joint are missing`);
  }
  jointInputs.set(name, { slider, number });

  slider.addEventListener("input", () => {
    number.value = slider.value;
    clearMessage();
  });
  slider.addEventListener("change", () => {
    requestJointMotion({ ...jointAngles, [name]: Number(slider.value) });
  });
  number.addEventListener("input", () => {
    if (number.value !== "") {
      slider.value = number.value;
    }
    clearMessage();
  });
  number.addEventListener("change", () => {
    const value = Number(number.value);
    const minimum = Number(slider.min);
    const maximum = Number(slider.max);
    if (!number.value.trim() || !Number.isFinite(value) || value < minimum || value > maximum) {
      showMessage(`${joint.label} preview angle must be between ${minimum}° and ${maximum}°.`);
      syncJointInputs();
      return;
    }
    requestJointMotion({ ...jointAngles, [name]: value });
  });
}

function createRobotApproximation() {
  const materials = {
    body: new THREE.MeshPhysicalMaterial({
      color: "#f5f7fa",
      roughness: 0.32,
      metalness: 0.22,
      clearcoat: 0.48,
      clearcoatRoughness: 0.24,
    }),
    accent: new THREE.MeshPhysicalMaterial({
      color: "#d93a37",
      roughness: 0.34,
      metalness: 0.16,
      clearcoat: 0.52,
      clearcoatRoughness: 0.2,
    }),
    dark: new THREE.MeshPhysicalMaterial({
      color: "#344355",
      roughness: 0.46,
      metalness: 0.24,
      clearcoat: 0.22,
    }),
    joint: new THREE.MeshPhysicalMaterial({
      color: "#cfd8e2",
      roughness: 0.38,
      metalness: 0.28,
      clearcoat: 0.32,
    }),
  };

  const addCylinder = (parent, name, radiusTop, radiusBottom, height, material, y) => {
    const mesh = new THREE.Mesh(
      new THREE.CylinderGeometry(radiusTop, radiusBottom, height, 32),
      material,
    );
    mesh.name = name;
    mesh.position.y = y;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };

  const addLink = (parent, name, length, material) => {
    const link = new THREE.Mesh(
      new THREE.BoxGeometry(length, VISUAL_ONLY_CONFIG.linkThickness, VISUAL_ONLY_CONFIG.linkDepth),
      material,
    );
    link.name = name;
    link.position.x = length / 2;
    link.castShadow = true;
    link.receiveShadow = true;
    parent.add(link);
    return link;
  };

  const root = new THREE.Group();
  root.name = "robotRoot";

  const fixedBase = new THREE.Group();
  fixedBase.name = "fixedBase";
  root.add(fixedBase);
  addCylinder(fixedBase, "baseFoot", 0.86, 0.94, 0.28, materials.dark, 0.14);
  addCylinder(fixedBase, "baseHousing", 0.77, 0.82, 0.2, materials.body, 0.36);
  addCylinder(fixedBase, "baseAccent", 0.35, 0.42, 0.42, materials.accent, 0.67);

  const baseRotation = new THREE.Group();
  baseRotation.name = "baseRotationJoint";
  baseRotation.position.y = VISUAL_ONLY_CONFIG.baseRotationHeight;
  root.add(baseRotation);
  addCylinder(baseRotation, "baseRotatingBearing", 0.45, 0.45, 0.12, materials.body, 0);

  const shoulderPivot = new THREE.Group();
  shoulderPivot.name = "shoulderJoint";
  shoulderPivot.position.y = VISUAL_ONLY_CONFIG.shoulderPivotOffset;
  baseRotation.add(shoulderPivot);

  const shoulderCap = new THREE.Mesh(
    new THREE.SphereGeometry(0.33, 32, 24),
    materials.accent,
  );
  shoulderCap.name = "shoulderJointHousing";
  shoulderCap.castShadow = true;
  shoulderPivot.add(shoulderCap);
  const upperArm = addLink(
    shoulderPivot,
    "upperArm",
    VISUAL_ONLY_CONFIG.upperArmPivotDistance,
    materials.body,
  );

  const elbowPivot = new THREE.Group();
  elbowPivot.name = "elbowJoint";
  elbowPivot.position.x = VISUAL_ONLY_CONFIG.upperArmPivotDistance;
  shoulderPivot.add(elbowPivot);
  addCylinder(elbowPivot, "elbowJointHousing", 0.29, 0.32, 0.2, materials.accent, 0);
  const elbowCap = new THREE.Mesh(
    new THREE.CylinderGeometry(0.13, 0.13, 0.46, 24),
    materials.joint,
  );
  elbowCap.name = "elbowAxis";
  elbowCap.rotation.x = Math.PI / 2;
  elbowCap.castShadow = true;
  elbowPivot.add(elbowCap);
  const forearm = addLink(
    elbowPivot,
    "forearm",
    VISUAL_ONLY_CONFIG.forearmPivotDistance,
    materials.body,
  );

  const wristPivot = new THREE.Group();
  wristPivot.name = "wristJoint";
  wristPivot.position.x = VISUAL_ONLY_CONFIG.forearmPivotDistance;
  elbowPivot.add(wristPivot);
  addCylinder(wristPivot, "wristJointHousing", 0.23, 0.25, 0.18, materials.accent, 0);

  const wristAssembly = new THREE.Group();
  wristAssembly.name = "wristAssembly";
  wristPivot.add(wristAssembly);
  const wristHousing = new THREE.Mesh(
    new THREE.BoxGeometry(0.34, 0.24, 0.29),
    materials.body,
  );
  wristHousing.name = "wristHousing";
  wristHousing.position.x = 0.12;
  wristHousing.castShadow = true;
  wristAssembly.add(wristHousing);

  const endEffector = new THREE.Group();
  endEffector.name = "suctionCupEndEffector";
  endEffector.position.set(0.3, -0.04, 0);
  wristAssembly.add(endEffector);
  addCylinder(endEffector, "suctionCupMount", 0.12, 0.15, 0.16, materials.dark, -0.08);
  addCylinder(endEffector, "suctionCupCollar", 0.18, 0.1, 0.2, materials.accent, -0.25);
  const suctionCup = new THREE.Mesh(
    new THREE.CylinderGeometry(0.12, 0.2, 0.14, 28),
    new THREE.MeshStandardMaterial({
      color: "#263442",
      roughness: 0.75,
      side: THREE.DoubleSide,
    }),
  );
  suctionCup.name = "suctionCup";
  suctionCup.position.y = -0.42;
  suctionCup.castShadow = true;
  endEffector.add(suctionCup);

  const toolTip = new THREE.Object3D();
  toolTip.name = "visualToolTip";
  toolTip.position.y = -0.52;
  endEffector.add(toolTip);

  return {
    root,
    baseRotation,
    shoulderPivot,
    elbowPivot,
    wristPivot,
    endEffector,
    suctionCup,
    toolTip,
  };
}

function applyJointAngles() {
  for (const [name, joint] of Object.entries(JOINTS)) {
    const rotation = THREE.MathUtils.degToRad(jointAngles[name]);
    robot[`${name === "base" ? "baseRotation" : `${name}Pivot`}`].rotation[joint.axis] = rotation;
  }
}

function requestJointMotion(targetAngles, label = "Moving") {
  if (activeMotion) {
    showMessage("Stop the current motion before starting another.");
    return Promise.resolve(false);
  }

  for (const [name, joint] of Object.entries(JOINTS)) {
    const slider = jointInputs.get(name).slider;
    const angle = targetAngles[name];
    if (!Number.isFinite(angle) || angle < Number(slider.min) || angle > Number(slider.max)) {
      showMessage(`${joint.label} target is outside its configurable visual preview range.`);
      syncJointInputs();
      return Promise.resolve(false);
    }
  }

  const start = { ...jointAngles };
  const target = { ...targetAngles };
  if (Object.keys(JOINTS).every((name) => start[name] === target[name])) {
    syncJointInputs();
    return Promise.resolve(true);
  }

  const motionPromise = new Promise((resolve) => {
    activeMotion = {
      start,
      target,
      elapsed: 0,
      lastUpdatedAt: performance.now(),
      duration: 720,
      resolve,
      pausedAt: null,
    };
  });
  motionStatus.textContent = label;
  setControlsLocked(true);
  clearMessage();
  return motionPromise;
}

function updateMotion(now) {
  if (!activeMotion || activeMotion.pausedAt !== null) {
    return;
  }
  const delta = THREE.MathUtils.clamp(now - activeMotion.lastUpdatedAt, 0, 100);
  activeMotion.lastUpdatedAt = now;
  activeMotion.elapsed += delta * simulationSpeed;
  const progress = Math.min(activeMotion.elapsed / activeMotion.duration, 1);
  const eased = progress * progress * (3 - 2 * progress);

  for (const name of Object.keys(JOINTS)) {
    jointAngles[name] =
      activeMotion.start[name] +
      (activeMotion.target[name] - activeMotion.start[name]) * eased;
  }
  applyJointAngles();

  if (progress === 1) {
    const resolve = activeMotion.resolve;
    activeMotion = null;
    motionStatus.textContent = "Idle";
    setControlsLocked(false);
    resolve(true);
  }
  syncJointReadouts(true);
}

function syncJointInputs() {
  for (const [name, inputs] of jointInputs) {
    const value = jointAngles[name].toFixed(1);
    inputs.slider.value = String(jointAngles[name]);
    inputs.number.value = value;
  }
  syncJointReadouts(false);
}

function syncJointReadouts(updateInputs) {
  for (const [name, joint] of Object.entries(JOINTS)) {
    const value = `${jointAngles[name].toFixed(1)}°`;
    document.getElementById(`angle-${name}`).textContent = value;
    document.getElementById(`status-${name}`).textContent = value;
    if (updateInputs) {
      const inputs = jointInputs.get(name);
      inputs.slider.value = String(jointAngles[name]);
      inputs.number.value = jointAngles[name].toFixed(1);
    }
  }
  updateVisualPose();
}

function updateVisualPose() {
  robot.root.updateWorldMatrix(true, true);
  const position = robot.toolTip.getWorldPosition(new THREE.Vector3());
  const worldEuler = new THREE.Euler().setFromQuaternion(
    robot.toolTip.getWorldQuaternion(new THREE.Quaternion()),
    "XYZ",
  );
  document.getElementById("visual-x").textContent = position.x.toFixed(2);
  document.getElementById("visual-y").textContent = position.y.toFixed(2);
  document.getElementById("visual-z").textContent = position.z.toFixed(2);
  document.getElementById("visual-r").textContent =
    `${THREE.MathUtils.radToDeg(worldEuler.y).toFixed(1)}°`;
}

function setControlsLocked(locked) {
  const shouldLock = locked || workflowLocked;
  for (const inputs of jointInputs.values()) {
    inputs.slider.disabled = shouldLock;
    inputs.number.disabled = shouldLock;
  }
  document.getElementById("home-joints").disabled = shouldLock;
  document.getElementById("ready-joints").disabled = shouldLock;
  document.getElementById("reset-pose").disabled = shouldLock;
  document.getElementById("stop-motion").disabled = !activeMotion || workflowLocked;
}

function setWorkflowLocked(locked) {
  workflowLocked = locked;
  setControlsLocked(Boolean(activeMotion));
}

function setWorkflowPaused(paused) {
  if (!activeMotion) {
    return;
  }
  if (paused && activeMotion.pausedAt === null) {
    activeMotion.pausedAt = performance.now();
  } else if (!paused && activeMotion.pausedAt !== null) {
    activeMotion.lastUpdatedAt = performance.now();
    activeMotion.pausedAt = null;
  }
}

function setPoseImmediately(pose) {
  Object.assign(jointAngles, pose);
  applyJointAngles();
  syncJointInputs();
}

function toolPosition() {
  robot.root.updateWorldMatrix(true, true);
  return robot.toolTip.getWorldPosition(new THREE.Vector3());
}

function setSuctionVisual(enabled) {
  robot.suctionCup.material.emissive.set(enabled ? "#2ebd85" : "#000000");
  robot.suctionCup.material.emissiveIntensity = enabled ? 0.75 : 0;
}

function stopActiveMotion() {
  if (!activeMotion) {
    return;
  }
  const resolve = activeMotion.resolve;
  activeMotion = null;
  motionStatus.textContent = "Stopped";
  setControlsLocked(false);
  syncJointInputs();
  resolve(false);
}

function showMessage(text) {
  if (message) {
    message.textContent = text;
  }
}

function clearMessage() {
  if (message) {
    message.textContent = "";
  }
}

const PRESET_GRAPHICS_SETTINGS = Object.freeze({
  low: {
    resolutionScale: 0.75,
    pixelRatioMode: "auto",
    pixelRatio: 1,
    antialias: false,
    shadows: "off",
    shadowQuality: 512,
    ambientIntensity: 1.5,
    directionalIntensity: 2.5,
    materialQuality: "low",
    toneMapping: "aces",
    exposure: 1.05,
    environmentQuality: "low",
    postProcessing: false,
  },
  medium: {
    resolutionScale: 1,
    pixelRatioMode: "auto",
    pixelRatio: 1.5,
    antialias: true,
    shadows: "medium",
    shadowQuality: 1024,
    ambientIntensity: 1.8,
    directionalIntensity: 2.8,
    materialQuality: "medium",
    toneMapping: "aces",
    exposure: 1.08,
    environmentQuality: "medium",
    postProcessing: true,
  },
  high: { ...DEFAULT_GRAPHICS_SETTINGS },
  ultra: {
    resolutionScale: 1,
    pixelRatioMode: "auto",
    pixelRatio: 2,
    antialias: true,
    shadows: "high",
    shadowQuality: 4096,
    ambientIntensity: 2.3,
    directionalIntensity: 3.6,
    materialQuality: "high",
    toneMapping: "agx",
    exposure: 1.15,
    environmentQuality: "high",
    postProcessing: true,
  },
});
let lastViewportWidth = 0;
let lastViewportHeight = 0;
let lastAppliedPixelRatio = 0;

function getEffectivePixelRatio() {
  const baseRatio = graphicsSettings.pixelRatioMode === "manual"
    ? Number(graphicsSettings.pixelRatio)
    : Math.min(window.devicePixelRatio || 1, 2);
  return THREE.MathUtils.clamp(baseRatio * Number(graphicsSettings.resolutionScale), 0.5, 2);
}

function resize() {
  const bounds = viewport.getBoundingClientRect();
  const width = Math.floor(bounds.width);
  const height = Math.floor(bounds.height);
  if (width <= 0 || height <= 0) return;
  const pixelRatio = getEffectivePixelRatio();
  if (
    width === lastViewportWidth &&
    height === lastViewportHeight &&
    pixelRatio === lastAppliedPixelRatio
  ) return;

  lastViewportWidth = width;
  lastViewportHeight = height;
  lastAppliedPixelRatio = pixelRatio;
  effectivePixelRatio = pixelRatio;
  updateSceneLabelResolution(Math.min(window.devicePixelRatio || 1, 2));
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
  renderer.setPixelRatio(pixelRatio);
  renderer.setSize(width, height, false);
  composer.setSize(width, height);
  fxaaPass.material.uniforms.resolution.value.set(
    1 / Math.max(1, width * pixelRatio),
    1 / Math.max(1, height * pixelRatio),
  );
  updateRenderMetrics();
}

function updateRenderMetrics(fps) {
  const width = renderer.domElement.width;
  const height = renderer.domElement.height;
  const preset = graphicsSettings.preset.toUpperCase();
  document.getElementById("render-preset-status").textContent = `${preset} graphics`;
  document.getElementById("render-resolution-status").textContent =
    `${width} × ${height} · ${effectivePixelRatio.toFixed(2)}×`;
  if (Number.isFinite(fps)) {
    document.getElementById("render-fps-status").textContent = `${fps} FPS`;
  }
  const viewerStatus = document.getElementById("viewer-status");
  if (viewerStatus) {
    viewerStatus.textContent =
      `${preset} graphics · ${width} × ${height} · ${effectivePixelRatio.toFixed(2)}× render scale`;
  }
}

function syncGraphicsControls() {
  graphicsControls.preset.value = graphicsSettings.preset;
  graphicsControls.resolutionScale.value = String(graphicsSettings.resolutionScale);
  graphicsControls.pixelRatioMode.value = graphicsSettings.pixelRatioMode;
  graphicsControls.pixelRatio.value = String(graphicsSettings.pixelRatio);
  graphicsControls.antialias.checked = graphicsSettings.antialias;
  graphicsControls.shadows.value = graphicsSettings.shadows;
  graphicsControls.shadowQuality.value = String(graphicsSettings.shadowQuality);
  graphicsControls.ambientIntensity.value = String(graphicsSettings.ambientIntensity);
  graphicsControls.directionalIntensity.value = String(graphicsSettings.directionalIntensity);
  graphicsControls.materialQuality.value = graphicsSettings.materialQuality;
  graphicsControls.toneMapping.value = graphicsSettings.toneMapping;
  graphicsControls.exposure.value = String(graphicsSettings.exposure);
  graphicsControls.environmentQuality.value = graphicsSettings.environmentQuality;
  graphicsControls.postProcessing.checked = graphicsSettings.postProcessing;
  graphicsControls.showLabels.checked = graphicsSettings.showLabels;

  document.getElementById("graphics-pixel-ratio-value").textContent =
    `${Number(graphicsSettings.pixelRatio).toFixed(1)}×`;
  document.getElementById("graphics-shadow-quality-value").textContent =
    `${graphicsSettings.shadowQuality} px`;
  document.getElementById("graphics-ambient-light-value").textContent =
    Number(graphicsSettings.ambientIntensity).toFixed(1);
  document.getElementById("graphics-directional-light-value").textContent =
    Number(graphicsSettings.directionalIntensity).toFixed(1);
  document.getElementById("graphics-exposure-value").textContent =
    Number(graphicsSettings.exposure).toFixed(2);
  document.getElementById("custom-graphics-controls").disabled =
    graphicsSettings.preset !== "custom";
  graphicsControls.pixelRatio.disabled = graphicsSettings.pixelRatioMode !== "manual";
  graphicsControls.shadowQuality.disabled = graphicsSettings.shadows === "off";
  graphicsControls.antialias.disabled = !graphicsSettings.postProcessing;

  const supportNote = document.getElementById("graphics-support-note");
  supportNote.classList.toggle("error", !graphicsSettings.postProcessing && graphicsSettings.antialias);
  supportNote.textContent = !graphicsSettings.postProcessing && graphicsSettings.antialias
    ? "Anti-aliasing requires post-processing in this renderer; turn post-processing on to enable FXAA."
    : "FXAA is a lightweight post-process; antialiasing is unavailable when post-processing is off.";
}

function applyMaterialQuality() {
  const quality = graphicsSettings.materialQuality;
  if (quality === appliedMaterialQuality) return;
  appliedMaterialQuality = quality;
  scene.userData.materialQuality = quality;
  const roughnessScale = quality === "low" ? 1.18 : quality === "medium" ? 1 : 0.86;
  const metalnessScale = quality === "low" ? 0.58 : quality === "medium" ? 0.82 : 1;
  scene.traverse((object) => {
    if (!object.isMesh || !object.material) return;
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) {
      if (!materialBaseProperties.has(material)) {
        materialBaseProperties.set(
          material,
          material.userData.graphicsQualityBase || {
            roughness: material.roughness,
            metalness: material.metalness,
          },
        );
      }
      const base = materialBaseProperties.get(material);
      if (base.roughness !== undefined) {
        material.roughness = THREE.MathUtils.clamp(base.roughness * roughnessScale, 0.05, 1);
      }
      if (base.metalness !== undefined) {
        material.metalness = THREE.MathUtils.clamp(base.metalness * metalnessScale, 0, 1);
      }
    }
  });
}

function applyShadowSettings() {
  const enabled = graphicsSettings.shadows !== "off";
  const maxTextureSize = renderer.capabilities.maxTextureSize || graphicsSettings.shadowQuality;
  const size = Math.min(Number(graphicsSettings.shadowQuality), maxTextureSize);
  const configuration = `${enabled}:${size}`;
  if (configuration === appliedShadowConfiguration) return;
  appliedShadowConfiguration = configuration;
  renderer.shadowMap.enabled = enabled;
  keyLight.castShadow = enabled;
  if (!enabled) return;

  if (keyLight.shadow.mapSize.x !== size || keyLight.shadow.mapSize.y !== size) {
    keyLight.shadow.map?.dispose();
    keyLight.shadow.map = null;
    keyLight.shadow.mapSize.set(size, size);
  }
  keyLight.shadow.radius = size <= 512 ? 2 : size <= 1024 ? 3 : 4;
  keyLight.shadow.needsUpdate = true;
  renderer.shadowMap.needsUpdate = true;
}

function applyGraphicsSettings() {
  renderer.toneMapping = TONE_MAPPING_MODES[graphicsSettings.toneMapping];
  renderer.toneMappingExposure = Number(graphicsSettings.exposure);
  ambientLight.intensity = Number(graphicsSettings.ambientIntensity);
  keyLight.intensity = Number(graphicsSettings.directionalIntensity);
  fillLight.intensity = Number(graphicsSettings.directionalIntensity) * 0.36;
  rimLight.intensity = Number(graphicsSettings.directionalIntensity) * 0.39;
  scene.environmentIntensity = ENVIRONMENT_INTENSITY[graphicsSettings.environmentQuality];
  fxaaPass.enabled = graphicsSettings.antialias;
  grid.visible = graphicsSettings.environmentQuality !== "low";
  axes.visible = graphicsSettings.environmentQuality === "high";
  floor.material.roughness = graphicsSettings.environmentQuality === "low" ? 0.96 : 0.86;
  applyShadowSettings();
  applyMaterialQuality();
  scene.traverse((object) => {
    if (object.userData.sceneLabel) object.visible = graphicsSettings.showLabels;
  });
  syncGraphicsControls();
  resize();
  updateRenderMetrics();
}

function saveGraphicsSettings() {
  try {
    localStorage.setItem(GRAPHICS_STORAGE_KEY, JSON.stringify(graphicsSettings));
  } catch (error) {
    showMessage(`Graphics settings could not be saved: ${error.message}`);
  }
}

function updateCustomSettings(event) {
  graphicsSettings.preset = "custom";
  if (event?.target === graphicsControls.shadows && graphicsControls.shadows.value !== "off") {
    graphicsControls.shadowQuality.value =
      String(SHADOW_SIZE_BY_QUALITY[graphicsControls.shadows.value]);
  }
  graphicsSettings.resolutionScale = Number(graphicsControls.resolutionScale.value);
  graphicsSettings.pixelRatioMode = graphicsControls.pixelRatioMode.value;
  graphicsSettings.pixelRatio = Number(graphicsControls.pixelRatio.value);
  graphicsSettings.antialias = graphicsControls.antialias.checked;
  graphicsSettings.shadows = graphicsControls.shadows.value;
  graphicsSettings.shadowQuality = Number(graphicsControls.shadowQuality.value);
  graphicsSettings.ambientIntensity = Number(graphicsControls.ambientIntensity.value);
  graphicsSettings.directionalIntensity = Number(graphicsControls.directionalIntensity.value);
  graphicsSettings.materialQuality = graphicsControls.materialQuality.value;
  graphicsSettings.toneMapping = graphicsControls.toneMapping.value;
  graphicsSettings.exposure = Number(graphicsControls.exposure.value);
  graphicsSettings.environmentQuality = graphicsControls.environmentQuality.value;
  graphicsSettings.postProcessing = graphicsControls.postProcessing.checked;
  syncGraphicsControls();
  applyGraphicsSettings();
  saveGraphicsSettings();
}

graphicsControls.preset.addEventListener("change", () => {
  const preset = graphicsControls.preset.value;
  if (preset === "custom") {
    graphicsSettings.preset = "custom";
  } else {
    const showLabels = graphicsSettings.showLabels;
    Object.assign(graphicsSettings, PRESET_GRAPHICS_SETTINGS[preset]);
    graphicsSettings.preset = preset;
    graphicsSettings.showLabels = showLabels;
  }
  syncGraphicsControls();
  applyGraphicsSettings();
  saveGraphicsSettings();
});

for (const control of [
  graphicsControls.resolutionScale,
  graphicsControls.pixelRatioMode,
  graphicsControls.pixelRatio,
  graphicsControls.antialias,
  graphicsControls.shadows,
  graphicsControls.shadowQuality,
  graphicsControls.ambientIntensity,
  graphicsControls.directionalIntensity,
  graphicsControls.materialQuality,
  graphicsControls.toneMapping,
  graphicsControls.exposure,
  graphicsControls.environmentQuality,
  graphicsControls.postProcessing,
]) {
  control.addEventListener("input", updateCustomSettings);
  control.addEventListener("change", updateCustomSettings);
}

graphicsControls.showLabels.addEventListener("change", () => {
  graphicsSettings.showLabels = graphicsControls.showLabels.checked;
  scene.traverse((object) => {
    if (object.userData.sceneLabel) object.visible = graphicsSettings.showLabels;
  });
  saveGraphicsSettings();
});

document.getElementById("reset-graphics-settings").addEventListener("click", () => {
  Object.assign(graphicsSettings, DEFAULT_GRAPHICS_SETTINGS);
  syncGraphicsControls();
  applyGraphicsSettings();
  saveGraphicsSettings();
});

const resizeObserver = new ResizeObserver(resize);
resizeObserver.observe(viewport);
function handleWindowResize() {
  resize();
}
window.addEventListener("resize", handleWindowResize, { passive: true });

document.getElementById("reset-camera").addEventListener("click", () => {
  fitRobotView(initialCameraDirection);
});

function fitRobotView(direction = initialCameraDirection) {
  scene.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(robot.root);
  if (bounds.isEmpty()) return;

  const sphere = bounds.getBoundingSphere(new THREE.Sphere());
  const viewDirection = direction.clone().normalize();
  if (viewDirection.lengthSq() === 0) viewDirection.copy(initialCameraDirection);
  const halfVerticalFov = THREE.MathUtils.degToRad(camera.fov) / 2;
  const halfHorizontalFov = Math.atan(
    Math.tan(halfVerticalFov) * Math.max(camera.aspect, 0.1),
  );
  const halfFov = Math.min(halfVerticalFov, halfHorizontalFov);
  const distance = (sphere.radius / Math.sin(halfFov)) * 1.2;

  controls.target.copy(sphere.center);
  camera.position.copy(sphere.center).addScaledVector(viewDirection, distance);
  controls.minDistance = Math.min(3.2, Math.max(0.5, sphere.radius * 0.35));
  controls.maxDistance = Math.max(20, distance * 3);
  camera.near = Math.max(0.05, distance / 100);
  camera.far = Math.max(100, distance * 6);
  camera.updateProjectionMatrix();
  controls.update();
}

document.getElementById("fit-view").addEventListener("click", () => {
  fitRobotView(camera.position.clone().sub(controls.target));
});

document.getElementById("fullscreen-simulator").addEventListener("click", async () => {
  try {
    if (document.fullscreenElement === simulatorShell) {
      await document.exitFullscreen();
    } else {
      await simulatorShell.requestFullscreen();
    }
  } catch (error) {
    showMessage(`Fullscreen is unavailable: ${error.message}`);
  }
});

function handleFullscreenChange() {
  const button = document.getElementById("fullscreen-simulator");
  button.textContent = document.fullscreenElement === simulatorShell
    ? "Exit Fullscreen"
    : "Fullscreen";
  requestAnimationFrame(resize);
}
document.addEventListener("fullscreenchange", handleFullscreenChange);

document.getElementById("home-joints").addEventListener("click", () => {
  requestJointMotion(HOME_POSE, "Moving to Home");
});
document.getElementById("ready-joints").addEventListener("click", () => {
  requestJointMotion(READY_POSE, "Moving to Visual Ready");
});
document.getElementById("reset-pose").addEventListener("click", () => {
  requestJointMotion(HOME_POSE, "Resetting pose");
});
document.getElementById("stop-motion").addEventListener("click", () => {
  stopActiveMotion();
});

function render(now) {
  if (disposed) return;
  updateMotion(now);
  controls.update();
  if (graphicsSettings.postProcessing) {
    composer.render();
  } else {
    renderer.render(scene, camera);
  }
  framesSinceFpsUpdate += 1;
  const elapsed = now - lastFpsUpdate;
  if (elapsed >= 1000) {
    updateRenderMetrics(Math.round(framesSinceFpsUpdate * 1000 / elapsed));
    framesSinceFpsUpdate = 0;
    lastFpsUpdate = now;
  }
  animationFrameId = requestAnimationFrame(render);
}

setPoseImmediately(READY_POSE);
initializeVirtualSorting({
  THREE,
  scene,
  robot,
  jointAngles,
  homePose: HOME_POSE,
  readyPose: READY_POSE,
  moveToPose: (pose, label) => requestJointMotion(pose, `Sorting: ${label}`),
  setPoseImmediately,
  toolPosition,
  createTextSprite: createSceneLabelSprite,
  getSimulationSpeed: () => simulationSpeed,
  setWorkflowLocked,
  setWorkflowPaused,
  stopActiveMotion,
  setSuctionVisual,
});
syncGraphicsControls();
applyGraphicsSettings();
resize();
fitRobotView(initialCameraDirection);
animationFrameId = requestAnimationFrame(render);

function disposeRendererResources() {
  if (disposed) return;
  disposed = true;
  resizeObserver.disconnect();
  window.removeEventListener("resize", handleWindowResize);
  document.removeEventListener("fullscreenchange", handleFullscreenChange);
  cancelAnimationFrame(animationFrameId);
  controls.dispose();
  composer.dispose();
  fxaaPass.material.dispose();
  environmentTarget.dispose();

  const disposedGeometries = new Set();
  const disposedMaterials = new Set();
  const disposedTextures = new Set();
  scene.traverse((object) => {
    if (object.geometry && !disposedGeometries.has(object.geometry)) {
      disposedGeometries.add(object.geometry);
      object.geometry.dispose();
    }
    if (!object.material) return;
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) {
      if (disposedMaterials.has(material)) continue;
      disposedMaterials.add(material);
      for (const value of Object.values(material)) {
        if (value?.isTexture && !disposedTextures.has(value)) {
          disposedTextures.add(value);
          value.dispose();
        }
      }
      material.dispose();
    }
  });
  renderer.dispose();
}

window.addEventListener("pagehide", (event) => {
  if (!event.persisted) disposeRendererResources();
}, { once: true });
