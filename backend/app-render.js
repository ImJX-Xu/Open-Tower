export function createRenderer({
  canvas,
  ctx,
  state,
  comboVisualProfile,
  helpers,
  constants,
}) {
const {
  clamp,
  worldXForLane,
  roadEdgeFrame,
  laneDividerFrame,
  shiftFrame,
  fillEdgeStrip,
  fillCenteredStrip,
  tracePixelPanel,
  drawPixelPanel,
} = helpers;
const {
  ROAD_GEOMETRY,
  LANE_COUNT,
  PLAYER_Y,
  MAX_COMBO,
  MAX_COMBO_VISUAL,
} = constants;

const PIXEL_FONT = {
  " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
  "+": ["00000", "00100", "00100", "11111", "00100", "00100", "00000"],
  "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
  ".": ["00000", "00000", "00000", "00000", "00000", "00110", "00110"],
  "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
  "/": ["00001", "00010", "00100", "01000", "10000", "00000", "00000"],
  "#": ["01010", "11111", "01010", "01010", "11111", "01010", "00000"],
  "?": ["01110", "10001", "00001", "00010", "00100", "00000", "00100"],
  A: ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
  B: ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
  C: ["01111", "10000", "10000", "10000", "10000", "10000", "01111"],
  D: ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
  E: ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
  F: ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
  G: ["01111", "10000", "10000", "10111", "10001", "10001", "01110"],
  H: ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
  I: ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
  J: ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
  K: ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
  L: ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
  M: ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
  N: ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
  O: ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
  P: ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
  Q: ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
  R: ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
  S: ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
  T: ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
  U: ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
  V: ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
  W: ["10001", "10001", "10001", "10101", "10101", "10101", "01010"],
  X: ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
  Y: ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
  Z: ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
  "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
  "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
  "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
  "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
  "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
  "5": ["11111", "10000", "10000", "11110", "00001", "00001", "11110"],
  "6": ["01110", "10000", "10000", "11110", "10001", "10001", "01110"],
  "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
  "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
  "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
};

function pixelGlyph(char) {
  return PIXEL_FONT[char] ?? PIXEL_FONT[char.toUpperCase()] ?? PIXEL_FONT["?"];
}

function measurePixelText(text, pixelSize, spacing = 1) {
  const glyphs = [...text.toUpperCase()];
  const width = glyphs.reduce((sum, glyph, index) => {
    const pattern = pixelGlyph(glyph);
    return sum + pattern[0].length * pixelSize + (index < glyphs.length - 1 ? spacing : 0);
  }, 0);
  return {
    width,
    height: 7 * pixelSize,
  };
}

function drawPixelText(text, x, y, pixelSize, options = {}) {
  const {
    align = "left",
    color = "#ffffff",
    outlineColor = null,
    outlineOffset = 1,
    spacing = 1,
    shadowColor = null,
    shadowBlur = 0,
  } = options;
  const content = text.toUpperCase();
  const metrics = measurePixelText(content, pixelSize, spacing);
  let cursorX = x;
  if (align === "right") {
    cursorX -= metrics.width;
  } else if (align === "center") {
    cursorX -= metrics.width / 2;
  }

  const drawGlyph = (fill, offsetX = 0, offsetY = 0) => {
    let glyphX = cursorX;
    for (const char of content) {
      const pattern = pixelGlyph(char);
      for (let row = 0; row < pattern.length; row += 1) {
        for (let col = 0; col < pattern[row].length; col += 1) {
          if (pattern[row][col] !== "1") {
            continue;
          }
          ctx.fillStyle = fill;
          ctx.fillRect(
            glyphX + col * pixelSize + offsetX,
            y + row * pixelSize + offsetY,
            pixelSize,
            pixelSize,
          );
        }
      }
      glyphX += pattern[0].length * pixelSize + spacing;
    }
  };

  ctx.save();
  if (shadowColor && shadowBlur > 0) {
    ctx.shadowColor = shadowColor;
    ctx.shadowBlur = shadowBlur;
  }
  if (outlineColor) {
    const offsets = [
      [-outlineOffset, 0],
      [outlineOffset, 0],
      [0, -outlineOffset],
      [0, outlineOffset],
      [-outlineOffset, -outlineOffset],
      [-outlineOffset, outlineOffset],
      [outlineOffset, -outlineOffset],
      [outlineOffset, outlineOffset],
    ];
    for (const [offsetX, offsetY] of offsets) {
      drawGlyph(outlineColor, offsetX, offsetY);
    }
  }
  drawGlyph(color);
  ctx.restore();

  return metrics;
}

function measureImpactText(text, fontSize) {
  ctx.save();
  ctx.font = `900 ${fontSize}px 'Arial Black', 'Microsoft YaHei UI'`;
  const metrics = ctx.measureText(text);
  ctx.restore();
  return {
    width: metrics.width,
    height: fontSize,
  };
}

function drawImpactText(text, x, y, fontSize, options = {}) {
  const {
    align = "center",
    baseline = "middle",
    color = "#ffffff",
    outlineColor = "rgba(4, 7, 14, 0.96)",
    outlineWidth = Math.max(4, Math.round(fontSize * 0.13)),
    shadowColor = "rgba(0, 0, 0, 0.55)",
    shadowBlur = Math.max(8, Math.round(fontSize * 0.28)),
  } = options;
  ctx.save();
  ctx.textAlign = align;
  ctx.textBaseline = baseline;
  ctx.lineJoin = "round";
  ctx.fillStyle = color;
  ctx.strokeStyle = outlineColor;
  ctx.lineWidth = outlineWidth;
  ctx.shadowColor = shadowColor;
  ctx.shadowBlur = shadowBlur;
  ctx.font = `900 ${fontSize}px 'Arial Black', 'Microsoft YaHei UI'`;
  ctx.strokeText(text, x, y);
  ctx.fillText(text, x, y);
  ctx.restore();
}


function drawRoad() {
  ctx.save();
  ctx.fillStyle = "#07101f";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const {
    horizonY,
    roadMouthY,
    roadMouthLeft,
    roadMouthRight,
    roadTopY,
    roadBottomLeft,
    roadBottomRight,
    roadTopLeft,
    roadTopRight,
  } = ROAD_GEOMETRY;

  const sky = ctx.createLinearGradient(0, 0, 0, horizonY + 40);
  sky.addColorStop(0, "#31124b");
  sky.addColorStop(0.5, "#1b2458");
  sky.addColorStop(1, "#081020");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, canvas.width, horizonY + 46);

  ctx.fillStyle = "#0b1330";
  ctx.fillRect(0, horizonY - 10, canvas.width, 20);

  const farSkyline = [];
  for (let x = -12, index = 0; x < canvas.width + 20; index += 1) {
    const width = 16 + (index % 4) * 6;
    const height = 18 + (index % 5) * 7 + ((index + 1) % 3) * 4;
    farSkyline.push({
      x,
      w: width,
      h: height,
      c: index % 2 === 0 ? "#10162e" : "#131a35",
    });
    x += width - 3;
  }

  for (const tower of farSkyline) {
    const topY = horizonY - tower.h - 4;
    ctx.fillStyle = tower.c;
    ctx.fillRect(tower.x, topY, tower.w, tower.h + 4);
    if (tower.w >= 22) {
      ctx.fillStyle = "rgba(87, 221, 255, 0.28)";
      ctx.fillRect(tower.x + 4, topY + 8, 3, 3);
      ctx.fillRect(tower.x + tower.w - 8, topY + 14, 3, 3);
    }
  }

  const skyline = [
    { x: 18, w: 34, h: 26, c: "#161d41" },
    { x: 58, w: 26, h: 38, c: "#12193a" },
    { x: 90, w: 24, h: 30, c: "#1a2147" },
    { x: 118, w: 32, h: 44, c: "#12193a" },
    { x: 156, w: 24, h: 52, c: "#101735" },
    { x: 186, w: 36, h: 36, c: "#161d41" },
    { x: 228, w: 26, h: 58, c: "#12193a" },
    { x: 258, w: 22, h: 30, c: "#1a2147" },
    { x: 286, w: 30, h: 62, c: "#111836" },
    { x: 322, w: 22, h: 34, c: "#171f42" },
    { x: 360, w: 30, h: 32, c: "#1a2147" },
    { x: 396, w: 24, h: 44, c: "#12193a" },
    { x: 438, w: 32, h: 28, c: "#171f42" },
    { x: 770, w: 28, h: 30, c: "#171f42" },
    { x: 804, w: 26, h: 42, c: "#12193a" },
    { x: 838, w: 36, h: 30, c: "#1a2147" },
    { x: 882, w: 24, h: 50, c: "#12193a" },
    { x: 914, w: 28, h: 34, c: "#171f42" },
    { x: 948, w: 24, h: 30, c: "#1a2147" },
    { x: 978, w: 38, h: 56, c: "#111836" },
    { x: 1022, w: 26, h: 38, c: "#171f42" },
    { x: 1054, w: 34, h: 48, c: "#12193a" },
    { x: 1094, w: 24, h: 34, c: "#171f42" },
    { x: 1124, w: 30, h: 42, c: "#101735" },
    { x: 1160, w: 24, h: 28, c: "#171f42" },
    { x: 1188, w: 34, h: 32, c: "#101735" },
  ];

  for (const tower of skyline) {
    const topY = horizonY - tower.h;
    ctx.fillStyle = tower.c;
    ctx.fillRect(tower.x, topY, tower.w, tower.h);
    for (let row = 0; row < Math.max(2, Math.floor(tower.h / 22)); row += 1) {
      const wy = topY + 10 + row * 12;
      ctx.fillStyle = ((tower.x + row) % 3 === 0) ? "#57ddff" : "#ff5c94";
      ctx.fillRect(tower.x + 6, wy, 4, 4);
      ctx.fillRect(tower.x + tower.w - 12, wy + 4, 4, 4);
    }
  }

  ctx.fillStyle = "#0f1733";
  ctx.beginPath();
  ctx.moveTo(0, horizonY + 8);
  ctx.lineTo(roadMouthLeft - 34, roadMouthY);
  ctx.lineTo(roadTopLeft - 34, roadTopY - 8);
  ctx.lineTo(roadBottomLeft, canvas.height);
  ctx.lineTo(0, canvas.height);
  ctx.closePath();
  ctx.fill();

  ctx.beginPath();
  ctx.moveTo(canvas.width, horizonY + 8);
  ctx.lineTo(roadMouthRight + 34, roadMouthY);
  ctx.lineTo(roadTopRight + 34, roadTopY - 8);
  ctx.lineTo(roadBottomRight, canvas.height);
  ctx.lineTo(canvas.width, canvas.height);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = "#131725";
  ctx.beginPath();
  ctx.moveTo(roadMouthLeft, roadMouthY);
  ctx.lineTo(roadMouthRight, roadMouthY);
  ctx.lineTo(roadTopRight, roadTopY);
  ctx.lineTo(roadTopLeft, roadTopY);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = "#171a28";
  ctx.beginPath();
  ctx.moveTo(roadTopLeft, roadTopY);
  ctx.lineTo(roadTopRight, roadTopY);
  ctx.lineTo(roadBottomRight, canvas.height);
  ctx.lineTo(roadBottomLeft, canvas.height);
  ctx.closePath();
  ctx.fill();

  const topLaneWidth = (roadTopRight - roadTopLeft) / LANE_COUNT;
  const bottomLaneWidth = (roadBottomRight - roadBottomLeft) / LANE_COUNT;
  for (let lane = 0; lane < LANE_COUNT; lane += 1) {
    ctx.fillStyle = lane === 1 || lane === 2 ? "rgba(255, 255, 255, 0.018)" : "rgba(0, 0, 0, 0.08)";
    ctx.beginPath();
    ctx.moveTo(roadTopLeft + topLaneWidth * lane, roadTopY);
    ctx.lineTo(roadTopLeft + topLaneWidth * (lane + 1), roadTopY);
    ctx.lineTo(roadBottomLeft + bottomLaneWidth * (lane + 1), canvas.height);
    ctx.lineTo(roadBottomLeft + bottomLaneWidth * lane, canvas.height);
    ctx.closePath();
    ctx.fill();
  }

  for (let stripe = 0; stripe < 16; stripe += 1) {
    const y = ((stripe * 84 + state.roadOffset) % 980) - 220;
    if (y < roadTopY + 4 || y > canvas.height + 40) {
      continue;
    }
    const perspective = clamp((y - roadTopY) / (canvas.height - roadTopY), 0, 1);
    const dashLength = 16 + perspective * 24;
    const whiteWidth = 4 + perspective * 2.4;
    const yellowWidth = 4.5 + perspective * 2.8;
    const centerGap = 5.5 + perspective * 1.2;
    const leftDivider = laneDividerFrame(1, y, dashLength);
    const centerDivider = laneDividerFrame(2, y - 2, dashLength + 4);
    const rightDivider = laneDividerFrame(3, y, dashLength);

    fillCenteredStrip(leftDivider, whiteWidth, "#fffdf5", 1);
    fillCenteredStrip(rightDivider, whiteWidth, "#fffdf5", 1);
    fillCenteredStrip(shiftFrame(centerDivider, -centerGap), yellowWidth, "#ffe4a1", 1);
    fillCenteredStrip(shiftFrame(centerDivider, centerGap), yellowWidth, "#ffe4a1", 1);
  }

  const railColor = state.boostTimer > 0 ? "#ffca57" : "#ff5c94";
  for (const side of ["left", "right"]) {
    const railFrame = roadEdgeFrame(side, roadTopY, canvas.height - roadTopY, 6);
    fillEdgeStrip(railFrame, 8, railColor, 1);
  }

  for (let marker = 0; marker < 18; marker += 1) {
    const y = ((marker * 64 + state.roadOffset * 1.18) % 980) - 180;
    if (y < roadTopY - 30 || y > canvas.height + 30) {
      continue;
    }
    const perspective = clamp((y - roadTopY) / (canvas.height - roadTopY), 0, 1);
    const markerLength = 18 + perspective * 34;
    const markerOffset = 17 + perspective * 7;
    const glowWidth = 8 + perspective * 6;
    const coreWidth = 3 + perspective * 2.5;
    const pulse = 0.28 + (Math.sin(state.time * 8 + marker * 0.7) * 0.5 + 0.5) * 0.22;
    for (const side of ["left", "right"]) {
      const glowFrame = roadEdgeFrame(side, y, markerLength, markerOffset);
      const coreFrame = roadEdgeFrame(side, y + 2, markerLength * 0.78, markerOffset + 1.4);
      fillEdgeStrip(glowFrame, glowWidth, "#57ddff", pulse);
      fillEdgeStrip(coreFrame, coreWidth, "#d8fbff", Math.min(0.92, pulse + 0.22));
    }
  }

  if (state.distance > 86) {
    ctx.fillStyle = "rgba(255, 202, 87, 0.1)";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }

  if (state.boostTimer > 0) {
    ctx.fillStyle = "rgba(255, 202, 87, 0.08)";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }

  if (state.finishLineFlash > 0) {
    ctx.fillStyle = `rgba(255, 202, 87, ${0.08 + state.finishLineFlash * 0.08})`;
    for (let band = 0; band < 8; band += 1) {
      const y = 160 + band * 42;
      ctx.fillRect(266, y, 748, 12);
    }
  }
  ctx.restore();
}

function drawForegroundCityMask() {
  const {
    horizonY,
    roadMouthY,
    roadTopY,
    roadMouthLeft,
    roadMouthRight,
    roadTopLeft,
    roadTopRight,
  } = ROAD_GEOMETRY;

  ctx.save();
  ctx.fillStyle = "#0c122b";
  const leftAnchor = roadTopLeft - 28;
  const rightAnchor = roadTopRight + 28;
  const leftSpan = leftAnchor;
  const rightSpan = canvas.width - rightAnchor;

  ctx.beginPath();
  ctx.moveTo(0, horizonY - 8);
  ctx.lineTo(leftSpan * 0.24, horizonY - 8);
  ctx.lineTo(leftSpan * 0.24, 96);
  ctx.lineTo(leftSpan * 0.38, 96);
  ctx.lineTo(leftSpan * 0.38, 84);
  ctx.lineTo(leftSpan * 0.54, 84);
  ctx.lineTo(leftSpan * 0.54, 102);
  ctx.lineTo(leftSpan * 0.72, 102);
  ctx.lineTo(leftSpan * 0.72, 82);
  ctx.lineTo(leftSpan * 0.9, 82);
  ctx.lineTo(leftAnchor, roadTopY + 4);
  ctx.lineTo(0, roadTopY + 4);
  ctx.closePath();
  ctx.fill();

  ctx.beginPath();
  ctx.moveTo(canvas.width, horizonY - 8);
  ctx.lineTo(canvas.width - rightSpan * 0.24, horizonY - 8);
  ctx.lineTo(canvas.width - rightSpan * 0.24, 96);
  ctx.lineTo(canvas.width - rightSpan * 0.38, 96);
  ctx.lineTo(canvas.width - rightSpan * 0.38, 84);
  ctx.lineTo(canvas.width - rightSpan * 0.54, 84);
  ctx.lineTo(canvas.width - rightSpan * 0.54, 102);
  ctx.lineTo(canvas.width - rightSpan * 0.72, 102);
  ctx.lineTo(canvas.width - rightSpan * 0.72, 82);
  ctx.lineTo(canvas.width - rightSpan * 0.9, 82);
  ctx.lineTo(rightAnchor, roadTopY + 4);
  ctx.lineTo(canvas.width, roadTopY + 4);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = "#101735";
  ctx.fillRect(0, roadTopY - 2, roadTopLeft - 10, 10);
  ctx.fillRect(roadTopRight + 10, roadTopY - 2, canvas.width - roadTopRight - 10, 10);
  ctx.fillRect(roadMouthLeft - 26, roadMouthY - 10, roadMouthRight - roadMouthLeft + 52, 20);

  ctx.strokeStyle = "rgba(255, 202, 87, 0.18)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, roadTopY + 8);
  ctx.lineTo(roadTopLeft - 18, roadTopY + 8);
  ctx.moveTo(roadTopRight + 18, roadTopY + 8);
  ctx.lineTo(canvas.width, roadTopY + 8);
  ctx.stroke();
  ctx.restore();
}

function drawCar(x, y, color, depth, facingPlayer) {
  const width = facingPlayer ? 50 : 42;
  const height = facingPlayer ? 78 : 62;
  ctx.save();
  ctx.translate(x, y);
  ctx.fillStyle = "#05070d";
  ctx.fillRect(-width / 2, -height / 2, width, height);
  ctx.fillStyle = color;
  ctx.fillRect(-width / 2 + 4, -height / 2 + 4, width - 8, height - 8);
  ctx.fillStyle = "#f9f7ff";
  ctx.fillRect(-width / 2 + 9, -height / 2 + 9, width - 18, 8);
  ctx.fillStyle = "#11131d";
  ctx.fillRect(-width / 2 + 10, height / 2 - 16, width - 20, 10);
  ctx.fillStyle = "#ffd36f";
  ctx.fillRect(-width / 2 + 4, -height / 2 + 15, 6, 10);
  ctx.fillRect(width / 2 - 10, -height / 2 + 15, 6, 10);
  ctx.fillStyle = "#05070d";
  ctx.fillRect(-width / 2 - 3, -height / 2 + 10, 7, 18);
  ctx.fillRect(width / 2 - 4, -height / 2 + 10, 7, 18);
  ctx.fillRect(-width / 2 - 3, height / 2 - 28, 7, 18);
  ctx.fillRect(width / 2 - 4, height / 2 - 28, 7, 18);
  ctx.restore();
}

function drawPickups() {
  for (const pickup of state.pickups) {
    const x = worldXForLane(pickup.lane, pickup.y);
    const size = 20;
    const glow = 0.5 + Math.sin(pickup.pulse) * 0.2;
    const color = pickup.kind === "shield" ? "#6fffb4" : "#44e38e";
    ctx.save();
    ctx.globalAlpha = 0.36 * glow;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, pickup.y, size + 8, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, pickup.y, size * 0.7, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#0b1d16";
    if (pickup.kind === "shield") {
      ctx.fillRect(x - 4, pickup.y - 9, 8, 18);
      ctx.fillRect(x - 9, pickup.y - 4, 18, 8);
    } else if (pickup.kind === "bomb") {
      ctx.beginPath();
      ctx.arc(x, pickup.y + 1, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillRect(x + 4, pickup.y - 10, 5, 4);
      ctx.fillStyle = "#fff2b8";
      ctx.fillRect(x + 10, pickup.y - 12, 3, 3);
    } else if (pickup.kind === "wave") {
      ctx.fillRect(x - 11, pickup.y - 2, 22, 4);
      ctx.fillRect(x - 8, pickup.y - 8, 16, 4);
      ctx.fillRect(x - 5, pickup.y - 14, 10, 4);
      ctx.fillRect(x - 2, pickup.y - 20, 4, 4);
    } else {
      ctx.fillRect(x - 2, pickup.y - 11, 4, 22);
      ctx.fillRect(x - 14, pickup.y - 4, 28, 4);
      ctx.fillRect(x - 11, pickup.y - 12, 5, 5);
      ctx.fillRect(x + 6, pickup.y + 7, 5, 5);
    }
    ctx.restore();
  }
}

function drawEnemies() {
  const drawables = [...state.enemies].sort((a, b) => a.y - b.y);
  for (const enemy of drawables) {
    const depth = clamp(enemy.y / canvas.height, 0.18, 1);
    const x = worldXForLane(enemy.lane, enemy.y) + Math.sin(enemy.sway) * (3 + depth * 5);
    if (enemy.type === "rammer" && enemy.chargeTimer > 0) {
      ctx.save();
      ctx.globalAlpha = 0.18 + enemy.chargeTimer * 0.14;
      ctx.fillStyle = "#ff784e";
      for (let trail = 1; trail <= 3; trail += 1) {
        drawCar(x, enemy.y - trail * 26, "#ff784e", depth * 0.92, false);
      }
      ctx.restore();
    }
    drawCar(x, enemy.y, enemy.color, depth, false);

    if (enemy.spawnInvuln > 0) {
      ctx.save();
      ctx.globalAlpha = 0.18 + (enemy.spawnInvuln / 0.5) * 0.34;
      ctx.strokeStyle = "#8df5ff";
      ctx.lineWidth = 3;
      ctx.strokeRect(x - 28, enemy.y - 40, 56, 80);
      ctx.restore();
    }

    if (enemy.attackTelegraph > 0) {
      ctx.save();
      ctx.strokeStyle = enemy.type === "boss" ? "#ffca57" : "#ff6471";
      ctx.lineWidth = 4;
      ctx.setLineDash([6, 6]);
      ctx.strokeRect(x - 34, enemy.y - 42, 68, 84);
      ctx.restore();
    }

    if (enemy.type === "boss") {
      drawPixelText("RIVAL", x, enemy.y - 70, 3, {
        align: "center",
        color: "#ffca57",
        outlineColor: "#04070e",
        outlineOffset: 1,
        spacing: 1,
        shadowColor: "rgba(255, 202, 87, 0.2)",
        shadowBlur: 8,
      });
    } else if (enemy.type === "spinner") {
      ctx.save();
      ctx.translate(x, enemy.y);
      ctx.rotate(enemy.sway * 2.4);
      ctx.strokeStyle = "#9d72ff";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.moveTo(-18, 0);
      ctx.lineTo(18, 0);
      ctx.moveTo(0, -18);
      ctx.lineTo(0, 18);
      ctx.stroke();
      ctx.restore();
    } else if (enemy.type === "miner") {
      ctx.fillStyle = "#7dff99";
      ctx.fillRect(x - 8, enemy.y - 28, 16, 8);
    } else if (enemy.type === "rammer") {
      ctx.fillStyle = "#fff2b8";
      ctx.fillRect(x - 13, enemy.y - 8, 26, 6);
      ctx.fillRect(x - 6, enemy.y - 22, 12, 7);
    } else if (enemy.type === "gunner") {
      ctx.strokeStyle = "#73f6d2";
      ctx.lineWidth = 3;
      ctx.strokeRect(x - 16, enemy.y - 20, 32, 12);
      ctx.fillStyle = "#73f6d2";
      ctx.fillRect(x - 5, enemy.y - 28, 10, 8);
    }
  }
}

function drawProjectiles() {
  for (const projectile of state.projectiles) {
    const x = worldXForLane(projectile.lane, projectile.y);
    if (projectile.type === "mine") {
      ctx.fillStyle = "#ff5662";
      ctx.beginPath();
      ctx.arc(x, projectile.y, 12, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffd0d2";
      ctx.lineWidth = 3;
      ctx.strokeRect(x - 10, projectile.y - 10, 20, 20);
    } else if (projectile.type === "pulse") {
      ctx.save();
      ctx.strokeStyle = "#ff6b72";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(x, projectile.y, projectile.radius ?? 16, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "rgba(255, 107, 114, 0.28)";
      ctx.beginPath();
      ctx.arc(x, projectile.y, (projectile.radius ?? 16) - 6, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    } else {
      ctx.fillStyle = projectile.color;
      ctx.fillRect(x - 4, projectile.y - 12, 8, 24);
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(x - 2, projectile.y - 18, 4, 8);
    }
  }
}

function drawSkillEffects() {
  for (const effect of state.skillEffects) {
    const alpha = clamp(effect.timer / effect.ttl, 0, 1);
    ctx.save();
    ctx.globalAlpha = alpha;
    if (effect.kind === "bomb") {
      const x = worldXForLane(effect.lane, 430);
      const radiusBoost = effect.powered ? 70 : 0;
      ctx.strokeStyle = "#ff9a3c";
      ctx.lineWidth = effect.powered ? 14 : 10;
      ctx.beginPath();
      ctx.arc(x, 430, 60 + radiusBoost + (1 - alpha) * 180, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeStyle = "#ffca57";
      ctx.lineWidth = 6;
      ctx.beginPath();
      ctx.arc(x, 430, 34 + radiusBoost * 0.5 + (1 - alpha) * 110, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = `rgba(255, 154, 60, ${0.12 + alpha * 0.12})`;
      ctx.fillRect(x - (22 + radiusBoost * 0.2), 430 - 180, 44 + radiusBoost * 0.4, 360);
      ctx.fillRect(x - 180, 430 - (16 + radiusBoost * 0.1), 360, 32 + radiusBoost * 0.2);
    } else if (effect.kind === "wave") {
      const x = worldXForLane(effect.lane, 460);
      const width = effect.powered ? 180 : 108;
      ctx.fillStyle = `rgba(87, 221, 255, ${0.18 + alpha * 0.22})`;
      ctx.fillRect(x - width / 2, 80, width, 560);
      ctx.fillStyle = "#57ddff";
      ctx.fillRect(x - 12, 80, 24, 560);
      ctx.strokeStyle = "#d8fbff";
      ctx.lineWidth = 4;
      for (let ring = 0; ring < (effect.powered ? 4 : 2); ring += 1) {
        ctx.beginPath();
        ctx.arc(x, 180 + ring * 120, 28 + (1 - alpha) * 44 + ring * 4, 0, Math.PI * 2);
        ctx.stroke();
      }
    } else if (effect.kind === "scatter") {
      ctx.strokeStyle = "#ffca57";
      ctx.lineWidth = effect.powered ? 8 : 6;
      for (let lane = 0; lane < LANE_COUNT; lane += 1) {
        const startX = worldXForLane(effect.lane, PLAYER_Y);
        const endX = worldXForLane(lane, 120);
        ctx.beginPath();
        ctx.moveTo(startX, PLAYER_Y);
        ctx.lineTo(endX, 120);
        ctx.stroke();
        ctx.fillStyle = "#fff1a4";
        ctx.fillRect(endX - 6, 110, 12, 12);
        if (effect.powered) {
          ctx.fillRect(endX - 20, 118, 40, 4);
          ctx.fillRect(endX - 4, 102, 8, 36);
        }
      }
    } else if (effect.kind === "frenzy") {
      const x = worldXForLane(effect.lane, PLAYER_Y - 48);
      const radius = (effect.radius ?? 180) * (1 - alpha * 0.2);
      ctx.strokeStyle = "#ff5c94";
      ctx.lineWidth = 10;
      ctx.beginPath();
      ctx.arc(x, PLAYER_Y - 48, radius, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeStyle = "#ffca57";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(x, PLAYER_Y - 48, radius * 0.72, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = `rgba(255, 92, 148, ${0.06 + alpha * 0.12})`;
      ctx.beginPath();
      ctx.arc(x, PLAYER_Y - 48, radius * 0.42, 0, Math.PI * 2);
      ctx.fill();
      for (let spike = 0; spike < 8; spike += 1) {
        const angle = (Math.PI * 2 * spike) / 8 + state.frenzyPulse * 0.8;
        const inner = radius * 0.78;
        const outer = radius * 1.06;
        ctx.beginPath();
        ctx.moveTo(x + Math.cos(angle) * inner, PLAYER_Y - 48 + Math.sin(angle) * inner);
        ctx.lineTo(x + Math.cos(angle) * outer, PLAYER_Y - 48 + Math.sin(angle) * outer);
        ctx.stroke();
      }
    } else if (effect.kind === "hit") {
      const x = worldXForLane(effect.lane, effect.y);
      const reach = 24 + (effect.power ?? 1) * 20;
      ctx.strokeStyle = effect.color ?? "#57ddff";
      ctx.lineWidth = 6;
      for (let burst = 0; burst < 4; burst += 1) {
        const angle = Math.PI / 4 + burst * (Math.PI / 2);
        ctx.beginPath();
        ctx.moveTo(x, effect.y);
        ctx.lineTo(x + Math.cos(angle) * reach, effect.y + Math.sin(angle) * reach);
        ctx.stroke();
      }
      ctx.fillStyle = "#fff4d9";
      ctx.fillRect(x - 6, effect.y - 6, 12, 12);
    }
    ctx.restore();
  }
}

function drawPlayer() {
  const x = worldXForLane(state.currentLane, PLAYER_Y);
  const y = PLAYER_Y;

  if (state.driftCharge > 0.5) {
    ctx.save();
    ctx.globalAlpha = 0.34;
    ctx.fillStyle = "#57ddff";
    ctx.beginPath();
    ctx.arc(x - 34, y + 16, 20 + state.driftCharge, 0, Math.PI * 2);
    ctx.arc(x + 34, y + 16, 20 + state.driftCharge, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  if (state.frenzyTimer > 0) {
    ctx.save();
    ctx.globalAlpha = 0.3 + Math.abs(Math.sin(state.frenzyPulse * 8)) * 0.14;
    ctx.fillStyle = "#ff5c94";
    ctx.beginPath();
    ctx.arc(x, y, 82, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#ffca57";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.arc(x, y, 92, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  if (state.invulnerableTimer <= 0 || Math.floor(state.invulnerableTimer * 10) % 2 === 0) {
    drawCar(x, y, state.frenzyTimer > 0 ? "#ff5c94" : state.boostTimer > 0 ? "#ffca57" : "#57ddff", 1, true);
  }

  if (state.shield > 0.05) {
    ctx.save();
    ctx.strokeStyle = "rgba(87, 221, 255, 0.78)";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.arc(x, y, 58, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  if (state.attackFlash > 0) {
    ctx.save();
    ctx.strokeStyle = "#ffca57";
    ctx.lineWidth = 10;
    ctx.beginPath();
    ctx.moveTo(x + 34, y - 20);
    ctx.lineTo(x + 112, y - 46);
    ctx.stroke();
    ctx.restore();
  }
}

function drawParticles() {
  for (const particle of state.particles) {
    ctx.save();
    const alpha = clamp(particle.life / particle.ttl, 0, 1);
    const size = particle.size;
    ctx.globalAlpha = alpha;
    ctx.translate(particle.x, particle.y);
    ctx.rotate(particle.rotation ?? 0);
    if (particle.glow > 0) {
      ctx.shadowColor = particle.glowColor ?? particle.color;
      ctx.shadowBlur = particle.glow;
    }
    if (particle.shape === "coin") {
      ctx.fillStyle = particle.color;
      ctx.fillRect(-size * 0.55, -size * 0.78, size * 1.1, size * 1.56);
      ctx.fillStyle = particle.color2 ?? "#fff4d9";
      ctx.fillRect(-size * 0.16, -size * 0.72, size * 0.32, size * 1.44);
      ctx.fillStyle = "rgba(4, 7, 14, 0.24)";
      ctx.fillRect(-size * 0.55, -size * 0.78, size * 1.1, size * 0.14);
    } else if (particle.shape === "star") {
      ctx.fillStyle = particle.color;
      ctx.fillRect(-size * 0.25, -size * 1.1, size * 0.5, size * 2.2);
      ctx.fillRect(-size * 1.1, -size * 0.25, size * 2.2, size * 0.5);
      ctx.fillStyle = particle.color2 ?? "#fff4d9";
      ctx.fillRect(-size * 0.6, -size * 0.6, size * 1.2, size * 1.2);
    } else if (particle.shape === "spark") {
      ctx.fillStyle = particle.color;
      ctx.fillRect(-size * 0.95, -size * 0.18, size * 1.9, size * 0.36);
      ctx.fillRect(-size * 0.18, -size * 0.95, size * 0.36, size * 1.9);
      ctx.fillStyle = particle.color2 ?? "#fff4d9";
      ctx.fillRect(-size * 0.3, -size * 0.3, size * 0.6, size * 0.6);
    } else {
      ctx.fillStyle = particle.color;
      ctx.fillRect(-size / 2, -size / 2, size, size);
    }
    ctx.restore();
  }
}

function drawPopups() {
  ctx.save();
  for (const popup of state.popups) {
    const alpha = clamp(popup.life / popup.ttl, 0, 1);
    const progress = 1 - alpha;
    const fontSize = Math.round((popup.size ?? 46) * (1 + (popup.pulse ?? 0.18) * progress));
    ctx.globalAlpha = alpha;
    drawImpactText(popup.text, popup.x, popup.y, fontSize, {
      align: popup.align ?? "center",
      baseline: "middle",
      color: popup.color,
      outlineColor: "rgba(4, 7, 14, 0.96)",
      outlineWidth: popup.outline ?? Math.max(4, Math.round(fontSize * 0.13)),
      shadowColor: popup.shadowColor ?? "rgba(0, 0, 0, 0.55)",
      shadowBlur: Math.max(8, Math.round(fontSize * 0.28)),
    });
  }
  ctx.restore();
}

function drawComboHud() {
  if ((state.mode !== "running" && state.mode !== "finished") || (state.combo <= 0 && state.frenzyTimer <= 0)) {
    return;
  }

  const profile = comboVisualProfile();
  const comboValue = Math.min(MAX_COMBO, Math.max(state.combo, state.frenzyTimer > 0 ? 5 : 0));
  const visualCombo = Math.min(comboValue, MAX_COMBO_VISUAL);
  const pulse = 1 + Math.abs(Math.sin(state.time * (state.frenzyTimer > 0 ? 9.5 : 7.2))) * profile.pulseStrength;
  const fontSize = clamp((60 + Math.sqrt(visualCombo) * 4.8 + (state.frenzyTimer > 0 ? 8 : 0)) * 0.75, 45, 87);
  const titleFontSize = profile.tier === "max" || profile.tier === "frenzy" ? 26 : 22;
  const comboLabel = `X${comboValue}`;
  const titleMetrics = measureImpactText(profile.title, titleFontSize);
  const numberMetrics = measureImpactText(comboLabel, fontSize);
  const digits = comboValue >= 100 ? 3 : comboValue >= 10 ? 2 : 1;
  const minimumPanelWidth = profile.tier === "max" || profile.tier === "frenzy" ? 220 : profile.tier === "nova" ? 200 : 168;
  const panelWidth = Math.max(
    minimumPanelWidth,
    fontSize * (digits >= 3 ? 2.72 : digits === 2 ? 2.18 : 1.86),
    titleMetrics.width + 38,
    numberMetrics.width + 42,
  );
  const panelHeight = profile.tier === "max" || profile.tier === "frenzy" ? 108 : profile.tier === "nova" ? 102 : 92;
  const hudAlpha = state.frenzyTimer > 0 ? 1 : clamp(0.42 + state.comboTimer * 0.42, 0.42, 1);

  ctx.save();
  ctx.translate(canvas.width - 36, 38);
  ctx.textAlign = "right";
  ctx.textBaseline = "top";
  ctx.globalAlpha = hudAlpha;

  drawPixelPanel(-panelWidth, 0, panelWidth, panelHeight, {
    cut: 14,
    base: profile.panel,
    glaze: "rgba(255, 255, 255, 0.08)",
    border: profile.shadow,
    innerBorder: profile.flare,
    stripe: profile.flare,
    alpha: hudAlpha,
  });

  if (profile.tier === "nova" || profile.tier === "max" || profile.tier === "frenzy") {
    ctx.save();
    ctx.fillStyle = profile.flare;
    ctx.globalAlpha = hudAlpha * 0.82;
    for (let spike = 0; spike < 3; spike += 1) {
      const offsetX = -panelWidth + 24 + spike * 24;
      ctx.fillRect(offsetX, 40 + (spike % 2) * 4, 14, 4);
      ctx.fillRect(offsetX + panelWidth - 62, 40 + ((spike + 1) % 2) * 4, 14, 4);
    }
    ctx.fillRect(-panelWidth + 18, panelHeight - 20, panelWidth - 36, 5);
    ctx.restore();
  }

  if (profile.tier === "max" || profile.tier === "frenzy") {
    ctx.save();
    ctx.strokeStyle = "rgba(255, 202, 87, 0.8)";
    ctx.lineWidth = 3;
    tracePixelPanel(-panelWidth + 8, 8, panelWidth - 16, panelHeight - 16, 10);
    ctx.stroke();
    ctx.restore();
  }

  const titlePlateWidth = Math.min(panelWidth - 104, titleMetrics.width + 28);
  ctx.save();
  ctx.fillStyle = "rgba(4, 7, 14, 0.46)";
  ctx.fillRect(-panelWidth + 16, 9, titlePlateWidth, 26);
  ctx.fillStyle = profile.flare;
  ctx.fillRect(-panelWidth + 16, 35, titlePlateWidth, 3);
  ctx.restore();

  drawImpactText(profile.title, -panelWidth + 30, 24, titleFontSize, {
    align: "left",
    baseline: "middle",
    color: profile.accent,
    outlineColor: "#04070e",
    outlineWidth: 4,
    shadowColor: profile.shadow,
    shadowBlur: 8,
  });

  ctx.save();
  ctx.translate(-18, profile.tier === "max" || profile.tier === "frenzy" ? 56 : 52);
  ctx.scale(pulse, pulse);
  drawImpactText(comboLabel, 0, 0, fontSize, {
    align: "right",
    baseline: "middle",
    color: profile.color,
    outlineColor: "#04070e",
    outlineWidth: Math.max(6, Math.round(fontSize * 0.12)),
    shadowColor: profile.glow,
    shadowBlur: profile.glowBlur + Math.sqrt(visualCombo) * 0.8,
  });
  ctx.restore();

  const meterWidth = panelWidth - 24;
  const comboFill = clamp(visualCombo / MAX_COMBO_VISUAL, 0, 1);
  ctx.fillStyle = "rgba(255, 255, 255, 0.08)";
  ctx.fillRect(-panelWidth + 12, panelHeight - 12, meterWidth, 6);
  ctx.fillStyle = profile.color;
  ctx.fillRect(-panelWidth + 12, panelHeight - 12, meterWidth * comboFill, 6);
  ctx.restore();
}

function drawMaxFeverBorder() {
  if ((state.mode !== "running" && state.mode !== "finished") || state.combo < MAX_COMBO_VISUAL) {
    return;
  }

  const flicker = 0.08 + Math.abs(Math.sin(state.time * 9.2)) * 0.08;
  const pulse = 0.22 + Math.abs(Math.sin(state.time * 6.4)) * 0.18;

  ctx.save();
  ctx.globalAlpha = flicker;
  ctx.strokeStyle = "#ff5c94";
  ctx.lineWidth = 6;
  ctx.strokeRect(6, 6, canvas.width - 12, canvas.height - 12);
  ctx.strokeStyle = "#ffca57";
  ctx.lineWidth = 3;
  ctx.strokeRect(18, 18, canvas.width - 36, canvas.height - 36);

  ctx.globalAlpha = pulse;
  ctx.fillStyle = "#ffca57";
  for (const [x, y] of [[18, 18], [canvas.width - 54, 18], [18, canvas.height - 54], [canvas.width - 54, canvas.height - 54]]) {
    ctx.fillRect(x, y, 36, 8);
    ctx.fillRect(x, y, 8, 36);
  }
  ctx.fillStyle = "#8df5ff";
  ctx.fillRect(canvas.width / 2 - 44, 10, 88, 6);
  ctx.fillRect(canvas.width / 2 - 44, canvas.height - 16, 88, 6);
  ctx.restore();
}

function drawStageFlash() {
  if (state.stageFlash <= 0 || state.bossIntroTimer > 0.05) {
    return;
  }
  const alpha = clamp(state.stageFlash / 1.15, 0, 1);
  const stageLabel = state.stageIndex >= 3
    ? "FINAL RUSH"
    : state.stageIndex === 2
      ? "TRAFFIC SURGE"
      : state.stageIndex === 1
        ? "LINE BREAK"
        : "ROLL OUT";
  ctx.save();
  ctx.globalAlpha = alpha * 0.9;
  drawPixelPanel(canvas.width / 2 - 170, 196, 340, 72, {
    cut: 12,
    base: "rgba(11, 16, 30, 0.92)",
    glaze: "rgba(255, 255, 255, 0.06)",
    border: "rgba(255, 202, 87, 0.54)",
    innerBorder: "rgba(255, 92, 148, 0.24)",
    stripe: "rgba(255, 202, 87, 0.5)",
    alpha: alpha * 0.95,
  });
  for (let mark = 0; mark < 5; mark += 1) {
    ctx.fillStyle = mark % 2 === 0 ? "rgba(255, 202, 87, 0.32)" : "rgba(255, 92, 148, 0.22)";
    ctx.fillRect(canvas.width / 2 - 132 + mark * 54, 244, 30, 8);
  }
  drawImpactText(stageLabel, canvas.width / 2, 232, 34, {
    align: "center",
    baseline: "middle",
    color: "#ffca57",
    outlineColor: "#04070e",
    outlineWidth: 5,
    shadowColor: "rgba(255, 202, 87, 0.3)",
    shadowBlur: 16,
  });
  ctx.restore();
}

function drawBossIntro() {
  if (state.bossIntroTimer <= 0) {
    return;
  }
  const alpha = clamp(state.bossIntroTimer / 2.2, 0, 1);
  ctx.save();
  ctx.globalAlpha = alpha;
  const pulse = 0.5 + Math.abs(Math.sin(state.time * 8)) * 0.5;
  drawPixelPanel(44, 138, canvas.width - 88, 136, {
    cut: 16,
    base: "rgba(10, 12, 22, 0.94)",
    glaze: `rgba(255, 255, 255, ${0.04 + pulse * 0.05})`,
    border: "rgba(255, 202, 87, 0.7)",
    innerBorder: `rgba(255, 92, 148, ${0.22 + pulse * 0.12})`,
    stripe: `rgba(255, 92, 148, ${0.28 + pulse * 0.18})`,
    alpha,
  });
  for (let band = 0; band < 7; band += 1) {
    ctx.fillStyle = band % 2 === 0 ? "rgba(255, 92, 148, 0.14)" : "rgba(255, 202, 87, 0.1)";
    ctx.fillRect(70 + band * 164, 162, 92, 88);
  }
  drawImpactText("RIVAL APPROACH", canvas.width / 2, 182, 42, {
    align: "center",
    baseline: "middle",
    color: "#ffca57",
    outlineColor: "#04070e",
    outlineWidth: 6,
    shadowColor: "rgba(255, 202, 87, 0.26)",
    shadowBlur: 18,
  });
  drawImpactText("FINAL DASH", canvas.width / 2, 228, 56, {
    align: "center",
    baseline: "middle",
    color: "#ff5c94",
    outlineColor: "#04070e",
    outlineWidth: 7,
    shadowColor: "rgba(255, 92, 148, 0.32)",
    shadowBlur: 22,
  });
  ctx.fillStyle = `rgba(255, 202, 87, ${0.2 + pulse * 0.16})`;
  for (let spike = 0; spike < 12; spike += 1) {
    ctx.fillRect(canvas.width / 2 - 264 + spike * 46, 244 + (spike % 2) * 8, 22, 10);
  }
  ctx.restore();
}

function drawCountdownBackplate() {
  if (state.mode !== "countdown") {
    return;
  }
  ctx.save();
  ctx.fillStyle = "rgba(0, 0, 0, 0.18)";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.restore();
}

function drawScanlines() {
  ctx.save();
  ctx.globalAlpha = 0.08;
  ctx.fillStyle = "#ffffff";
  for (let y = 0; y < canvas.height; y += 4) {
    ctx.fillRect(0, y, canvas.width, 1);
  }
  ctx.restore();
}

function draw() {
  ctx.save();
  if (state.shake > 0) {
    ctx.translate((Math.random() - 0.5) * state.shake, (Math.random() - 0.5) * state.shake);
  }
  drawRoad();
  drawPickups();
  drawEnemies();
  drawProjectiles();
  drawForegroundCityMask();
  drawSkillEffects();
  drawPlayer();
  drawParticles();
  drawPopups();
  drawStageFlash();
  drawBossIntro();
  drawCountdownBackplate();
  drawScanlines();
  if (state.impactFlash > 0) {
    ctx.fillStyle = `rgba(255, 255, 255, ${state.impactFlash})`;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  if (state.boostFlash > 0) {
    ctx.fillStyle = `rgba(255, 202, 87, ${state.boostFlash * 0.2})`;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  if (state.frenzyTimer > 0) {
    ctx.fillStyle = `rgba(255, 92, 148, ${0.04 + Math.abs(Math.sin(state.frenzyPulse * 6)) * 0.08})`;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  ctx.restore();
  drawComboHud();
  drawMaxFeverBorder();
}


  return { draw };
}
