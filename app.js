import { createRenderer } from "./app-render.js";
const canvas = document.getElementById("game-canvas");
const ctx = canvas.getContext("2d");

const ui = {
  scoreLabel: document.getElementById("score-label"),
  scoreCard: document.getElementById("score-card"),
  scoreCombo: document.getElementById("score-combo"),
  rankLabel: document.getElementById("rank-label"),
  distanceLabel: document.getElementById("distance-label"),
  healthLabel: document.getElementById("health-label"),
  comboSignal: document.getElementById("combo-signal"),
  dangerSignal: document.getElementById("danger-signal"),
  boostSignal: document.getElementById("boost-signal"),
  comboPill: document.getElementById("combo-pill"),
  dangerPill: document.getElementById("danger-pill"),
  boostPill: document.getElementById("boost-pill"),
  momentumFill: document.getElementById("momentum-fill"),
  momentumText: document.getElementById("momentum-text"),
  bombCount: document.getElementById("bomb-count"),
  waveCount: document.getElementById("wave-count"),
  scatterCount: document.getElementById("scatter-count"),
  statusBanner: document.getElementById("status-banner"),
  countdownLabel: document.getElementById("countdown-label"),
  overlay: document.getElementById("overlay"),
  overlayTitle: document.getElementById("overlay-title"),
  overlayMessage: document.getElementById("overlay-message"),
  overlayButton: document.getElementById("overlay-button"),
  startButton: document.getElementById("start-button"),
  restartButton: document.getElementById("restart-button"),
  fullscreenButton: document.getElementById("fullscreen-button"),
  bombChip: document.querySelector('.skill-chip[data-skill="bomb"]'),
  waveChip: document.querySelector('.skill-chip[data-skill="wave"]'),
  scatterChip: document.querySelector('.skill-chip[data-skill="scatter"]'),
};

const ROAD_GEOMETRY = {
  horizonY: 84,
  roadMouthY: 92,
  roadMouthLeft: 420,
  roadMouthRight: 860,
  roadTopY: 118,
  roadBottomLeft: 120,
  roadBottomRight: 1160,
  roadTopLeft: 226,
  roadTopRight: 1054,
};

const LANE_COUNT = 4;
const PLAYER_START_LANE = 1;
const MAX_COMBO = 999;
const MAX_COMBO_VISUAL = 99;
const FRENZY_COOLDOWN = 15;

const enemyTemplates = {
  slash: { color: "#ff5c94", hp: 1, points: 220, label: "Slash Rider" },
  tank: { color: "#ffca57", hp: 2, points: 340, label: "Tank Rider" },
  dart: { color: "#57ddff", hp: 1, points: 280, label: "Dart Rider" },
  spinner: { color: "#9d72ff", hp: 1, points: 320, label: "Spin Rider" },
  miner: { color: "#7dff99", hp: 2, points: 360, label: "Mine Rider" },
  boss: { color: "#ff9a3c", hp: 5, points: 1500, label: "Final Boss" },
};

enemyTemplates.rammer = { color: "#ff784e", hp: 1, points: 340, label: "Rammer" };
enemyTemplates.gunner = { color: "#73f6d2", hp: 1, points: 380, label: "Gunner" };

const PLAYER_Y = 582;

const stageMarkers = [
  { threshold: 0, name: "Warmup", banner: "Hold the line" },
  { threshold: 22, name: "Pressure", banner: "Start the combo" },
  { threshold: 54, name: "Traffic", banner: "Crowd incoming" },
  { threshold: 84, name: "Final Lap", banner: "Leader in sight" },
];

const state = {
  mode: "attract",
  lastTimestamp: null,
  currentLane: PLAYER_START_LANE,
  targetLane: PLAYER_START_LANE,
  maxHealth: 8,
  health: 8,
  shield: 0,
  score: 0,
  distance: 0,
  momentum: 0,
  rank: 4,
  combo: 0,
  comboTimer: 0,
  attackCooldown: 0,
  boostTimer: 0,
  driftCharge: 0,
  shake: 0,
  roadOffset: 0,
  time: 0,
  countdownTime: 0,
  warmupTime: 0,
  spawnTimer: 0,
  invulnerableTimer: 0,
  attackFlash: 0,
  finishRivalActive: false,
  stageIndex: 0,
  stageFlash: 0,
  banner: "",
  bannerTimer: 0,
  overtakeScore: 0,
  rescueCount: 0,
  frenzyCharge: 0,
  frenzyTimer: 0,
  frenzyCooldown: 0,
  frenzyPulse: 0,
  frenzyNovaTimer: 0,
  bombCharges: 0,
  waveCharges: 0,
  scatterCharges: 0,
  enemies: [],
  projectiles: [],
  pickups: [],
  particles: [],
  popups: [],
  skillEffects: [],
  impactFlash: 0,
  boostFlash: 0,
  bossIntroTimer: 0,
  trafficPulseTimer: 0,
  finishLineFlash: 0,
};

const renderHelpers = {
  clamp,
  worldXForLane,
  roadEdgeFrame,
  laneDividerFrame,
  shiftFrame,
  fillEdgeStrip,
  fillCenteredStrip,
  tracePixelPanel,
  drawPixelPanel,
};

const renderConstants = {
  ROAD_GEOMETRY,
  LANE_COUNT,
  PLAYER_Y,
  MAX_COMBO,
  MAX_COMBO_VISUAL,
};

let audioCtx = null;

function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

function formatScore(score) {
  return Math.floor(score).toString().padStart(6, "0");
}

function playerLaneIndex() {
  return clamp(Math.round(state.currentLane), 0, LANE_COUNT - 1);
}

function laneDeltaFromPlayer(lane) {
  return Math.abs(lane - state.currentLane);
}

function comboVisualProfile(combo = state.combo) {
  const visualCombo = Math.min(combo, MAX_COMBO_VISUAL);
  if (state.frenzyTimer > 0) {
    return {
      tier: "frenzy",
      title: "FRENZY",
      color: "#ff5c94",
      accent: "#ffe07f",
      glow: "rgba(255, 92, 148, 0.48)",
      shadow: "rgba(255, 92, 148, 0.22)",
      panel: "rgba(62, 14, 34, 0.62)",
      flare: "#ffe07f",
      glowBlur: 34,
      pulseStrength: 0.2,
    };
  }
  if (visualCombo >= 99) {
    return {
      tier: "max",
      title: "MAX FEVER",
      color: "#ff5c94",
      accent: "#ffe9a8",
      glow: "rgba(255, 92, 148, 0.46)",
      shadow: "rgba(255, 92, 148, 0.22)",
      panel: "rgba(62, 14, 34, 0.7)",
      flare: "#ffca57",
      glowBlur: 36,
      pulseStrength: 0.19,
    };
  }
  if (visualCombo >= 50) {
    return {
      tier: "nova",
      title: "OVERDRIVE",
      color: "#ff7f52",
      accent: "#ffd9b6",
      glow: "rgba(255, 127, 82, 0.42)",
      shadow: "rgba(255, 127, 82, 0.18)",
      panel: "rgba(56, 22, 10, 0.66)",
      flare: "#ffca57",
      glowBlur: 30,
      pulseStrength: 0.16,
    };
  }
  if (visualCombo >= 20) {
    return {
      tier: "heat",
      title: "HOT STREAK",
      color: "#ff9a3c",
      accent: "#fff0b6",
      glow: "rgba(255, 154, 60, 0.36)",
      shadow: "rgba(255, 154, 60, 0.16)",
      panel: "rgba(52, 30, 10, 0.62)",
      flare: "#ffe7a3",
      glowBlur: 24,
      pulseStrength: 0.12,
    };
  }
  if (visualCombo >= 10) {
    return {
      tier: "rush",
      title: "RUSH",
      color: "#ffca57",
      accent: "#fff6d0",
      glow: "rgba(255, 202, 87, 0.32)",
      shadow: "rgba(255, 202, 87, 0.14)",
      panel: "rgba(52, 44, 14, 0.58)",
      flare: "#fff4cb",
      glowBlur: 18,
      pulseStrength: 0.09,
    };
  }
  return {
    tier: "base",
    title: "COMBO",
    color: "#57ddff",
    accent: "#d8fbff",
    glow: "rgba(87, 221, 255, 0.28)",
    shadow: "rgba(87, 221, 255, 0.12)",
    panel: "rgba(10, 28, 44, 0.56)",
    flare: "#d8fbff",
    glowBlur: 12,
    pulseStrength: 0.06,
  };
}

function extendCombo(amount) {
  if (amount <= 0) {
    return comboVisualProfile(state.combo);
  }
  state.combo = Math.min(MAX_COMBO, state.combo + amount);
  state.comboTimer = 2.2;
  return comboVisualProfile(state.combo);
}

function setBanner(text, duration = 1.4) {
  state.banner = text;
  state.bannerTimer = duration;
  ui.statusBanner.textContent = text;
}

function addPopup(x, y, text, color = "#ffca57", life = 0.8, options = {}) {
  state.popups.push({
    x,
    y,
    text,
    color,
    life,
    ttl: life,
    size: options.size ?? 46,
    rise: options.rise ?? 102,
    driftX: options.driftX ?? 0,
    align: options.align ?? "center",
    outline: options.outline ?? null,
    shadowColor: options.shadowColor ?? "rgba(0, 0, 0, 0.55)",
    pulse: options.pulse ?? 0.18,
  });
}

function setPillTone(element, tone) {
  element.dataset.tone = tone;
}

async function requestGameFullscreen() {
  const root = document.documentElement;
  if (!document.fullscreenEnabled || document.fullscreenElement) {
    return;
  }
  try {
    await root.requestFullscreen();
  } catch {
    // Ignore denied fullscreen requests.
  }
}

function openOverlay(title, message, buttonLabel, onConfirm) {
  ui.overlayTitle.textContent = title;
  ui.overlayMessage.textContent = message;
  ui.overlayButton.textContent = buttonLabel;
  ui.overlayButton.onclick = () => {
    ui.overlay.classList.add("hidden");
    onConfirm();
  };
  ui.overlay.classList.remove("hidden");
}

function closeOverlay() {
  ui.overlay.classList.add("hidden");
}

function lerp(start, end, amount) {
  return start + (end - start) * amount;
}

function roadBoundsAtY(y) {
  const clampedY = clamp(y, ROAD_GEOMETRY.roadMouthY, canvas.height);
  if (clampedY <= ROAD_GEOMETRY.roadTopY) {
    const throatT = clamp((clampedY - ROAD_GEOMETRY.roadMouthY) / (ROAD_GEOMETRY.roadTopY - ROAD_GEOMETRY.roadMouthY), 0, 1);
    return {
      left: lerp(ROAD_GEOMETRY.roadMouthLeft, ROAD_GEOMETRY.roadTopLeft, throatT),
      right: lerp(ROAD_GEOMETRY.roadMouthRight, ROAD_GEOMETRY.roadTopRight, throatT),
      t: throatT * 0.1,
    };
  }
  const t = clamp((clampedY - ROAD_GEOMETRY.roadTopY) / (canvas.height - ROAD_GEOMETRY.roadTopY), 0, 1);
  return {
    left: lerp(ROAD_GEOMETRY.roadTopLeft, ROAD_GEOMETRY.roadBottomLeft, t),
    right: lerp(ROAD_GEOMETRY.roadTopRight, ROAD_GEOMETRY.roadBottomRight, t),
    t,
  };
}

function worldXForLane(lane, y) {
  const { left, right } = roadBoundsAtY(y);
  const clampedLane = clamp(lane, 0, LANE_COUNT - 1);
  const laneStep = (right - left) / LANE_COUNT;
  return left + laneStep * (clampedLane + 0.5);
}

function roadEdgeFrame(side, y, length, offset = 0) {
  const startY = clamp(y, ROAD_GEOMETRY.roadTopY, canvas.height - 2);
  const endY = clamp(startY + length, ROAD_GEOMETRY.roadTopY + 2, canvas.height);
  const startBounds = roadBoundsAtY(startY);
  const endBounds = roadBoundsAtY(endY);
  const startX = side === "left" ? startBounds.left : startBounds.right;
  const endX = side === "left" ? endBounds.left : endBounds.right;
  const dx = endX - startX;
  const dy = endY - startY;
  const magnitude = Math.hypot(dx, dy) || 1;
  const tangentX = dx / magnitude;
  const tangentY = dy / magnitude;
  const normalX = side === "left" ? -tangentY : tangentY;
  const normalY = side === "left" ? tangentX : -tangentX;
  return {
    a: { x: startX + normalX * offset, y: startY + normalY * offset },
    b: { x: endX + normalX * offset, y: endY + normalY * offset },
    normalX,
    normalY,
  };
}

function laneDividerFrame(divider, y, length, offset = 0) {
  const startY = clamp(y, ROAD_GEOMETRY.roadTopY, canvas.height - 2);
  const endY = clamp(startY + length, ROAD_GEOMETRY.roadTopY + 2, canvas.height);
  const startBounds = roadBoundsAtY(startY);
  const endBounds = roadBoundsAtY(endY);
  const startLaneWidth = (startBounds.right - startBounds.left) / LANE_COUNT;
  const endLaneWidth = (endBounds.right - endBounds.left) / LANE_COUNT;
  const startX = startBounds.left + startLaneWidth * divider;
  const endX = endBounds.left + endLaneWidth * divider;
  const dx = endX - startX;
  const dy = endY - startY;
  const magnitude = Math.hypot(dx, dy) || 1;
  const tangentX = dx / magnitude;
  const tangentY = dy / magnitude;
  const normalX = -tangentY;
  const normalY = tangentX;
  return {
    a: { x: startX + normalX * offset, y: startY + normalY * offset },
    b: { x: endX + normalX * offset, y: endY + normalY * offset },
    normalX,
    normalY,
  };
}

function shiftFrame(frame, offset) {
  return {
    a: { x: frame.a.x + frame.normalX * offset, y: frame.a.y + frame.normalY * offset },
    b: { x: frame.b.x + frame.normalX * offset, y: frame.b.y + frame.normalY * offset },
    normalX: frame.normalX,
    normalY: frame.normalY,
  };
}

function fillEdgeStrip(frame, width, color, alpha = 1) {
  const outerX = frame.normalX * width;
  const outerY = frame.normalY * width;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(frame.a.x, frame.a.y);
  ctx.lineTo(frame.b.x, frame.b.y);
  ctx.lineTo(frame.b.x + outerX, frame.b.y + outerY);
  ctx.lineTo(frame.a.x + outerX, frame.a.y + outerY);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function fillCenteredStrip(frame, width, color, alpha = 1) {
  const halfX = frame.normalX * width * 0.5;
  const halfY = frame.normalY * width * 0.5;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(frame.a.x - halfX, frame.a.y - halfY);
  ctx.lineTo(frame.b.x - halfX, frame.b.y - halfY);
  ctx.lineTo(frame.b.x + halfX, frame.b.y + halfY);
  ctx.lineTo(frame.a.x + halfX, frame.a.y + halfY);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

function tracePixelPanel(x, y, width, height, cut = 10) {
  ctx.beginPath();
  ctx.moveTo(x + cut, y);
  ctx.lineTo(x + width - cut, y);
  ctx.lineTo(x + width, y + cut);
  ctx.lineTo(x + width, y + height - cut);
  ctx.lineTo(x + width - cut, y + height);
  ctx.lineTo(x + cut, y + height);
  ctx.lineTo(x, y + height - cut);
  ctx.lineTo(x, y + cut);
  ctx.closePath();
}

function drawPixelPanel(x, y, width, height, options = {}) {
  const {
    cut = 10,
    base = "rgba(12, 18, 34, 0.9)",
    glaze = "rgba(255, 255, 255, 0.06)",
    border = "rgba(255, 255, 255, 0.14)",
    innerBorder = "rgba(255, 202, 87, 0.18)",
    stripe = null,
    alpha = 1,
  } = options;
  ctx.save();
  ctx.globalAlpha = alpha;
  tracePixelPanel(x, y, width, height, cut);
  ctx.fillStyle = base;
  ctx.fill();
  ctx.save();
  tracePixelPanel(x, y, width, height, cut);
  ctx.clip();
  const glazeFill = ctx.createLinearGradient(x, y, x, y + height);
  glazeFill.addColorStop(0, glaze);
  glazeFill.addColorStop(0.24, "rgba(255, 255, 255, 0.01)");
  glazeFill.addColorStop(1, "rgba(0, 0, 0, 0.12)");
  ctx.fillStyle = glazeFill;
  ctx.fillRect(x, y, width, height);
  for (let line = 6; line < height; line += 6) {
    ctx.fillStyle = line % 12 === 0 ? "rgba(255, 255, 255, 0.02)" : "rgba(0, 0, 0, 0.06)";
    ctx.fillRect(x + 2, y + line, width - 4, 2);
  }
  if (stripe) {
    ctx.fillStyle = stripe;
    ctx.fillRect(x + cut, y + 8, width - cut * 2, 5);
    ctx.fillRect(x + cut + 8, y + 22, width - cut * 2 - 16, 2);
  }
  ctx.restore();
  tracePixelPanel(x, y, width, height, cut);
  ctx.lineWidth = 2;
  ctx.strokeStyle = border;
  ctx.stroke();
  tracePixelPanel(x + 5, y + 5, width - 10, height - 10, Math.max(5, cut - 4));
  ctx.lineWidth = 2;
  ctx.strokeStyle = innerBorder;
  ctx.stroke();
  ctx.restore();
}

function addParticles(x, y, color, count = 10, spread = 10, size = 4, options = {}) {
  for (let index = 0; index < count; index += 1) {
    const ttl = (options.ttlMin ?? 0.4) + Math.random() * ((options.ttlMax ?? 0.65) - (options.ttlMin ?? 0.4));
    state.particles.push({
      x,
      y,
      dx: (Math.random() - 0.5) * spread * (options.dxScale ?? 1),
      dy: -(options.dyMin ?? 1) - Math.random() * ((options.dyMax ?? 4) - (options.dyMin ?? 1)),
      life: ttl,
      ttl,
      color,
      size: size + Math.random() * 4,
      color2: options.color2 ?? "#fff4d9",
      gravity: options.gravity ?? 0,
      drag: options.drag ?? 0,
      shape: options.shape ?? "square",
      rotation: (Math.random() - 0.5) * (options.rotationRange ?? 0),
      spin: (Math.random() - 0.5) * (options.spinRange ?? 0),
      glow: options.glow ?? 0,
      glowColor: options.glowColor ?? color,
    });
  }
}

function emitComboImpactParticles(x, y, combo = state.combo) {
  if (combo < 50) {
    return;
  }

  const isMaxFever = combo >= MAX_COMBO_VISUAL;
  addParticles(x, y, "#ffca57", isMaxFever ? 16 : 10, isMaxFever ? 28 : 22, isMaxFever ? 5 : 4, {
    shape: "coin",
    color2: isMaxFever ? "#fff6cf" : "#ffe7a3",
    ttlMin: 0.52,
    ttlMax: isMaxFever ? 0.96 : 0.82,
    dyMin: 1.8,
    dyMax: isMaxFever ? 6.2 : 5.2,
    gravity: isMaxFever ? 18 : 14,
    drag: 0.04,
    rotationRange: 0.8,
    spinRange: isMaxFever ? 8 : 5,
    glow: isMaxFever ? 10 : 6,
    glowColor: "#ffca57",
  });
  addParticles(x, y, isMaxFever ? "#8df5ff" : "#fff4ba", isMaxFever ? 14 : 8, isMaxFever ? 34 : 24, isMaxFever ? 5 : 4, {
    shape: "star",
    color2: isMaxFever ? "#ff5c94" : "#ff9a3c",
    ttlMin: 0.26,
    ttlMax: isMaxFever ? 0.52 : 0.42,
    dyMin: 0.8,
    dyMax: isMaxFever ? 4.8 : 3.8,
    rotationRange: Math.PI,
    spinRange: isMaxFever ? 10 : 7,
    glow: isMaxFever ? 12 : 7,
    glowColor: isMaxFever ? "#8df5ff" : "#fff4ba",
  });
  if (isMaxFever) {
    addParticles(x, y, "#ff5c94", 10, 26, 4, {
      shape: "spark",
      color2: "#ffe07f",
      ttlMin: 0.24,
      ttlMax: 0.4,
      dyMin: 1.2,
      dyMax: 3.8,
      rotationRange: Math.PI,
      spinRange: 12,
      glow: 8,
      glowColor: "#ff5c94",
    });
  }
}

function ensureAudio() {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) {
    return null;
  }
  if (!audioCtx) {
    audioCtx = new AudioContextClass();
  }
  if (audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

function playTone(frequency, duration, type = "square", volume = 0.03, sweep = 0) {
  const context = ensureAudio();
  if (!context) {
    return;
  }
  const now = context.currentTime;
  const osc = context.createOscillator();
  const gain = context.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(frequency, now);
  if (sweep !== 0) {
    osc.frequency.linearRampToValueAtTime(Math.max(40, frequency + sweep), now + duration);
  }
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.linearRampToValueAtTime(volume, now + 0.01);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
  osc.connect(gain);
  gain.connect(context.destination);
  osc.start(now);
  osc.stop(now + duration + 0.02);
}

function playHitSfx(power = 1) {
  playTone(180 + power * 28, 0.09, "square", 0.028 + power * 0.005, -70);
  playTone(72 + power * 10, 0.12, "triangle", 0.022, -22);
  playTone(880 + power * 80, 0.05, "square", 0.01 + power * 0.002, -260);
}

function playBoostSfx() {
  playTone(240, 0.18, "sawtooth", 0.03, 480);
  playTone(110, 0.24, "triangle", 0.024, 120);
}

function playPickupSfx(kind) {
  if (kind === "shield") {
    playTone(520, 0.12, "triangle", 0.018, 110);
  } else {
    playTone(680, 0.09, "square", 0.02, 140);
    playTone(820, 0.09, "square", 0.015, 100);
  }
}

function playBossSfx() {
  playTone(120, 0.22, "sawtooth", 0.03, -40);
  playTone(180, 0.18, "square", 0.02, 80);
  playTone(66, 0.34, "triangle", 0.028, -18);
}

function playRescueSfx() {
  playTone(160, 0.15, "triangle", 0.03, 220);
  playTone(420, 0.14, "square", 0.024, 130);
}

function playFrenzySfx() {
  playTone(160, 0.2, "sawtooth", 0.034, 220);
  playTone(320, 0.18, "square", 0.026, 360);
  playTone(680, 0.12, "triangle", 0.018, -120);
}

function triggerFrenzy() {
  state.frenzyTimer = 5.4;
  state.frenzyCooldown = FRENZY_COOLDOWN;
  state.frenzyCharge = 100;
  state.frenzyPulse = 1.1;
  state.frenzyNovaTimer = 0.12;
  state.boostFlash = 1;
  state.shield = Math.max(state.shield, 5.4);
  state.invulnerableTimer = Math.max(state.invulnerableTimer, 1.5);
  state.momentum = 100;
  state.bombCharges = Math.min(5, state.bombCharges + 1);
  state.waveCharges = Math.min(5, state.waveCharges + 1);
  state.scatterCharges = Math.min(5, state.scatterCharges + 1);
  state.skillEffects.push({ kind: "frenzy", lane: playerLaneIndex(), timer: 0.55, ttl: 0.55, radius: 180 });
  addPopup(canvas.width / 2, 250, "FRENZY", "#ff5c94", 1.2, { size: 74, rise: 84 });
  addPopup(canvas.width / 2, 292, "OVERDRIVE", "#ffca57", 0.95, { size: 54, rise: 78 });
  setBanner("Frenzy ignited", 1.4);
  playFrenzySfx();
}

function gainFrenzy(amount) {
  if (state.frenzyTimer > 0) {
    state.frenzyCharge = 100;
    return;
  }
  state.frenzyCharge = clamp(state.frenzyCharge + amount, 0, 100);
  if (state.frenzyCooldown > 0) {
    return;
  }
  if (state.frenzyCharge >= 100 && state.combo >= 5) {
    state.frenzyTimer = 5.4;
    state.frenzyCooldown = FRENZY_COOLDOWN;
    state.frenzyCharge = 100;
    state.frenzyPulse = 1.1;
    state.frenzyNovaTimer = 0.12;
    state.boostFlash = 1;
    state.shield = Math.max(state.shield, 5.4);
    state.invulnerableTimer = Math.max(state.invulnerableTimer, 1.5);
    state.momentum = 100;
    state.bombCharges = Math.min(5, state.bombCharges + 1);
    state.waveCharges = Math.min(5, state.waveCharges + 1);
    state.scatterCharges = Math.min(5, state.scatterCharges + 1);
    state.skillEffects.push({ kind: "frenzy", lane: playerLaneIndex(), timer: 0.55, ttl: 0.55, radius: 180 });
    addPopup(canvas.width / 2, 250, "FRENZY", "#ff5c94", 1.2, { size: 74, rise: 84 });
    addPopup(canvas.width / 2, 292, "OVERDRIVE", "#ffca57", 0.95, { size: 54, rise: 78 });
    setBanner("Frenzy ignited", 1.4);
    playFrenzySfx();
  }
}

function awardSkillCharge(kind) {
  if (kind === "bomb") {
    state.bombCharges = Math.min(5, state.bombCharges + 1);
  } else if (kind === "wave") {
    state.waveCharges = Math.min(5, state.waveCharges + 1);
  } else if (kind === "scatter") {
    state.scatterCharges = Math.min(5, state.scatterCharges + 1);
  }
}

function pickDropKind(enemyType) {
  const roll = Math.random();
  if (enemyType === "boss") {
    if (roll < 0.34) return "bomb";
    if (roll < 0.67) return "wave";
    return "scatter";
  }
  if (roll < 0.16) return "bomb";
  if (roll < 0.28) return "wave";
  if (roll < 0.4) return "scatter";
  if (roll < 0.7) return "momentum";
  return "shield";
}

function resolveSkillHits(hitTest, pointsBase, popupText, color) {
  let hits = 0;
  for (const enemy of state.enemies) {
    if (enemy.dead || enemy.spawnInvuln > 0 || !hitTest(enemy)) {
      continue;
    }
    enemy.hp -= enemy.type === "boss" ? 2 : 99;
    hits += 1;
    if (enemy.hp <= 0) {
      defeatEnemy(enemy, "skill", true);
    } else {
      const bonus = pointsBase;
      state.score += bonus;
      addPopup(worldXForLane(enemy.lane, enemy.y), enemy.y - 18, `+${bonus}`, color, 0.7, { size: 42, rise: 88 });
      addParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, color, 16, 22, 4);
      emitComboImpactParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, state.combo);
      gainFrenzy(18);
      playHitSfx(1.8);
    }
  }
  state.enemies = state.enemies.filter((enemy) => !enemy.dead);
  if (hits > 0) {
    extendCombo(hits);
    state.score += hits * pointsBase;
    addPopup(canvas.width / 2, 232, popupText, color, 0.9, { size: 60, rise: 70 });
    state.impactFlash = Math.max(state.impactFlash, 0.18);
    gainFrenzy(hits * 14);
  }
}

function useBomb() {
  const empowered = state.frenzyTimer > 0;
  if (state.mode !== "running" || (!empowered && state.bombCharges <= 0)) {
    return;
  }
  if (!empowered) {
    state.bombCharges -= 1;
  }
  const lane = playerLaneIndex();
  state.skillEffects.push({ kind: "bomb", lane, timer: empowered ? 0.72 : 0.55, ttl: empowered ? 0.72 : 0.55, powered: empowered });
  resolveSkillHits(
    (enemy) => Math.abs(enemy.lane - lane) <= (empowered ? 2 : 1) && enemy.y > 90 && enemy.y < (empowered ? 540 : 470),
    empowered ? 280 : 180,
    empowered ? "BOMB MAX" : "BOMB",
    "#ff9a3c",
  );
  setBanner("Bomb detonated", 0.9);
  state.boostFlash = Math.max(state.boostFlash, 0.45);
  playBoostSfx();
}

function useWave() {
  const empowered = state.frenzyTimer > 0;
  if (state.mode !== "running" || (!empowered && state.waveCharges <= 0)) {
    return;
  }
  if (!empowered) {
    state.waveCharges -= 1;
  }
  const lane = playerLaneIndex();
  state.skillEffects.push({ kind: "wave", lane, timer: empowered ? 0.56 : 0.4, ttl: empowered ? 0.56 : 0.4, powered: empowered });
  resolveSkillHits(
    (enemy) => Math.abs(enemy.lane - lane) <= (empowered ? 1 : 0) && enemy.y > 60 && enemy.y < 540,
    empowered ? 300 : 210,
    empowered ? "WAVE MAX" : "WAVE",
    "#57ddff",
  );
  setBanner("Wave cleared", 0.9);
  state.impactFlash = Math.max(state.impactFlash, 0.2);
  playTone(260, 0.18, "sawtooth", 0.028, 320);
}

function useScatter() {
  const empowered = state.frenzyTimer > 0;
  if (state.mode !== "running" || (!empowered && state.scatterCharges <= 0)) {
    return;
  }
  if (!empowered) {
    state.scatterCharges -= 1;
  }
  state.skillEffects.push({ kind: "scatter", lane: playerLaneIndex(), timer: empowered ? 0.58 : 0.45, ttl: empowered ? 0.58 : 0.45, powered: empowered });
  resolveSkillHits(
    (enemy) => enemy.y > (empowered ? 120 : 180) && enemy.y < (empowered ? 520 : 430),
    empowered ? 230 : 150,
    empowered ? "SCATTER MAX" : "SCATTER",
    "#ffca57",
  );
  setBanner("Scatter sweep", 0.9);
  state.impactFlash = Math.max(state.impactFlash, 0.16);
  playTone(220, 0.12, "square", 0.03, 180);
  playTone(320, 0.1, "square", 0.022, 120);
}

function openStartScreen() {
  state.mode = "attract";
  state.lastTimestamp = null;
  ui.countdownLabel.classList.add("hidden");
  setBanner("Stand by", 99);
  syncHud();
  openOverlay(
    "Pixel Road Riot",
    "Hold the opening, build combos through the middle, then crush the final stretch with boosts and skills.",
    "Start",
    () => {
      requestGameFullscreen();
      restartRace();
    },
  );
}

function resetRunState() {
  state.mode = "countdown";
  state.currentLane = PLAYER_START_LANE;
  state.targetLane = PLAYER_START_LANE;
  state.health = state.maxHealth;
  state.shield = 2.8;
  state.score = 0;
  state.distance = 0;
  state.momentum = 48;
  state.rank = 4;
  state.combo = 0;
  state.comboTimer = 0;
  state.attackCooldown = 0;
  state.boostTimer = 0;
  state.driftCharge = 0;
  state.shake = 0;
  state.roadOffset = 0;
  state.time = 0;
  state.countdownTime = 2.4;
  state.warmupTime = 4.8;
  state.spawnTimer = 2.8;
  state.invulnerableTimer = 0;
  state.attackFlash = 0;
  state.finishRivalActive = false;
  state.stageIndex = 0;
  state.stageFlash = 0;
  state.banner = "";
  state.bannerTimer = 0;
  state.overtakeScore = 0;
  state.rescueCount = 0;
  state.frenzyCharge = 0;
  state.frenzyTimer = 0;
  state.frenzyCooldown = 0;
  state.frenzyPulse = 0;
  state.frenzyNovaTimer = 0;
  state.bombCharges = 1;
  state.waveCharges = 0;
  state.scatterCharges = 0;
  state.enemies = [];
  state.projectiles = [];
  state.pickups = [];
  state.particles = [];
  state.popups = [];
  state.skillEffects = [];
  state.impactFlash = 0;
  state.boostFlash = 0;
  state.bossIntroTimer = 0;
  state.trafficPulseTimer = 2.2;
  state.finishLineFlash = 0;
  state.lastTimestamp = null;
  ui.countdownLabel.classList.remove("hidden");
  ui.countdownLabel.textContent = "3";
  setBanner("Ready to launch", 99);
  syncHud();
}

function restartRace() {
  closeOverlay();
  requestGameFullscreen();
  resetRunState();
}

function currentDifficulty() {
  if (state.distance < 22) {
    return {
      spawnGap: 1.18,
      speedMin: 156,
      speedMax: 198,
      dartChance: 0,
      spinnerChance: 0,
      minerChance: 0.06,
      rammerChance: 0.08,
      gunnerChance: 0,
      tankChance: 0.24,
      maxActiveEnemies: 9,
      maxProjectiles: 6,
      bonusSpawnChance: 0.08,
      surgeSpawnChance: 0,
      pulseBurstCount: 1,
    };
  }
  if (state.distance < 54) {
    return {
      spawnGap: 0.74,
      speedMin: 182,
      speedMax: 236,
      dartChance: 0.14,
      spinnerChance: 0.12,
      minerChance: 0.12,
      rammerChance: 0.12,
      gunnerChance: 0.08,
      tankChance: 0.24,
      maxActiveEnemies: 12,
      maxProjectiles: 8,
      bonusSpawnChance: 0.24,
      surgeSpawnChance: 0.08,
      pulseBurstCount: 2,
    };
  }
  if (state.distance < 84) {
    return {
      spawnGap: 0.5,
      speedMin: 212,
      speedMax: 276,
      dartChance: 0.2,
      spinnerChance: 0.14,
      minerChance: 0.14,
      rammerChance: 0.11,
      gunnerChance: 0.1,
      tankChance: 0.18,
      maxActiveEnemies: 15,
      maxProjectiles: 10,
      bonusSpawnChance: 0.42,
      surgeSpawnChance: 0.18,
      pulseBurstCount: 3,
    };
  }
  return {
    spawnGap: 0.32,
    speedMin: 248,
    speedMax: 318,
    dartChance: 0.22,
    spinnerChance: 0.16,
    minerChance: 0.16,
    rammerChance: 0.12,
    gunnerChance: 0.11,
    tankChance: 0.18,
    maxActiveEnemies: 18,
    maxProjectiles: 12,
    bonusSpawnChance: 0.58,
    surgeSpawnChance: 0.3,
    pulseBurstCount: 4,
  };
}

function activeEnemyCount() {
  let count = 0;
  for (const enemy of state.enemies) {
    if (!enemy.dead && enemy.y < 676) {
      count += 1;
    }
  }
  return count;
}

function chooseEnemyType(difficulty = currentDifficulty()) {
  const roll = Math.random();
  if (roll < difficulty.dartChance) {
    return "dart";
  }
  if (roll < difficulty.dartChance + difficulty.spinnerChance) {
    return "spinner";
  }
  if (roll < difficulty.dartChance + difficulty.spinnerChance + difficulty.minerChance) {
    return "miner";
  }
  if (roll < difficulty.dartChance + difficulty.spinnerChance + difficulty.minerChance + difficulty.rammerChance) {
    return "rammer";
  }
  if (roll < difficulty.dartChance + difficulty.spinnerChance + difficulty.minerChance + difficulty.rammerChance + difficulty.gunnerChance) {
    return "gunner";
  }
  if (roll < difficulty.dartChance + difficulty.spinnerChance + difficulty.minerChance + difficulty.rammerChance + difficulty.gunnerChance + difficulty.tankChance) {
    return "tank";
  }
  return "slash";
}

function spawnEnemy(difficulty = currentDifficulty(), activeCount = activeEnemyCount()) {
  if (activeCount >= difficulty.maxActiveEnemies) {
    return false;
  }
  const type = chooseEnemyType(difficulty);
  const template = enemyTemplates[type];
  const topLaneLoad = Array.from({ length: LANE_COUNT }, (_, lane) => {
    let load = 0;
    for (const enemy of state.enemies) {
      if (!enemy.dead && enemy.y < 240 && enemy.lane === lane) {
        load += enemy.type === "tank" || enemy.type === "boss" ? 1.35 : 1;
      }
    }
    return load;
  });
  const playerLane = playerLaneIndex();
  if (state.distance < 24) {
    topLaneLoad[playerLane] += 2.2;
    if (playerLane > 0) {
      topLaneLoad[playerLane - 1] += 0.8;
    }
    if (playerLane < LANE_COUNT - 1) {
      topLaneLoad[playerLane + 1] += 0.8;
    }
  }
  const lowestLoad = Math.min(...topLaneLoad);
  const lanePool = [];
  for (let lane = 0; lane < LANE_COUNT; lane += 1) {
    if (topLaneLoad[lane] <= lowestLoad + 0.35) {
      lanePool.push(lane);
    }
  }
  let lane = lanePool[Math.floor(Math.random() * lanePool.length)];

  if (state.distance < 18 && lane === playerLaneIndex() && Math.random() < 0.86) {
    lane = (lane + 1 + Math.floor(Math.random() * (LANE_COUNT - 1))) % LANE_COUNT;
  }

  state.enemies.push({
    type,
    label: template.label,
    lane,
    laneIntent: lane,
    y: ROAD_GEOMETRY.roadMouthY - 10 - Math.random() * 10,
    hp: template.hp,
    points: template.points,
    color: template.color,
    speed: difficulty.speedMin + Math.random() * (difficulty.speedMax - difficulty.speedMin),
    sway: Math.random() * Math.PI,
    attackTelegraph: 0,
    laneIntentTimer:
      type === "spinner"
        ? 0.55
        : type === "miner"
          ? 0.75
          : type === "rammer"
            ? 0.44 + Math.random() * 0.16
            : type === "gunner"
              ? 0.78 + Math.random() * 0.22
              : 0.9 + Math.random() * 0.55,
    spawnPulse: 0.25,
    mineTimer: type === "miner" ? 0.8 + Math.random() * 0.4 : 0,
    skillTimer: type === "gunner" ? 0.9 + Math.random() * 0.35 : 0,
    chargeTimer: 0,
    spawnInvuln: 0.5,
    dead: false,
  });
  return true;
}

function spawnBoss() {
  const template = enemyTemplates.boss;
  state.finishRivalActive = true;
  state.bossIntroTimer = 2.2;
  state.finishLineFlash = 1.8;
  state.enemies.push({
    type: "boss",
    label: template.label,
    lane: 2,
    laneIntent: 2,
    y: ROAD_GEOMETRY.roadMouthY - 14,
    hp: template.hp,
    points: template.points,
    color: template.color,
    speed: 210,
    sway: 0,
    attackTelegraph: 0,
    laneIntentTimer: 0.45,
    spawnPulse: 0.4,
    spawnInvuln: 0.5,
    dead: false,
  });
  state.enemies.push({
    type: "slash",
    label: enemyTemplates.slash.label,
    lane: 0,
    laneIntent: 0,
    y: ROAD_GEOMETRY.roadMouthY - 8,
    hp: 1,
    points: 220,
    color: enemyTemplates.slash.color,
    speed: 246,
    sway: 0,
    attackTelegraph: 0.3,
    laneIntentTimer: 0.8,
    spawnPulse: 0.28,
    spawnInvuln: 0.5,
    dead: false,
  });
  state.enemies.push({
    type: "dart",
    label: enemyTemplates.dart.label,
    lane: 3,
    laneIntent: 3,
    y: ROAD_GEOMETRY.roadMouthY - 10,
    hp: 1,
    points: 280,
    color: enemyTemplates.dart.color,
    speed: 252,
    sway: 0,
    attackTelegraph: 0.3,
    laneIntentTimer: 0.8,
    spawnPulse: 0.28,
    spawnInvuln: 0.5,
    dead: false,
  });
  state.stageFlash = 1.25;
  setBanner("Rival inbound", 1.8);
  addPopup(canvas.width / 2, 240, "RIVAL", "#ffca57", 1.2, { size: 68, rise: 86 });
  playBossSfx();
}

function spawnPickup(kind, lane, y) {
  state.pickups.push({
    kind,
    lane,
    y,
    pulse: Math.random() * Math.PI,
  });
}

function defeatEnemy(enemy, mode = "attack", sameLane = true) {
  const isMaxFever = state.combo >= MAX_COMBO_VISUAL;
  const scoreColor = isMaxFever ? "#ffe07f" : "#ffca57";
  const finisherColor = isMaxFever ? "#8df5ff" : "#ff5c94";
  const finisherShadow = isMaxFever ? "rgba(141, 245, 255, 0.34)" : "rgba(255, 92, 148, 0.28)";
  enemy.dead = true;
  const comboBonus = state.combo * 120;
  const burstBonus = state.frenzyTimer > 0 ? 520 : 0;
  const basePoints = enemy.points + comboBonus + burstBonus + (state.boostTimer > 0 ? 180 : 0);
  state.score += basePoints;
  state.overtakeScore += enemy.type === "boss" ? 2.2 : 0.55;
  state.momentum = clamp(state.momentum + (sameLane ? 18 : 10), 0, 100);
  addPopup(worldXForLane(enemy.lane, enemy.y), enemy.y - 20, `+${basePoints}`, scoreColor, 0.9, {
    size: enemy.type === "boss" ? 62 : 46,
    rise: enemy.type === "boss" ? 118 : 98,
    shadowColor: isMaxFever ? "rgba(255, 224, 127, 0.36)" : "rgba(255, 202, 87, 0.28)",
  });
  addParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, mode === "boost" ? "#ffca57" : mode === "frenzy" ? "#ff5c94" : "#57ddff", enemy.type === "boss" ? 34 : mode === "frenzy" ? 28 : 22, 26, enemy.type === "boss" ? 6 : mode === "frenzy" ? 5 : 4);
  emitComboImpactParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, state.combo);
  state.skillEffects.push({ kind: "hit", lane: enemy.lane, y: enemy.y, timer: enemy.type === "boss" ? 0.38 : 0.24, ttl: enemy.type === "boss" ? 0.38 : 0.24, color: enemy.type === "boss" ? "#ffca57" : mode === "frenzy" ? "#ff5c94" : "#57ddff", power: enemy.type === "boss" ? 1.8 : mode === "frenzy" ? 1.3 : 1 });
  state.shake = Math.max(state.shake, enemy.type === "boss" ? 18 : mode === "frenzy" ? 12 : 9);
  state.impactFlash = Math.max(state.impactFlash, enemy.type === "boss" ? 0.22 : mode === "boost" ? 0.18 : mode === "frenzy" ? 0.22 : 0.12);
  if (enemy.type === "boss") {
    addPopup(worldXForLane(enemy.lane, enemy.y), enemy.y - 52, "SMASH", finisherColor, 1.1, {
      size: 70,
      rise: 126,
      shadowColor: finisherShadow,
    });
  } else if (mode === "frenzy") {
    addPopup(worldXForLane(enemy.lane, enemy.y), enemy.y - 44, "BURST", isMaxFever ? "#ffe07f" : "#ff5c94", 0.48, {
      size: 44,
      rise: 74,
      shadowColor: isMaxFever ? "rgba(255, 224, 127, 0.34)" : "rgba(255, 92, 148, 0.28)",
    });
  }
  playHitSfx(enemy.type === "boss" ? 2.6 : mode === "frenzy" ? 2.1 : sameLane ? 1.6 : 1.1);
  gainFrenzy(enemy.type === "boss" ? 36 : 14);
  if (enemy.type === "boss" || Math.random() > 0.44) {
    spawnPickup(pickDropKind(enemy.type), enemy.lane, enemy.y - 14);
  }
  if (mode === "frenzy") {
    extendCombo(1);
  }
}

function useBoost() {
  if (state.mode !== "running" || state.boostTimer > 0 || state.momentum < 60) {
    return;
  }
  state.momentum -= 60;
  state.boostTimer = 1.9;
  state.shield = Math.max(state.shield, 2.2);
  state.shake = 10;
  state.boostFlash = 0.8;
  addPopup(canvas.width / 2, 300, "BOOST", "#ffca57", 0.7, { size: 66, rise: 82 });
  setBanner("Boost engaged", 0.9);
  playBoostSfx();
}

function tryAttack() {
  if (state.mode !== "running" || state.attackCooldown > 0) {
    return;
  }
  state.attackCooldown = 0.21;
  state.attackFlash = 0.12;

  let hitCount = 0;

  for (const enemy of state.enemies) {
    const laneGap = laneDeltaFromPlayer(enemy.lane);
    const sameLane = laneGap <= 0.42 && enemy.y > 336 && enemy.y < 614;
    const sideSwipe = laneGap > 0.42 && laneGap <= 1.08 && enemy.y > 364 && enemy.y < 566;
    if ((!sameLane && !sideSwipe) || enemy.dead || enemy.spawnInvuln > 0) {
      continue;
    }

    enemy.hp -= sameLane ? 2 : 1;
    enemy.y += sameLane ? 54 : 36;
    enemy.attackTelegraph = 0;
    hitCount += 1;
    state.shake = Math.max(state.shake, 7);
    state.impactFlash = Math.max(state.impactFlash, sameLane ? 0.12 : 0.07);

    if (enemy.hp <= 0) {
      defeatEnemy(enemy, "attack", sameLane);
    } else {
      const partial = sameLane ? 120 : 60;
      state.score += partial;
      state.momentum = clamp(state.momentum + (sameLane ? 10 : 6), 0, 100);
      addPopup(worldXForLane(enemy.lane, enemy.y), enemy.y - 14, `+${partial}`, "#57ddff", 0.55, { size: 40, rise: 76 });
      addParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, "#57ddff", 10, 16, 3);
      emitComboImpactParticles(worldXForLane(enemy.lane, enemy.y), enemy.y, state.combo);
      state.skillEffects.push({ kind: "hit", lane: enemy.lane, y: enemy.y, timer: 0.16, ttl: 0.16, color: "#57ddff", power: sameLane ? 0.95 : 0.7 });
      state.shake = Math.max(state.shake, sameLane ? 9 : 6);
      playHitSfx(sameLane ? 1.2 : 0.8);
      gainFrenzy(sameLane ? 8 : 4);
    }
  }

  state.enemies = state.enemies.filter((enemy) => !enemy.dead);

  if (hitCount > 0) {
    extendCombo(hitCount);
    const comboProfile = comboVisualProfile(state.combo);
    addPopup(canvas.width - 72, 112, `x${state.combo}`, comboProfile.color, 0.55, {
      size: 40 + Math.min(Math.sqrt(Math.min(state.combo, MAX_COMBO_VISUAL)) * 4, 36),
      rise: 18,
      align: "right",
      shadowColor: comboProfile.glow,
    });
    setBanner(hitCount > 1 ? `Combo x${state.combo}` : "Target pinned", 0.7);
  } else {
    setBanner("Swing and miss", 0.55);
  }
}

function shiftLane(direction) {
  if (state.mode !== "running") {
    return;
  }
  const nextLane = clamp(state.targetLane + direction, 0, LANE_COUNT - 1);
  if (nextLane === state.targetLane) {
    return;
  }
  state.targetLane = nextLane;
  state.driftCharge = Math.min(22, state.driftCharge + 5);
  state.momentum = clamp(state.momentum + 1.5, 0, 100);
}

function triggerRescue() {
  state.rescueCount += 1;
  state.health = 4;
  state.shield = 2.6;
  state.invulnerableTimer = 2.2;
  state.boostTimer = Math.max(state.boostTimer, 1.3);
  state.momentum = 100;
  state.combo = 0;
  state.comboTimer = 0;
  state.shake = 14;
  addPopup(canvas.width / 2, 326, "SAVE", "#ff5c94", 0.9);
  addParticles(worldXForLane(playerLaneIndex(), PLAYER_Y), PLAYER_Y, "#ff5c94", 30, 24, 5);
  state.boostFlash = 0.7;
  setBanner("Last stand", 1.4);
  playRescueSfx();
}

function damagePlayer(reason) {
  if (state.invulnerableTimer > 0 || state.mode !== "running") {
    return;
  }

  if (state.shield > 0.05) {
    state.shield = Math.max(0, state.shield - 1.1);
    state.invulnerableTimer = 0.5;
    setBanner(reason === "projectile" ? "Shield blocked the dart" : "Shield absorbed the hit", 0.7);
    addParticles(worldXForLane(playerLaneIndex(), PLAYER_Y), PLAYER_Y, "#57ddff", 16, 18, 3);
    addPopup(worldXForLane(playerLaneIndex(), PLAYER_Y), PLAYER_Y - 58, "BLOCK", "#57ddff", 0.55, { size: 44, rise: 72 });
    state.impactFlash = Math.max(state.impactFlash, 0.08);
    return;
  }

  const comboBeforeBreak = state.combo;
  state.health -= 1;
  state.invulnerableTimer = 0.75;
  state.combo = 0;
  state.comboTimer = 0;
  state.momentum = clamp(state.momentum - 16, 0, 100);
  state.shake = Math.max(state.shake, 11);
  state.impactFlash = Math.max(state.impactFlash, 0.14);
  addParticles(worldXForLane(playerLaneIndex(), PLAYER_Y), PLAYER_Y, "#ff6471", 18, 20, 4);
  addPopup(worldXForLane(playerLaneIndex(), PLAYER_Y), PLAYER_Y - 54, "-1", "#ff6471", 0.85, { size: 58, rise: 94 });
  if (comboBeforeBreak > 1) {
    addPopup(canvas.width - 84, 146, "BREAK", "#ff6471", 0.8, {
      size: 54,
      rise: 32,
      align: "right",
      shadowColor: "rgba(255, 100, 113, 0.32)",
    });
  }
  setBanner(reason === "projectile" ? "Watch the warning lane" : "You got clipped", 0.85);

  if (state.health <= 0) {
    triggerRescue();
  }
}

function updateEnemies(dt) {
  const laneIndex = playerLaneIndex();
  const difficulty = currentDifficulty();
  for (const enemy of state.enemies) {
    if (enemy.chargeTimer > 0) {
      enemy.chargeTimer -= dt;
    }
    enemy.spawnInvuln = Math.max(0, (enemy.spawnInvuln ?? 0) - dt);

    const chargeBoost = enemy.type === "rammer" && enemy.chargeTimer > 0 ? 240 : 0;
    enemy.y += (enemy.speed + chargeBoost + (state.boostTimer > 0 ? 42 : 0)) * dt;
    enemy.sway += dt * 3.4;
    enemy.spawnPulse = Math.max(0, enemy.spawnPulse - dt);
    enemy.laneIntentTimer -= dt;

    if (enemy.type !== "boss" && enemy.laneIntentTimer <= 0) {
      const chaseBias = laneIndex === enemy.lane ? (Math.random() > 0.5 ? 1 : -1) : laneIndex > enemy.lane ? 1 : -1;
      const drift = enemy.type === "spinner"
        ? (Math.random() > 0.5 ? 1 : -1)
        : enemy.type === "rammer"
          ? chaseBias
          : Math.random() > 0.58
            ? chaseBias
            : (Math.random() > 0.5 ? 1 : -1);
      enemy.laneIntent = clamp(enemy.lane + drift, 0, LANE_COUNT - 1);
      enemy.attackTelegraph =
        enemy.type === "tank"
          ? 0.55
          : enemy.type === "spinner"
            ? 0.3
            : enemy.type === "rammer"
              ? 0.26
              : enemy.type === "gunner"
                ? 0.38
                : 0.42;
      enemy.laneIntentTimer =
        enemy.type === "spinner"
          ? 0.5 + Math.random() * 0.26
          : enemy.type === "rammer"
            ? 0.45 + Math.random() * 0.18
            : enemy.type === "gunner"
              ? 0.82 + Math.random() * 0.22
              : 0.95 + Math.random() * 0.5;
    }

    if (enemy.type === "boss" && enemy.laneIntentTimer <= 0) {
      const bias = Math.random() > 0.68 ? 0 : (Math.random() > 0.5 ? 1 : -1);
      enemy.laneIntent = clamp(laneIndex + bias, 0, LANE_COUNT - 1);
      enemy.attackTelegraph = 0.5;
      enemy.laneIntentTimer = 0.7;
    }

    if (enemy.attackTelegraph > 0) {
      enemy.attackTelegraph -= dt;
      if (enemy.attackTelegraph <= 0) {
        enemy.lane = enemy.laneIntent;
        if (enemy.type === "dart" && enemy.y > 100 && enemy.y < 320 && state.projectiles.length < difficulty.maxProjectiles) {
          state.projectiles.push({
            lane: enemy.lane,
            y: enemy.y + 18,
            speed: 420,
            color: "#ff6b72",
            type: "dart",
            hit: false,
          });
        }
        if (enemy.type === "rammer" && enemy.y > 120 && enemy.y < 420) {
          enemy.chargeTimer = 0.95;
          enemy.spawnPulse = 0.35;
        }
      }
    }

    if (enemy.type === "miner") {
      enemy.mineTimer -= dt;
      if (enemy.mineTimer <= 0 && enemy.y > 180 && enemy.y < 520 && state.projectiles.length < difficulty.maxProjectiles) {
        state.projectiles.push({
          lane: enemy.lane,
          y: enemy.y + 24,
          speed: 90,
          color: "#ff5662",
          type: "mine",
          hit: false,
        });
        enemy.mineTimer = 1.1 + Math.random() * 0.5;
      }
    }

    if (enemy.type === "gunner") {
      enemy.skillTimer -= dt;
      if (enemy.skillTimer <= 0 && enemy.y > 110 && enemy.y < 380 && state.projectiles.length < difficulty.maxProjectiles) {
        const lanes = [enemy.lane];
        if (Math.random() > 0.55) {
          lanes.push(clamp(enemy.lane + (Math.random() > 0.5 ? 1 : -1), 0, LANE_COUNT - 1));
        }
        for (const pulseLane of [...new Set(lanes)]) {
          state.projectiles.push({
            lane: pulseLane,
            y: enemy.y + 24,
            speed: 230,
            color: "#ff6b72",
            type: "pulse",
            radius: pulseLane === enemy.lane ? 18 : 14,
            hit: false,
          });
        }
        enemy.skillTimer = 1.35 + Math.random() * 0.55;
        enemy.spawnPulse = 0.32;
      }
    }

    if (state.boostTimer > 0 && enemy.spawnInvuln <= 0 && laneDeltaFromPlayer(enemy.lane) <= 0.38 && enemy.y > 340 && enemy.y < 630) {
      defeatEnemy(enemy, "boost", true);
      continue;
    }

    if (state.frenzyTimer > 0 && enemy.spawnInvuln <= 0 && enemy.y > 160 && enemy.y < 668) {
      defeatEnemy(enemy, "frenzy", enemy.lane === laneIndex);
      if (Math.random() > 0.55) {
        state.skillEffects.push({ kind: "frenzy", lane: enemy.lane, timer: 0.22, ttl: 0.22, radius: 72 });
      }
      continue;
    }

    if (laneDeltaFromPlayer(enemy.lane) <= 0.32 && enemy.y > 522 && enemy.y < 632) {
      enemy.dead = true;
      damagePlayer("ram");
    }
  }

  state.enemies = state.enemies.filter((enemy) => !enemy.dead && enemy.y < 700);
}

function updateProjectiles(dt) {
  for (const projectile of state.projectiles) {
    projectile.y += projectile.speed * dt;
    if (state.frenzyTimer > 0 && projectile.y > 180 && projectile.y < 656) {
      projectile.hit = true;
      addPopup(worldXForLane(projectile.lane, projectile.y), projectile.y - 12, "CLEAR", projectile.color, 0.5, { size: 38, rise: 72 });
      addParticles(worldXForLane(projectile.lane, projectile.y), projectile.y, projectile.color, 12, 18, 3);
      continue;
    }
    if (laneDeltaFromPlayer(projectile.lane) <= 0.3 && projectile.y > 520 && projectile.y < 610) {
      projectile.hit = true;
      damagePlayer("projectile");
    }
  }
  state.projectiles = state.projectiles.filter((projectile) => projectile.y < 660 && !projectile.hit);
}

function updatePickups(dt) {
  for (const pickup of state.pickups) {
    pickup.y += (300 + (state.boostTimer > 0 ? 40 : 0)) * dt;
    pickup.pulse += dt * 8;
    const laneGap = laneDeltaFromPlayer(pickup.lane);
    if (state.frenzyTimer > 0 && pickup.y > 220) {
      pickup.lane = playerLaneIndex();
      pickup.y += 120 * dt;
    }
    if ((laneGap <= 0.58 || state.frenzyTimer > 0) && pickup.y > 500 && pickup.y < 624) {
      pickup.collected = true;
      if (pickup.kind === "shield") {
        state.shield = Math.max(state.shield, 2.8);
        addPopup(worldXForLane(pickup.lane, pickup.y), pickup.y - 18, "SHIELD", "#6fffb4", 0.7);
        setBanner("Shield restored", 0.7);
      } else if (pickup.kind === "momentum") {
        state.momentum = clamp(state.momentum + 30, 0, 100);
        addPopup(worldXForLane(pickup.lane, pickup.y), pickup.y - 18, "CHARGE", "#6fffb4", 0.7);
        setBanner("Momentum refilled", 0.7);
      } else {
        awardSkillCharge(pickup.kind);
        const names = { bomb: "BOMB+1", wave: "WAVE+1", scatter: "SCAT+1" };
        const colors = { bomb: "#44e38e", wave: "#44e38e", scatter: "#44e38e" };
        addPopup(worldXForLane(pickup.lane, pickup.y), pickup.y - 18, names[pickup.kind], colors[pickup.kind], 0.8, { size: 40, rise: 90 });
        setBanner(names[pickup.kind], 0.8);
      }
      playPickupSfx(pickup.kind);
      addParticles(
        worldXForLane(pickup.lane, pickup.y),
        pickup.y,
        pickup.kind === "shield" ? "#6fffb4" : "#44e38e",
        14,
        18,
        3,
      );
    }
  }
  state.pickups = state.pickups.filter((pickup) => pickup.y < 680 && !pickup.collected);
}

function updateParticles(dt) {
  for (const particle of state.particles) {
    particle.dx *= 1 - particle.drag * dt;
    particle.dy += particle.gravity * dt;
    particle.x += particle.dx;
    particle.y += particle.dy;
    particle.rotation += particle.spin * dt;
    particle.life -= dt;
  }
  state.particles = state.particles.filter((particle) => particle.life > 0);
}

function updatePopups(dt) {
  for (const popup of state.popups) {
    popup.y -= popup.rise * dt;
    popup.x += popup.driftX * dt;
    popup.life -= dt;
  }
  state.popups = state.popups.filter((popup) => popup.life > 0);
}

function updateStageProgress() {
  const nextIndex = state.stageIndex + 1;
  if (nextIndex < stageMarkers.length && state.distance >= stageMarkers[nextIndex].threshold) {
    state.stageIndex = nextIndex;
    state.stageFlash = 1.15;
    setBanner(stageMarkers[nextIndex].banner, 1.5);
  }
}

function updateRank() {
  const rankLift = Math.floor(state.overtakeScore / 1.8) + (state.boostTimer > 0 ? 1 : 0);
  state.rank = clamp(4 - rankLift, 1, 4);
}

function syncHud() {
  ui.scoreLabel.textContent = formatScore(state.score);
  const scoreTier = state.frenzyTimer > 0 ? 4 : state.combo >= 99 ? 4 : state.combo >= 50 ? 3 : state.combo >= 20 ? 2 : state.combo >= 10 ? 1 : 0;
  ui.scoreCard.dataset.tier = scoreTier.toString();
  ui.scoreCombo.textContent = state.frenzyTimer > 0
    ? `FRENZY x${state.combo}`
    : state.combo >= 99
      ? `MAX FEVER x${state.combo}`
      : state.combo >= 50
        ? `OVERDRIVE x${state.combo}`
        : state.combo >= 20
          ? `HOT STREAK x${state.combo}`
      : state.combo > 1
        ? `COMBO x${state.combo}`
        : state.combo === 1
          ? "HIT"
          : "READY";
  ui.rankLabel.textContent = `#${state.rank}`;
  ui.distanceLabel.textContent = `${Math.floor(state.distance)}%`;
  ui.healthLabel.textContent = `${state.health}/${state.maxHealth}`;
  ui.momentumFill.style.width = `${clamp(state.momentum, 0, 100)}%`;
  ui.bombCount.textContent = state.bombCharges.toString();
  ui.waveCount.textContent = state.waveCharges.toString();
  ui.scatterCount.textContent = state.scatterCharges.toString();
  ui.bombChip.dataset.ready = state.bombCharges > 0 || state.frenzyTimer > 0 ? "true" : "false";
  ui.waveChip.dataset.ready = state.waveCharges > 0 || state.frenzyTimer > 0 ? "true" : "false";
  ui.scatterChip.dataset.ready = state.scatterCharges > 0 || state.frenzyTimer > 0 ? "true" : "false";
  ui.bombChip.dataset.hot = state.frenzyTimer > 0 ? "true" : "false";
  ui.waveChip.dataset.hot = state.frenzyTimer > 0 ? "true" : "false";
  ui.scatterChip.dataset.hot = state.frenzyTimer > 0 ? "true" : "false";

  if (state.mode === "attract") {
    ui.comboSignal.textContent = "Ready";
    ui.dangerSignal.textContent = "Launch";
    ui.boostSignal.textContent = "Prime";
    ui.momentumText.textContent = "Press Start to roll out";
    setPillTone(ui.comboPill, "calm");
    setPillTone(ui.dangerPill, "calm");
    setPillTone(ui.boostPill, "calm");
    ui.statusBanner.textContent = "Stand by";
    return;
  }

  if (state.bannerTimer > 0) {
    ui.statusBanner.textContent = state.banner;
  } else if (state.mode === "countdown") {
    ui.statusBanner.textContent = "Ready to launch";
  } else if (state.boostTimer > 0) {
    ui.statusBanner.textContent = "Punch through traffic";
  } else {
    ui.statusBanner.textContent = stageMarkers[state.stageIndex].banner;
  }

  if (state.mode === "countdown") {
    ui.comboSignal.textContent = "Warmup";
    ui.dangerSignal.textContent = "Clear";
    ui.boostSignal.textContent = "Hold";
    ui.momentumText.textContent = "Wait for the countdown, then attack the line";
    setPillTone(ui.comboPill, "calm");
    setPillTone(ui.dangerPill, "calm");
    setPillTone(ui.boostPill, "calm");
    return;
  }

  if (state.frenzyTimer > 0) {
    ui.comboSignal.textContent = `Frenzy ${state.combo}`;
    setPillTone(ui.comboPill, "ready");
  } else if (state.combo >= 99) {
    ui.comboSignal.textContent = "MAX";
    setPillTone(ui.comboPill, "ready");
  } else if (state.combo >= 50) {
    ui.comboSignal.textContent = "FEVER";
    setPillTone(ui.comboPill, "ready");
  } else if (state.combo >= 20) {
    ui.comboSignal.textContent = "HOT";
    setPillTone(ui.comboPill, "ready");
  } else if (state.combo >= 5) {
    ui.comboSignal.textContent = `x${state.combo}`;
    setPillTone(ui.comboPill, "ready");
  } else if (state.combo > 0) {
    ui.comboSignal.textContent = `x${state.combo}`;
    setPillTone(ui.comboPill, "calm");
  } else {
    ui.comboSignal.textContent = "Ready";
    setPillTone(ui.comboPill, "calm");
  }

  const threats = state.enemies.filter((enemy) => enemy.y > 160 && enemy.y < 470).length + state.projectiles.length;
  if (state.warmupTime > 0) {
    ui.dangerSignal.textContent = "Warm";
    setPillTone(ui.dangerPill, "calm");
  } else if (threats >= 5 || state.distance > 86) {
    ui.dangerSignal.textContent = "High";
    setPillTone(ui.dangerPill, "warning");
  } else if (threats >= 2) {
    ui.dangerSignal.textContent = "Press";
    setPillTone(ui.dangerPill, "warning");
  } else {
    ui.dangerSignal.textContent = "Clear";
    setPillTone(ui.dangerPill, "calm");
  }

  if (state.boostTimer > 0) {
    ui.boostSignal.textContent = "Burst";
    setPillTone(ui.boostPill, "ready");
  } else if (state.waveCharges + state.bombCharges + state.scatterCharges >= 4) {
    ui.boostSignal.textContent = "Skill Up";
    setPillTone(ui.boostPill, "ready");
  } else if (state.momentum >= 60) {
    ui.boostSignal.textContent = "Boost";
    setPillTone(ui.boostPill, "ready");
  } else if (state.momentum >= 36) {
    ui.boostSignal.textContent = "Near";
    setPillTone(ui.boostPill, "warning");
  } else {
    ui.boostSignal.textContent = "Charge";
    setPillTone(ui.boostPill, "calm");
  }

  if (state.boostTimer > 0) {
    ui.momentumText.textContent = "Boost live: punch straight through";
  } else if (state.frenzyTimer > 0) {
    ui.momentumText.textContent = "Frenzy active: score is amplified";
  } else if (state.warmupTime > 0) {
    ui.momentumText.textContent = "Stay on line before you start swinging";
  } else if (state.distance >= 84) {
    ui.momentumText.textContent = "Final stretch: push for the lead";
  } else if (state.combo >= 3) {
    ui.momentumText.textContent = "Keep the combo stable and the score climbs";
  } else {
    ui.momentumText.textContent = "Hits, close passes, and dodges all build momentum";
  }
}


const { draw } = createRenderer({
  canvas,
  ctx,
  state,
  comboVisualProfile,
  helpers: renderHelpers,
  constants: renderConstants,
});

function finishRun() {
  state.mode = "finished";
  syncHud();
  openOverlay(
    "Run complete",
    `You crushed the final stretch. Final rank ${ui.rankLabel.textContent}, score ${formatScore(state.score)}, rescues ${state.rescueCount}.`,
    "Run again",
    restartRace,
  );
}

function updateRunning(dt) {
  state.time += dt;
  state.attackCooldown = Math.max(0, state.attackCooldown - dt);
  state.attackFlash = Math.max(0, state.attackFlash - dt);
  state.comboTimer = Math.max(0, state.comboTimer - dt);
  state.invulnerableTimer = Math.max(0, state.invulnerableTimer - dt);
  state.boostTimer = Math.max(0, state.boostTimer - dt);
  state.frenzyTimer = Math.max(0, state.frenzyTimer - dt);
  state.frenzyCooldown = Math.max(0, state.frenzyCooldown - dt);
  state.shield = Math.max(0, state.shield - dt * 0.26);
  state.stageFlash = Math.max(0, state.stageFlash - dt);
  state.bossIntroTimer = Math.max(0, state.bossIntroTimer - dt);
  state.bannerTimer = Math.max(0, state.bannerTimer - dt);
  state.shake = Math.max(0, state.shake - dt * 18);
  state.driftCharge = Math.max(0, state.driftCharge - dt * 7.2);
  state.impactFlash = Math.max(0, state.impactFlash - dt * 0.9);
  state.boostFlash = Math.max(0, state.boostFlash - dt * 1.35);
  state.finishLineFlash = Math.max(0, state.finishLineFlash - dt * 0.45);
  state.trafficPulseTimer = Math.max(0, state.trafficPulseTimer - dt);
  state.frenzyNovaTimer = Math.max(0, state.frenzyNovaTimer - dt);
  state.frenzyPulse += dt;

  for (const effect of state.skillEffects) {
    effect.timer -= dt;
  }
  state.skillEffects = state.skillEffects.filter((effect) => effect.timer > 0);

  if (state.comboTimer <= 0) {
    state.combo = 0;
  }
  if (state.frenzyTimer <= 0 && state.frenzyCharge > 0) {
    state.frenzyCharge = Math.max(0, state.frenzyCharge - dt * 12);
  }

  if (state.currentLane !== state.targetLane) {
    const laneMove = clamp(dt * 12.8, 0, 1);
    state.currentLane += (state.targetLane - state.currentLane) * laneMove;
  }

  if (state.warmupTime > 0) {
    state.warmupTime = Math.max(0, state.warmupTime - dt);
  }

  const roadSpeed = state.boostTimer > 0 ? 1360 : state.warmupTime > 0 ? 650 : 940;
  state.roadOffset += roadSpeed * dt;

  let pace = 0.36;
  if (state.distance >= 22) {
    pace = 0.44;
  }
  if (state.distance >= 54) {
    pace = 0.52;
  }
  if (state.distance >= 84) {
    pace = 0.6;
  }
  if (state.warmupTime > 0) {
    pace *= 0.78;
  }
  if (state.boostTimer > 0) {
    pace += 0.28;
  }
  state.distance = clamp(state.distance + pace * dt, 0, 100);

  state.momentum = clamp(state.momentum + 2.2 * dt, 0, 100);
  if (state.driftCharge > 0) {
    state.momentum = clamp(state.momentum + 4.8 * dt, 0, 100);
  }
  if (state.frenzyTimer > 0) {
    state.momentum = 100;
    state.score += 280 * dt;
    state.shield = Math.max(state.shield, 3.8);
    if (state.frenzyNovaTimer <= 0) {
        state.skillEffects.push({ kind: "frenzy", lane: playerLaneIndex(), timer: 0.24, ttl: 0.24, radius: 320 });
        if (Math.random() > 0.62) {
          addPopup(canvas.width / 2, 222 + Math.random() * 80, "DOMINATE", "#ff5c94", 0.38, { size: 42, rise: 72 });
        }
        state.frenzyNovaTimer = 0.16;
      }
  }
  if (state.warmupTime <= 0) {
    state.spawnTimer -= dt;
    if (state.spawnTimer <= 0) {
      const difficulty = currentDifficulty();
      let activeCount = activeEnemyCount();
      const slots = Math.max(0, difficulty.maxActiveEnemies - activeCount);
      let spawnCount = Math.min(1, slots);
      if (slots > spawnCount && Math.random() < (state.frenzyTimer > 0 ? Math.min(0.74, difficulty.bonusSpawnChance + 0.14) : difficulty.bonusSpawnChance)) {
        spawnCount += 1;
      }
      if (slots > spawnCount && Math.random() < (state.frenzyTimer > 0 ? Math.min(0.5, difficulty.surgeSpawnChance + 0.12) : difficulty.surgeSpawnChance)) {
        spawnCount += 1;
      }
      for (let spawnIndex = 0; spawnIndex < spawnCount; spawnIndex += 1) {
        if (spawnEnemy(difficulty, activeCount)) {
          activeCount += 1;
        }
      }
      state.spawnTimer = difficulty.spawnGap * (state.frenzyTimer > 0 ? 0.76 : 1);
    }
  }

  if (state.warmupTime <= 0 && state.trafficPulseTimer <= 0 && state.distance > 40) {
    const difficulty = currentDifficulty();
    let activeCount = activeEnemyCount();
    const burstCount = Math.min(
      difficulty.pulseBurstCount,
      Math.max(0, difficulty.maxActiveEnemies - activeCount),
    );
    let actualBursts = 0;
    for (let burst = 0; burst < burstCount; burst += 1) {
      if (spawnEnemy(difficulty, activeCount)) {
        activeCount += 1;
        actualBursts += 1;
      }
    }
    state.trafficPulseTimer = state.distance > 84 ? 1.7 : state.distance > 54 ? 2.2 : 3.1;
    if (actualBursts > 0) {
      addPopup(canvas.width / 2, 214, "RUSH", "#ff5c94", 0.7, { size: 58, rise: 78 });
    }
  }

  if (!state.finishRivalActive && state.distance >= 84) {
    spawnBoss();
  }

  updateEnemies(dt);
  updateProjectiles(dt);
  updatePickups(dt);
  updateParticles(dt);
  updatePopups(dt);
  updateStageProgress();
  updateRank();

  if (state.distance >= 100) {
    state.score += 1800 + state.rank * 240 + state.rescueCount * 80;
    finishRun();
  }
}

function updateCountdown(dt) {
  state.roadOffset += 520 * dt;
  state.countdownTime = Math.max(0, state.countdownTime - dt);
  const ticks = Math.ceil(state.countdownTime);
  ui.countdownLabel.textContent = ticks > 0 ? ticks.toString() : "GO";
  if (state.countdownTime <= 0) {
    state.mode = "running";
    ui.countdownLabel.classList.add("hidden");
    setBanner("Hold the line", 1.2);
  }
}

function updateAttract(dt) {
  state.roadOffset += 180 * dt;
  state.stageFlash = Math.max(0, state.stageFlash - dt);
}

function updateGame(timestamp) {
  if (state.lastTimestamp == null) {
    state.lastTimestamp = timestamp;
  }

  const dt = Math.min(0.05, (timestamp - state.lastTimestamp) / 1000 || 0.016);
  state.lastTimestamp = timestamp;

  if (state.mode === "countdown") {
    updateCountdown(dt);
  } else if (state.mode === "running") {
    updateRunning(dt);
  } else {
    updateAttract(dt);
  }

  syncHud();
  draw();
  requestAnimationFrame(updateGame);
}

function handleKeyDown(event) {
  const key = event.key.toLowerCase();

  if (!ui.overlay.classList.contains("hidden")) {
    if (event.code === "Enter" || event.code === "Space") {
      event.preventDefault();
      ui.overlayButton.click();
    }
    return;
  }

  if (key === "r") {
    restartRace();
    return;
  }

  if (key === "arrowleft" || key === "a") {
    shiftLane(-1);
  }

  if (key === "arrowright" || key === "d") {
    shiftLane(1);
  }

  if (event.code === "Space") {
    event.preventDefault();
    tryAttack();
  }

  if (key === "q") {
    useBomb();
  }

  if (key === "e") {
    useWave();
  }

  if (key === "f") {
    useScatter();
  }

  if (event.code === "ShiftLeft" || event.code === "ShiftRight") {
    event.preventDefault();
    useBoost();
  }
}

ui.startButton.addEventListener("click", () => {
  if (state.mode === "running" || state.mode === "countdown") {
    return;
  }
  restartRace();
});
ui.restartButton.addEventListener("click", () => restartRace());
ui.fullscreenButton.addEventListener("click", () => requestGameFullscreen());
window.addEventListener("keydown", handleKeyDown);

openStartScreen();
requestAnimationFrame(updateGame);
