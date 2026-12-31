import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from 'react';
import { ShellIcon } from './icons';
import {
  buildNodePodStatus,
  getEdgeChannel,
  getNodeBespokeKind,
  getNodeGravityTier,
  getNodeVisualArchetype,
  getNodeVisualScale,
  type ArchitectureEdge,
  type ArchitectureLiveBrief,
  type ArchitectureNode,
  type ArchitecturePin,
  type ArchitecturePinTargetType,
  type ArchitecturePipeGate,
  type ArchitectureSlowEdge,
  type ArchitectureTopologyPayload,
  type BlastRadiusResult,
  type NodeBespokeKind,
  type NodeGravityTier,
  type NodePodStatus,
  type NodeVisualArchetype,
  type NodeVisualScale,
} from './architecture-topology-model';

export interface Live3DPulse {
  id: string;
  sourceId: string;
  targetId: string;
  t: number;
  tone: string;
  label: string;
  failed?: boolean;
  haltFrames?: number;
  remainingHops?: string[];
  relayed?: boolean;
}

export interface Architecture3DCanvasProps {
  topology: ArchitectureTopologyPayload;
  visibleEdges: ArchitectureEdge[];
  selectedNodeId: string | null;
  hoveredNodeId: string | null;
  demoActiveNodeId?: string | null;
  demoVisitedNodeIds: Set<string>;
  demoVisitedEdgeIds: Set<string>;
  diffAddedNodeIds: Set<string>;
  diffChangedNodeIds: Set<string>;
  liveSignalsRef: React.MutableRefObject<Live3DPulse[]>;
  liveNodeHitIds: Set<string>;
  onHoverNode: (nodeId: string | null) => void;
  onSelectNode: (nodeId: string) => void;
  onDrillDownNode?: (nodeId: string) => void;
  onInspectNode?: (nodeId: string) => void;
  pipeGates?: ArchitecturePipeGate[];
  selectedGateId?: string | null;
  onSelectGate?: (gateId: string, anchor?: { x: number; y: number }) => void;
  onHoverGate?: (info: { gateId: string; x: number; y: number } | null) => void;
  diffCompareActive?: boolean;
  diffAddedEdgeIds?: Set<string>;
  pins?: ArchitecturePin[];
  pinMode?: boolean;
  onPinTarget?: (target: {
    targetType: ArchitecturePinTargetType;
    targetId: string;
    targetTitle: string;
  }) => void;
  onContextPinTarget?: (draft: {
    targetType: 'node' | 'gate';
    targetId: string;
    targetTitle: string;
    clientX: number;
    clientY: number;
  }) => void;
  activeJourneyNotice?: {
    label: string;
    routeSummary: string;
    durationMs?: number | null;
    failed?: boolean;
    tone: 'success' | 'warning' | 'danger';
  } | null;
  traceNodeIds?: Set<string> | null;
  traceEdgeIds?: Set<string> | null;
  liveBrief?: ArchitectureLiveBrief | null;
  linkedHoverNodeId?: string | null;
  blastRadius?: BlastRadiusResult | null;
  commitHighlightIds?: Set<string> | null;
  slowEdges?: ArchitectureSlowEdge[];
  resetNonce?: number;
  onCameraDirtyChange?: (dirty: boolean) => void;
}

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface RgbTuple {
  r: number;
  g: number;
  b: number;
}

interface ProjectedPoint {
  x: number;
  y: number;
  depth: number;
  scale: number;
}

interface ApparatusPlacement {
  node: ArchitectureNode;
  archetype: NodeVisualArchetype;
  bespokeKind: NodeBespokeKind;
  visualScale: NodeVisualScale;
  gravity: NodeGravityTier;
  cx: number;
  baseY: number;
  cz: number;
  plinthW: number;
  plinthH: number;
  plinthD: number;
  apparatusScale: number;
  totalH: number;
  layerIndex: number; // 0 = bottom tier ... N-1 = top tier
}

interface Face3D {
  pts: Vec3[];
  tone: 'plinth' | 'body' | 'accent' | 'screen' | 'trim';
  partOrder: number;
  strokeAlpha?: number;
  doubleSided?: boolean;
}

interface Wire3D {
  pts: Vec3[];
  closed?: boolean;
  tone: 'accent' | 'muted' | 'glow';
  width: number;
  partOrder: number;
}

interface HitRegion {
  nodeId: string;
  title: string;
  depth: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

interface GateHitRegion {
  gateId: string;
  title: string;
  x: number;
  y: number;
  radius: number;
  depth: number;
}

interface TierLabelHitRegion {
  layerIndex: number;
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}

interface Conduit3D {
  edge: ArchitectureEdge;
  samples: Vec3[];
  isRsiFeedback: boolean;
  srcLayer: number;
  dstLayer: number;
}

interface PaletteTokens {
  dark: boolean;
  canvas: RgbTuple;
  surface: RgbTuple;
  line: RgbTuple;
  text: RgbTuple;
  muted: RgbTuple;
  accent: RgbTuple;
  success: RgbTuple;
  warning: RgbTuple;
  danger: RgbTuple;
  chart: RgbTuple;
  textCss: string;
  mutedCss: string;
  surfaceCss: string;
  accentCss: string;
  onAccentCss: string;
  successCss: string;
  warningCss: string;
  dangerCss: string;
  chartCss: string;
}

// Architectural upper-front-left studio key light (normalized)
const KEY_LIGHT: Vec3 = { x: -0.46, y: 0.82, z: -0.34 };

// Terraced Isometric Campus camera angle: sweeps broadly across full 16:9 canvas with zero empty corner triangles
const DEFAULT_CAMERA = { yaw: -0.34, pitch: 0.44, zoom: 1.0 };

function readToken(name: string, fallback: string): string {
  if (typeof window === 'undefined') return fallback;
  try {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  } catch {
    return fallback;
  }
}

function isDarkTheme(): boolean {
  if (typeof document === 'undefined') return false;
  return document.documentElement.getAttribute('data-theme') === 'dark';
}

function isReducedMotion(): boolean {
  if (typeof window === 'undefined') return true;
  try {
    if (document.documentElement.getAttribute('data-motion') === 'reduced') return true;
    return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
  } catch {
    return false;
  }
}

function parseRgb(color: string, fallback: RgbTuple): RgbTuple {
  const c = color.trim();
  if (c.startsWith('#')) {
    let hex = c.slice(1);
    if (hex.length === 3) hex = hex.split('').map((ch) => ch + ch).join('');
    if (hex.length >= 6) {
      const r = parseInt(hex.slice(0, 2), 16);
      const g = parseInt(hex.slice(2, 4), 16);
      const b = parseInt(hex.slice(4, 6), 16);
      if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
        return { r, g, b };
      }
    }
  }
  const rgbMatch = c.match(/rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/i);
  if (rgbMatch) {
    const r = Number(rgbMatch[1]);
    const g = Number(rgbMatch[2]);
    const b = Number(rgbMatch[3]);
    if (Number.isFinite(r) && Number.isFinite(g) && Number.isFinite(b)) {
      return { r, g, b };
    }
  }
  return fallback;
}

function mixRgb(a: RgbTuple, b: RgbTuple, t: number): RgbTuple {
  const k = Math.max(0, Math.min(1, t));
  return {
    r: Math.round(a.r + (b.r - a.r) * k),
    g: Math.round(a.g + (b.g - a.g) * k),
    b: Math.round(a.b + (b.b - a.b) * k),
  };
}

function rgba(c: RgbTuple, alpha: number): string {
  return `rgba(${c.r}, ${c.g}, ${c.b}, ${Math.max(0, Math.min(1, alpha)).toFixed(3)})`;
}

function readPalette(): PaletteTokens {
  const dark = isDarkTheme();
  const canvasCss = readToken('--canvas', dark ? '#0a0a0c' : '#fafafa');
  const surfaceCss = readToken('--surface', dark ? '#141418' : '#ffffff');
  const lineCss = readToken('--line', dark ? '#232329' : '#e6e6eb');
  const textCss = readToken('--text', dark ? '#f4f4f5' : '#111114');
  const mutedCss = readToken('--muted', dark ? '#8f8f9b' : '#6c6c78');
  const accentCss = readToken('--accent', dark ? '#38bdf8' : '#0369a1');
  const onAccentCss = readToken('--on-accent', dark ? '#09090b' : '#ffffff');
  const successCss = readToken('--color-success', dark ? '#34d399' : '#059669');
  const warningCss = readToken('--color-warning', dark ? '#fbbf24' : '#d97706');
  const dangerCss = readToken('--color-danger', dark ? '#f87171' : '#dc2626');
  const chartCss = readToken('--chart-s1', dark ? '#38bdf8' : '#0284c7');

  return {
    dark,
    canvas: parseRgb(canvasCss, dark ? { r: 10, g: 10, b: 12 } : { r: 250, g: 250, b: 250 }),
    surface: parseRgb(surfaceCss, dark ? { r: 20, g: 20, b: 24 } : { r: 255, g: 255, b: 255 }),
    line: parseRgb(lineCss, dark ? { r: 35, g: 35, b: 41 } : { r: 230, g: 230, b: 235 }),
    text: parseRgb(textCss, dark ? { r: 244, g: 244, b: 245 } : { r: 17, g: 17, b: 20 }),
    muted: parseRgb(mutedCss, dark ? { r: 143, g: 143, b: 155 } : { r: 108, g: 108, b: 120 }),
    accent: parseRgb(accentCss, dark ? { r: 56, g: 189, b: 248 } : { r: 3, g: 105, b: 161 }),
    success: parseRgb(successCss, dark ? { r: 52, g: 211, b: 153 } : { r: 5, g: 150, b: 105 }),
    warning: parseRgb(warningCss, dark ? { r: 251, g: 191, b: 36 } : { r: 217, g: 119, b: 6 }),
    danger: parseRgb(dangerCss, dark ? { r: 248, g: 113, b: 113 } : { r: 220, g: 38, b: 38 }),
    chart: parseRgb(chartCss, dark ? { r: 56, g: 189, b: 248 } : { r: 2, g: 132, b: 199 }),
    textCss,
    mutedCss,
    surfaceCss,
    accentCss,
    onAccentCss,
    successCss,
    warningCss,
    dangerCss,
    chartCss,
  };
}

interface RawProjected {
  sx: number;
  sy: number;
  depth: number;
  persp: number;
}

function projectRaw(p: Vec3, yaw: number, pitch: number): RawProjected {
  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const cosP = Math.cos(pitch);
  const sinP = Math.sin(pitch);

  const x1 = p.x * cosY - p.z * sinY;
  const z1 = p.x * sinY + p.z * cosY;
  const y2 = p.y * cosP + z1 * sinP;
  const z2 = -p.y * sinP + z1 * cosP;

  const camDist = 1520;
  const persp = camDist / Math.max(340, camDist + z2);
  return {
    sx: x1 * persp,
    sy: -y2 * persp,
    depth: z2,
    persp,
  };
}

function projectWithOrigin(
  p: Vec3,
  yaw: number,
  pitch: number,
  zoom: number,
  originX: number,
  originY: number,
): ProjectedPoint {
  const raw = projectRaw(p, yaw, pitch);
  return {
    x: originX + raw.sx * zoom,
    y: originY + raw.sy * zoom,
    depth: raw.depth,
    scale: raw.persp * zoom,
  };
}

function faceOutwardNormal(pts: Vec3[]): Vec3 {
  const v0 = pts[0];
  const v1 = pts[1];
  const v2 = pts[2];
  const e1x = v1.x - v0.x;
  const e1y = v1.y - v0.y;
  const e1z = v1.z - v0.z;
  const e2x = v2.x - v0.x;
  const e2y = v2.y - v0.y;
  const e2z = v2.z - v0.z;
  const nx = e1y * e2z - e1z * e2y;
  const ny = e1z * e2x - e1x * e2z;
  const nz = e1x * e2y - e1y * e2x;
  const len = Math.hypot(nx, ny, nz) || 1;
  return { x: nx / len, y: ny / len, z: nz / len };
}

function rotateAroundPivot(p: Vec3, pivot: Vec3, rx: number, ry: number, rz: number): Vec3 {
  let x = p.x - pivot.x;
  let y = p.y - pivot.y;
  let z = p.z - pivot.z;

  if (rx !== 0) {
    const c = Math.cos(rx);
    const s = Math.sin(rx);
    const ny = y * c - z * s;
    const nz = y * s + z * c;
    y = ny;
    z = nz;
  }
  if (ry !== 0) {
    const c = Math.cos(ry);
    const s = Math.sin(ry);
    const nx = x * c + z * s;
    const nz = -x * s + z * c;
    x = nx;
    z = nz;
  }
  if (rz !== 0) {
    const c = Math.cos(rz);
    const s = Math.sin(rz);
    const nx = x * c - y * s;
    const ny = x * s + y * c;
    x = nx;
    y = ny;
  }
  return { x: x + pivot.x, y: y + pivot.y, z: z + pivot.z };
}

// ── Outward-wound 3D Solid Primitives (guaranteed screenCross > 0 when front-facing) ──

function addBox(
  faces: Face3D[],
  cx: number,
  y0: number,
  cz: number,
  w: number,
  h: number,
  d: number,
  tone: Face3D['tone'],
  partOrder: number,
  rot?: { pivot: Vec3; rx?: number; ry?: number; rz?: number },
): void {
  const hw = w / 2;
  const hd = d / 2;
  const y1 = y0 + h;
  const tx = (v: Vec3) => (rot ? rotateAroundPivot(v, rot.pivot, rot.rx ?? 0, rot.ry ?? 0, rot.rz ?? 0) : v);

  const b0 = tx({ x: cx - hw, y: y0, z: cz - hd });
  const b1 = tx({ x: cx + hw, y: y0, z: cz - hd });
  const b2 = tx({ x: cx + hw, y: y0, z: cz + hd });
  const b3 = tx({ x: cx - hw, y: y0, z: cz + hd });
  const t0 = tx({ x: cx - hw, y: y1, z: cz - hd });
  const t1 = tx({ x: cx + hw, y: y1, z: cz - hd });
  const t2 = tx({ x: cx + hw, y: y1, z: cz + hd });
  const t3 = tx({ x: cx - hw, y: y1, z: cz + hd });

  faces.push(
    { pts: [t0, t3, t2, t1], tone, partOrder }, // +Y top
    { pts: [b0, b1, b2, b3], tone, partOrder }, // -Y bottom
    { pts: [t0, t1, b1, b0], tone, partOrder }, // -Z front
    { pts: [t2, t3, b3, b2], tone, partOrder }, // +Z back
    { pts: [t1, t2, b2, b1], tone, partOrder }, // +X right
    { pts: [t3, t0, b0, b3], tone, partOrder }, // -X left
  );
}

function addFrustum(
  faces: Face3D[],
  cx: number,
  y0: number,
  cz: number,
  rBot: number,
  rTop: number,
  h: number,
  sides: number,
  angleOffset: number,
  tone: Face3D['tone'],
  partOrder: number,
  rot?: { pivot: Vec3; rx?: number; ry?: number; rz?: number },
): void {
  const y1 = y0 + h;
  const tx = (v: Vec3) => (rot ? rotateAroundPivot(v, rot.pivot, rot.rx ?? 0, rot.ry ?? 0, rot.rz ?? 0) : v);

  const botPts: Vec3[] = [];
  const topPts: Vec3[] = [];
  for (let i = 0; i < sides; i += 1) {
    const ang = angleOffset + (i / sides) * Math.PI * 2;
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);
    botPts.push(tx({ x: cx + rBot * ca, y: y0, z: cz + rBot * sa }));
    topPts.push(tx({ x: cx + rTop * ca, y: y1, z: cz + rTop * sa }));
  }

  const topApex = tx({ x: cx, y: y1, z: cz });
  const botApex = tx({ x: cx, y: y0, z: cz });

  for (let i = 0; i < sides; i += 1) {
    const next = (i + 1) % sides;
    if (rTop <= 0.01) {
      faces.push({ pts: [topApex, botPts[next], botPts[i]], tone, partOrder });
    } else if (rBot <= 0.01) {
      faces.push({ pts: [topPts[i], topPts[next], botApex], tone, partOrder });
    } else {
      faces.push({ pts: [topPts[i], topPts[next], botPts[next], botPts[i]], tone, partOrder });
    }
  }

  if (rTop > 0.01) {
    // Reverse order gives +Y outward normal
    faces.push({ pts: [...topPts].reverse(), tone, partOrder });
  }
  if (rBot > 0.01) {
    // Forward order gives -Y outward normal
    faces.push({ pts: botPts, tone, partOrder });
  }
}

function makeCircleRing(
  cx: number,
  cy: number,
  cz: number,
  rx: number,
  rz: number,
  segments: number,
  phase = 0,
  rot?: { pivot: Vec3; rx?: number; ry?: number; rz?: number },
): Vec3[] {
  const pts: Vec3[] = [];
  for (let i = 0; i < segments; i += 1) {
    const ang = phase + (i / segments) * Math.PI * 2;
    const p = { x: cx + Math.cos(ang) * rx, y: cy, z: cz + Math.sin(ang) * rz };
    pts.push(rot ? rotateAroundPivot(p, rot.pivot, rot.rx ?? 0, rot.ry ?? 0, rot.rz ?? 0) : p);
  }
  return pts;
}

// ── 21 Bespoke Miniature Architectural / Mechanical 3D Sculptures (Zero Cloned Shapes!) ──

function buildApparatusGeometry(
  placement: ApparatusPlacement,
  y0: number,
  spinAngle: number,
): { faces: Face3D[]; wires: Wire3D[] } {
  const faces: Face3D[] = [];
  const wires: Wire3D[] = [];
  const { cx, cz, plinthW: pw, plinthH: ph, plinthD: pd, apparatusScale: s, bespokeKind } = placement;

  // 1. Sleek beveled pedestal platform (2-step refined architectural base)
  const collarH = Math.max(2, ph * 0.34);
  addBox(faces, cx, y0, cz, pw, ph - collarH, pd, 'plinth', 1);
  addBox(faces, cx, y0 + ph - collarH, cz, pw * 0.94, collarH, pd * 0.94, 'trim', 1);

  const yTop = y0 + ph;

  switch (bespokeKind) {
    case 'datahub_silo': {
      // Twin fluted octagonal storage silos + overhead bridge pipe + angled telemetry dish
      const primaryX = cx - 11 * s;
      const primaryZ = cz + 2 * s;
      const siloH = 26 * s;
      addFrustum(faces, primaryX, yTop, primaryZ, 12.5 * s, 12.5 * s, siloH, 8, Math.PI / 8, 'body', 2);
      addFrustum(faces, primaryX, yTop + siloH * 0.66, primaryZ, 13.8 * s, 13.8 * s, 2.8 * s, 8, Math.PI / 8, 'accent', 2);
      addFrustum(faces, primaryX, yTop + siloH, primaryZ, 10.5 * s, 6.5 * s, 3.8 * s, 8, Math.PI / 8, 'body', 3);
      const dishPivot = { x: primaryX, y: yTop + siloH + 6.5 * s, z: primaryZ };
      addFrustum(faces, primaryX, yTop + siloH + 4.2 * s, primaryZ, 2.5 * s, 9.2 * s, 3.8 * s, 8, 0, 'accent', 3, {
        pivot: dishPivot,
        rx: -0.34,
        ry: 0.25,
      });
      const secX = cx + 14 * s;
      const secZ = cz - 4 * s;
      addFrustum(faces, secX, yTop, secZ, 9.5 * s, 9.5 * s, 19 * s, 8, Math.PI / 8, 'body', 2);
      addFrustum(faces, secX, yTop + 13.5 * s, secZ, 10.5 * s, 10.5 * s, 2.4 * s, 8, Math.PI / 8, 'trim', 2);
      addBox(faces, cx + 2 * s, yTop + 15 * s, cz - 1 * s, 14 * s, 2.8 * s, 3.8 * s, 'trim', 2);
      break;
    }

    case 'pit_vault': {
      // Armored stepped cylindrical data vault with 2 horizontal strata bands & top circular hatch
      addFrustum(faces, cx, yTop, cz, 19 * s, 18 * s, 7.5 * s, 10, Math.PI / 10, 'body', 2);
      addFrustum(faces, cx, yTop + 7.5 * s, cz, 18.8 * s, 18.8 * s, 2.2 * s, 10, Math.PI / 10, 'trim', 2);
      addFrustum(faces, cx, yTop + 9.7 * s, cz, 15.5 * s, 14.5 * s, 7.5 * s, 10, Math.PI / 10, 'body', 2);
      addFrustum(faces, cx, yTop + 17.2 * s, cz, 15.2 * s, 15.2 * s, 2.0 * s, 10, Math.PI / 10, 'accent', 3);
      addFrustum(faces, cx, yTop + 19.2 * s, cz, 9.5 * s, 8.5 * s, 3.4 * s, 10, 0, 'trim', 3);
      break;
    }

    case 'wiki_library': {
      // Architectural archival cabinet / stepped bookshelf pavilion with louver dividers & top folio
      const lw = pw * 0.68;
      const ld = pd * 0.56;
      addBox(faces, cx, yTop, cz + 2 * s, lw, 17 * s, ld, 'body', 2);
      // 3 crisp vertical book/folio louver fins across front shelving bay
      for (const frac of [-0.2, 0, 0.2]) {
        addBox(faces, cx + lw * frac, yTop + 2 * s, cz - ld * 0.48 + 2 * s, 2.6 * s, 13 * s, 3.4 * s, 'trim', 2);
      }
      // Stepped roof & open document folio resting on top
      addBox(faces, cx, yTop + 17 * s, cz + 2 * s, lw * 0.84, 3.2 * s, ld * 0.82, 'trim', 3);
      addBox(faces, cx - 5 * s, yTop + 20.2 * s, cz + 1 * s, 13 * s, 2.2 * s, 15 * s, 'accent', 3);
      addBox(faces, cx + 6 * s, yTop + 20.2 * s, cz + 3 * s, 12 * s, 2.2 * s, 14 * s, 'body', 3);
      break;
    }

    case 'mcp_bridge': {
      // Dual-pylon cable-stayed suspension bridge with tension cables
      const spanOffset = pw * 0.28;
      addBox(faces, cx - spanOffset, yTop, cz, 9 * s, 23 * s, 15 * s, 'body', 2);
      addBox(faces, cx + spanOffset, yTop, cz, 9 * s, 23 * s, 15 * s, 'body', 2);
      addBox(faces, cx, yTop + 11 * s, cz, pw * 0.76, 4.2 * s, 12 * s, 'accent', 3);
      for (const dz of [-5.5 * s, 5.5 * s]) {
        wires.push(
          {
            pts: [
              { x: cx - spanOffset, y: yTop + 23 * s, z: cz + dz },
              { x: cx - spanOffset * 0.36, y: yTop + 15.2 * s, z: cz + dz },
            ],
            tone: 'accent',
            width: 1.2,
            partOrder: 3,
          },
          {
            pts: [
              { x: cx - spanOffset, y: yTop + 23 * s, z: cz + dz },
              { x: cx, y: yTop + 15.2 * s, z: cz + dz },
              { x: cx + spanOffset, y: yTop + 23 * s, z: cz + dz },
            ],
            tone: dz < 0 ? 'accent' : 'muted',
            width: 1.25,
            partOrder: 3,
          },
          {
            pts: [
              { x: cx + spanOffset, y: yTop + 23 * s, z: cz + dz },
              { x: cx + spanOffset * 0.36, y: yTop + 15.2 * s, z: cz + dz },
            ],
            tone: 'accent',
            width: 1.2,
            partOrder: 3,
          },
        );
      }
      break;
    }

    case 'dq_checkpoint': {
      // Twin-arch inspection portal gate with overhead sensor bar & 3 vertical barrier louvers
      const pillarOffset = pw * 0.28;
      const pillarH = 22.5 * s;
      addBox(faces, cx - pillarOffset, yTop, cz, 8.8 * s, pillarH, 13 * s, 'body', 2);
      addBox(faces, cx + pillarOffset, yTop, cz, 8.8 * s, pillarH, 13 * s, 'body', 2);
      addBox(faces, cx, yTop + pillarH, cz, pw * 0.74, 4.8 * s, 14.5 * s, 'accent', 3);
      addBox(faces, cx, yTop + pillarH + 4.8 * s, cz, pw * 0.44, 2.6 * s, 7.5 * s, 'trim', 3);
      for (const frac of [-0.11, 0, 0.11]) {
        addBox(faces, cx + pw * frac, yTop, cz, 2.8 * s, 16 * s, 7.5 * s, 'trim', 2);
      }
      break;
    }

    case 'veto_shield': {
      // Hexagonal fortress bastion with angled blast-shield walls & central red-line prism
      addFrustum(faces, cx, yTop, cz, 21 * s, 18.5 * s, 8.5 * s, 6, Math.PI / 6, 'body', 2);
      // 3 angled perimeter rampart shield walls around the bastion
      for (let k = 0; k < 3; k += 1) {
        const ang = (k / 3) * Math.PI * 2 + 0.35;
        const rx = cx + Math.cos(ang) * 14 * s;
        const rz = cz + Math.sin(ang) * 11 * s;
        addBox(faces, rx, yTop + 8.5 * s, rz, 11 * s, 9.5 * s, 4.2 * s, 'trim', 2, {
          pivot: { x: rx, y: yTop + 13 * s, z: rz },
          ry: -ang + Math.PI / 2,
        });
      }
      // Central tall warning prism core
      addFrustum(faces, cx, yTop + 8.5 * s, cz, 8.2 * s, 0, 17.5 * s, 4, Math.PI / 4, 'accent', 3);
      break;
    }

    case 'scheduler_clock': {
      // Stepped chronometer dial console with reclined octagonal clock face & radial hands
      addBox(faces, cx, yTop, cz, pw * 0.62, 7.5 * s, pd * 0.56, 'body', 2);
      const dialPivot = { x: cx, y: yTop + 15.5 * s, z: cz + 1 * s };
      const dialRot = { pivot: dialPivot, rx: -1.18 };
      addFrustum(faces, cx, yTop + 12.5 * s, cz + 1 * s, 13.5 * s, 13.5 * s, 5.2 * s, 8, Math.PI / 8, 'body', 3, dialRot);
      addFrustum(faces, cx, yTop + 17.6 * s, cz + 1 * s, 10.5 * s, 10.5 * s, 0.9 * s, 8, Math.PI / 8, 'accent', 3, dialRot);
      // Crisp clock hands etched on face
      const faceY = yTop + 19.0 * s;
      const center = rotateAroundPivot({ x: cx, y: faceY, z: cz + 1 * s }, dialPivot, -1.18, 0, 0);
      const hourTip = rotateAroundPivot({ x: cx + 5.8 * s, y: faceY, z: cz - 2.5 * s }, dialPivot, -1.18, 0, 0);
      const minTip = rotateAroundPivot({ x: cx - 2.0 * s, y: faceY, z: cz - 8.2 * s }, dialPivot, -1.18, 0, 0);
      wires.push(
        { pts: [center, hourTip], tone: 'accent', width: 1.7, partOrder: 3 },
        { pts: [center, minTip], tone: 'accent', width: 1.35, partOrder: 3 },
      );
      break;
    }

    case 'tool_rsi_gear': {
      // Industrial calibration bench with twin interlocking octagonal gear rotors
      addBox(faces, cx, yTop, cz, pw * 0.72, 6.2 * s, pd * 0.56, 'body', 2);
      // Left primary gear + outer teeth ring
      const gx1 = cx - 10 * s;
      const gz1 = cz + 1 * s;
      addFrustum(faces, gx1, yTop + 6.2 * s, gz1, 11.5 * s, 11.5 * s, 6.5 * s, 8, spinAngle, 'accent', 3);
      addFrustum(faces, gx1, yTop + 12.7 * s, gz1, 4.5 * s, 4.5 * s, 4.5 * s, 8, spinAngle, 'trim', 3);
      // Right meshed secondary gear (counter-rotating)
      const gx2 = cx + 12 * s;
      const gz2 = cz - 2 * s;
      addFrustum(faces, gx2, yTop + 6.2 * s, gz2, 8.8 * s, 8.8 * s, 9.5 * s, 8, -spinAngle * 1.3 + Math.PI / 8, 'body', 3);
      addFrustum(faces, gx2, yTop + 15.7 * s, gz2, 3.8 * s, 3.8 * s, 3.5 * s, 8, -spinAngle * 1.3, 'accent', 3);
      // Interlocking calibration ring wire
      wires.push({
        pts: makeCircleRing(gx1, yTop + 10 * s, gz1, 13.5 * s, 13.5 * s, 16, spinAngle),
        closed: true,
        tone: 'accent',
        width: 1.25,
        partOrder: 3,
      });
      break;
    }

    case 'logic_crystal': {
      // 4-point brass/ink alignment cradle supporting a levitating faceted octahedron core crystal
      for (const [dx, dz] of [
        [-13 * s, -10 * s],
        [13 * s, -10 * s],
        [13 * s, 10 * s],
        [-13 * s, 10 * s],
      ]) {
        addBox(faces, cx + dx, yTop, cz + dz, 3.8 * s, 9.5 * s, 3.8 * s, 'trim', 2);
      }
      addFrustum(faces, cx, yTop, cz, 12 * s, 7.5 * s, 5.2 * s, 6, Math.PI / 6, 'body', 2);
      const coreMidY = yTop + 20 * s;
      const pivot = { x: cx, y: coreMidY, z: cz };
      addFrustum(faces, cx, coreMidY - 10 * s, cz, 0, 12.2 * s, 10 * s, 6, spinAngle, 'accent', 3, { pivot, ry: 0 });
      addFrustum(faces, cx, coreMidY, cz, 12.2 * s, 0, 13.2 * s, 6, spinAngle, 'accent', 3, { pivot, ry: 0 });
      wires.push({
        pts: makeCircleRing(cx, coreMidY + 0.5 * s, cz, 19.5 * s, 19.5 * s, 24, spinAngle * 0.7, {
          pivot,
          rx: 0.24,
          rz: -0.16,
        }),
        closed: true,
        tone: 'accent',
        width: 1.45,
        partOrder: 3,
      });
      break;
    }

    case 'fingpt_cluster': {
      // 4-tower asymmetric neural compute cluster with connecting skybridge & top crowns
      addBox(faces, cx - 3 * s, yTop, cz + 2 * s, 15 * s, 29 * s, 14 * s, 'body', 2);
      addBox(faces, cx - 3 * s, yTop + 29 * s, cz + 2 * s, 11.5 * s, 3.6 * s, 10.5 * s, 'accent', 3);
      addBox(faces, cx - 19 * s, yTop, cz - 5 * s, 10.5 * s, 18 * s, 10.5 * s, 'body', 2);
      addBox(faces, cx + 14 * s, yTop, cz - 6 * s, 10.5 * s, 22 * s, 10.5 * s, 'body', 2);
      addBox(faces, cx + 16 * s, yTop, cz + 9 * s, 9.5 * s, 13.5 * s, 9.5 * s, 'trim', 2);
      // Connecting elevated skybridge beams
      addBox(faces, cx - 11 * s, yTop + 12 * s, cz - 1.5 * s, 10 * s, 2.5 * s, 3.2 * s, 'trim', 2);
      addBox(faces, cx + 6 * s, yTop + 15 * s, cz - 2 * s, 10 * s, 2.5 * s, 3.2 * s, 'accent', 3);
      break;
    }

    case 'skill_matrix': {
      // 3×3 miniature modular tile deck with varied terraced micro-blocks
      const heights = [
        [7, 13, 9],
        [12, 20, 14],
        [8, 11, 16],
      ];
      const stepX = 12.5 * s;
      const stepZ = 10.5 * s;
      for (let r = 0; r < 3; r += 1) {
        for (let c = 0; c < 3; c += 1) {
          const h = heights[r][c] * s;
          const tone: Face3D['tone'] = r === 1 && c === 1 ? 'accent' : (r + c) % 2 === 0 ? 'body' : 'trim';
          addBox(
            faces,
            cx + (c - 1) * stepX,
            yTop,
            cz + (r - 1) * stepZ,
            9.2 * s,
            h,
            8.0 * s,
            tone,
            h > 15 * s ? 3 : 2,
          );
        }
      }
      break;
    }

    case 'market_board': {
      // Wide angled panoramic ticker wall mounted on twin feet with multi-bar rising chart trace
      addBox(faces, cx - 15 * s, yTop, cz + 4 * s, 7 * s, 7.5 * s, 9 * s, 'trim', 2);
      addBox(faces, cx + 15 * s, yTop, cz + 4 * s, 7 * s, 7.5 * s, 9 * s, 'trim', 2);
      const wallPivot = { x: cx, y: yTop + 16 * s, z: cz + 3 * s };
      const tilt = { pivot: wallPivot, rx: 0.22 };
      addBox(faces, cx, yTop + 6.5 * s, cz + 3 * s, pw * 0.78, 18.5 * s, 4 * s, 'body', 3, tilt);
      addBox(faces, cx, yTop + 8.8 * s, cz + 0.7 * s, pw * 0.68, 14 * s, 1.3 * s, 'screen', 3, tilt);
      const chartY0 = yTop + 11.8 * s;
      const chartZ = cz - 0.3 * s;
      const traceLine: Vec3[] = [
        { x: cx - pw * 0.27, y: chartY0, z: chartZ },
        { x: cx - pw * 0.14, y: chartY0 + 4.4 * s, z: chartZ },
        { x: cx - pw * 0.02, y: chartY0 + 2.2 * s, z: chartZ },
        { x: cx + pw * 0.12, y: chartY0 + 6.8 * s, z: chartZ },
        { x: cx + pw * 0.26, y: chartY0 + 9.2 * s, z: chartZ },
      ].map((p) => rotateAroundPivot(p, wallPivot, 0.22, 0, 0));
      wires.push({ pts: traceLine, tone: 'accent', width: 1.6, partOrder: 3 });
      break;
    }

    case 'asset_terminal': {
      // Dual-screen cockpit desk workstation with sloped keyboard console ledge
      addBox(faces, cx, yTop, cz - 3 * s, pw * 0.68, 5.5 * s, pd * 0.56, 'body', 2);
      // Sloped keyboard wedge in front
      addBox(faces, cx - 2 * s, yTop + 5.5 * s, cz - 9 * s, pw * 0.48, 2.5 * s, 9 * s, 'trim', 2, {
        pivot: { x: cx, y: yTop + 6.5 * s, z: cz - 9 * s },
        rx: -0.18,
      });
      // Main left monitor + angled right wing monitor
      const mainPivot = { x: cx - 7 * s, y: yTop + 15 * s, z: cz + 5 * s };
      addBox(faces, cx - 7 * s, yTop + 7.5 * s, cz + 5 * s, pw * 0.4, 15.5 * s, 3.6 * s, 'body', 3, {
        pivot: mainPivot,
        rx: 0.24,
      });
      addBox(faces, cx - 7 * s, yTop + 9.2 * s, cz + 3.0 * s, pw * 0.33, 12 * s, 1.2 * s, 'screen', 3, {
        pivot: mainPivot,
        rx: 0.24,
      });
      const wingPivot = { x: cx + 16 * s, y: yTop + 14.5 * s, z: cz + 2 * s };
      addBox(faces, cx + 16 * s, yTop + 7.5 * s, cz + 2 * s, pw * 0.24, 14.5 * s, 3.4 * s, 'accent', 3, {
        pivot: wingPivot,
        rx: 0.22,
        ry: -0.38,
      });
      break;
    }

    case 'intel_radar': {
      // Stepped telemetry tower + vertical signal mast + tilted parabolic dish + concentric wave arcs
      addFrustum(faces, cx, yTop, cz, 12.5 * s, 9.5 * s, 7.5 * s, 8, Math.PI / 8, 'body', 2);
      addFrustum(faces, cx, yTop + 7.5 * s, cz, 2.8 * s, 2.2 * s, 11.5 * s, 6, 0, 'trim', 2);
      const dishPivot = { x: cx, y: yTop + 20 * s, z: cz };
      const dishRot = { pivot: dishPivot, rx: -0.44, ry: spinAngle * 0.4 - 0.3 };
      addFrustum(faces, cx, yTop + 17.5 * s, cz, 3 * s, 14.2 * s, 6.2 * s, 8, 0, 'body', 3, dishRot);
      addFrustum(faces, cx, yTop + 23.6 * s, cz, 10.2 * s, 10.2 * s, 0.8 * s, 8, 0, 'trim', 3, dishRot);
      addFrustum(faces, cx, yTop + 24.2 * s, cz, 2.0 * s, 0.4 * s, 6.8 * s, 6, 0, 'accent', 3, dishRot);
      // Concentric signal wave rings hovering ahead of dish
      wires.push(
        {
          pts: makeCircleRing(cx, yTop + 28 * s, cz, 8.5 * s, 8.5 * s, 16, 0, dishRot),
          closed: true,
          tone: 'accent',
          width: 1.25,
          partOrder: 3,
        },
        {
          pts: makeCircleRing(cx, yTop + 31.5 * s, cz, 12.5 * s, 12.5 * s, 16, 0, dishRot),
          closed: true,
          tone: 'muted',
          width: 0.95,
          partOrder: 3,
        },
      );
      break;
    }

    case 'strategy_lab': {
      // 4-seat simulation balance-beam console with fulcrum pillar & twin calibration weight cylinders
      addBox(faces, cx, yTop, cz, pw * 0.56, 5.2 * s, pd * 0.48, 'body', 2);
      addFrustum(faces, cx, yTop + 5.2 * s, cz, 5.5 * s, 3.6 * s, 15.5 * s, 6, 0, 'trim', 2);
      // Cantilevered horizontal balance beam
      const beamPivot = { x: cx, y: yTop + 20.5 * s, z: cz };
      const beamRot = { pivot: beamPivot, rz: 0.08 };
      addBox(faces, cx, yTop + 19.2 * s, cz, pw * 0.72, 2.8 * s, 4.5 * s, 'accent', 3, beamRot);
      // Twin stepped calibration weight cylinders suspended on each side
      addFrustum(faces, cx - pw * 0.3, yTop + 10.5 * s, cz, 6.8 * s, 6.8 * s, 7.5 * s, 8, 0, 'body', 3);
      addFrustum(faces, cx + pw * 0.3, yTop + 13.0 * s, cz, 6.8 * s, 6.8 * s, 7.5 * s, 8, 0, 'body', 3);
      wires.push(
        {
          pts: [
            { x: cx - pw * 0.3, y: yTop + 19.2 * s, z: cz },
            { x: cx - pw * 0.3, y: yTop + 17.8 * s, z: cz },
          ],
          tone: 'muted',
          width: 1.2,
          partOrder: 3,
        },
        {
          pts: [
            { x: cx + pw * 0.3, y: yTop + 21.8 * s, z: cz },
            { x: cx + pw * 0.3, y: yTop + 20.2 * s, z: cz },
          ],
          tone: 'muted',
          width: 1.2,
          partOrder: 3,
        },
      );
      break;
    }

    case 'report_press': {
      // Bespoke architectural printing press with paper feed drum & cascading output sheet tray (「推广流程」)
      addBox(faces, cx - 12 * s, yTop, cz, 24 * s, 16.5 * s, pd * 0.58, 'body', 2);
      // Horizontal paper feed roller drum atop the press housing
      addFrustum(faces, cx - 12 * s, yTop + 16.5 * s, cz, 6.2 * s, 6.2 * s, 16 * s, 8, 0, 'accent', 3, {
        pivot: { x: cx - 12 * s, y: yTop + 21.5 * s, z: cz },
        rx: Math.PI / 2,
      });
      // Right output tray + 3 cascading report sheets
      addBox(faces, cx + 15 * s, yTop, cz, 20 * s, 4.8 * s, pd * 0.54, 'trim', 2);
      addBox(faces, cx + 14 * s, yTop + 5.0 * s, cz + 2 * s, 16 * s, 2.1 * s, 18 * s, 'body', 3);
      addBox(faces, cx + 16 * s, yTop + 7.8 * s, cz - 1 * s, 16 * s, 2.1 * s, 18 * s, 'body', 3);
      addBox(faces, cx + 18 * s, yTop + 10.6 * s, cz - 4 * s, 16 * s, 2.0 * s, 18 * s, 'accent', 3);
      break;
    }

    case 'delivery_beacon': {
      // Tall signal relay spire with 3 stacked broadcast rings & apex finial
      addFrustum(faces, cx, yTop, cz, 12.5 * s, 8.5 * s, 6.5 * s, 8, Math.PI / 8, 'body', 2);
      addFrustum(faces, cx, yTop + 6.5 * s, cz, 4.2 * s, 1.4 * s, 23 * s, 6, 0, 'trim', 2);
      addFrustum(faces, cx, yTop + 29.5 * s, cz, 3.2 * s, 0, 4.5 * s, 6, 0, 'accent', 3);
      // 3 stacked broadcast halo rings climbing the spire
      for (const [ry, rad, isTop] of [
        [yTop + 13 * s, 14.5 * s, false],
        [yTop + 19.5 * s, 11.2 * s, false],
        [yTop + 25.5 * s, 7.6 * s, true],
      ] as const) {
        wires.push({
          pts: makeCircleRing(cx, ry, cz, rad, rad * 0.88, 22, spinAngle),
          closed: true,
          tone: isTop ? 'accent' : 'muted',
          width: isTop ? 1.7 : 1.2,
          partOrder: 3,
        });
      }
      break;
    }

    case 'research_rsi_orbit': {
      // Central research spindle surrounded by dual tilted intersecting orbital rings
      addFrustum(faces, cx, yTop, cz, 9 * s, 7.5 * s, 21 * s, 8, Math.PI / 8, 'body', 2);
      addFrustum(faces, cx, yTop + 21 * s, cz, 6 * s, 6 * s, 3 * s, 8, Math.PI / 8, 'accent', 3);
      const rotorPivot = { x: cx, y: yTop + 13.5 * s, z: cz };
      wires.push(
        {
          pts: makeCircleRing(cx, yTop + 12 * s, cz, 21.5 * s, 16.5 * s, 28, spinAngle, {
            pivot: rotorPivot,
            rx: -0.22,
            rz: -0.18,
          }),
          closed: true,
          tone: 'accent',
          width: 1.9,
          partOrder: 3,
        },
        {
          pts: makeCircleRing(cx, yTop + 15 * s, cz, 17.5 * s, 14 * s, 24, -spinAngle * 1.2, {
            pivot: rotorPivot,
            rx: 0.36,
            rz: 0.24,
          }),
          closed: true,
          tone: 'glow',
          width: 1.45,
          partOrder: 3,
        },
      );
      for (const offset of [0, Math.PI]) {
        const a = spinAngle + offset;
        addBox(faces, cx + Math.cos(a) * 20.5 * s, yTop + 10.5 * s, cz + Math.sin(a) * 15.5 * s, 3.8 * s, 3.4 * s, 3.8 * s, 'accent', 3);
      }
      break;
    }

    case 'ops_gauge': {
      // Precision analog barometer / oscilloscope instrument housing with recessed dial face & needle
      addBox(faces, cx, yTop, cz, pw * 0.64, 15.5 * s, pd * 0.54, 'body', 2);
      addBox(faces, cx, yTop + 15.5 * s, cz, pw * 0.56, 3.5 * s, pd * 0.46, 'trim', 3);
      // Front recessed gauge dial window
      const dialZ = cz - pd * 0.27 - 0.8 * s;
      const dialY = yTop + 8.2 * s;
      addBox(faces, cx, yTop + 3.2 * s, dialZ, pw * 0.46, 10.2 * s, 1.4 * s, 'screen', 3);
      // Crisp semi-circular gauge arc + needle wire across the instrument front
      const arcPts: Vec3[] = [];
      for (let k = 0; k <= 10; k += 1) {
        const ang = Math.PI + (k / 10) * Math.PI;
        arcPts.push({
          x: cx + Math.cos(ang) * 9.5 * s,
          y: dialY - 1.5 * s - Math.sin(ang) * 5.8 * s,
          z: dialZ - 0.9 * s,
        });
      }
      wires.push(
        { pts: arcPts, tone: 'muted', width: 1.15, partOrder: 3 },
        {
          pts: [
            { x: cx, y: dialY - 1.5 * s, z: dialZ - 1.0 * s },
            { x: cx + 5.8 * s, y: dialY + 3.6 * s, z: dialZ - 1.0 * s },
          ],
          tone: 'accent',
          width: 1.65,
          partOrder: 3,
        },
      );
      break;
    }

    case 'provider_rack': {
      // Compact 3-blade vented server rack stack with horizontal LED louver lines
      const rw = pw * 0.62;
      const rd = pd * 0.56;
      addBox(faces, cx, yTop, cz, rw, 5.5 * s, rd, 'body', 2);
      addBox(faces, cx, yTop + 6.8 * s, cz, rw, 5.5 * s, rd, 'body', 2);
      addBox(faces, cx, yTop + 13.6 * s, cz, rw, 5.5 * s, rd, 'body', 3);
      addBox(faces, cx, yTop + 19.2 * s, cz, rw * 0.72, 2.0 * s, rd * 0.72, 'accent', 3);
      break;
    }

    default: {
      // Clean architectural studio pavilion with recessed skylight lantern
      addBox(faces, cx, yTop, cz, pw * 0.58, 16 * s, pd * 0.54, 'body', 2);
      addBox(faces, cx, yTop + 16 * s, cz, pw * 0.38, 4.2 * s, pd * 0.36, 'accent', 3);
      break;
    }
  }

  return { faces, wires };
}

// ── 3D Rounded Orthogonal Architectural Conduit Sampler ──

function sampleRoundedPolyline3D(waypoints: Vec3[], cornerRadius: number, stepsPerCorner = 5): Vec3[] {
  if (waypoints.length <= 2) return waypoints;
  const out: Vec3[] = [waypoints[0]];

  for (let i = 1; i < waypoints.length - 1; i += 1) {
    const prev = waypoints[i - 1];
    const curr = waypoints[i];
    const next = waypoints[i + 1];

    const v1 = { x: prev.x - curr.x, y: prev.y - curr.y, z: prev.z - curr.z };
    const v2 = { x: next.x - curr.x, y: next.y - curr.y, z: next.z - curr.z };
    const l1 = Math.hypot(v1.x, v1.y, v1.z);
    const l2 = Math.hypot(v2.x, v2.y, v2.z);

    if (l1 < 1e-3 || l2 < 1e-3) {
      out.push(curr);
      continue;
    }

    const r = Math.min(cornerRadius, l1 * 0.42, l2 * 0.42);
    const pStart = {
      x: curr.x + (v1.x / l1) * r,
      y: curr.y + (v1.y / l1) * r,
      z: curr.z + (v1.z / l1) * r,
    };
    const pEnd = {
      x: curr.x + (v2.x / l2) * r,
      y: curr.y + (v2.y / l2) * r,
      z: curr.z + (v2.z / l2) * r,
    };

    for (let s = 0; s <= stepsPerCorner; s += 1) {
      const t = s / stepsPerCorner;
      const u = 1 - t;
      out.push({
        x: u * u * pStart.x + 2 * u * t * curr.x + t * t * pEnd.x,
        y: u * u * pStart.y + 2 * u * t * curr.y + t * t * pEnd.y,
        z: u * u * pStart.z + 2 * u * t * curr.z + t * t * pEnd.z,
      });
    }
  }

  out.push(waypoints[waypoints.length - 1]);
  return out;
}

function evalPolyline3D(samples: Vec3[], t: number): Vec3 {
  if (samples.length === 0) return { x: 0, y: 0, z: 0 };
  if (samples.length === 1) return samples[0];
  const clamped = Math.max(0, Math.min(1, t));
  let totalLen = 0;
  const segLens: number[] = [];
  for (let i = 0; i < samples.length - 1; i += 1) {
    const a = samples[i];
    const b = samples[i + 1];
    const d = Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
    segLens.push(d);
    totalLen += d;
  }
  if (totalLen < 1e-4) return samples[0];
  let targetDist = clamped * totalLen;
  for (let i = 0; i < segLens.length; i += 1) {
    const d = segLens[i];
    if (targetDist <= d || i === segLens.length - 1) {
      const localT = d > 1e-4 ? Math.max(0, Math.min(1, targetDist / d)) : 0;
      const a = samples[i];
      const b = samples[i + 1];
      return {
        x: a.x + (b.x - a.x) * localT,
        y: a.y + (b.y - a.y) * localT,
        z: a.z + (b.z - a.z) * localT,
      };
    }
    targetDist -= d;
  }
  return samples[samples.length - 1];
}

function shortStageLabel(code: string, title: string): string {
  const upper = code.trim().toUpperCase();
  if (upper === 'L5') return '交付';
  if (upper === 'L4') return '应用';
  if (upper === 'L3') return '编排';
  if (upper === 'L2') return '治理';
  if (upper === 'L1') return '数据';
  if (upper === 'D4') return '入口';
  if (upper === 'D3') return '调度';
  if (upper === 'D2') return '存储';
  if (upper === 'D1') return '数据源';
  const clean = title.replace(/[（(].*?[)）]/g, '').replace(/层$/, '').trim();
  return clean.length > 4 ? clean.slice(0, 4) : clean;
}

function getTierColor(
  code: string,
  layerIndex: number,
  totalLayers: number,
  palette: PaletteTokens,
): RgbTuple {
  const upper = code.toUpperCase();
  if (upper === 'L1' || upper === 'D1') return palette.chart;
  if (upper === 'L5' || upper === 'D4') return palette.success;
  if (upper === 'L3' || upper === 'D3') return palette.accent;
  if (upper === 'L2' || upper === 'D2') return palette.warning;
  if (totalLayers <= 1) return palette.accent;
  if (layerIndex === 0) return palette.chart;
  if (layerIndex === totalLayers - 1) return palette.success;
  if (layerIndex === 1) return palette.warning;
  return palette.accent;
}

export function Architecture3DCanvas({
  topology,
  visibleEdges,
  selectedNodeId,
  hoveredNodeId,
  demoActiveNodeId,
  demoVisitedNodeIds,
  demoVisitedEdgeIds,
  diffAddedNodeIds,
  diffChangedNodeIds,
  liveSignalsRef,
  liveNodeHitIds,
  onHoverNode,
  onSelectNode,
  onDrillDownNode,
  onInspectNode,
  pipeGates,
  selectedGateId,
  onSelectGate,
  onHoverGate,
  diffCompareActive,
  diffAddedEdgeIds,
  pins,
  pinMode,
  onPinTarget,
  onContextPinTarget,
  activeJourneyNotice,
  traceNodeIds,
  traceEdgeIds,
  liveBrief,
  linkedHoverNodeId,
  blastRadius,
  commitHighlightIds,
  slowEdges,
  resetNonce,
  onCameraDirtyChange,
}: Architecture3DCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hitRegionsRef = useRef<HitRegion[]>([]);
  const gateHitRegionsRef = useRef<GateHitRegion[]>([]);
  const tierLabelHitRegionsRef = useRef<TierLabelHitRegion[]>([]);
  const infoHitRegionRef = useRef<{ nodeId: string; x: number; y: number; r: number } | null>(null);
  const dragRef = useRef<{
    active: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    yaw0: number;
    pitch0: number;
  }>({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
    yaw0: DEFAULT_CAMERA.yaw,
    pitch0: DEFAULT_CAMERA.pitch,
  });

  const cameraRef = useRef({
    yaw: DEFAULT_CAMERA.yaw,
    pitch: DEFAULT_CAMERA.pitch,
    zoom: DEFAULT_CAMERA.zoom,
    targetYaw: DEFAULT_CAMERA.yaw,
    targetPitch: DEFAULT_CAMERA.pitch,
    targetZoom: DEFAULT_CAMERA.zoom,
  });
  const fitRef = useRef<{ ready: boolean; scale: number; originX: number; originY: number }>({
    ready: false,
    scale: 1,
    originX: 560,
    originY: 300,
  });

  const [size, setSize] = useState({ width: 1120, height: 600 });
  const [cameraMoved, setCameraMoved] = useState(false);
  const [hoveredGateId, setHoveredGateId] = useState<string | null>(null);
  const [hoveredInfoNodeId, setHoveredInfoNodeId] = useState<string | null>(null);
  const [focusedLayerIndex, setFocusedLayerIndex] = useState<number | null>(null);
  const [hoveredLayerIndex, setHoveredLayerIndex] = useState<number | null>(null);
  const lastResetNonceRef = useRef<number>(resetNonce ?? 0);

  const syncCameraMoved = (sliceOverride?: number | null) => {
    const cam = cameraRef.current;
    const activeSlice = sliceOverride !== undefined ? sliceOverride : focusedLayerIndex;
    const moved =
      activeSlice !== null ||
      Math.abs(cam.targetYaw - DEFAULT_CAMERA.yaw) > 0.015 ||
      Math.abs(cam.targetPitch - DEFAULT_CAMERA.pitch) > 0.015 ||
      Math.abs(cam.targetZoom - DEFAULT_CAMERA.zoom) > 0.015;
    setCameraMoved((prev) => (prev === moved ? prev : moved));
  };

  const resetCamera = () => {
    cameraRef.current.targetYaw = DEFAULT_CAMERA.yaw;
    cameraRef.current.targetPitch = DEFAULT_CAMERA.pitch;
    cameraRef.current.targetZoom = DEFAULT_CAMERA.zoom;
    setFocusedLayerIndex(null);
    setCameraMoved(false);
  };

  useEffect(() => {
    if (typeof resetNonce === 'number' && resetNonce > 0 && resetNonce !== lastResetNonceRef.current) {
      lastResetNonceRef.current = resetNonce;
      resetCamera();
    }
  }, [resetNonce]);

  useEffect(() => {
    onCameraDirtyChange?.(cameraMoved || focusedLayerIndex !== null);
  }, [onCameraDirtyChange, cameraMoved, focusedLayerIndex]);

  const toggleSliceLayer = (layerIndex: number) => {
    if (focusedLayerIndex === layerIndex) {
      resetCamera();
      return;
    }
    setFocusedLayerIndex(layerIndex);
    cameraRef.current.targetYaw = DEFAULT_CAMERA.yaw;
    cameraRef.current.targetPitch = 0.52;
    cameraRef.current.targetZoom = 1.28;
    setCameraMoved(true);
  };

  // Measure responsive viewport container
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const update = () => {
      setSize({
        width: Math.max(600, Math.round(el.clientWidth)),
        height: Math.max(440, Math.round(el.clientHeight)),
      });
    };
    update();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Non-passive wheel listener for smooth zoom without scrolling the outer page
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onNativeWheel = (e: WheelEvent) => {
      e.preventDefault();
      const factor = e.deltaY > 0 ? 0.93 : 1.07;
      cameraRef.current.targetZoom = Math.max(0.62, Math.min(1.85, cameraRef.current.targetZoom * factor));
      syncCameraMoved();
    };
    canvas.addEventListener('wheel', onNativeWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', onNativeWheel);
  }, []);

  // Terraced Isometric Campus Layout (sweeps broadly across full 16:9 canvas with zero empty corner triangles!)
  const layout3D = useMemo(() => {
    const stageOrderBottomUp = [...topology.stages].reverse();
    const floorCount = Math.max(stageOrderBottomUp.length, 1);

    const floorBuckets = stageOrderBottomUp.map((stage) => ({
      stage,
      nodes: topology.nodes.filter((n) => n.stage === stage.id),
    }));
    const maxNodesPerFloor = Math.max(...floorBuckets.map((b) => b.nodes.length), 1);
    const isMacroSpacious =
      topology.nodes.length <= 11 && (maxNodesPerFloor <= 2 || (floorCount <= 2 && maxNodesPerFloor <= 3));

    const baseSpacing = floorCount <= 2 ? 116 : floorCount <= 4 ? 108 : isMacroSpacious ? 102 : 98;
    // Permanent widescreen expanded tier spacing (156+ units) so all 5 layers fill the stage edge-to-edge
    const floorSpacing = Math.max(baseSpacing + 46, 156);
    const baseOffset = -((floorCount - 1) * floorSpacing) / 2;
    const slabW = isMacroSpacious ? 760 : maxNodesPerFloor >= 5 ? 1060 : maxNodesPerFloor >= 4 ? 1020 : 860;
    const slabD = isMacroSpacious ? 220 : maxNodesPerFloor >= 4 ? 250 : 230;

    // Counter-diagonal terraced campus shift: tiers step back into +Z while staying horizontally centered in screen X!
    const terraceStepZ = floorCount <= 2 ? 22 : 34;
    const tanDefaultYaw = Math.tan(DEFAULT_CAMERA.yaw);

    const floors = floorBuckets.map((bucket, idx) => {
      const centeredIdx = idx - (floorCount - 1) / 2;
      const shiftZ = centeredIdx * terraceStepZ;
      const shiftX = shiftZ * tanDefaultYaw;
      return {
        stage: bucket.stage,
        layerIndex: idx,
        y: baseOffset + idx * floorSpacing,
        shiftX,
        shiftZ,
        w: slabW,
        d: slabD,
      };
    });

    const placements: ApparatusPlacement[] = [];
    const placementMap = new Map<string, ApparatusPlacement>();

    for (let fi = 0; fi < floors.length; fi += 1) {
      const floor = floors[fi];
      const floorNodes = floorBuckets[fi].nodes;
      const count = Math.max(floorNodes.length, 1);

      const edgeMargin = isMacroSpacious ? 100 : count >= 5 ? 46 : count === 4 ? 52 : 70;
      const spanX = Math.max(0, slabW - edgeMargin * 2);
      const rowPhase = fi % 2 === 0 ? 1 : -1;

      for (let i = 0; i < floorNodes.length; i += 1) {
        const node = floorNodes[i];
        const archetype = getNodeVisualArchetype(node);
        const bespokeKind = getNodeBespokeKind(node);
        const visualScale = getNodeVisualScale(node);
        const gravity = getNodeGravityTier(node);

        const frac = count === 1 ? 0.5 : i / (count - 1);
        const cx = floor.shiftX + (count === 1 ? 0 : -spanX / 2 + frac * spanX);
        const localStaggerZ =
          count === 1
            ? 0
            : count === 2
              ? (i === 0 ? -16 : 16) * rowPhase
              : count === 3
                ? (i === 1 ? 20 : -16) * rowPhase
                : (i % 2 === 0 ? -22 : 22) * rowPhase;
        const cz = floor.shiftZ + localStaggerZ;

        const gravityMul = gravity === 'anchor' ? 1.12 : gravity === 'flank' ? 0.9 : 1.0;
        const macroBoost = isMacroSpacious ? 1.12 : 1.0;
        const densityCompress = count >= 5 ? 0.88 : 1.0;
        const scaleFactor = gravityMul * macroBoost * densityCompress;

        const plinthW = 102 * scaleFactor;
        const plinthD = 68 * scaleFactor;
        const plinthH = gravity === 'anchor' ? 8.5 : gravity === 'flank' ? 6.2 : 7.4;
        const apparatusScale = 1.08 * scaleFactor;
        const totalH = plinthH + 28 * apparatusScale;

        const placement: ApparatusPlacement = {
          node,
          archetype,
          bespokeKind,
          visualScale,
          gravity,
          cx,
          baseY: floor.y,
          cz,
          plinthW,
          plinthH,
          plinthD,
          apparatusScale,
          totalH,
          layerIndex: floor.layerIndex,
        };
        placements.push(placement);
        placementMap.set(node.id, placement);
      }
    }

    return { floors, placements, placementMap, slabW, slabD, floorSpacing, isMacroSpacious };
  }, [topology]);

  // Pre-compute Live Pod operational statuses from liveBrief (Direction 3)
  const podStatusMap = useMemo(() => {
    const map = new Map<string, NodePodStatus>();
    if (!liveBrief) return map;
    for (const node of topology.nodes) {
      map.set(node.id, buildNodePodStatus(node, liveBrief));
    }
    return map;
  }, [topology.nodes, liveBrief]);

  // Compute active focus lineage (End-to-End Trace Spotlight > Selected Lock > Hover Causal Chain > Demo)
  const hasTrace = Boolean(traceNodeIds && traceNodeIds.size > 0);
  const focusNodeId = selectedNodeId || hoveredNodeId || demoActiveNodeId || null;
  const { highlightedNodes, highlightedEdges } = useMemo(() => {
    const nodes = new Set<string>();
    const edges = new Set<string>();
    if (hasTrace && traceNodeIds) {
      for (const n of traceNodeIds) nodes.add(n);
      if (traceEdgeIds) {
        for (const e of traceEdgeIds) edges.add(e);
      }
      if (focusNodeId) {
        nodes.add(focusNodeId);
        for (const edge of visibleEdges) {
          if (edge.source === focusNodeId || edge.target === focusNodeId) {
            edges.add(edge.id);
            nodes.add(edge.source);
            nodes.add(edge.target);
          }
        }
      }
      return { highlightedNodes: nodes, highlightedEdges: edges };
    }
    if (demoVisitedNodeIds.size > 0) {
      for (const n of demoVisitedNodeIds) nodes.add(n);
      for (const e of demoVisitedEdgeIds) edges.add(e);
      return { highlightedNodes: nodes, highlightedEdges: edges };
    }
    if (!focusNodeId) return { highlightedNodes: nodes, highlightedEdges: edges };
    nodes.add(focusNodeId);
    for (const edge of visibleEdges) {
      if (edge.source === focusNodeId || edge.target === focusNodeId) {
        edges.add(edge.id);
        nodes.add(edge.source);
        nodes.add(edge.target);
      }
    }
    return { highlightedNodes: nodes, highlightedEdges: edges };
  }, [focusNodeId, visibleEdges, demoVisitedNodeIds, demoVisitedEdgeIds, hasTrace, traceNodeIds, traceEdgeIds]);

  const hasFocus = highlightedNodes.size > 0;

  // Build strictly 30° isometric orthogonal 3D conduits (ONLY X, Y, or Z changes per segment; zero diagonals!)
  const conduits3D = useMemo<Conduit3D[]>(() => {
    const hw = layout3D.slabW / 2;
    const result: Conduit3D[] = [];
    const sameFloorLaneCounts = new Map<number, number>();
    const floorMaxRearZ = new Map<number, number>();
    for (const p of layout3D.placements) {
      const rear = p.cz + p.plinthD * 0.5;
      floorMaxRearZ.set(p.layerIndex, Math.max(floorMaxRearZ.get(p.layerIndex) ?? rear, rear));
    }

    for (let idx = 0; idx < visibleEdges.length; idx += 1) {
      const edge = visibleEdges[idx];
      const src = layout3D.placementMap.get(edge.source);
      const dst = layout3D.placementMap.get(edge.target);
      if (!src || !dst) continue;

      const isRsiFeedback = edge.kind === 'rsi_feedback' && src.layerIndex >= dst.layerIndex;
      let waypoints: Vec3[];

      if (isRsiFeedback) {
        // Strictly orthogonal right-hand exterior RSI trunk aligned cleanly to the terraced campus outer rim
        const maxShiftX = Math.max(...layout3D.floors.map((f) => f.shiftX), 0);
        const outerX = maxShiftX + hw + 44;
        const outerZ = (src.cz + dst.cz) / 2;
        const start: Vec3 = { x: src.cx + src.plinthW * 0.48, y: src.baseY + src.plinthH * 0.75, z: src.cz };
        const end: Vec3 = { x: dst.cx + dst.plinthW * 0.48, y: dst.baseY + dst.plinthH * 0.75, z: dst.cz };
        waypoints = [
          start,
          { x: outerX, y: start.y, z: start.z },
          { x: outerX, y: start.y, z: outerZ },
          { x: outerX, y: end.y, z: outerZ },
          { x: outerX, y: end.y, z: end.z },
          end,
        ];
      } else if (src.layerIndex === dst.layerIndex) {
        // Strictly rear-aisle orthogonal pipe BEHIND all pedestals on this tier (NEVER crosses front labels!)
        const laneIdx = sameFloorLaneCounts.get(src.layerIndex) ?? 0;
        sameFloorLaneCounts.set(src.layerIndex, laneIdx + 1);
        const deckY = src.baseY + 2.8;
        const srcRearZ = src.cz + src.plinthD * 0.52;
        const dstRearZ = dst.cz + dst.plinthD * 0.52;
        const rearAisleZ = (floorMaxRearZ.get(src.layerIndex) ?? Math.max(srcRearZ, dstRearZ)) + 28 + laneIdx * 10;
        waypoints = [
          { x: src.cx, y: deckY, z: srcRearZ },
          { x: src.cx, y: deckY, z: rearAisleZ },
          { x: dst.cx, y: deckY, z: rearAisleZ },
          { x: dst.cx, y: deckY, z: dstRearZ },
        ];
      } else {
        // Strictly axis-aligned orthogonal cross-tier riser behind rear terrace corridor (zero front-text crossing!)
        const goingUp = dst.layerIndex > src.layerIndex;
        const srcPortZ = src.cz + src.plinthD * 0.5;
        const dstPortZ = dst.cz + dst.plinthD * 0.5;
        const startY = goingUp ? src.baseY + src.plinthH : src.baseY - 4;
        const endY = goingUp ? dst.baseY - 3 : dst.baseY + dst.plinthH;
        const laneOffset = ((idx % 4) - 1.5) * 5;
        const midY = src.baseY + (dst.baseY - src.baseY) * (goingUp ? 0.54 : 0.46) + laneOffset * 0.5;
        const rearCorridorZ = Math.max(srcPortZ, dstPortZ) + 18 + (idx % 3) * 8;
        waypoints = [
          { x: src.cx, y: startY, z: srcPortZ },
          { x: src.cx, y: midY, z: srcPortZ },
          { x: src.cx, y: midY, z: rearCorridorZ },
          { x: dst.cx, y: midY, z: rearCorridorZ },
          { x: dst.cx, y: midY, z: dstPortZ },
          { x: dst.cx, y: endY, z: dstPortZ },
        ];
      }

      const samples = sampleRoundedPolyline3D(waypoints, isRsiFeedback ? 18 : 11, 5);
      result.push({
        edge,
        samples,
        isRsiFeedback,
        srcLayer: src.layerIndex,
        dstLayer: dst.layerIndex,
      });
    }

    return result;
  }, [visibleEdges, layout3D]);

  // Stable view signature so live telemetry polls (same stages) preserve 3D Floor Slice focus & camera spring
  const stageSignature = `${topology.scope ?? 'system'}:${topology.parent_node?.id ?? ''}:${topology.stages.map((s) => s.id).join('|')}`;

  useEffect(() => {
    fitRef.current.ready = false;
  }, [stageSignature, size.width, size.height]);

  useEffect(() => {
    cameraRef.current.targetYaw = DEFAULT_CAMERA.yaw;
    cameraRef.current.targetPitch = DEFAULT_CAMERA.pitch;
    cameraRef.current.targetZoom = DEFAULT_CAMERA.zoom;
    setFocusedLayerIndex(null);
    setHoveredLayerIndex(null);
    setCameraMoved(false);
  }, [stageSignature]);

  // Main 60fps Architectural 3D Render Loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(size.width * dpr);
    canvas.height = Math.round(size.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const reduced = isReducedMotion();
    let rafId = 0;
    let tick = 0;
    let demoWaveT = 0;

    const unresolvedPins = (pins ?? []).filter((p) => !p.resolved);
    const activePipeGates = pipeGates ?? [];
    const addedEdges = diffAddedEdgeIds ?? new Set<string>();
    const hasBlast = Boolean(blastRadius);
    const blastNodeSet = new Set<string>();
    if (blastRadius) {
      blastNodeSet.add(blastRadius.sourceNodeId);
      for (const id of blastRadius.directIds) blastNodeSet.add(id);
      for (const id of blastRadius.indirectIds) blastNodeSet.add(id);
    }
    const blastEdgeSet = blastRadius?.edgeIds ?? new Set<string>();
    const hasCommitHighlight = Boolean(commitHighlightIds && commitHighlightIds.size > 0);
    const slowEdgeMap = new Map<string, ArchitectureSlowEdge>();
    if (slowEdges) {
      for (const se of slowEdges) {
        if (se.max_ms >= 2000) {
          slowEdgeMap.set(`${se.source}__${se.target}`, se);
        }
      }
    }

    const drawFrame = () => {
      tick += 1;
      const palette = readPalette();
      const { dark } = palette;

      const cam = cameraRef.current;
      const damp = reduced ? 1 : 0.14;
      cam.yaw += (cam.targetYaw - cam.yaw) * damp;
      cam.pitch += (cam.targetPitch - cam.pitch) * damp;
      cam.zoom += (cam.targetZoom - cam.zoom) * damp;

      // Exact native RWB var(--canvas) ground in both light & dark modes (zero separate background tint!)
      const paperGround = palette.canvas;
      const sageSuccess = dark ? palette.success : mixRgb(palette.success, palette.text, 0.22);
      const vermilionDanger = dark ? palette.danger : mixRgb(palette.danger, palette.warning, 0.16);
      const brassWarning = dark ? palette.warning : mixRgb(palette.warning, palette.text, 0.22);

      const { width, height } = size;
      // Clear cleanly to native RWB var(--canvas) — zero separate beige/yellow tint, zero fog!
      ctx.clearRect(0, 0, width, height);

      const hw = layout3D.slabW / 2;
      const hd = layout3D.slabD / 2;
      const yMin = layout3D.floors[0]?.y ?? -180;
      const yMax = layout3D.floors[layout3D.floors.length - 1]?.y ?? 180;

      // True Dynamic Projected Bounding-Box Auto-Fit (all 5 spacious tiers + labels cleanly framed, zero clipping)
      const hasAnyRsiConduit = conduits3D.some((c) => c.isRsiFeedback);
      let rawMinX = Infinity;
      let rawMaxX = -Infinity;
      let rawMinY = Infinity;
      let rawMaxY = -Infinity;
      const includeRawPoint = (v: Vec3) => {
        const r = projectRaw(v, cam.yaw, cam.pitch);
        if (r.sx < rawMinX) rawMinX = r.sx;
        if (r.sx > rawMaxX) rawMaxX = r.sx;
        if (r.sy < rawMinY) rawMinY = r.sy;
        if (r.sy > rawMaxY) rawMaxY = r.sy;
      };

      if (layout3D.placements.length > 0) {
        for (const p of layout3D.placements) {
          const py = p.baseY;
          const phw = p.plinthW / 2;
          const phd = p.plinthD / 2;
          includeRawPoint({ x: p.cx - phw, y: py - 12, z: p.cz - phd - 10 });
          includeRawPoint({ x: p.cx + phw, y: py - 12, z: p.cz - phd - 10 });
          includeRawPoint({ x: p.cx - phw, y: py + p.totalH + 2, z: p.cz + phd });
          includeRawPoint({ x: p.cx + phw, y: py + p.totalH + 2, z: p.cz + phd });
        }
      } else {
        includeRawPoint({ x: -hw, y: yMin, z: -hd });
        includeRawPoint({ x: hw, y: yMax + 40, z: hd });
      }
      // Include terraced left tier elevation anchors & right RSI trunk in exact projected bounds
      for (const fl of layout3D.floors) {
        const fy = fl.y;
        includeRawPoint({ x: fl.shiftX - hw - 48, y: fy, z: fl.shiftZ });
        if (hasAnyRsiConduit) {
          includeRawPoint({ x: fl.shiftX + hw + 44, y: fy, z: fl.shiftZ });
        }
      }

      const rawSpanX = Math.max(180, rawMaxX - rawMinX);
      const rawSpanY = Math.max(160, rawMaxY - rawMinY);
      const leftPad = 38;
      const rightPad = hasAnyRsiConduit ? 16 : 10;
      const topPad = 8;
      const botPad = 14;
      const availW = Math.max(260, width - leftPad - rightPad);
      const availH = Math.max(220, height - topPad - botPad);

      const targetAutoScale = Math.max(
        0.68,
        Math.min(2.2, Math.min(availW / rawSpanX, availH / rawSpanY) * 0.995),
      );
      const boxCenterRawX = (rawMinX + rawMaxX) / 2;
      const boxCenterRawY = (rawMinY + rawMaxY) / 2;
      const targetCenterX = leftPad + availW / 2;
      const targetCenterY = topPad + availH / 2;

      // Direction 2: When a single 3D floor slice is focused, smoothly center camera on that terrace
      let focusRawX = boxCenterRawX;
      let focusRawY = boxCenterRawY;
      if (focusedLayerIndex !== null) {
        const slicedFloor = layout3D.floors.find((f) => f.layerIndex === focusedLayerIndex);
        if (slicedFloor) {
          const slicedY = slicedFloor.y + 14;
          const slicedRaw = projectRaw({ x: slicedFloor.shiftX, y: slicedY, z: slicedFloor.shiftZ }, cam.yaw, cam.pitch);
          focusRawX = slicedRaw.sx;
          focusRawY = slicedRaw.sy;
        }
      }

      const targetOriginX = targetCenterX - focusRawX * targetAutoScale * cam.zoom;
      const targetOriginY = targetCenterY - focusRawY * targetAutoScale * cam.zoom;

      if (!fitRef.current.ready || reduced) {
        fitRef.current = {
          ready: true,
          scale: targetAutoScale,
          originX: targetOriginX,
          originY: targetOriginY,
        };
      } else {
        fitRef.current.scale += (targetAutoScale - fitRef.current.scale) * 0.18;
        fitRef.current.originX += (targetOriginX - fitRef.current.originX) * 0.18;
        fitRef.current.originY += (targetOriginY - fitRef.current.originY) * 0.18;
      }

      const effectiveZoom = cam.zoom * fitRef.current.scale;
      const originX = fitRef.current.originX;
      const originY = fitRef.current.originY;
      const proj = (v: Vec3) => projectWithOrigin(v, cam.yaw, cam.pitch, effectiveZoom, originX, originY);

      const drawPoly = (
        pts: ProjectedPoint[],
        fill: string | null,
        stroke: string | null,
        lw = 1,
      ) => {
        ctx.beginPath();
        for (let i = 0; i < pts.length; i += 1) {
          if (i === 0) ctx.moveTo(pts[i].x, pts[i].y);
          else ctx.lineTo(pts[i].x, pts[i].y);
        }
        ctx.closePath();
        if (fill) {
          ctx.fillStyle = fill;
          ctx.fill();
        }
        if (stroke) {
          ctx.strokeStyle = stroke;
          ctx.lineWidth = lw;
          ctx.lineJoin = 'round';
          ctx.stroke();
        }
      };

      // ── 1. Clean Uniform 45° Isometric Diamond Drafting Ground Grid (Zero Fog / Zero Cage) ──
      const groundY = yMin - 24;
      const gridMaxX = hw + 360;
      const gridMaxZ = hd + 320;
      const diagStep = 78;
      const maxSpan = gridMaxX + gridMaxZ;
      ctx.save();
      ctx.strokeStyle = rgba(palette.line, dark ? 0.24 : 0.45);
      ctx.lineWidth = 0.75;
      for (let u = -maxSpan; u <= maxSpan; u += diagStep) {
        const xStart = Math.max(-gridMaxX, u - gridMaxZ);
        const xEnd = Math.min(gridMaxX, u + gridMaxZ);
        if (xEnd > xStart) {
          const pA = proj({ x: xStart, y: groundY, z: u - xStart });
          const pB = proj({ x: xEnd, y: groundY, z: u - xEnd });
          ctx.beginPath();
          ctx.moveTo(pA.x, pA.y);
          ctx.lineTo(pB.x, pB.y);
          ctx.stroke();
        }
        const x2Start = Math.max(-gridMaxX, u - gridMaxZ);
        const x2End = Math.min(gridMaxX, u + gridMaxZ);
        if (x2End > x2Start) {
          const pC = proj({ x: x2Start, y: groundY, z: x2Start - u });
          const pD = proj({ x: x2End, y: groundY, z: x2End - u });
          ctx.beginPath();
          ctx.moveTo(pC.x, pC.y);
          ctx.lineTo(pD.x, pD.y);
          ctx.stroke();
        }
      }
      ctx.restore();

      // Pre-scan live SSE signals so any conduit carrying a real pulse is ALWAYS rendered underneath it
      const activePulseEdgeIds = new Set<string>();
      if (!reduced && liveSignalsRef.current.length > 0) {
        for (const sig of liveSignalsRef.current) {
          const matched =
            conduits3D.find((c) => c.edge.source === sig.sourceId && c.edge.target === sig.targetId) ??
            conduits3D.find((c) => c.edge.source === sig.targetId && c.edge.target === sig.sourceId);
          if (matched) activePulseEdgeIds.add(matched.edge.id);
        }
      }

      const isConduitVisible = (c: Conduit3D): boolean => {
        const isCodeImport = c.edge.kind === 'code_import';
        const isHi = highlightedEdges.has(c.edge.id);
        const isTraced = Boolean(traceEdgeIds && traceEdgeIds.has(c.edge.id));
        const isBlastEdge = hasBlast && blastEdgeSet.has(c.edge.id);
        const isDiffAddedEdge = addedEdges.has(c.edge.id);
        const showDiffEdge = isDiffAddedEdge && (Boolean(diffCompareActive) || addedEdges.size > 0);
        const hasLivePulse = activePulseEdgeIds.has(c.edge.id);
        if (isTraced || isBlastEdge) return true;
        if (isCodeImport && (!hasFocus || !isHi) && !showDiffEdge && !hasLivePulse) return false;
        // Strict Adjacent-Layer Backbone on 5-layer global 19-module view (and macro view):
        // hide skip-layer edges (|Δlayer| >= 2) unless focused, traced, blast-impacted, diff-added, or carrying a real live SSE pulse
        const isGlobalOverview = layout3D.floors.length >= 5 || layout3D.isMacroSpacious;
        const isSkipLayer =
          isGlobalOverview && !c.isRsiFeedback && Math.abs(c.srcLayer - c.dstLayer) >= 2;
        if (isSkipLayer && !(hasFocus && isHi) && !showDiffEdge && !hasLivePulse) return false;
        return true;
      };

      // Helper: render a graded 3D orthogonal architectural conduit pipe
      const drawConduit = (c: Conduit3D, forceHighlightPass: boolean) => {
        if (!isConduitVisible(c)) return;
        const channel = getEdgeChannel(c.edge);
        const isCodeImport = c.edge.kind === 'code_import';
        const isHi = highlightedEdges.has(c.edge.id);
        const isTraced = Boolean(traceEdgeIds && traceEdgeIds.has(c.edge.id));
        const isBlastEdge = hasBlast && blastEdgeSet.has(c.edge.id);
        const isSliceGhostEdge =
          focusedLayerIndex !== null && c.srcLayer !== focusedLayerIndex && c.dstLayer !== focusedLayerIndex;
        const isLinkedEdge = Boolean(
          linkedHoverNodeId && (c.edge.source === linkedHoverNodeId || c.edge.target === linkedHoverNodeId),
        );
        const isDiffAddedEdge = addedEdges.has(c.edge.id);
        const showDiffEdge = isDiffAddedEdge && (Boolean(diffCompareActive) || addedEdges.size > 0);
        const hasLivePulse = activePulseEdgeIds.has(c.edge.id);

        const hasHoverOnlyCausalFocus = Boolean(
          hoveredNodeId &&
            !selectedNodeId &&
            !hasBlast &&
            !hasTrace &&
            !hasCommitHighlight &&
            focusedLayerIndex === null &&
            demoVisitedNodeIds.size === 0,
        );
        const anyDimMode = hasFocus || hasBlast || hasCommitHighlight || focusedLayerIndex !== null;

        if (anyDimMode && !isHi && !isTraced && !isBlastEdge && !c.isRsiFeedback && !showDiffEdge && !hasLivePulse) {
          if (forceHighlightPass) return;
        }
        if (
          forceHighlightPass &&
          !isHi &&
          !isTraced &&
          !isBlastEdge &&
          !isLinkedEdge &&
          !c.isRsiFeedback &&
          !showDiffEdge &&
          !hasLivePulse
        ) {
          return;
        }

        const projected = c.samples.map(proj);
        if (projected.length < 2) return;

        // Direction 6: 92% monochrome silver-graphite in dark mode; warm architectural ink in light mode; surgical accents when active
        const baseColor = showDiffEdge
          ? sageSuccess
          : isBlastEdge
            ? vermilionDanger
            : channel === 'rsi' || c.isRsiFeedback
              ? sageSuccess
              : isCodeImport
                ? palette.muted
                : isTraced || isHi || isLinkedEdge
                  ? palette.accent
                  : channel === 'control'
                    ? dark
                      ? palette.muted
                      : brassWarning
                    : hasLivePulse
                      ? palette.chart
                      : dark
                        ? mixRgb(palette.line, palette.muted, 0.55)
                        : mixRgb(palette.text, palette.muted, 0.42);

        const lineAlpha = showDiffEdge
          ? 0.92
          : isBlastEdge || isTraced || isHi || isLinkedEdge
            ? 1.0
            : isSliceGhostEdge
              ? 0.08
              : hasLivePulse
                ? dark
                  ? 0.65
                  : 0.62
                : channel === 'rsi' || c.isRsiFeedback
                  ? anyDimMode
                    ? hasHoverOnlyCausalFocus
                      ? 0.24
                      : 0.16
                    : dark
                      ? 0.76
                      : 0.78
                  : hasBlast
                    ? 0.08
                    : hasHoverOnlyCausalFocus
                      ? 0.22
                      : hasFocus
                        ? 0.08
                        : hasCommitHighlight
                          ? 0.18
                          : channel === 'control'
                            ? dark
                              ? 0.32
                              : 0.44
                            : dark
                              ? 0.44
                              : 0.56;

        ctx.save();
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';

        const tracePath = () => {
          ctx.beginPath();
          for (let i = 0; i < projected.length; i += 1) {
            if (i === 0) ctx.moveTo(projected[i].x, projected[i].y);
            else ctx.lineTo(projected[i].x, projected[i].y);
          }
        };

        const isTubular = (channel === 'data' || channel === 'rsi' || c.isRsiFeedback) && !isCodeImport;
        if (isTubular) {
          // Direction 2: Double-Walled Physical Tubular 3D Conduit (outer crisp wall + solid inner bore)
          const isLitTube =
            isBlastEdge ||
            isTraced ||
            isHi ||
            isLinkedEdge ||
            showDiffEdge ||
            hasLivePulse ||
            channel === 'rsi' ||
            c.isRsiFeedback;
          const isDimmedTube = isSliceGhostEdge || (anyDimMode && !isLitTube);
          const wallColor = isLitTube
            ? baseColor
            : dark
              ? mixRgb(palette.line, palette.muted, 0.72)
              : mixRgb(palette.text, palette.muted, 0.35);
          const boreColor = isLitTube
            ? dark
              ? mixRgb(palette.canvas, baseColor, 0.55)
              : mixRgb(palette.surface, baseColor, 0.36)
            : dark
              ? mixRgb(palette.canvas, palette.surface, 0.85)
              : palette.surface;

          tracePath();
          ctx.strokeStyle = rgba(
            wallColor,
            isDimmedTube
              ? hasHoverOnlyCausalFocus && !isSliceGhostEdge
                ? 0.22
                : 0.12
              : isLitTube
                ? Math.max(0.8, lineAlpha)
                : dark
                  ? 0.58
                  : 0.66,
          );
          ctx.lineWidth = isBlastEdge || isTraced || isHi || isLinkedEdge || showDiffEdge ? 4.4 : channel === 'rsi' ? 4.0 : 3.6;
          if (showDiffEdge) ctx.setLineDash([6, 4]);
          ctx.stroke();

          ctx.setLineDash([]);
          tracePath();
          ctx.strokeStyle = rgba(
            boreColor,
            isDimmedTube ? (hasHoverOnlyCausalFocus && !isSliceGhostEdge ? 0.24 : 0.14) : 0.96,
          );
          ctx.lineWidth = isBlastEdge || isTraced || isHi || isLinkedEdge || showDiffEdge ? 2.1 : 1.75;
          ctx.stroke();
        } else {
          // Fine dashed control / AST dependency conduit
          tracePath();
          ctx.strokeStyle = rgba(baseColor, lineAlpha);
          ctx.lineWidth = isBlastEdge || isTraced || isHi || isLinkedEdge || showDiffEdge ? 1.8 : 1.1;
          if (showDiffEdge) ctx.setLineDash([6, 4]);
          else if (isCodeImport) ctx.setLineDash([3, 4]);
          else if (channel === 'control' && !isTraced && !isBlastEdge) ctx.setLineDash([4, 4]);
          ctx.stroke();
        }

        // Crisp subtle arrowhead near conduit end
        const tip = projected[projected.length - 1];
        const prev = projected[Math.max(0, projected.length - 2)];
        const ang = Math.atan2(tip.y - prev.y, tip.x - prev.x);
        const arrowLen = isHi ? 6.5 : 5;
        if (lineAlpha >= 0.2) {
          ctx.setLineDash([]);
          ctx.fillStyle = rgba(baseColor, Math.min(1, lineAlpha + 0.15));
          ctx.beginPath();
          ctx.moveTo(tip.x, tip.y);
          ctx.lineTo(tip.x - arrowLen * Math.cos(ang - 0.42), tip.y - arrowLen * Math.sin(ang - 0.42));
          ctx.lineTo(tip.x - arrowLen * Math.cos(ang + 0.42), tip.y - arrowLen * Math.sin(ang + 0.42));
          ctx.closePath();
          ctx.fill();
        }
        ctx.restore();
      };

      // Planned label metadata for guaranteed zero-collision 2D repulsion pass (Direction 3)
      interface PlannedLabel {
        nodeId: string;
        gravity: NodeGravityTier;
        titleText: string;
        subLabel: string | null;
        isFocusedNode: boolean;
        isHighlighted: boolean;
        statusTint: RgbTuple | null;
        titleFontPx: number;
        subFontPx: number;
        baseAnchorX: number;
        baseAnchorY: number;
        x: number;
        y: number;
        w: number;
        h: number;
      }

      const plannedLabels: PlannedLabel[] = [];
      const modelBoxes: Array<{ nodeId: string; minX: number; maxX: number; minY: number; maxY: number }> = [];

      const queueApparatusLabel = (
        placement: ApparatusPlacement,
        y0: number,
        isFocusedNode: boolean,
        isHighlighted: boolean,
        statusTint: RgbTuple | null,
        subLabel: string | null,
      ) => {
        const anchor = proj({
          x: placement.cx,
          y: y0 - 2,
          z: placement.cz - placement.plinthD * 0.5 - 8,
        });
        const titleFontPx = Math.max(
          10.5,
          Math.min(13.5, Math.round((placement.gravity === 'anchor' ? 12.2 : 11.2) * anchor.scale)),
        );
        const subFontPx = Math.max(9, Math.min(10.5, Math.round(9.5 * anchor.scale)));

        const titleText = placement.node.short_title;
        ctx.font = `${placement.gravity === 'anchor' || isFocusedNode ? 600 : 500} ${titleFontPx}px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif`;
        const titleW = ctx.measureText(titleText).width;
        let subW = 0;
        if (subLabel) {
          ctx.font = `500 ${subFontPx}px ui-monospace, SFMono-Regular, Menlo, monospace`;
          subW = ctx.measureText(subLabel).width;
        }
        const w = Math.max(titleW, subW) + 8;
        const h = subLabel ? titleFontPx + subFontPx + 6 : titleFontPx + 4;

        plannedLabels.push({
          nodeId: placement.node.id,
          gravity: placement.gravity,
          titleText,
          subLabel,
          isFocusedNode,
          isHighlighted,
          statusTint,
          titleFontPx,
          subFontPx,
          baseAnchorX: anchor.x,
          baseAnchorY: anchor.y,
          x: anchor.x,
          y: anchor.y + 2,
          w,
          h,
        });
      };

      // ── 2. Render Elevation Tiers Bottom-to-Top in Pure Open Space (Zero Giant Glass Floor Boxes!) ──
      const orderedFloors = cam.pitch >= -0.05 ? layout3D.floors : [...layout3D.floors].reverse();
      const nextHitRegions: HitRegion[] = [];
      const nextTierHits: TierLabelHitRegion[] = [];

      for (const floor of orderedFloors) {
        const floorY = floor.y;
        const isSliceGhostFloor = focusedLayerIndex !== null && focusedLayerIndex !== floor.layerIndex;
        const isSliceActiveFloor = focusedLayerIndex === floor.layerIndex;
        const isTierHovered = hoveredLayerIndex === floor.layerIndex;
        const floorHasFocus =
          !isSliceGhostFloor &&
          (!hasFocus ||
            layout3D.placements.some((p) => p.layerIndex === floor.layerIndex && highlightedNodes.has(p.node.id)));
        const tierColor = getTierColor(floor.stage.code, floor.layerIndex, layout3D.floors.length, palette);

        // Single whisper-thin horizontal architectural elevation guide hairline aligned to terraced tier center
        const guideL = proj({ x: floor.shiftX - hw - 28, y: floorY, z: floor.shiftZ });
        const guideR = proj({ x: floor.shiftX + hw + 8, y: floorY, z: floor.shiftZ });
        ctx.save();
        ctx.strokeStyle = rgba(
          isSliceActiveFloor ? palette.accent : palette.line,
          isSliceActiveFloor ? 0.55 : floorHasFocus ? (dark ? 0.36 : 0.64) : 0.1,
        );
        ctx.lineWidth = isSliceActiveFloor ? 1.1 : 0.75;
        ctx.beginPath();
        ctx.moveTo(guideL.x, guideL.y);
        ctx.lineTo(guideR.x, guideR.y);
        ctx.stroke();

        // Direction 2: Clickable left-edge architectural tier label (Floor Slice Anatomy Focus!)
        const rimTick = proj({ x: floor.shiftX - hw - 30, y: floorY, z: floor.shiftZ });
        const labelAnchor = proj({ x: floor.shiftX - hw - 46, y: floorY, z: floor.shiftZ });
        const anchorOnRight = labelAnchor.x > rimTick.x;
        const shortName = shortStageLabel(floor.stage.code, floor.stage.title);
        ctx.globalAlpha = isSliceGhostFloor ? (isTierHovered ? 0.85 : 0.28) : floorHasFocus || isTierHovered ? 0.96 : 0.24;
        ctx.strokeStyle = rgba(isSliceActiveFloor || isTierHovered ? palette.accent : tierColor, 0.82);
        ctx.lineWidth = isSliceActiveFloor || isTierHovered ? 1.4 : 1;
        ctx.beginPath();
        ctx.moveTo(rimTick.x, rimTick.y);
        ctx.lineTo(labelAnchor.x + (anchorOnRight ? -5 : 5), labelAnchor.y);
        ctx.stroke();

        ctx.textAlign = anchorOnRight ? 'left' : 'right';
        ctx.textBaseline = 'middle';
        ctx.font = '700 10.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        const codeW = ctx.measureText(floor.stage.code).width;
        const crispTierCode = dark ? tierColor : mixRgb(tierColor, palette.text, 0.24);
        ctx.fillStyle = isSliceActiveFloor || isTierHovered ? palette.accentCss : rgba(crispTierCode, 0.96);
        ctx.fillText(floor.stage.code, labelAnchor.x, labelAnchor.y - 6.5);
        ctx.font = `${isSliceActiveFloor || isTierHovered ? 600 : 500} 11px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif`;
        const nameW = ctx.measureText(shortName).width;
        ctx.fillStyle = isSliceActiveFloor ? palette.accentCss : palette.textCss;
        ctx.fillText(shortName, labelAnchor.x, labelAnchor.y + 6.5);

        const textSpanW = Math.max(codeW, nameW, 24);
        const boxMinX = anchorOnRight ? labelAnchor.x - 4 : labelAnchor.x - textSpanW - 6;
        const boxMaxX = anchorOnRight ? labelAnchor.x + textSpanW + 6 : labelAnchor.x + 4;
        // Crisp accent underline when hovered or slice-focused
        if (isSliceActiveFloor || isTierHovered) {
          ctx.strokeStyle = palette.accentCss;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(anchorOnRight ? labelAnchor.x : labelAnchor.x - textSpanW, labelAnchor.y + 13.5);
          ctx.lineTo(anchorOnRight ? labelAnchor.x + textSpanW : labelAnchor.x, labelAnchor.y + 13.5);
          ctx.stroke();
        }
        ctx.restore();

        nextTierHits.push({
          layerIndex: floor.layerIndex,
          minX: boxMinX - 4,
          maxX: boxMaxX + 4,
          minY: labelAnchor.y - 16,
          maxY: labelAnchor.y + 18,
        });

        // Draw same-floor horizontal conduits on this deck before apparatuses
        for (const c of conduits3D) {
          if (!c.isRsiFeedback && c.srcLayer === floor.layerIndex && c.dstLayer === floor.layerIndex) {
            drawConduit(c, false);
          }
        }

        // Sort apparatuses on this floor farthest-first by projected center depth
        const floorApparatuses = layout3D.placements
          .filter((p) => p.layerIndex === floor.layerIndex)
          .map((placement) => ({
            placement,
            centerProj: proj({
              x: placement.cx,
              y: floorY + placement.totalH * 0.45,
              z: placement.cz,
            }),
          }))
          .sort((a, b) => b.centerProj.depth - a.centerProj.depth);

        for (const { placement, centerProj } of floorApparatuses) {
          const { node } = placement;
          const podStatus = podStatusMap.get(node.id) ?? null;
          const isSelected = selectedNodeId === node.id;
          const isHovered = hoveredNodeId === node.id;
          const isLinkedHover = Boolean(linkedHoverNodeId && linkedHoverNodeId === node.id);
          const isDemo = demoActiveNodeId === node.id;
          const isTracedNode = Boolean(traceNodeIds && traceNodeIds.has(node.id));
          const isBlastSource = Boolean(blastRadius && blastRadius.sourceNodeId === node.id);
          const isBlastDirect = Boolean(blastRadius && blastRadius.directIds.has(node.id));
          const isBlastIndirect = Boolean(blastRadius && blastRadius.indirectIds.has(node.id));
          const isBlastHit = isBlastSource || isBlastDirect || isBlastIndirect;
          const isCommitHit = Boolean(commitHighlightIds && commitHighlightIds.has(node.id));
          const isLiveHit = liveNodeHitIds.has(node.id);
          const isAdded = diffAddedNodeIds.has(node.id);
          const isModified = diffChangedNodeIds.has(node.id);
          const isChanged = isAdded || isModified;
          const isFocusedNode =
            isSelected || isHovered || isLinkedHover || isDemo || isTracedNode || isBlastHit || isCommitHit;
          const isHighlighted =
            !isSliceGhostFloor &&
            (hasBlast
              ? isBlastHit || isHovered
              : hasCommitHighlight && !hasFocus
                ? isCommitHit || isHovered
                : !hasFocus || highlightedNodes.has(node.id) || isLinkedHover);

          let statusTint: RgbTuple | null = null;
          if (isBlastSource) statusTint = vermilionDanger;
          else if (isBlastDirect) statusTint = vermilionDanger;
          else if (isBlastIndirect) statusTint = brassWarning;
          else if (isCommitHit) statusTint = palette.chart;
          else if (podStatus?.state === 'blocked' || node.status === 'blocked') statusTint = vermilionDanger;
          else if (isAdded) statusTint = sageSuccess;
          else if (podStatus?.state === 'running' || isLiveHit || isDemo) statusTint = sageSuccess;
          else if (podStatus?.state === 'warning' || node.status === 'warning' || isModified) statusTint = brassWarning;
          else if (isTracedNode || isSelected || isHovered || isLinkedHover) statusTint = palette.accent;

          const isVivid = statusTint !== null;
          const gentleBob =
            !reduced && (isLiveHit || isDemo)
              ? Math.sin(tick * 0.065 + placement.cx * 0.02) * 1.8
              : 0;
          const lift =
            (isHovered || isSelected || isDemo
              ? 7.5
              : isBlastSource
                ? 6.5
                : isTracedNode || isLinkedHover || isBlastDirect || isCommitHit
                  ? 4.5
                  : isBlastIndirect
                    ? 2.5
                    : isLiveHit
                      ? 4
                      : 0) + gentleBob;
          const y0 = floorY + Math.max(0, lift);

          // Single crisp architectural cast contact shadow (clean low-alpha solid polygon, zero blurry fog)
          const shW = (placement.plinthW * 1.04) / 2;
          const shD = (placement.plinthD * 1.04) / 2;
          const shPts = [
            proj({ x: placement.cx + 3.5 - shW, y: floorY - 1.2, z: placement.cz + 3.5 - shD }),
            proj({ x: placement.cx + 3.5 + shW, y: floorY - 1.2, z: placement.cz + 3.5 - shD }),
            proj({ x: placement.cx + 3.5 + shW, y: floorY - 1.2, z: placement.cz + 3.5 + shD }),
            proj({ x: placement.cx + 3.5 - shW, y: floorY - 1.2, z: placement.cz + 3.5 + shD }),
          ];
          drawPoly(
            shPts,
            rgba(palette.text, isHighlighted ? (dark ? 0.22 : 0.115) : 0.025),
            null,
          );

          // Direction 5, 6 & 9: Crisp 3D dashed perimeter frame on Diff, Blast Origin, or Git Commit hit
          const perimeterCol =
            isBlastSource
              ? vermilionDanger
              : isCommitHit
                ? palette.chart
                : (isAdded || isModified) && (diffCompareActive || isChanged)
                  ? isAdded
                    ? sageSuccess
                    : brassWarning
                  : null;
          if (perimeterCol) {
            const haloW = (placement.plinthW * 1.18) / 2;
            const haloD = (placement.plinthD * 1.18) / 2;
            const haloPts = [
              proj({ x: placement.cx - haloW, y: floorY + 0.85, z: placement.cz - haloD }),
              proj({ x: placement.cx + haloW, y: floorY + 0.85, z: placement.cz - haloD }),
              proj({ x: placement.cx + haloW, y: floorY + 0.85, z: placement.cz + haloD }),
              proj({ x: placement.cx - haloW, y: floorY + 0.85, z: placement.cz + haloD }),
            ];
            ctx.save();
            ctx.setLineDash([5, 4]);
            drawPoly(
              haloPts,
              rgba(perimeterCol, isHighlighted ? (dark ? 0.12 : 0.08) : 0.03),
              rgba(perimeterCol, isHighlighted ? 0.92 : 0.22),
              1.6,
            );
            ctx.restore();
          }

          // Build miniature 3D apparatus solids + wires (still when idle; spins only on live hit / demo / focus)
          const spinAngle =
            !reduced && (isLiveHit || isDemo || isSelected || isHovered || isLinkedHover)
              ? tick * 0.016
              : 0.42;
          const geom = buildApparatusGeometry(placement, y0, spinAngle);

          // Project & backface-cull all faces, then sort by (partOrder, depth descending)
          const renderedFaces: Array<{
            pts: ProjectedPoint[];
            partOrder: number;
            depth: number;
            fill: string;
            stroke: string;
            lw: number;
          }> = [];

          const isHoverCausalSpotlight = Boolean(
            hoveredNodeId &&
              !selectedNodeId &&
              !hasBlast &&
              !hasTrace &&
              !hasCommitHighlight &&
              focusedLayerIndex === null &&
              demoVisitedNodeIds.size === 0,
          );
          const opacityMul = isHighlighted
            ? 1
            : isSliceGhostFloor
              ? 0.14
              : isHoverCausalSpotlight
                ? 0.24
                : hasCommitHighlight && !hasBlast && !hasFocus
                  ? 0.28
                  : dark
                    ? 0.15
                    : 0.18;

          for (const face of geom.faces) {
            const pPts = face.pts.map(proj);
            if (pPts.length < 3) continue;
            const cross =
              (pPts[1].x - pPts[0].x) * (pPts[2].y - pPts[0].y) -
              (pPts[1].y - pPts[0].y) * (pPts[2].x - pPts[0].x);
            if (!face.doubleSided && cross <= 0) continue;

            // Direction 4 & 6: True calibrated 3-tone architectural shading (Top / Sunlit Front-Left / Shaded Front-Right)
            const n = faceOutwardNormal(face.pts);
            const dot = n.x * KEY_LIGHT.x + n.y * KEY_LIGHT.y + n.z * KEY_LIGHT.z;
            const planeBand: 'top' | 'mid' | 'shade' =
              n.y > 0.52 ? 'top' : dot >= 0.02 || n.z < -0.45 ? 'mid' : 'shade';

            let faceColor: RgbTuple;
            if (!dark) {
              // Crisp Museum Ceramic / Architectural Maquette 3-Tone Shading against native light var(--canvas)
              const tierPastel = mixRgb(palette.surface, tierColor, 0.16);
              const mineralTop = palette.surface;
              const mineralMid = mixRgb(palette.surface, palette.text, 0.085);
              const mineralShade = mixRgb(palette.surface, palette.text, 0.175);
              const baseTone =
                planeBand === 'top' ? mineralTop : planeBand === 'mid' ? mineralMid : mineralShade;

              if (face.tone === 'screen') {
                faceColor = isVivid && statusTint
                  ? mixRgb(palette.text, statusTint, 0.34)
                  : mixRgb(palette.text, palette.surface, 0.14);
              } else if (face.tone === 'accent') {
                faceColor = isVivid && statusTint
                  ? mixRgb(
                      statusTint,
                      mineralTop,
                      planeBand === 'top' ? 0.32 : planeBand === 'mid' ? 0.16 : 0.04,
                    )
                  : mixRgb(
                      tierPastel,
                      palette.text,
                      planeBand === 'top' ? 0.14 : planeBand === 'mid' ? 0.24 : 0.34,
                    );
              } else if (face.tone === 'trim') {
                faceColor = isVivid && statusTint
                  ? mixRgb(baseTone, statusTint, 0.34)
                  : mixRgb(baseTone, tierPastel, 0.58);
              } else if (face.tone === 'plinth') {
                faceColor = isVivid && statusTint
                  ? mixRgb(baseTone, statusTint, 0.14)
                  : baseTone;
              } else {
                faceColor = isVivid && statusTint
                  ? mixRgb(baseTone, statusTint, 0.18)
                  : baseTone;
              }
            } else {
              // 92% Monochrome Machined Graphite 3-Tone Shading + Surgical Luminous Accents
              const graphiteTop = mixRgb(palette.surface, palette.text, 0.21);
              const graphiteMid = mixRgb(palette.surface, palette.text, 0.09);
              const graphiteShade = mixRgb(palette.canvas, palette.surface, 0.44);
              const baseTone =
                planeBand === 'top' ? graphiteTop : planeBand === 'mid' ? graphiteMid : graphiteShade;

              if (face.tone === 'screen') {
                faceColor = isVivid && statusTint
                  ? mixRgb(palette.canvas, statusTint, 0.38)
                  : mixRgb(palette.canvas, palette.muted, 0.18);
              } else if (face.tone === 'accent') {
                faceColor = isVivid && statusTint
                  ? mixRgb(
                      palette.surface,
                      statusTint,
                      planeBand === 'top' ? 0.78 : planeBand === 'mid' ? 0.58 : 0.42,
                    )
                  : mixRgb(
                      palette.surface,
                      palette.text,
                      planeBand === 'top' ? 0.3 : planeBand === 'mid' ? 0.18 : 0.1,
                    );
              } else if (face.tone === 'trim') {
                faceColor = isVivid && statusTint
                  ? mixRgb(baseTone, statusTint, 0.32)
                  : mixRgb(baseTone, palette.muted, 0.16);
              } else {
                faceColor = isVivid && statusTint
                  ? mixRgb(baseTone, statusTint, 0.16)
                  : baseTone;
              }
            }

            // Crisp architectural ink contour (light maquette) / machined graphite rim (dark)
            const inkContour = dark ? palette.muted : mixRgb(palette.text, palette.muted, 0.34);
            const strokeBase = isVivid && statusTint
              ? face.tone === 'accent' || face.tone === 'trim' || isFocusedNode
                ? statusTint
                : mixRgb(inkContour, statusTint, 0.52)
              : inkContour;
            const strokeAlpha =
              (isFocusedNode
                ? 0.95
                : isVivid
                  ? 0.84
                  : dark
                    ? 0.44
                    : face.tone === 'plinth'
                      ? 0.58
                      : 0.48) * opacityMul;
            const lw =
              isFocusedNode && face.tone === 'plinth'
                ? 1.45
                : dark
                  ? 0.88
                  : face.tone === 'plinth'
                    ? 1.05
                    : 0.94;

            const avgDepth = pPts.reduce((acc, p) => acc + p.depth, 0) / pPts.length;
            renderedFaces.push({
              pts: pPts,
              partOrder: face.partOrder,
              depth: avgDepth,
              fill: rgba(faceColor, (dark ? 0.96 : 0.99) * opacityMul),
              stroke: rgba(strokeBase, strokeAlpha),
              lw,
            });
          }

          // Painter's sort: plinth first (unless viewing from underneath), then back-to-front by depth
          const invertParts = cam.pitch < -0.05;
          renderedFaces.sort((a, b) => {
            if (a.partOrder !== b.partOrder) {
              return invertParts ? b.partOrder - a.partOrder : a.partOrder - b.partOrder;
            }
            return b.depth - a.depth;
          });

          for (const rf of renderedFaces) {
            drawPoly(rf.pts, rf.fill, rf.stroke, rf.lw);
          }

          // Direction 4: Crisp 0.85px specular top-front ridge highlight along the plinth bevel edge
          const rHw = (placement.plinthW * 0.94) / 2;
          const rHd = (placement.plinthD * 0.94) / 2;
          const ridgeY = y0 + placement.plinthH;
          const ridgeL = proj({ x: placement.cx - rHw, y: ridgeY, z: placement.cz - rHd });
          const ridgeC = proj({ x: placement.cx + rHw, y: ridgeY, z: placement.cz - rHd });
          const ridgeR = proj({ x: placement.cx + rHw, y: ridgeY, z: placement.cz + rHd });
          ctx.save();
          ctx.beginPath();
          ctx.moveTo(ridgeL.x, ridgeL.y);
          ctx.lineTo(ridgeC.x, ridgeC.y);
          ctx.lineTo(ridgeR.x, ridgeR.y);
          ctx.strokeStyle =
            isFocusedNode && statusTint
              ? rgba(statusTint, 0.92 * opacityMul)
              : dark
                ? rgba(palette.text, 0.3 * opacityMul)
                : rgba(palette.surface, 0.92 * opacityMul);
          ctx.lineWidth = isFocusedNode ? 1.3 : 0.85;
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';
          ctx.stroke();
          ctx.restore();

          // Draw crisp architectural wireframe details (orbital rings, cables, terminal chart line)
          for (const wire of geom.wires) {
            const pPts = wire.pts.map(proj);
            if (pPts.length < 2) continue;
            const wireCol =
              wire.tone === 'muted'
                ? palette.muted
                : isVivid && statusTint
                  ? statusTint
                  : placement.archetype === 'loop'
                    ? mixRgb(palette.muted, palette.success, 0.48)
                    : palette.muted;
            const wireAlpha =
              (isVivid ? 0.9 : wire.tone === 'glow' ? 0.5 : 0.55) * opacityMul;
            ctx.save();
            ctx.beginPath();
            for (let wi = 0; wi < pPts.length; wi += 1) {
              if (wi === 0) ctx.moveTo(pPts[wi].x, pPts[wi].y);
              else ctx.lineTo(pPts[wi].x, pPts[wi].y);
            }
            if (wire.closed) ctx.closePath();
            ctx.strokeStyle = rgba(wireCol, wireAlpha);
            ctx.lineWidth = wire.width * Math.max(0.85, centerProj.scale);
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            ctx.stroke();
            ctx.restore();
          }

          // Expanding 3D elliptical telemetry ripple when receiving live SSE pulse or active demo step
          if ((isLiveHit || isDemo) && !reduced) {
            const phase = (tick % 50) / 50;
            const rx = placement.plinthW * (0.56 + phase * 0.42);
            const rz = placement.plinthD * (0.56 + phase * 0.42);
            const ringPts = makeCircleRing(placement.cx, y0 + 2, placement.cz, rx, rz, 24).map(proj);
            drawPoly(ringPts, null, rgba(palette.success, (1 - phase) * 0.78), 1.6);
          }

          // Direction 3 & 4: Ultra-terse operational sub-label (zero verbose filler!)
          let subLabel: string | null = null;
          if (podStatus && podStatus.state !== 'idle' && podStatus.headline) {
            subLabel = podStatus.headline;
          } else if (isLiveHit) {
            subLabel = '调用';
          } else if (node.status === 'blocked') {
            subLabel = '阻塞';
          } else if (isAdded) {
            subLabel = '新增';
          } else if (node.status === 'warning' || isModified) {
            const warnMetric = node.metrics.find((m) => m.tone === 'warning' || m.tone === 'danger');
            subLabel = warnMetric ? `${warnMetric.label} ${warnMetric.value}` : isModified ? '变更' : '告警';
          } else if (isSelected || isHovered) {
            subLabel = onDrillDownNode ? '进入' : '源码';
          }

          queueApparatusLabel(placement, y0, isFocusedNode, isHighlighted, statusTint, subLabel);

          // Accurate 2D screen hit box & model silhouette box (used by Section 6 collision repulsion)
          const pHw = placement.plinthW / 2;
          const pHd = placement.plinthD / 2;
          const boxCorners = [
            proj({ x: placement.cx - pHw, y: y0, z: placement.cz - pHd }),
            proj({ x: placement.cx + pHw, y: y0, z: placement.cz - pHd }),
            proj({ x: placement.cx + pHw, y: y0, z: placement.cz + pHd }),
            proj({ x: placement.cx - pHw, y: y0, z: placement.cz + pHd }),
            proj({ x: placement.cx - pHw, y: y0 + placement.totalH, z: placement.cz - pHd }),
            proj({ x: placement.cx + pHw, y: y0 + placement.totalH, z: placement.cz - pHd }),
            proj({ x: placement.cx + pHw, y: y0 + placement.totalH, z: placement.cz + pHd }),
            proj({ x: placement.cx - pHw, y: y0 + placement.totalH, z: placement.cz + pHd }),
          ];
          const mMinX = Math.min(...boxCorners.map((p) => p.x));
          const mMaxX = Math.max(...boxCorners.map((p) => p.x));
          const mMinY = Math.min(...boxCorners.map((p) => p.y));
          const mMaxY = Math.max(...boxCorners.map((p) => p.y));
          modelBoxes.push({
            nodeId: node.id,
            minX: mMinX,
            maxX: mMaxX,
            minY: mMinY,
            maxY: mMaxY,
          });
          nextHitRegions.push({
            nodeId: node.id,
            title: node.short_title || node.title,
            depth: centerProj.depth,
            minX: mMinX - 4,
            maxX: mMaxX + 4,
            minY: mMinY - 4,
            maxY: mMaxY + 18,
          });
        }

        // Draw cross-tier conduits rising from this floor cleanly inside the open airspace before the next floor!
        for (const c of conduits3D) {
          if (!c.isRsiFeedback && c.srcLayer !== c.dstLayer && Math.min(c.srcLayer, c.dstLayer) === floor.layerIndex) {
            drawConduit(c, false);
          }
        }
      }

      // ── 3. Exterior Right-Hand RSI Closed-Loop Return Conduits & Highlighted X-Ray Focus Conduits ──
      let hasRsiReturn = false;
      let rsiMinY = Infinity;
      let rsiMaxY = -Infinity;
      let rsiMaxX = hw + 54;
      let rsiZSum = 0;
      let rsiZCount = 0;
      for (const c of conduits3D) {
        if (c.isRsiFeedback) {
          hasRsiReturn = true;
          drawConduit(c, false);
          for (const sample of c.samples) {
            if (sample.y < rsiMinY) rsiMinY = sample.y;
            if (sample.y > rsiMaxY) rsiMaxY = sample.y;
            if (sample.x > rsiMaxX) rsiMaxX = sample.x;
            if (sample.x >= hw + 20) {
              rsiZSum += sample.z;
              rsiZCount += 1;
            }
          }
        }
      }
      if (hasFocus || hasBlast || linkedHoverNodeId) {
        for (const c of conduits3D) {
          const isLinkedEdge = Boolean(
            linkedHoverNodeId && (c.edge.source === linkedHoverNodeId || c.edge.target === linkedHoverNodeId),
          );
          if (
            highlightedEdges.has(c.edge.id) ||
            Boolean(traceEdgeIds && traceEdgeIds.has(c.edge.id)) ||
            (hasBlast && blastEdgeSet.has(c.edge.id)) ||
            isLinkedEdge
          ) {
            drawConduit(c, true);
          }
        }
      }

      // Crisp borderless RSI exterior callout anchored to actual RSI conduit midpoint (zero box/pill)
      if (hasRsiReturn && Number.isFinite(rsiMinY) && Number.isFinite(rsiMaxY)) {
        const rsiAnchorZ = rsiZCount > 0 ? rsiZSum / rsiZCount : -8;
        const rsiTagAnchor = proj({
          x: rsiMaxX + 12,
          y: (rsiMinY + rsiMaxY) / 2,
          z: rsiAnchorZ,
        });
        ctx.save();
        ctx.globalAlpha = hasFocus ? 0.3 : 0.88;
        ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.lineJoin = 'round';
        ctx.strokeStyle = rgba(palette.canvas, 0.96);
        ctx.lineWidth = 3;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.strokeText('RSI', rsiTagAnchor.x, rsiTagAnchor.y);
        ctx.fillStyle = palette.successCss;
        ctx.fillText('RSI', rsiTagAnchor.x, rsiTagAnchor.y);
        ctx.restore();
      }

      // ── 4. Direction 4 & 8: Crisp Geometric 3D Pipeline RSI Checkpoint Valves (Zero Fog Halo) ──
      const nextGateHits: GateHitRegion[] = [];
      const gateScreenPos = new Map<string, { x: number; y: number; r: number }>();
      for (const gate of activePipeGates) {
        const conduit = conduits3D.find((c) => c.edge.id === gate.edgeId);
        if (!conduit || conduit.samples.length < 2) continue;
        const isGateSelected = selectedGateId === gate.id;
        const isGateHovered = hoveredGateId === gate.id;
        if (!isConduitVisible(conduit) && !isGateSelected && !isGateHovered) continue;

        const portT =
          conduit.srcLayer !== conduit.dstLayer
            ? 0.36
            : gate.nodeId === conduit.edge.target && gate.nodeId !== conduit.edge.source
              ? 0.78
              : 0.22;
        const port3D = evalPolyline3D(conduit.samples, portT);
        const pm = proj(port3D);
        const gateVisibleAlpha =
          !hasFocus || highlightedEdges.has(gate.edgeId) || isGateSelected || isGateHovered ? 0.98 : 0.24;
        const gateCol = gate.gateType === 'blocked' ? palette.danger : palette.warning;
        const r =
          (isGateSelected || isGateHovered ? 11.2 : 8.8) *
          Math.max(0.84, Math.min(1.16, pm.scale));

        ctx.save();
        ctx.globalAlpha = gateVisibleAlpha;

        // Crisp hairline selection ring only when selected or hovered (no hazy fill)
        if (isGateSelected || isGateHovered) {
          ctx.beginPath();
          ctx.moveTo(pm.x, pm.y - r - 3.5);
          ctx.lineTo(pm.x + r + 3.5, pm.y);
          ctx.lineTo(pm.x, pm.y + r + 3.5);
          ctx.lineTo(pm.x - r - 3.5, pm.y);
          ctx.closePath();
          ctx.strokeStyle = rgba(gateCol, 0.85);
          ctx.lineWidth = 1.1;
          ctx.stroke();
        }

        // Subtle 3D beveled extrusion underside of the diamond valve
        const extrudeY = 3;
        ctx.beginPath();
        ctx.moveTo(pm.x - r, pm.y);
        ctx.lineTo(pm.x, pm.y + r);
        ctx.lineTo(pm.x + r, pm.y);
        ctx.lineTo(pm.x + r, pm.y + extrudeY);
        ctx.lineTo(pm.x, pm.y + r + extrudeY);
        ctx.lineTo(pm.x - r, pm.y + extrudeY);
        ctx.closePath();
        ctx.fillStyle = rgba(mixRgb(gateCol, palette.canvas, dark ? 0.45 : 0.22), 0.9);
        ctx.fill();

        // Top beveled diamond valve face
        ctx.beginPath();
        ctx.moveTo(pm.x, pm.y - r);
        ctx.lineTo(pm.x + r, pm.y);
        ctx.lineTo(pm.x, pm.y + r);
        ctx.lineTo(pm.x - r, pm.y);
        ctx.closePath();
        ctx.fillStyle = rgba(
          isGateSelected ? mixRgb(palette.surface, gateCol, dark ? 0.34 : 0.22) : palette.surface,
          0.96,
        );
        ctx.fill();
        ctx.strokeStyle = rgba(gateCol, 0.95);
        ctx.lineWidth = isGateSelected || isGateHovered ? 1.8 : 1.35;
        ctx.stroke();

        // Miniature geometric checkpoint valve bar / gate fins inside diamond (zero dots)
        ctx.strokeStyle = rgba(gateCol, 0.96);
        ctx.lineWidth = 1.5;
        ctx.lineCap = 'round';
        if (gate.gateType === 'blocked') {
          const k = r * 0.34;
          ctx.beginPath();
          ctx.moveTo(pm.x - k, pm.y - k);
          ctx.lineTo(pm.x + k, pm.y + k);
          ctx.moveTo(pm.x + k, pm.y - k);
          ctx.lineTo(pm.x - k, pm.y + k);
          ctx.stroke();
        } else {
          // Twin vertical gate barrier bars perpendicular to conduit
          const barH = r * 0.42;
          const barGap = r * 0.22;
          ctx.beginPath();
          ctx.moveTo(pm.x - barGap, pm.y - barH);
          ctx.lineTo(pm.x - barGap, pm.y + barH);
          ctx.moveTo(pm.x + barGap, pm.y - barH);
          ctx.lineTo(pm.x + barGap, pm.y + barH);
          ctx.stroke();
        }

        ctx.restore();

        gateScreenPos.set(gate.id, { x: pm.x, y: pm.y, r });
        modelBoxes.push({
          nodeId: `__valve__${gate.id}`,
          minX: pm.x - r - 2,
          maxX: pm.x + r + 2,
          minY: pm.y - r - 2,
          maxY: pm.y + r + 4,
        });
        nextGateHits.push({
          gateId: gate.id,
          title: `${gate.title} · ${gate.statusLabel}`,
          x: pm.x,
          y: pm.y,
          radius: Math.min(12, Math.max(8, r + 2)),
          depth: pm.depth - 80,
        });
      }

      // ── 4b. Direction 3: 3D Slow-Link Latency Thermal Badges (matte-brass mono, obstacle-registered) ──
      if (slowEdgeMap.size > 0) {
        for (const c of conduits3D) {
          if (!isConduitVisible(c)) continue;
          const slow = slowEdgeMap.get(`${c.edge.source}__${c.edge.target}`);
          if (!slow) continue;
          const isSliceGhostEdge =
            focusedLayerIndex !== null && c.srcLayer !== focusedLayerIndex && c.dstLayer !== focusedLayerIndex;
          const badgeT = c.srcLayer !== c.dstLayer ? 0.64 : 0.5;
          const ps = proj(evalPolyline3D(c.samples, badgeT));
          const text = `${(slow.max_ms / 1000).toFixed(1)}s`;
          ctx.save();
          ctx.globalAlpha = isSliceGhostEdge ? 0.16 : 0.94;
          ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
          const tw = ctx.measureText(text).width;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.lineJoin = 'round';
          ctx.strokeStyle = rgba(paperGround, 1);
          ctx.lineWidth = 5;
          ctx.strokeText(text, ps.x, ps.y);
          ctx.fillStyle = rgba(brassWarning, 0.98);
          ctx.fillText(text, ps.x, ps.y);
          ctx.restore();
          modelBoxes.push({
            nodeId: `__slow__${c.edge.id}`,
            minX: ps.x - tw / 2 - 4,
            maxX: ps.x + tw / 2 + 4,
            minY: ps.y - 7,
            maxY: ps.y + 7,
          });
        }
      }

      // ── 5. Direction 7 & 9: Strictly Orthogonal Conduit-Locked Fiber-Optic Signal Pulse Waves (Real-Only!) ──
      const drawFiberPulseWave = (
        samples: Vec3[],
        headT: number,
        sigCol: RgbTuple,
        isFaultHalted: boolean,
        sourcePlacement: ApparatusPlacement | null,
        arrivalPlacement: ApparatusPlacement | null,
      ) => {
        if (samples.length < 2) return;
        const clampedHead = Math.max(0.02, Math.min(1, headT));
        const tailSpan = isFaultHalted ? 0.16 : 0.22;
        const tailT = Math.max(0, clampedHead - tailSpan);
        const segCount = 14;
        const pts: ProjectedPoint[] = [];
        for (let k = 0; k <= segCount; k += 1) {
          const tk = tailT + (k / segCount) * (clampedHead - tailT);
          pts.push(proj(evalPolyline3D(samples, tk)));
        }

        ctx.save();
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';

        // Direction 9: Crisp geometric source port ignition ring on launch (t < 0.22)
        if (clampedHead < 0.22 && sourcePlacement) {
          const launchPhase = clampedHead / 0.22;
          const srx = sourcePlacement.plinthW * (0.42 + launchPhase * 0.34);
          const srz = sourcePlacement.plinthD * (0.42 + launchPhase * 0.34);
          const launchY = sourcePlacement.baseY + 2.2;
          const launchPts = makeCircleRing(
            sourcePlacement.cx,
            launchY,
            sourcePlacement.cz,
            srx,
            srz,
            24,
          ).map(proj);
          drawPoly(launchPts, null, rgba(sigCol, (1 - launchPhase) * 0.78), 1.4);
        }

        // Sharp tapered luminous signal segment strictly locked on the orthogonal conduit polyline
        for (let k = 1; k < pts.length; k += 1) {
          const frac = k / segCount;
          const a = pts[k - 1];
          const b = pts[k];
          const coreCol = mixRgb(sigCol, palette.surface, frac * 0.35);
          ctx.strokeStyle = rgba(coreCol, 0.18 + frac * 0.82);
          ctx.lineWidth = 1.4 + frac * 1.9;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }

        const headPt = pts[pts.length - 1];

        if (isFaultHalted) {
          const pulse = 0.5 + 0.5 * Math.sin(tick * 0.22);
          ctx.strokeStyle = rgba(vermilionDanger, 0.55 + pulse * 0.4);
          ctx.lineWidth = 1.5;
          ctx.beginPath();
          ctx.arc(headPt.x, headPt.y, 6.5 + pulse * 3.5, 0, Math.PI * 2);
          ctx.stroke();

          ctx.fillStyle = rgba(vermilionDanger, 0.96);
          ctx.beginPath();
          ctx.arc(headPt.x, headPt.y, 4.2, 0, Math.PI * 2);
          ctx.fill();

          ctx.strokeStyle = palette.surfaceCss;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(headPt.x - 2.2, headPt.y - 2.2);
          ctx.lineTo(headPt.x + 2.2, headPt.y + 2.2);
          ctx.moveTo(headPt.x + 2.2, headPt.y - 2.2);
          ctx.lineTo(headPt.x - 2.2, headPt.y + 2.2);
          ctx.stroke();
        } else {
          ctx.fillStyle = rgba(sigCol, 0.98);
          ctx.beginPath();
          ctx.arc(headPt.x, headPt.y, 3.2, 0, Math.PI * 2);
          ctx.fill();

          // Crisp geometric target arrival glow & expanding ring on destination plinth (t > 0.85)
          if (clampedHead > 0.85 && arrivalPlacement) {
            const arrivePhase = Math.min(1, (clampedHead - 0.85) / 0.15);
            const gHw = (arrivalPlacement.plinthW * 0.52);
            const gHd = (arrivalPlacement.plinthD * 0.52);
            const topGlowY = arrivalPlacement.baseY + arrivalPlacement.plinthH + 0.6;
            const glowDeckPts = [
              proj({ x: arrivalPlacement.cx - gHw, y: topGlowY, z: arrivalPlacement.cz - gHd }),
              proj({ x: arrivalPlacement.cx + gHw, y: topGlowY, z: arrivalPlacement.cz - gHd }),
              proj({ x: arrivalPlacement.cx + gHw, y: topGlowY, z: arrivalPlacement.cz + gHd }),
              proj({ x: arrivalPlacement.cx - gHw, y: topGlowY, z: arrivalPlacement.cz + gHd }),
            ];
            drawPoly(
              glowDeckPts,
              rgba(sigCol, (1 - arrivePhase * 0.65) * (dark ? 0.24 : 0.18)),
              rgba(sigCol, (1 - arrivePhase * 0.35) * 0.92),
              1.6,
            );

            const rx = arrivalPlacement.plinthW * (0.48 + arrivePhase * 0.44);
            const rz = arrivalPlacement.plinthD * (0.48 + arrivePhase * 0.44);
            const arriveY = arrivalPlacement.baseY + 2.2;
            const ripplePts = makeCircleRing(
              arrivalPlacement.cx,
              arriveY,
              arrivalPlacement.cz,
              rx,
              rz,
              24,
            ).map(proj);
            drawPoly(ripplePts, null, rgba(sigCol, (1 - arrivePhase) * 0.88), 1.75);
          }
        }

        ctx.restore();
      };

      const resolvePulsePath = (
        sourceId: string,
        targetId: string,
      ): { samples: Vec3[]; isSyntheticFallback: boolean } | null => {
        const direct = conduits3D.find(
          (c) => c.edge.source === sourceId && c.edge.target === targetId,
        );
        if (direct) return { samples: direct.samples, isSyntheticFallback: false };
        const reverse = conduits3D.find(
          (c) => c.edge.source === targetId && c.edge.target === sourceId,
        );
        if (reverse) return { samples: [...reverse.samples].reverse(), isSyntheticFallback: false };
        const src = layout3D.placementMap.get(sourceId);
        const dst = layout3D.placementMap.get(targetId);
        if (!src || !dst) return null;
        // Strictly axis-aligned orthogonal fallback conduit (pure Y -> Z -> X -> Z -> Y, zero diagonals)
        const srcY = src.baseY;
        const dstY = dst.baseY;
        const goingUp = dst.layerIndex >= src.layerIndex;
        const srcZ = src.cz + src.plinthD * 0.46;
        const dstZ = dst.cz + dst.plinthD * 0.46;
        const corridorZ = Math.max(srcZ, dstZ) + 18;
        const midY =
          src.layerIndex === dst.layerIndex
            ? srcY + 3
            : srcY + (dstY - srcY) * (goingUp ? 0.54 : 0.46);
        return {
          samples: sampleRoundedPolyline3D(
            [
              { x: src.cx, y: srcY + src.plinthH, z: srcZ },
              { x: src.cx, y: midY, z: srcZ },
              { x: src.cx, y: midY, z: corridorZ },
              { x: dst.cx, y: midY, z: corridorZ },
              { x: dst.cx, y: midY, z: dstZ },
              { x: dst.cx, y: dstY - 4, z: dstZ },
            ],
            11,
            5,
          ),
          isSyntheticFallback: true,
        };
      };

      // Real-time SSE pulses ONLY — strictly locked onto a visible 3D orthogonal conduit with sequential multi-hop relay
      if (!reduced && liveSignalsRef.current.length > 0) {
        const remaining: Live3DPulse[] = [];
        const relayedNext: Live3DPulse[] = [];
        for (const sig of liveSignalsRef.current) {
          const isFailed = Boolean(sig.failed || sig.tone === 'danger');
          if (isFailed && sig.t >= 0.92) {
            sig.t = 0.92;
            sig.haltFrames = (sig.haltFrames ?? 0) + 1;
            if (sig.haltFrames > 135) continue;
          } else {
            sig.t += 0.014;
            if (!isFailed && sig.t >= 0.96 && !sig.relayed && sig.remainingHops && sig.remainingHops.length > 0) {
              sig.relayed = true;
              const [nextTarget, ...restHops] = sig.remainingHops;
              if (nextTarget && nextTarget !== sig.targetId) {
                relayedNext.push({
                  id: `${sig.id}__hop_${restHops.length}`,
                  sourceId: sig.targetId,
                  targetId: nextTarget,
                  t: 0,
                  tone: sig.tone,
                  label: sig.label,
                  failed: false,
                  remainingHops: restHops,
                });
              }
            }
            if (!isFailed && sig.t >= 1) continue;
          }
          remaining.push(sig);

          const resolved = resolvePulsePath(sig.sourceId, sig.targetId);
          if (!resolved) continue;

          const sigCol =
            isFailed
              ? vermilionDanger
              : sig.tone === 'warning'
                ? brassWarning
                : sageSuccess;

          if (resolved.isSyntheticFallback && resolved.samples.length >= 2) {
            const carrierPts = resolved.samples.map(proj);
            ctx.save();
            ctx.beginPath();
            for (let ci = 0; ci < carrierPts.length; ci += 1) {
              if (ci === 0) ctx.moveTo(carrierPts[ci].x, carrierPts[ci].y);
              else ctx.lineTo(carrierPts[ci].x, carrierPts[ci].y);
            }
            ctx.strokeStyle = rgba(sigCol, dark ? 0.34 : 0.28);
            ctx.lineWidth = 1.2;
            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';
            ctx.stroke();
            ctx.restore();
          }

          const srcPlacement = layout3D.placementMap.get(sig.sourceId) ?? null;
          const dstPlacement = layout3D.placementMap.get(sig.targetId) ?? null;
          drawFiberPulseWave(resolved.samples, sig.t, sigCol, isFailed && sig.t >= 0.92, srcPlacement, dstPlacement);
        }
        liveSignalsRef.current = relayedNext.length > 0 ? [...remaining, ...relayedNext] : remaining;
      }

      // Explicit user-started demo walkthrough pulse (ONLY while demoActiveNodeId is active)
      if (!reduced && demoActiveNodeId && demoVisitedEdgeIds.size > 0) {
        let activeDemoConduit: Conduit3D | undefined;
        for (const edgeId of demoVisitedEdgeIds) {
          const found = conduits3D.find((c) => c.edge.id === edgeId && c.edge.target === demoActiveNodeId);
          if (found) activeDemoConduit = found;
        }
        if (activeDemoConduit) {
          demoWaveT = (demoWaveT + 0.016) % 1;
          const srcPlacement = layout3D.placementMap.get(activeDemoConduit.edge.source) ?? null;
          const dstPlacement = layout3D.placementMap.get(activeDemoConduit.edge.target) ?? null;
          const demoCol = activeDemoConduit.isRsiFeedback ? sageSuccess : palette.accent;
          drawFiberPulseWave(
            activeDemoConduit.samples,
            demoWaveT,
            demoCol,
            false,
            srcPlacement,
            dstPlacement,
          );
        }
      }

      // ── 6. Direction 3: Mandatory 2D Label Collision Repulsion Pass (ZERO Model-Label or Label-Label Overlap!) ──
      const placedLabelRects: Array<{ minX: number; maxX: number; minY: number; maxY: number }> = [];
      let nextInfoHit: { nodeId: string; x: number; y: number; r: number } | null = null;
      const rectOverlapArea = (
        a: { minX: number; maxX: number; minY: number; maxY: number },
        b: { minX: number; maxX: number; minY: number; maxY: number },
      ): number => {
        const ox = Math.max(0, Math.min(a.maxX, b.maxX) - Math.max(a.minX, b.minX));
        const oy = Math.max(0, Math.min(a.maxY, b.maxY) - Math.max(a.minY, b.minY));
        return ox * oy;
      };

      const orderedLabels = [
        ...plannedLabels.filter((l) => !l.isFocusedNode),
        ...plannedLabels.filter((l) => l.isFocusedNode),
      ];

      const candidateOffsets: ReadonlyArray<[number, number]> = [
        [0, 0],
        [0, 9],
        [-24, 4],
        [24, 4],
        [0, 18],
        [-36, 10],
        [36, 10],
        [-32, -12],
        [32, -12],
        [0, -18],
        [-48, 0],
        [48, 0],
      ];

      for (const lbl of orderedLabels) {
        let bestX = lbl.x;
        let bestY = lbl.y;
        let bestScore = Infinity;

        for (const [dx, dy] of candidateOffsets) {
          const cx = Math.max(lbl.w / 2 + 8, Math.min(width - lbl.w / 2 - 8, lbl.x + dx));
          const cy = Math.max(14, Math.min(height - lbl.h - 14, lbl.y + dy));
          const cand = {
            minX: cx - lbl.w / 2 - 2,
            maxX: cx + lbl.w / 2 + 2,
            minY: cy - 2,
            maxY: cy + lbl.h + 2,
          };
          let overlap = 0;
          for (const mb of modelBoxes) {
            if (mb.nodeId === lbl.nodeId) continue;
            overlap += rectOverlapArea(cand, {
              minX: mb.minX - 2,
              maxX: mb.maxX + 2,
              minY: mb.minY - 3,
              maxY: mb.maxY + 2,
            });
          }
          for (const pr of placedLabelRects) {
            overlap += rectOverlapArea(cand, pr) * 1.4;
          }
          const shiftPenalty = (Math.abs(dx) + Math.abs(dy)) * 0.25;
          const score = overlap + shiftPenalty;
          if (overlap === 0) {
            bestX = cx;
            bestY = cy;
            bestScore = 0;
            break;
          }
          if (score < bestScore) {
            bestScore = score;
            bestX = cx;
            bestY = cy;
          }
        }

        placedLabelRects.push({
          minX: bestX - lbl.w / 2 - 2,
          maxX: bestX + lbl.w / 2 + 2,
          minY: bestY - 2,
          maxY: bestY + lbl.h + 2,
        });

        // Register rendered 2D label box in hitRegions so clicking/hovering either the 3D sculpture OR its label hits 100% reliably
        const ownerHit = nextHitRegions.find((r) => r.nodeId === lbl.nodeId);
        nextHitRegions.push({
          nodeId: lbl.nodeId,
          title: ownerHit?.title ?? lbl.titleText,
          depth: (ownerHit?.depth ?? 0) - 10,
          minX: bestX - lbl.w / 2 - 4,
          maxX: bestX + lbl.w / 2 + 4,
          minY: bestY - 3,
          maxY: bestY + lbl.h + 4,
        });

        const labelAlpha = lbl.isHighlighted ? 0.98 : 0.26;
        ctx.save();
        ctx.globalAlpha = labelAlpha;

        // Draw crisp 0.8px architectural leader tick whenever repulsion shifted the label clear of a model
        const distShifted = Math.hypot(bestX - lbl.baseAnchorX, bestY - lbl.baseAnchorY);
        if (distShifted > 9) {
          ctx.strokeStyle = rgba(lbl.statusTint ?? palette.muted, 0.55);
          ctx.lineWidth = 0.8;
          ctx.beginPath();
          ctx.moveTo(lbl.baseAnchorX, lbl.baseAnchorY);
          ctx.lineTo(bestX, bestY + lbl.titleFontPx * 0.4);
          ctx.stroke();
        }

        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        const titleY = bestY + lbl.titleFontPx * 0.5;
        ctx.font = `${lbl.gravity === 'anchor' || lbl.isFocusedNode ? 600 : 500} ${lbl.titleFontPx}px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif`;
        const measuredTitleW = ctx.measureText(lbl.titleText).width;
        ctx.strokeStyle = rgba(paperGround, 1);
        ctx.lineWidth = 5.2;
        ctx.strokeText(lbl.titleText, bestX, titleY);
        ctx.fillStyle = lbl.isFocusedNode && lbl.statusTint ? rgba(lbl.statusTint, 0.98) : palette.textCss;
        ctx.fillText(lbl.titleText, bestX, titleY);

        // Hover-only whisper-subtle frameless 13px circle-i micro-glyph to open Root-Module Detail Sheet in 3D
        if (onInspectNode && hoveredNodeId === lbl.nodeId) {
          const ix = Math.min(width - 11, bestX + measuredTitleW / 2 + 11);
          const iy = titleY;
          const ir = 6.5;
          const isInfoHot = hoveredInfoNodeId === lbl.nodeId;
          const infoCol = isInfoHot ? palette.text : palette.muted;
          const infoAlpha = isInfoHot ? 0.98 : 0.74;

          ctx.save();
          ctx.globalAlpha = 1;
          // Crisp knockout ring so circle-i reads cleanly over any conduit/plinth behind it (zero fog)
          ctx.strokeStyle = rgba(paperGround, 0.96);
          ctx.lineWidth = 3.2;
          ctx.beginPath();
          ctx.arc(ix, iy, ir, 0, Math.PI * 2);
          ctx.stroke();

          ctx.strokeStyle = rgba(infoCol, infoAlpha);
          ctx.lineWidth = isInfoHot ? 1.25 : 1.05;
          ctx.beginPath();
          ctx.arc(ix, iy, ir, 0, Math.PI * 2);
          ctx.stroke();

          // Crisp 'i' stem + top dot
          ctx.fillStyle = rgba(infoCol, infoAlpha);
          ctx.beginPath();
          ctx.arc(ix, iy - 2.4, 0.9, 0, Math.PI * 2);
          ctx.fill();
          ctx.lineWidth = 1.2;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(ix, iy - 0.5);
          ctx.lineTo(ix, iy + 3.1);
          ctx.stroke();
          ctx.restore();

          nextInfoHit = { nodeId: lbl.nodeId, x: ix, y: iy, r: ir + 4 };
        }

        if (lbl.subLabel) {
          const subY = titleY + lbl.titleFontPx * 0.6 + lbl.subFontPx * 0.55;
          ctx.font = `500 ${lbl.subFontPx}px ui-monospace, SFMono-Regular, Menlo, monospace`;
          ctx.strokeStyle = rgba(paperGround, 1);
          ctx.lineWidth = 4.6;
          ctx.strokeText(lbl.subLabel, bestX, subY);
          ctx.fillStyle = lbl.statusTint ? rgba(lbl.statusTint, 0.98) : palette.mutedCss;
          ctx.fillText(lbl.subLabel, bestX, subY);
        }

        ctx.restore();
      }

      // ── 7. Direction 10: Figma-Style Numbered 3D Pin Flags (Above Roof / Valve, Zero Title Overlap) ──
      if (unresolvedPins.length > 0) {
        const nodePinCounts = new Map<string, number>();
        for (let pi = 0; pi < unresolvedPins.length; pi += 1) {
          const pin = unresolvedPins[pi];
          const badgeNum = String(pi + 1);
          let screenAnchor: { x: number; y: number } | null = null;

          if (pin.targetType === 'node') {
            let placement = layout3D.placementMap.get(pin.targetId);
            if (!placement) {
              placement = layout3D.placements.find((p) => p.node.member_node_ids?.includes(pin.targetId));
            }
            if (placement) {
              const stackIdx = nodePinCounts.get(placement.node.id) ?? 0;
              nodePinCounts.set(placement.node.id, stackIdx + 1);
              const p = proj({
                x: placement.cx + stackIdx * 18,
                y: placement.baseY + placement.totalH + 6,
                z: placement.cz,
              });
              screenAnchor = { x: p.x, y: p.y };
            }
          } else if (pin.targetType === 'gate') {
            const gPos = gateScreenPos.get(pin.targetId);
            if (gPos) {
              screenAnchor = { x: gPos.x, y: gPos.y - gPos.r - 4 };
            }
          } else if (pin.targetType === 'edge') {
            const conduit = conduits3D.find((c) => c.edge.id === pin.targetId);
            if (conduit) {
              const p = proj(evalPolyline3D(conduit.samples, 0.38));
              screenAnchor = { x: p.x, y: p.y - 4 };
            }
          }

          if (!screenAnchor) continue;

          const stemH = 11;
          const badgeR = 8.5;
          const bx = screenAnchor.x;
          const by = screenAnchor.y - stemH - badgeR;

          ctx.save();
          // Pin stem anchored to roof/valve
          ctx.strokeStyle = palette.accentCss;
          ctx.lineWidth = 1.6;
          ctx.beginPath();
          ctx.moveTo(screenAnchor.x, screenAnchor.y);
          ctx.lineTo(bx, by + badgeR - 1);
          ctx.stroke();

          // Soft contrast halo behind badge
          ctx.fillStyle = rgba(palette.surface, 0.94);
          ctx.beginPath();
          ctx.arc(bx, by, badgeR + 1.8, 0, Math.PI * 2);
          ctx.fill();

          // Numbered circular pin head
          ctx.fillStyle = palette.accentCss;
          ctx.beginPath();
          ctx.arc(bx, by, badgeR, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = palette.onAccentCss;
          ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(badgeNum, bx, by + 0.5);
          ctx.restore();
        }
      }

      // Sort hit regions nearest-first so clicks always pick the front-most 3D apparatus / gate / tier label
      hitRegionsRef.current = nextHitRegions.sort((a, b) => a.depth - b.depth);
      gateHitRegionsRef.current = nextGateHits.sort((a, b) => a.depth - b.depth);
      tierLabelHitRegionsRef.current = nextTierHits;
      infoHitRegionRef.current = nextInfoHit;

      rafId = window.requestAnimationFrame(drawFrame);
    };

    rafId = window.requestAnimationFrame(drawFrame);
    return () => window.cancelAnimationFrame(rafId);
  }, [
    size,
    layout3D,
    conduits3D,
    selectedNodeId,
    hoveredNodeId,
    hoveredGateId,
    hoveredInfoNodeId,
    focusedLayerIndex,
    hoveredLayerIndex,
    demoActiveNodeId,
    demoVisitedEdgeIds,
    highlightedNodes,
    highlightedEdges,
    hasFocus,
    diffAddedNodeIds,
    diffChangedNodeIds,
    diffCompareActive,
    diffAddedEdgeIds,
    pipeGates,
    selectedGateId,
    pins,
    liveNodeHitIds,
    liveSignalsRef,
    podStatusMap,
    traceNodeIds,
    traceEdgeIds,
    linkedHoverNodeId,
    blastRadius,
    commitHighlightIds,
    slowEdges,
    onDrillDownNode,
    onInspectNode,
  ]);

  const hitTestTierLabel = (clientX: number, clientY: number): TierLabelHitRegion | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    for (const region of tierLabelHitRegionsRef.current) {
      if (x >= region.minX && x <= region.maxX && y >= region.minY && y <= region.maxY) {
        return region;
      }
    }
    return null;
  };

  const hitTestGate = (clientX: number, clientY: number): GateHitRegion | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    for (const g of gateHitRegionsRef.current) {
      if (Math.hypot(x - g.x, y - g.y) <= g.radius) {
        return g;
      }
    }
    return null;
  };

  const hitTestInfo = (clientX: number, clientY: number): { nodeId: string; x: number; y: number; r: number } | null => {
    const info = infoHitRegionRef.current;
    const canvas = canvasRef.current;
    if (!info || !canvas || !onInspectNode) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    return Math.hypot(x - info.x, y - info.y) <= info.r ? info : null;
  };

  const hitTestNode = (clientX: number, clientY: number): HitRegion | null => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    for (const region of hitRegionsRef.current) {
      if (x >= region.minX && x <= region.maxX && y >= region.minY && y <= region.maxY) {
        return region;
      }
    }
    return null;
  };

  const toStageCoords = (gx: number, gy: number): { x: number; y: number } => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: Math.round(gx), y: Math.round(gy) };
    const stageWrap = canvas.closest('.rwb-arch-stage-wrap');
    if (!stageWrap) return { x: Math.round(gx), y: Math.round(gy) };
    const cRect = canvas.getBoundingClientRect();
    const sRect = stageWrap.getBoundingClientRect();
    return {
      x: Math.round(gx + (cRect.left - sRect.left)),
      y: Math.round(gy + (cRect.top - sRect.top)),
    };
  };

  const handlePointerDown = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      active: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      yaw0: cameraRef.current.targetYaw,
      pitch0: cameraRef.current.targetPitch,
    };
  };

  const handlePointerMove = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    if (dragRef.current.active) {
      const dx = e.clientX - dragRef.current.startX;
      const dy = e.clientY - dragRef.current.startY;
      if (!dragRef.current.moved) {
        if (Math.hypot(dx, dy) <= 9) return;
        dragRef.current.moved = true;
        // Re-anchor smoothly at deadzone exit so orbit begins without a sudden jump
        dragRef.current.startX = e.clientX;
        dragRef.current.startY = e.clientY;
        dragRef.current.yaw0 = cameraRef.current.targetYaw;
        dragRef.current.pitch0 = cameraRef.current.targetPitch;
        if (hoveredGateId) {
          setHoveredGateId(null);
          onHoverGate?.(null);
        }
        return;
      }
      cameraRef.current.targetYaw = dragRef.current.yaw0 + dx * 0.0075;
      cameraRef.current.targetPitch = Math.max(-0.32, Math.min(1.18, dragRef.current.pitch0 + dy * 0.006));
      syncCameraMoved();
      return;
    }
    const tierHit = hitTestTierLabel(e.clientX, e.clientY);
    const nextTierIdx = tierHit ? tierHit.layerIndex : null;
    if (nextTierIdx !== hoveredLayerIndex) setHoveredLayerIndex(nextTierIdx);

    const gateHit = tierHit ? null : hitTestGate(e.clientX, e.clientY);
    const nextGateId = gateHit ? gateHit.gateId : null;
    if (nextGateId !== hoveredGateId) {
      setHoveredGateId(nextGateId);
      if (gateHit) {
        const pos = toStageCoords(gateHit.x, gateHit.y);
        onHoverGate?.({ gateId: gateHit.gateId, x: pos.x, y: pos.y });
      } else {
        onHoverGate?.(null);
      }
    }

    const infoHit = tierHit || gateHit ? null : hitTestInfo(e.clientX, e.clientY);
    const nextInfoNodeId = infoHit ? infoHit.nodeId : null;
    if (nextInfoNodeId !== hoveredInfoNodeId) setHoveredInfoNodeId(nextInfoNodeId);

    const nodeHit = tierHit || gateHit || infoHit ? null : hitTestNode(e.clientX, e.clientY);
    const nextNodeId = infoHit ? infoHit.nodeId : nodeHit ? nodeHit.nodeId : null;
    if (nextNodeId !== hoveredNodeId) onHoverNode(nextNodeId);
  };

  const handlePointerUp = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const wasMoved = dragRef.current.moved;
    const downX = dragRef.current.startX;
    const downY = dragRef.current.startY;
    dragRef.current.active = false;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (!wasMoved) {
      const tierHit = hitTestTierLabel(e.clientX, e.clientY);
      if (tierHit && !pinMode) {
        toggleSliceLayer(tierHit.layerIndex);
        return;
      }
      const gateHit = hitTestGate(e.clientX, e.clientY);
      if (gateHit) {
        onHoverGate?.(null);
        if (pinMode && onPinTarget) {
          onPinTarget({ targetType: 'gate', targetId: gateHit.gateId, targetTitle: gateHit.title });
        } else {
          onSelectGate?.(gateHit.gateId, toStageCoords(gateHit.x, gateHit.y));
        }
        return;
      }
      const infoHit = hitTestInfo(e.clientX, e.clientY) ?? hitTestInfo(downX, downY);
      if (infoHit && onInspectNode && !pinMode) {
        onInspectNode(infoHit.nodeId);
        return;
      }
      const nodeHit = hitTestNode(e.clientX, e.clientY) ?? hitTestNode(downX, downY);
      if (nodeHit) {
        if (pinMode && onPinTarget) {
          onPinTarget({ targetType: 'node', targetId: nodeHit.nodeId, targetTitle: nodeHit.title });
        } else {
          onSelectNode(nodeHit.nodeId);
        }
      }
    }
  };

  const canvasCursor = pinMode
    ? 'crosshair'
    : hoveredLayerIndex !== null || hoveredGateId || hoveredInfoNodeId || hoveredNodeId
      ? 'pointer'
      : undefined;

  const journeyToneColor =
    activeJourneyNotice?.failed || activeJourneyNotice?.tone === 'danger'
      ? 'var(--color-danger)'
      : activeJourneyNotice?.tone === 'warning'
        ? 'var(--color-warning)'
        : 'var(--color-success)';

  return (
    <div
      ref={containerRef}
      className="rwb-arch-3d-stage"
      data-rwb-arch-3d="1"
      data-focused-layer={focusedLayerIndex !== null ? String(focusedLayerIndex) : undefined}
    >
      <canvas
        ref={canvasRef}
        className="rwb-arch-3d-canvas"
        style={canvasCursor ? { cursor: canvasCursor } : undefined}
        aria-label="RWB 立体 3D 等轴测微缩装置架构塔，可拖拽 360 度旋转与滚轮缩放，双击空白处复位视角，点击任意模块进入内部结构"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onDoubleClick={(e) => {
          if (pinMode) return;
          if (hitTestTierLabel(e.clientX, e.clientY)) return;
          if (hitTestGate(e.clientX, e.clientY)) return;
          if (hitTestInfo(e.clientX, e.clientY)) return;
          const hit = hitTestNode(e.clientX, e.clientY);
          if (hit) {
            if (onDrillDownNode) onDrillDownNode(hit.nodeId);
            return;
          }
          // Double-clicking empty 3D canvas space smoothly resets to default isometric framing
          resetCamera();
        }}
        onContextMenu={(e) => {
          if (!onContextPinTarget && !onPinTarget) return;
          const gateHit = hitTestGate(e.clientX, e.clientY);
          if (gateHit) {
            e.preventDefault();
            if (onContextPinTarget) {
              onContextPinTarget({
                targetType: 'gate',
                targetId: gateHit.gateId,
                targetTitle: gateHit.title,
                clientX: e.clientX,
                clientY: e.clientY,
              });
            } else {
              onPinTarget?.({ targetType: 'gate', targetId: gateHit.gateId, targetTitle: gateHit.title });
            }
            return;
          }
          const nodeHit = hitTestNode(e.clientX, e.clientY);
          if (nodeHit) {
            e.preventDefault();
            if (onContextPinTarget) {
              onContextPinTarget({
                targetType: 'node',
                targetId: nodeHit.nodeId,
                targetTitle: nodeHit.title,
                clientX: e.clientX,
                clientY: e.clientY,
              });
            } else {
              onPinTarget?.({ targetType: 'node', targetId: nodeHit.nodeId, targetTitle: nodeHit.title });
            }
          }
        }}
        onPointerLeave={() => {
          dragRef.current.active = false;
          if (hoveredGateId) {
            setHoveredGateId(null);
            onHoverGate?.(null);
          }
          if (hoveredInfoNodeId) setHoveredInfoNodeId(null);
          if (hoveredLayerIndex !== null) setHoveredLayerIndex(null);
          onHoverNode(null);
        }}
      />

      {activeJourneyNotice || pinMode ? (
        <div
          className="rwb-arch-3d-hud"
          style={{
            background: 'transparent',
            border: 'none',
            backdropFilter: 'none',
            WebkitBackdropFilter: 'none',
            boxShadow: 'none',
            pointerEvents: 'none',
          }}
        >
          <div style={{ pointerEvents: 'auto' }}>
            {activeJourneyNotice ? (
              <span
                className="rwb-arch-3d-hint"
                data-live-journey="1"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 'var(--space-1-5)',
                  color: journeyToneColor,
                  fontWeight: 600,
                }}
              >
                <ShellIcon
                  name={
                    activeJourneyNotice.failed || activeJourneyNotice.tone === 'danger'
                      ? 'errorCircle'
                      : activeJourneyNotice.tone === 'warning'
                        ? 'warning'
                        : 'zap'
                  }
                />
                <span>{activeJourneyNotice.label}</span>
                {activeJourneyNotice.failed ? (
                  <span style={{ color: 'var(--color-danger)', fontWeight: 500 }}>· 失败</span>
                ) : typeof activeJourneyNotice.durationMs === 'number' &&
                  Number.isFinite(activeJourneyNotice.durationMs) ? (
                  <span style={{ color: 'var(--muted)', fontWeight: 400 }}>
                    · {Math.round(activeJourneyNotice.durationMs)}ms
                  </span>
                ) : null}
              </span>
            ) : (
              <span className="rwb-arch-3d-hint">批注</span>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}
