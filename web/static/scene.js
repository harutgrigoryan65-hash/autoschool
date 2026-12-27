// Перекрёсток в 3D (низкополигональный). Чистые функции: одинаково работают в браузере и в node.
// Движок считает список плоских фигур, а рисует его canvas (страница) или SVG (проверка кадров).
// Правостороннее движение, ось y направлена на юг, z вверх, центр перекрёстка в точке (0, 0).

const ARMS = { N: [0, -1], E: [1, 0], S: [0, 1], W: [-1, 0] };
const REACH = 320;
const ACCEL = 70;
const SPEED = 95;
const CLEARANCE = 5;
const START_PAUSE = 0.5;

const SIZES = {
  car: { length: 44, width: 21, parts: 1 },
  truck: { length: 66, width: 24, parts: 1 },
  bus: { length: 80, width: 25, parts: 1 },
  trolley: { length: 80, width: 25, parts: 1 },
  tram: { length: 122, width: 23, parts: 2 },
  van: { length: 54, width: 23, parts: 1 },
  tanker: { length: 66, width: 24, parts: 1 },
  moto: { length: 30, width: 11, parts: 1 },
  bike: { length: 25, width: 8, parts: 1 },
  people: { length: 12, width: 17, parts: 1 },
};
const WALK = 42;

const PAINT = {
  red: "#d3262c",
  green: "#2f9e52",
  blue: "#2467c4",
  yellow: "#f2b90c",
  black: "#1d2126",
  white: "#f4f4f1",
  orange: "#ee7a1c",
};

const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k];
const neg = (a) => [-a[0], -a[1]];
const right = (h) => [-h[1], h[0]];
const n = (x) => Math.round(x * 100) / 100;

export function buildPath(from, to, offset, radius) {
  const heading = neg(ARMS[from]);
  const out = ARMS[to];
  const start = add(add([0, 0], ARMS[from], REACH), right(heading), offset);
  const cross = heading[0] * out[1] - heading[1] * out[0];

  if (from === to) {
    // Разворот: доехать почти до середины и по полукругу на встречную сторону
    const before = REACH - 4;
    const arc = Math.PI * offset;
    const axis = add([0, 0], ARMS[from], 4);
    return {
      length: before * 2 + arc,
      turn: "left",
      turnEnd: before + arc,
      at(s) {
        if (s <= before) return { p: add(start, heading, s), h: heading };
        if (s >= before + arc) return { p: add(add(axis, right(heading), -offset), heading, before + arc - s), h: neg(heading) };
        const a = (s - before) / offset;
        const side = right(heading);
        return {
          p: add(add(axis, side, offset * Math.cos(a)), heading, offset * Math.sin(a)),
          h: add([heading[0] * Math.cos(a), heading[1] * Math.cos(a)], side, -Math.sin(a)),
        };
      },
    };
  }
  if (cross === 0) {
    const length = REACH * 2;
    return { length, turn: null, at: (s) => ({ p: add(start, heading, s), h: heading }) };
  }

  const turn = cross > 0 ? "right" : "left";
  const corner = add(add([0, 0], right(heading), offset), right(out), offset);
  const toCorner = Math.abs((corner[0] - start[0]) * heading[0] + (corner[1] - start[1]) * heading[1]);
  const before = toCorner - radius;
  const arc = (Math.PI / 2) * radius;
  const center = add(add(corner, heading, -radius), out, radius);
  const exit = add(corner, out, radius);

  return {
    length: before + arc + REACH,
    turn,
    turnEnd: before + arc,
    at(s) {
      if (s <= before) return { p: add(start, heading, s), h: heading };
      if (s >= before + arc) return { p: add(exit, out, s - before - arc), h: out };
      const a = (s - before) / radius;
      const p = add(add(center, out, -radius * Math.cos(a)), heading, radius * Math.sin(a));
      return { p, h: add([heading[0] * Math.cos(a), heading[1] * Math.cos(a)], out, Math.sin(a)) };
    },
  };
}

// Путь по точкам: для круга. За концами продолжается по прямой.
function pathThrough(points, extra) {
  const at = [0];
  for (let i = 1; i < points.length; i++) at.push(at[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  return {
    length: at.at(-1),
    ...extra(at),
    at(s) {
      let i = at.findIndex((v) => v >= s);
      if (i < 0) i = at.length - 1;
      if (i === 0) i = 1;
      const [a, b] = [points[i - 1], points[i]];
      const step = at[i] - at[i - 1];
      const h = [(b[0] - a[0]) / step, (b[1] - a[1]) / step];
      return { p: add(a, h, s - at[i - 1]), h };
    },
  };
}

const BEARING = { S: 0, E: 90, N: 180, W: 270 };
const RING = { inner: 42, outer: 102, lane: 72 };

function curve(a, da, b, db) {
  const k = Math.hypot(b[0] - a[0], b[1] - a[1]) * 0.36;
  const c1 = add(a, da, k);
  const c2 = add(b, db, -k);
  return Array.from({ length: 13 }, (_, i) => {
    const t = i / 12;
    const w = [(1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3];
    return [0, 1].map((j) => w[0] * a[j] + w[1] * c1[j] + w[2] * c2[j] + w[3] * b[j]);
  });
}

// Круговое движение против часовой стрелки. on: машина уже на круге (градусы от южного въезда).
function ringPath({ from, to, on, radius = RING.lane }) {
  const offset = 22;
  const point = (deg) => [radius * Math.sin((deg * Math.PI) / 180), radius * Math.cos((deg * Math.PI) / 180)];
  const heading = (deg) => [Math.cos((deg * Math.PI) / 180), -Math.sin((deg * Math.PI) / 180)];
  const points = [];
  let first = on;
  if (on === undefined) {
    const inward = neg(ARMS[from]);
    const lane = (d) => add(add([0, 0], ARMS[from], d), right(inward), offset);
    first = BEARING[from] + 42;
    points.push(lane(REACH), ...curve(lane(RING.outer + 6), inward, point(first), heading(first)));
  }
  let last = BEARING[to] - 42;
  while (last < first) last += 360;
  for (let deg = first; deg < last; deg += 4) points.push(point(deg));
  const out = ARMS[to];
  const leave = (d) => add(add([0, 0], out, d), right(out), offset);
  const bend = curve(point(last), heading(last), leave(RING.outer + 6), out);
  points.push(...bend, leave(REACH));
  const unique = points.filter((q, i) => !i || Math.hypot(q[0] - points[i - 1][0], q[1] - points[i - 1][1]) > 0.01);
  return pathThrough(unique, (at) => ({ turn: "right", turnEnd: at.at(-2) }));
}

// Пешеходы переходят дорогу arm в шаге от перекрёстка.
function walkPath(arm, half, dir) {
  const across = right(ARMS[arm]).map((v) => v * dir);
  const start = add(add([0, 0], ARMS[arm], half + 17), across, -half - 11);
  const length = 2 * (half + 11);
  return { length, turn: null, stop: length, at: (s) => ({ p: add(start, across, s), h: across }) };
}

// Траектория по опорным точкам: углы скругляются, машина останавливается в конце.
function viaPath(via, back = false, radius = 30) {
  const points = [via[0]];
  for (let i = 1; i < via.length - 1; i++) {
    const [a, b, c] = [via[i - 1], via[i], via[i + 1]];
    const [la, lc] = [Math.hypot(a[0] - b[0], a[1] - b[1]), Math.hypot(c[0] - b[0], c[1] - b[1])];
    const k = Math.min(radius, la / (i === 1 ? 1 : 2), lc / (i === via.length - 2 ? 1 : 2));
    const p = add(b, [(a[0] - b[0]) / la, (a[1] - b[1]) / la], k);
    const q = add(b, [(c[0] - b[0]) / lc, (c[1] - b[1]) / lc], k);
    for (let j = 0; j <= 8; j++) {
      const t = j / 8;
      points.push([0, 1].map((m) => (1 - t) ** 2 * p[m] + 2 * t * (1 - t) * b[m] + t * t * q[m]));
    }
  }
  points.push(via.at(-1));
  const unique = points.filter((q, i) => !i || Math.hypot(q[0] - points[i - 1][0], q[1] - points[i - 1][1]) > 0.01);
  const path = pathThrough(unique, () => ({ turn: null }));
  // back: задний ход, машина едет кормой вперёд.
  const at = back ? (q) => { const { p, h } = path.at(q); return { p, h: neg(h) }; } : path.at;
  return { ...path, at, back, halt: path.length };
}

const DIRS = { N: [0, -1], E: [1, 0], S: [0, 1], W: [-1, 0] };
const standing = (x, y, dir = "N") => ({ length: 0, turn: null, halt: 0, at: (s) => ({ p: add([x, y], DIRS[dir], s), h: DIRS[dir] }) });
const rideTime = (length) => 1 + length / 75;

function travelled(dt) {
  if (dt <= 0) return 0;
  const ramp = SPEED / ACCEL;
  return dt < ramp ? (ACCEL * dt * dt) / 2 : (SPEED * ramp) / 2 + SPEED * (dt - ramp);
}

function progress(v, t) {
  if (v.path.halt !== undefined) {
    const k = Math.min(1, Math.max(0, (t - v.start) / rideTime(v.path.halt)));
    return v.path.halt * k * k * (3 - 2 * k);
  }
  if (v.path.stop) return Math.min(v.path.stop, Math.max(0, t - v.start) * WALK);
  return v.s0 + travelled(t - v.start);
}

// Прямоугольники кузова (у трамвая две секции) в момент t.
export function bodies(v, t) {
  return bodiesAt(v, progress(v, t));
}

export function bodiesAt(v, s) {
  const { length, width, parts } = SIZES[v.type];
  if (v.path.back) {
    const { p, h } = v.path.at(s);
    return [{ x: p[0], y: p[1], a: Math.atan2(h[1], h[0]), length, width, index: 0 }];
  }
  const part = length / parts;
  const list = [];
  for (let i = 0; i < parts; i++) {
    const mid = s + length / 2 - part * (i + 0.5);
    const front = v.path.at(mid + part * 0.32).p;
    const rear = v.path.at(mid - part * 0.32).p;
    list.push({
      x: (front[0] + rear[0]) / 2,
      y: (front[1] + rear[1]) / 2,
      a: Math.atan2(front[1] - rear[1], front[0] - rear[0]),
      length: part,
      width,
      index: i,
    });
  }
  return list;
}

function corners(b, pad) {
  const c = Math.cos(b.a);
  const s = Math.sin(b.a);
  const l = b.length / 2 + pad;
  const w = b.width / 2 + pad;
  return [[l, w], [l, -w], [-l, -w], [-l, w]].map(([x, y]) => [b.x + x * c - y * s, b.y + x * s + y * c]);
}

export function touch(a, b, pad = 0) {
  const pa = corners(a, pad);
  const pb = corners(b, 0);
  for (const angle of [a.a, a.a + Math.PI / 2, b.a, b.a + Math.PI / 2]) {
    const axis = [Math.cos(angle), Math.sin(angle)];
    const proj = (ps) => ps.map((p) => p[0] * axis[0] + p[1] * axis[1]);
    const qa = proj(pa);
    const qb = proj(pb);
    if (Math.max(...qa) < Math.min(...qb) || Math.max(...qb) < Math.min(...qa)) return false;
  }
  return true;
}

export function collide(v1, v2, t, pad = 0) {
  return bodies(v1, t).some((a) => bodies(v2, t).some((b) => touch(a, b, pad)));
}

// Когда хвост машины покинул перекрёсток.
function clearTime(v, edge) {
  if (v.path.halt !== undefined) return v.start + rideTime(v.path.halt) + 0.3;
  if (v.path.stop) return v.start + v.path.stop / WALK;
  const { length } = SIZES[v.type];
  for (let t = v.start; ; t += 0.05) {
    const s = progress(v, t) - length / 2;
    const [x, y] = v.path.at(s).p;
    if (s > (v.path.turnEnd ?? REACH) - 10 && Math.max(Math.abs(x), Math.abs(y)) > edge + 6) return t;
  }
}

// Шаги идут строго по одному: пауза на чтение причины, проезд, перекрёсток свободен, следующий шаг.
// Без steps получается сцена до ответа: машины стоят, номеров и стрелок нет.
export function planScene(scene) {
  const tracks = scene.tracks || [];
  const arms = scene.arms || (scene.road ? ["S", "N"] : Object.keys(ARMS));
  const half = scene.narrow ? 30 : scene.wide ? 66 : tracks.length ? 62 : 44;
  const edge = scene.ring ? RING.outer : scene.road ? 0 : half;
  const lane = scene.wide ? 48 : tracks.length ? 42 : 22;
  const vehicles = scene.vehicles.map((raw) => {
    if (raw.type === "people") return { ...raw, path: walkPath(raw.at, half, raw.dir || 1), s0: 0, start: Infinity };
    if (raw.x !== undefined) return { ...raw, path: standing(raw.x, raw.y, raw.dir), s0: 0, start: Infinity, still: true };
    if (raw.via) return { ...raw, path: viaPath(raw.via), s0: 0, start: Infinity };
    const size = SIZES[raw.type].length;
    if (scene.ring) {
      const path = ringPath(raw);
      return { ...raw, path, s0: raw.on === undefined ? REACH - edge - 12 - size / 2 : 0, start: Infinity };
    }
    const offset = raw.offset ?? (raw.type === "tram" ? 14 : raw.type === "bike" ? half - 9 : lane);
    const turn = raw.from === raw.to ? "back" : buildPath(raw.from, raw.to, offset, 1).turn;
    const radius = raw.radius ?? (raw.type === "tram" ? (turn === "left" ? 60 : 32) : turn === "left" ? offset + 26 : 28);
    const path = buildPath(raw.from, raw.to, offset, radius);
    return { ...raw, path, s0: REACH - half - 12 - size / 2 - (raw.back || 0), start: Infinity };
  });

  const byId = Object.fromEntries(vehicles.map((v) => [v.id, v]));
  const ways = (scene.ways || []).map((way) => ({ ...way, path: viaPath(way.via, way.back) }));
  const trials = [];
  let time = START_PAUSE;
  const steps = (scene.steps || []).map((step, index) => {
    const go = time + Math.min(3.4, 1.2 + step.why.length * 0.022);
    if (!step.go?.length) {
      // Шаг про траектории: по разрешённой едет машина, запрещённая только краснеет.
      const result = { ...step, go, start: time, end: go + 0.9 };
      for (const id of step.flags || []) byId[id].flag = { ok: step.ok, order: index };
      for (const i of step.ways || []) {
        ways[i].order = index;
        ways[i].ok = step.ok;
        if (!step.ok) continue;
        const base = byId[ways[i].by || "you"];
        const trial = { ...base, path: ways[i].path, start: go, still: false, trial: true, order: index + 1 };
        result.end = Math.max(result.end, clearTime(trial, edge) + 0.4);
        trials.push(trial);
        base.away = [...(base.away || []), result];
        trial.show = result;
      }
      time = result.end;
      return result;
    }
    const group = step.go.map((id) => byId[id]);
    group.forEach((v) => { v.start = go; v.order = index + 1; });
    const end = Math.max(...group.map((v) => clearTime(v, edge)));
    const result = { ...step, start: time, go, end };
    time = end;
    return result;
  });
  if (steps.length && vehicles.some((v) => !v.order && !v.still && !(scene.waits || []).includes(v.id))) throw new Error("Не у всех машин указана очередь");
  return { scene, half, edge, arms, lane, tracks, vehicles: [...vehicles, ...trials], ways, steps, duration: time + 0.8 };
}

// Пробный проезд виден только в свой шаг, а сама машина на это время уходит со своего места.
export function shown(v, t) {
  if (v.trial) return t >= v.show.start && t < v.show.end;
  return !(v.away || []).some((step) => t >= step.start && t < step.end);
}

export function stepAt(plan, t) {
  if (!plan.steps.length) return -1;
  if (t >= plan.steps.at(-1).end) return plan.steps.length;
  return Math.max(0, plan.steps.findLastIndex((s) => t >= s.start));
}

/* Камера и фигуры */

export const WIDTH = 400;
export const HEIGHT = 280;
const TARGET = [0, 2, 0];
const DISTANCE = 433;
const LENS = 505;
const NEAR = 20;
const LIGHT = unit([-0.45, 0.42, 0.79]);

// Камера ходит по сфере вокруг перекрёстка. turn: поворот от южной дороги, tilt: наклон вниз, в радианах.
export const CAMERA = { turn: -0.163, tilt: 0.64 };
const TILT = [0.46, 1.45];
let EYE, FORWARD, SIDE, UP, FOCAL;

export function orbit(camera, dTurn, dTilt) {
  return { turn: camera.turn + dTurn, tilt: Math.min(TILT[1], Math.max(TILT[0], camera.tilt + dTilt)) };
}

function aim({ turn, tilt }, focal) {
  const flatten = Math.cos(tilt) * DISTANCE;
  EYE = [TARGET[0] + Math.sin(turn) * flatten, TARGET[1] + Math.cos(turn) * flatten, Math.sin(tilt) * DISTANCE];
  FORWARD = unit(sub(TARGET, EYE));
  SIDE = unit(cross(FORWARD, [0, 0, 1]));
  UP = cross(SIDE, FORWARD);
  FOCAL = focal;
}

function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
function unit(a) { const k = Math.hypot(...a); return a.map((v) => v / k); }

const depth = (p) => dot(sub(p, EYE), FORWARD);

function project(p) {
  const d = sub(p, EYE);
  const z = Math.max(NEAR, dot(d, FORWARD));
  // Вектор SIDE смотрит влево от направления взгляда, потому что ось y направлена на юг.
  return [WIDTH / 2 - (dot(d, SIDE) * FOCAL) / z, HEIGHT / 2 - (dot(d, UP) * FOCAL) / z];
}

function tint(hex, k) {
  const v = parseInt(hex.slice(1), 16);
  return `rgb(${[v >> 16, (v >> 8) & 255, v & 255].map((c) => Math.round(Math.min(255, c * k))).join(",")})`;
}

// Часть фигуры за спиной камеры отрезается.
function clip(points) {
  const far = points.map(depth);
  if (far.every((d) => d >= NEAR)) return points;
  return points.flatMap((p, i) => {
    const j = (i + 1) % points.length;
    const kept = far[i] >= NEAR ? [p] : [];
    if ((far[i] >= NEAR) === (far[j] >= NEAR)) return kept;
    const k = (NEAR - far[i]) / (far[j] - far[i]);
    return [...kept, p.map((v, n) => v + (points[j][n] - v) * k)];
  });
}

const poly = (points, fill, alpha = 1) => ({ points: clip(points).map(project), fill, alpha });
const flat = (points, fill, alpha) => poly(points.map(([x, y]) => [x, y, 0]), fill, alpha);
const rect = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];

// Поверхность видна, только если повёрнута к камере. center помогает развернуть нормаль наружу.
function face(points, color, center) {
  let normal = unit(cross(sub(points[1], points[0]), sub(points[2], points[0])));
  if (dot(normal, sub(points[0], center)) < 0) normal = normal.map((v) => -v);
  if (dot(normal, sub(EYE, points[0])) <= 0) return null;
  return poly(points, tint(color, 0.66 + 0.42 * Math.max(0, dot(normal, LIGHT))));
}

// Усечённая пирамида: низ и верх заданы как [x0, x1, полуширина, z].
function solid(place, low, high, colors) {
  const ring = ([x0, x1, w, z]) => [[x1, -w, z], [x1, w, z], [x0, w, z], [x0, -w, z]].map(place);
  const a = ring(low);
  const b = ring(high);
  const center = [0, 1, 2].map((i) => (a[0][i] + a[2][i] + b[0][i] + b[2][i]) / 4);
  const side = (i, j) => [a[i], a[j], b[j], b[i]];
  const { front, back, side: flank, top } = colors;
  return [face(side(0, 1), front, center), face(side(1, 2), flank, center), face(side(2, 3), back, center),
    face(side(3, 0), flank, center), face(b, top, center)].filter(Boolean);
}

const paint = (c) => ({ front: c, back: c, side: c, top: c });

/* Земля */

const ASPHALT = "#5d646c";
const GRASS = "#98bd7c";
const FAR = 700;

function ground({ scene, half, edge, arms, tracks }) {
  const out = [];
  const add2 = (points, fill, alpha) => out.push(flat(points, fill, alpha));
  const h = half;
  const disc = (radius) => Array.from({ length: 48 }, (_, i) =>
    [radius * Math.cos((i * Math.PI) / 24), radius * Math.sin((i * Math.PI) / 24)]);
  const strip = (arm, wide, from) => {
    const a = ARMS[arm];
    const side = right(a);
    return [[from, -wide], [FAR, -wide], [FAR, wide], [from, wide]].map(([d, o]) => add([a[0] * d, a[1] * d], side, o));
  };
  add2(rect(-FAR, -FAR, FAR, FAR), GRASS);
  const walk = h + 24;
  const curb = scene.rural ? "#cbb994" : "#d5d8d9";
  if (scene.bridge) add2(rect(-FAR, scene.bridge[0], FAR, scene.bridge[1]), "#6fa9cf");
  add2(scene.ring ? disc(edge + 24) : rect(-walk, -walk, walk, walk), curb);
  for (const arm of arms) add2(strip(arm, walk, 0), curb);

  // Асфальт: середина, дороги и скруглённые углы между соседними дорогами
  const r = 16;
  const pieces = [scene.ring ? disc(edge) : rect(-h, -h, h, h), ...arms.map((arm) => strip(arm, h, h - 3))];
  for (const [first, second] of ["NE", "ES", "SW", "WN"]) {
    if (scene.ring || !arms.includes(first) || !arms.includes(second)) continue;
    const [sx, sy] = add(ARMS[first], ARMS[second]);
    const arc = Array.from({ length: 7 }, (_, i) => (i / 6) * (Math.PI / 2))
      .map((q) => [sx * (h + r - r * Math.sin(q)), sy * (h + r - r * Math.cos(q))]);
    pieces.push([[sx * (h - 3), sy * (h - 3)], [sx * (h + r), sy * (h - 3)], ...arc, [sx * (h - 3), sy * (h + r)]]);
  }
  if (!scene.rural) for (const piece of pieces) out.push(poly(piece.map(([x, y]) => [x, y, 1.8]), "#eef0f0"));
  for (const piece of pieces) add2(piece, ASPHALT);
  for (const arm of scene.dirt || []) add2(strip(arm, h, h + 8), "#b3946a");
  if (scene.ring) {
    out.push(poly(disc(RING.inner + 3).map(([x, y]) => [x, y, 2]), "#eef0f0"), poly(disc(RING.inner).map(([x, y]) => [x, y, 2]), "#7fb067"));
  }

  const crossed = scene.vehicles.filter((v) => v.type === "people").map((v) => v.at);
  for (const arm of arms) {
    if (scene.plain || (scene.dirt || []).includes(arm)) continue;
    const a = ARMS[arm];
    const side = right(neg(a));
    const bar = (d1, d2, o1, o2) => add2([[d1, o1], [d2, o1], [d2, o2], [d1, o2]]
      .map(([d, o]) => add([a[0] * d, a[1] * d], side, o)), "#ffffff");
    const limit = 560;
    const railed = tracks.some((t) => t.includes(arm));
    const zebra = crossed.includes(arm) || (scene.zebra || []).includes(arm);
    if (zebra) for (let o = -h + 3; o < h - 4; o += 11) bar(h + 8, h + 26, o, o + 6);
    const line = arm === "N" || arm === "S" ? scene.line : null;
    const median = scene.median === true ? arm === "N" || arm === "S" : (scene.median || "").includes(arm);
    if (median) {
      out.push(poly([[edge && edge + 8, -5], [limit, -5], [limit, 5], [edge && edge + 8, 5]].map(([d, o]) => [...add([a[0] * d, a[1] * d], side, o), 1.6]), "#7fb067"));
    }
    if (scene.rural && scene.road) for (const o of [-h + 2, h - 4]) bar(0, limit, o, o + 2);
    for (let d = scene.road ? 5 : edge + (zebra ? 32 : 14); d < limit; d += 25) {
      if (line) {
        const flip = arm === "N" ? -1 : 1; // near: прерывистая со стороны нашей полосы
        const half2 = (o) => (o * flip > 0 ? [o, o + (o > 0 ? 1.8 : -1.8)].sort((p, q) => p - q) : [o + (o > 0 ? 0 : -1.8), o + (o > 0 ? 1.8 : 0)]);
        const [ours, theirs] = [half2(1.8 * flip), half2(-1.8 * flip)];
        if (line === "solid") bar(d, d + 25.5, -1.2, 1.2);
        if (line === "double" || line === "far") bar(d, d + 25.5, ...ours);
        if (line === "double" || line === "near") bar(d, d + 25.5, ...theirs);
        if (line === "near") bar(d, d + 14, ...ours);
        if (line === "far") bar(d, d + 14, ...theirs);
        if (line === "reverse") for (const o of [-1.8, 1.8]) bar(d, d + 17, o - 0.9, o + 0.9);
        if (scene.wide) for (const o of [32, -34]) bar(d, d + 13, o, o + 2);
      } else if (median) { if (scene.wide) { bar(d, d + 13, 32, 34); bar(d, d + 13, -34, -32); } }
      else if (scene.wide) { bar(d, d + 26, -1.1, 1.1); bar(d, d + 13, 32, 34); bar(d, d + 13, -34, -32); }
      else if (railed) { bar(d, d + 14, 27, 29); bar(d, d + 14, -29, -27); }
      else bar(d, d + 15, -1.1, 1.1);
    }
    // До ответа разметка у других въездов не подсказывает, как идёт главная дорога.
    const sign = scene.mainRoad && !scene.steps && arm !== "S" ? null : scene.signs?.[arm];
    const inner = railed ? 29 : 2;
    if (zebra) continue;
    if (scene.road) continue;
    if (sign === "stop" || (scene.lights || {})[arm] || (arm === "S" && scene.stopline)) bar(edge + 4, edge + 9, inner, h - 3);
    else if (sign === "yield") for (let o = inner; o < h - 6; o += 9) bar(edge + 4, edge + 8, o, o + 5.5);
  }

  for (const item of scene.paint || []) painted(item, add2, h);
  if (scene.rail !== undefined) {
    for (let i = 0; i < (scene.rails || 1); i++) {
      const y = scene.rail - i * 34;
      add2(rect(-FAR, y - 17, FAR, y + 17), "#8f8578");
      add2(rect(-h, y - 17, h, y + 17), "#6d6a67");
      for (let x = -480; x < 480; x += 13) if (Math.abs(x + 3) > h) add2(rect(x, y - 13, x + 6, y + 13), "#6b5644");
      for (const o of [-8, 8]) add2(rect(-FAR, y + o - 1.2, FAR, y + o + 1.2), "#d3d7da");
    }
  }
  for (const y of scene.road ? scene.zebra || [] : []) for (let x = -h + 4; x < h - 4; x += 11) add2(rect(x, y - 10, x + 6, y + 10), "#ffffff");

  for (const [from, to] of tracks) {
    for (const [f, t] of [[from, to], [to, from]]) {
      const turn = buildPath(f, t, 14, 1).turn;
      const path = buildPath(f, t, 14, turn === "left" ? 60 : 32);
      for (const o of [-5, 5]) out.push(...ribbon(path, -260, path.length + 260, o, 1.3, "#c7ccd1", 1));
    }
  }
  return out;
}

// Стрелки «куда можно»: L влево, S прямо, R вправо, U назад. Размер 1: около 18 на 18.
function glyph(dirs, k = 1, cx = 0, cy = 0) {
  const out = [];
  const add4 = (points) => out.push(points.map(([x, y]) => [cx + x * k, cy + y * k]));
  if (dirs === "U") {
    add4([[2.6, 9], [5.2, 9], [5.2, -4], [2.6, -5]]);
    add4([[-4.8, -4], [-2, -8.4], [2.6, -8.4], [5.2, -4], [2.6, -5], [1.4, -6], [-1, -6], [-2.2, -4]]);
    add4([[-4.8, -4.2], [-2.2, -4.2], [-2.2, 3], [-4.8, 3]]);
    add4([[-7.4, 2.4], [0.4, 2.4], [-3.5, 8]]);
    return out;
  }
  const high = dirs.includes("S") ? -4 : -1.2;
  add4([[-1.3, 9], [1.3, 9], [1.3, high], [-1.3, high]]);
  if (dirs.includes("S")) add4([[-4, -3.6], [4, -3.6], [0, -10]]);
  for (const [name, m] of [["L", -1], ["R", 1]]) {
    if (!dirs.includes(name)) continue;
    add4([[-1.3 * m, -1.3], [5 * m, -1.3], [5 * m, 1.3], [-1.3 * m, 1.3]]);
    add4([[4.6 * m, -4], [10 * m, 0], [4.6 * m, 4]]);
  }
  return out;
}

const LETTER_A = [[[-6, 9], [-3.6, 9], [0.6, -9], [-1.4, -9]], [[6, 9], [3.6, 9], [-0.6, -9], [1.4, -9]], [[-3.4, 3.6], [3.4, 3.6], [2.8, 1.2], [-2.8, 1.2]]];

function painted([kind, x, y, extra, color], add2, h) {
  const fill = color || "#ffffff";
  if (kind === "A") LETTER_A.forEach((points) => add2(points.map(([u, v]) => [x + u * 1.1, y + v * 1.9]), fill));
  if (kind === "arrow") glyph(extra).forEach((points) => add2(points.map(([u, v]) => [x + u * 0.9, y + v * 2]), fill));
  if (kind === "line") add2(rect(x - 1.2, y, x + 1.2, extra), fill);
  if (kind === "dash") for (let q = y; q < extra; q += 20) add2(rect(x - 1.2, q, x + 1.2, q + 11), fill);
  if (kind === "cross") add2(rect(x, y - 2.5, extra, y + 2.5), fill);
  if (kind === "zigzag") {
    for (let q = y, side = 1; q < extra; q += 16, side = -side) {
      add2([[x + 7 * side - 1.2, q], [x + 7 * side + 1.2, q], [x - 7 * side + 1.2, q + 16], [x - 7 * side - 1.2, q + 16]], fill);
    }
  }
  if (kind === "grid") {
    const q = extra;
    for (const [a, b, c, d] of [[-q, -q, q, -q], [q, -q, q, q], [q, q, -q, q], [-q, q, -q, -q], [-q, -q, q, q], [q, -q, -q, q]]) {
      const w = unit([c - a, d - b, 0]);
      const o = [-w[1] * 1.3, w[0] * 1.3];
      add2([[x + a + o[0], y + b + o[1]], [x + c + o[0], y + d + o[1]], [x + c - o[0], y + d - o[1]], [x + a - o[0], y + b - o[1]]], fill);
    }
  }
}

function ribbon(path, from, to, offset, width, fill, alpha) {
  const left = [];
  const rightSide = [];
  for (let s = from; ; s = Math.min(to, s + 7)) {
    const { p, h } = path.at(s);
    const side = right(h);
    left.push(add(p, side, offset - width / 2));
    rightSide.push(add(p, side, offset + width / 2));
    if (s >= to) break;
  }
  return [flat([...left, ...rightSide.reverse()], fill, alpha)];
}

/* Дома, деревья, знаки */

function building(x0, x1, y0, y1, full, color, up = 1) {
  const height = full * up;
  const cy = (y0 + y1) / 2;
  const place = ([x, y, z]) => [x, cy + y, z];
  const shapes = solid(place, [x0, x1, (y1 - y0) / 2, 0], [x0, x1, (y1 - y0) / 2, height],
    { front: color, back: color, side: color, top: "#a9786a" });
  const pane = (points, center) => {
    const f = face(points, "#4b5c69", center);
    if (f) shapes.push(f);
  };
  const center = [(x0 + x1) / 2, cy, height / 2];
  for (let z = 12; z + 13 < height; z += 23) {
    for (let x = x0 + 9; x + 9 < x1; x += 20) {
      for (const y of [y0, y1]) pane([[x, y, z], [x + 9, y, z], [x + 9, y, z + 13], [x, y, z + 13]], center);
    }
    for (let y = y0 + 9; y + 9 < y1; y += 20) {
      for (const x of [x0, x1]) pane([[x, y, z], [x, y + 9, z], [x, y + 9, z + 13], [x, y, z + 13]], center);
    }
  }
  return { key: depth([center[0], center[1], 0]), shapes };
}

function tree(x, y, k = 1) {
  const place = ([a, b, z]) => [x + a * k, y + b * k, z * k];
  const shade = flat(Array.from({ length: 10 }, (_, i) =>
    [x + 5 + 14 * k * Math.cos(i * 0.628), y - 4 + 10 * k * Math.sin(i * 0.628)]), "#20301b", 0.22);
  return { key: depth([x, y, 0]), shapes: [shade,
    ...solid(place, [-1.8, 1.8, 1.8, 0], [-1.4, 1.4, 1.4, 14], paint("#7a5a41")),
    ...solid(place, [-11, 11, 11, 9], [-6, 6, 6, 21], paint("#4f8f45")),
    ...solid(place, [-9, 9, 9, 20], [-1.5, 1.5, 1.5, 38], paint("#5ba24f"))] };
}

// Дом между камерой и перекрёстком опускается, чтобы не закрывать дорогу. 1: дальняя сторона, -1: ближняя.
function rise(x, y) {
  const toward = (x * EYE[0] + y * EYE[1]) / (Math.hypot(x, y) * Math.hypot(EYE[0], EYE[1]));
  const k = Math.min(1, Math.max(0, (0.35 - toward) / 0.75));
  return 2 * k * k * (3 - 2 * k) - 1;
}

function lot([x0, x1], [y0, y1], height, color, trees = []) {
  const up = rise((x0 + x1) / 2, (y0 + y1) / 2);
  if (up > 0.02) return [building(Math.min(x0, x1), Math.max(x0, x1), Math.min(y0, y1), Math.max(y0, y1), height, color, up)];
  return up < -0.02 ? trees.map(([x, y]) => tree(x, y, -0.9 * up)) : [];
}

const FACADES = ["#dc9f8c", "#e2ab98", "#e6b7a4", "#d39583", "#dcb08f", "#d9a18a"];

function city({ half, edge, arms, scene }) {
  const b = (scene.ring ? edge - 18 : half) + 40;
  const out = [];
  // На рельсах и на воде деревья не растут.
  const dry = (y) => Math.abs(y - (scene.rail ?? 999)) >= 40 && !(scene.bridge && y > scene.bridge[0] - 15 && y < scene.bridge[1] + 15);
  if (scene.rural) {
    // За городом вместо домов деревья, ближние к камере опускаются так же, как дома.
    for (const sx of [-1, 1]) {
      for (const [i, y] of [-250, -205, -150, -108, 108, 150, 205].entries()) {
        const x = sx * (half + 52 + ((i * 37) % 46));
        if (!dry(y)) continue;
        const up = rise(x, y);
        if (up > 0.02) out.push(tree(x, y, 1.15 * up));
      }
    }
    return out;
  }
  if (scene.ring) out.push(tree(0, 0, 1));
  if (!arms.includes("N")) out.push(...lot([-58, 58], [-b, -b - 92], 66, FACADES[4], [[-30, -b - 20], [26, -b - 34]]));
  for (const [arm, k] of [["W", -1], ["E", 1]]) {
    if (!arms.includes(arm)) for (const [x, y] of [[40, -10], [84, 16], [128, -12]]) if (dry(y)) out.push(tree(k * (half + x), y, 0.9));
  }
  [[-1, -1, 64], [1, -1, 78], [-1, 1, 72], [1, 1, 60]].forEach(([sx, sy, height], i) => {
    const line = (k, ...values) => values.map((v) => k * (b + v));
    out.push(
      ...lot(line(sx, 0, 115), line(sy, 0, 92), height, FACADES[i % 6], [[sx * (b + 18), sy * (b + 22)], [sx * (b + 64), sy * (b + 8)]].filter(([, y]) => dry(y))),
      ...lot(line(sx, 128, 262), line(sy, 0, 92), 142 - height, FACADES[(i + 2) % 6]),
      ...lot(line(sx, 0, 100), line(sy, 106, 230), 136 - height, FACADES[(i + 4) % 6]));
    if (scene.ring) return;
    for (const along of [114, 166]) {
      const [x, y] = [sx * (half + 33), sy * (half + along)];
      const up = rise(x, y);
      if (up > 0.02 && dry(y)) out.push(tree(x, y, up));
    }
  });
  return out;
}

// Знак стоит справа от дороги и повёрнут к тем, кто по ней подъезжает. С других сторон видна изнанка.
function post(plan, arm, t) {
  const { half, edge, scene } = plan;
  const kind = scene.signs?.[arm];
  const light = scene.lights?.[arm];
  const a = ARMS[arm];
  const across = right(neg(a));
  const base = add([a[0] * (edge + 16), a[1] * (edge + 16)], across, half + 15);
  const plated = Boolean(scene.mainRoad && kind);
  const K = 1.02;
  const middle = plated ? 40 : 29;
  const facing = dot([...a, 0], sub(EYE, [...base, middle])) > 0;
  // Точка на плоскости знака: u вправо и v вниз глазами водителя, out вперёд к нему.
  const at = (u, v, out = 0) => [...add(add(base, across, u * K), a, out), middle - v * K];
  const shape = (points, fill, dy = 0) => facing && shapes.push(poly(points.map(([u, v]) => at(u, v + dy, 1.2)), fill));
  const ring = (count, radius, turn = 0) => Array.from({ length: count }, (_, i) => {
    const q = turn + (i * 2 * Math.PI) / count;
    return [Math.cos(q) * radius, Math.sin(q) * radius];
  });
  const box = (w, v = w, dx = 0, dy = 0) => [[dx - w, dy - v], [dx + w, dy - v], [dx + w, dy + v], [dx - w, dy + v]];
  const shapes = [];
  // Пластина с толщиной: торец и та сторона, которая смотрит на камеру.
  const plate = (points, fill, back, dy = 0, thick = 1.2) => {
    const front = points.map(([u, v]) => at(u, v + dy, 1.2));
    const rear = points.map(([u, v]) => at(u, v + dy, -thick));
    const center = at(points.reduce((sum, p) => sum + p[0], 0) / points.length, points.reduce((sum, p) => sum + p[1], 0) / points.length + dy);
    points.forEach((_, i) => {
      const j = (i + 1) % points.length;
      const f = face([front[i], front[j], rear[j], rear[i]], back, center);
      if (f) shapes.push(f);
    });
    shapes.push(facing ? poly(front, fill) : poly(rear, back));
  };
  const steel = "#aab1b7";
  const up = kind ? (kind === "yield" ? -32 : -36) : -10;
  const pole = solid(([u, v, z]) => [base[0] + u, base[1] + v, z], [-1, 1, 1, 0], [-1, 1, 1, middle - (light ? up : 0) * K], paint("#8b939a"));
  if (facing) shapes.push(...pole);

  if (kind === "main") {
    plate(ring(4, 14), "#30363c", steel);
    shape(ring(4, 12.8), "#ffffff");
    shape(ring(4, 8.8), "#f7bf00");
  } else if (kind === "yield") {
    plate([[-14, -10], [14, -10], [0, 14]], "#c8171e", steel);
    shape([[-7.8, -6.4], [7.8, -6.4], [0, 7]], "#ffffff");
  } else if (kind === "stop") {
    plate(ring(8, 14, Math.PI / 8), "#ffffff", steel);
    shape(ring(8, 12.8, Math.PI / 8), "#c8171e");
    if (facing && depth(at(0, 0)) > NEAR) {
      const [o, u, v] = [at(0, 0, 1.2), at(1, 0, 1.2), at(0, 1, 1.2)].map(project);
      shapes.push({ text: "STOP", x: 0, y: 0, size: 8.4, fill: "#ffffff", matrix: [u[0] - o[0], u[1] - o[1], v[0] - o[0], v[1] - o[1], o[0], o[1]] });
    }
  } else if (kind === "ring") {
    plate(ring(24, 14), "#ffffff", steel);
    shape(ring(24, 13), "#0b57a4");
    for (let i = 0; i < 3; i++) {
      const q = -Math.PI / 2 + (i * 2 * Math.PI) / 3;
      const spot = (angle, radius) => [Math.cos(angle) * radius, Math.sin(angle) * radius];
      const arc = (radius, from, to) => Array.from({ length: 6 }, (_, j) => spot(q - from - ((to - from) * j) / 5, radius));
      shape([...arc(9.2, 0, 1.2), ...arc(6.4, 0, 1.2).reverse()], "#ffffff");
      shape([spot(q - 1.15, 11.2), spot(q - 1.15, 4.4), spot(q - 1.85, 7.8)], "#ffffff");
    }
  }
  if (plated) {
    // Рисунок на табличке такой, каким его видит подъезжающий водитель.
    const spin = { S: 0, W: -Math.PI / 2, N: Math.PI, E: Math.PI / 2 }[arm];
    plate(box(10), "#30363c", steel, 24);
    shape(box(9), "#ffffff", 24);
    for (const road of plan.arms) {
      const [dx, dy] = ARMS[road];
      const q = [dx * Math.cos(spin) - dy * Math.sin(spin), dx * Math.sin(spin) + dy * Math.cos(spin)];
      const w = scene.mainRoad.includes(road) ? 2.3 : 0.6;
      const o = right(q);
      shape(box(w), "#22262b", 24);
      shape([add([0, 0], o, w), add([q[0] * 8, q[1] * 8], o, w), add([q[0] * 8, q[1] * 8], o, -w), add([0, 0], o, -w)], "#22262b", 24);
    }
  }
  if (light) {
    const lamp = (dy, on, fill) => shape(ring(16, 5.2), on ? fill : "#3f474f", up + dy);
    plate(box(8.4, 19.4), "#ffffff", "#3a4149", up, 7);
    shape(box(7.4, 18.4), "#1b2026", up);
    // red, green, blink, redyellow, off; вторая часть после дефиса: стрелка в дополнительной секции.
    const [main, arrow] = light.split("-");
    lamp(-11.8, main.startsWith("red"), "#ff3b30");
    lamp(0, main === "redyellow" || (main === "blink" && Math.floor(t * 1.6) % 2 === 0), "#ffc21a");
    lamp(11.8, main === "green", "#25d366");
    if (arrow) {
      const m = arrow.startsWith("left") ? -1 : 1;
      plate(box(7, 6.5, 15.4 * m, 11.9), "#ffffff", "#3a4149", up, 7);
      shape(box(6.2, 5.5, 15.4 * m, 11.9), "#1b2026", up);
      const on = arrow.endsWith("off") ? "#3f474f" : "#25d366";
      if (arrow === "up") shape([[14.3, 16.7], [14.3, 12], [11.5, 12], [15.4, 6.8], [19.3, 12], [16.5, 12], [16.5, 16.7]], on, up);
      else shape([[10.4, 10.8], [15, 10.8], [15, 8], [20.2, 11.9], [15, 15.8], [15, 13], [10.4, 13]].map(([u, v]) => [15.4 * m + (u - 15.4) * m, v]), on, up);
    }
  }
  if (!facing) shapes.push(...pole);
  return { key: depth([...base, 0]), shapes };
}

/* Прочие знаки, регулировщик, предметы */

const circle = (radius, cx = 0, cy = 0, count = 24) => Array.from({ length: count }, (_, i) =>
  [cx + radius * Math.cos((i * 2 * Math.PI) / count), cy + radius * Math.sin((i * 2 * Math.PI) / count)]);
const square = (w, v = w, cx = 0, cy = 0) => [[cx - w, cy - v], [cx + w, cy - v], [cx + w, cy + v], [cx - w, cy + v]];
const slash = (q, w = 1.4) => {
  const [c, s1] = [Math.cos(q), Math.sin(q)];
  return [[-12 * c - w * s1, -12 * s1 + w * c], [12 * c - w * s1, 12 * s1 + w * c], [12 * c + w * s1, 12 * s1 - w * c], [-12 * c + w * s1, -12 * s1 - w * c]];
};
const stroke = (points, w = 1.3) => points.slice(1).map((b, i) => {
  const a = points[i];
  const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  const o = [(-(b[1] - a[1]) / l) * w, ((b[0] - a[0]) / l) * w];
  return [[a[0] + o[0], a[1] + o[1]], [b[0] + o[0], b[1] + o[1]], [b[0] - o[0], b[1] - o[1]], [a[0] - o[0], a[1] - o[1]]];
});

// Силуэты в квадрате примерно 18 на 12.
const FIGURES = {
  car: [[[-8, 3], [-8, 0], [-5, -1], [-3, -4.5], [3.5, -4.5], [5.5, -1], [8, 0], [8, 3]], circle(1.9, -4.6, 3, 10), circle(1.9, 4.6, 3, 10)],
  truck: [[[-8, 3], [-8, -5], [2, -5], [2, 3]], [[3, 3], [3, -3.4], [6, -3.4], [8, 0], [8, 3]], circle(1.9, -4.6, 3.4, 10), circle(1.9, 5, 3.4, 10)],
  bus: [[[-8, 3], [-8, -4.6], [8, -4.6], [8, 3]], circle(1.9, -4.6, 3.2, 10), circle(1.9, 4.6, 3.2, 10)],
  walk: [circle(1.7, 0.6, -6.6, 10), ...stroke([[0, -4.6], [0, 0.6]], 1.7), ...stroke([[0, 0.4], [-2.8, 6.6]], 1.1), ...stroke([[0, 0.4], [3, 6.4]], 1.1), ...stroke([[0, -3.8], [3.4, -0.6]], 0.8), ...stroke([[0, -3.8], [-3, -0.8]], 0.8)],
  work: [circle(1.7, -1, -6, 10), ...stroke([[-1.6, -4], [-3, 1]], 1.7), ...stroke([[-3, 1], [-5, 6]], 1), ...stroke([[-3, 1], [0, 6]], 1), ...stroke([[-1.4, -3], [5, 4]], 0.7), [[2, 6], [8, 6], [5, 2]]],
  fence: [...stroke([[-7, 0], [7, 0]], 0.8), ...stroke([[-7, 4], [7, 4]], 0.8), ...[-6, -3, 0, 3, 6].flatMap((x) => stroke([[x, -4], [x, 6]], 0.9))],
  train: [[[-7, 3], [-7, -1], [2, -1], [2, -5], [7, -5], [7, 3]], [[-5.6, -1], [-5.6, -4], [-3.8, -4], [-3.8, -1]], circle(2, -4.6, 3.6, 10), circle(2, 0, 3.6, 10), circle(2, 4.8, 3.6, 10)],
  cross: [...stroke([[0, -6.5], [0, 6.5]], 1.7), ...stroke([[-5, 1], [5, 1]], 0.9)],
  side: [...stroke([[0, -6.5], [0, 6.5]], 1.7), ...stroke([[0, 1], [5, 1]], 0.9)],
  sideleft: [...stroke([[0, -6.5], [0, 6.5]], 1.7), ...stroke([[0, 1], [-5, 1]], 0.9)],
  equal: [...stroke([[-4, -4.4], [4, 5]], 1.5), ...stroke([[4, -4.4], [-4, 5]], 1.5)],
  bend: [...stroke([[-1.5, 6], [-1.5, 0], [2.6, -3.4]], 1.3), [[1, -5.6], [5.6, -6], [4.4, -1.6]]],
  zig: [...stroke([[3, 6], [3, 0.6], [-3, 0.6], [-3, -3]], 1.2), [[-5.6, -2.6], [-0.4, -2.6], [-3, -6.8]]],
  narrow: [...stroke([[-3, 6], [-3, -6]], 1.1), ...stroke([[4, 6], [4, 1], [1.6, -2], [1.6, -6]], 1.1)],
  hill: [[[-7, 6], [7, 6], [7, -3]]],
  down: [[[-7, 6], [7, 6], [-7, -3]]],
};
const BLUE = "#0b57a4";
const RED = "#c8171e";
const INK = "#22262b";

// Описание знака: вид, после двоеточия надпись или стрелки. Возвращает фигуры на плоскости знака.
function design(code) {
  const [kind, arg = ""] = code.split(":");
  const out = [];
  const put = (points, fill) => out.push({ points, fill });
  const many = (list, fill, k = 1, dy = 0) => list.forEach((points) => put(points.map(([x, y]) => [x * k, y * k + dy]), fill));
  const text = (value, size, fill, y = 0) => out.push({ text: value, size, fill, y });
  let outline = circle(14);
  const banned = () => { put(circle(14), RED); put(circle(10.8), "#ffffff"); };
  if (kind === "must") { put(circle(13), BLUE); many(glyph(arg, 0.95), "#ffffff"); }
  else if (kind === "min") { put(circle(13), BLUE); text(arg, 12, "#ffffff"); }
  else if (kind === "no") { banned(); many(glyph(arg, 0.78), INK); put(slash(Math.PI / 4), RED); }
  else if (kind === "ban") { banned(); if (FIGURES[arg]) many(FIGURES[arg], INK, 0.95); }
  else if (kind === "limit") { banned(); text(arg, 12, INK); }
  else if (kind === "brick") { put(circle(13), RED); put(square(9.5, 2.3), "#ffffff"); }
  else if (kind === "nopass") { banned(); many(FIGURES.car, RED, 0.5, 0); out.slice(-3).forEach((f) => { f.points = f.points.map(([x, y]) => [x - 4.6, y]); }); many(FIGURES.car, INK, 0.5, 0); out.slice(-3).forEach((f) => { f.points = f.points.map(([x, y]) => [x + 4.6, y]); }); }
  else if (kind === "nopasstruck") { banned(); many(FIGURES.truck, RED, 0.5, 0); out.slice(-4).forEach((f) => { f.points = f.points.map(([x, y]) => [x - 4.6, y]); }); many(FIGURES.car, INK, 0.5, 0); out.slice(-3).forEach((f) => { f.points = f.points.map(([x, y]) => [x + 4.6, y]); }); }
  else if (kind === "nostop" || kind === "nopark") {
    put(circle(14), RED); put(circle(10.8), BLUE); put(slash(Math.PI / 4), RED);
    if (kind === "nostop") put(slash(-Math.PI / 4), RED);
    if (arg) for (const x of arg === "I" ? [0] : [-2.6, 2.6]) put(square(1, 7, x), "#ffffff");
  } else if (kind === "giveway") {
    banned();
    many([...stroke([[-3.6, -7], [-3.6, 1]], 1.2), [[-7, 0.6], [-0.2, 0.6], [-3.6, 6]]], INK);
    many([...stroke([[3.8, 7], [3.8, 1]], 1), [[1, 1.4], [6.6, 1.4], [3.8, -3.4]]], RED);
  } else if (kind === "goahead") {
    outline = square(13); put(square(12), BLUE);
    many([...stroke([[-4, -9], [-4, -1]], 1), [[-7, -1.4], [-1, -1.4], [-4, 3.4]]], "#e23b2e");
    many([...stroke([[4, 9], [4, -1]], 1.6), [[0, -0.6], [8, -0.6], [4, -8]]], "#ffffff");
  } else if (kind === "blue") { outline = square(13); put(square(12), BLUE); many(glyph(arg, 1), "#ffffff"); }
  else if (kind === "blueend") { outline = square(13); put(square(12), BLUE); many(glyph(arg, 1), "#ffffff"); put([[-12, 9.6], [-12, 12], [-9.6, 12], [12, -9.6], [12, -12], [9.6, -12]], "#e23b2e"); }
  else if (kind === "pass") { put(circle(13), BLUE); for (const m of [-1, 1]) { many(stroke([[1.4 * m, -7], [5 * m, 2]], 1.4), "#ffffff"); put([[2 * m, 2.6], [8.6 * m, 0.2], [7 * m, 7.4]], "#ffffff"); } }
  else if (kind === "buscross") {
    outline = square(14, 13); put(square(13, 12), BLUE); put(square(12, 0.6), "#ffffff");
    put(square(6, 1.3, 2, -6), "#ffffff"); put([[-3.4, -9.6], [-10.4, -6], [-3.4, -2.4]], "#ffffff");
    many(FIGURES.bus.map((points) => points.map(([x, y]) => [x - 9, y + 9])), "#ffffff", 0.62);
    put(square(3, 1.2, 3.4, 6), "#ffffff"); put([[5.6, 2.8], [11.4, 6], [5.6, 9.2]], "#ffffff");
  } else if (kind === "bluetext") { outline = square(13); put(square(12), BLUE); text(arg, arg.length > 1 ? 12 : 19, "#ffffff"); }
  else if (kind === "bus" || kind === "zebra") {
    outline = square(12, 14); put(square(11, 13), BLUE);
    if (kind === "bus") { put(square(8.4, 7), "#ffffff"); many(FIGURES.bus, INK, 0.8); } else { put([[-9.4, 9.6], [9.4, 9.6], [0, -10.6]], "#ffffff"); many(FIGURES.walk, INK, 0.85, 1.8); }
  } else if (kind === "buslane") { outline = square(11, 14); put(square(10, 13), BLUE); many(glyph("S", 0.7), "#ffffff", 1, -5); many(FIGURES.bus, "#ffffff", 0.8, 6.6); }
  else if (kind === "oneway") {
    outline = square(21, 7.5); put(square(20, 6.5), BLUE);
    const m = arg === "L" ? -1 : 1;
    put(square(11, 1.6, -4 * m), "#ffffff"); put([[6 * m, -4.4], [16 * m, 0], [6 * m, 4.4]], "#ffffff");
  } else if (kind === "lanes") {
    const list = arg.split("|");
    const w = 8.5 * list.length;
    outline = square(w + 1, 13); put(square(w, 12), BLUE);
    list.forEach((dirs, i) => glyph(dirs, 0.82, -w + 8.5 + 17 * i, 0).forEach((points) => put(points, "#ffffff")));
    for (let i = 1; i < list.length; i++) for (const y of [-8, -2, 4]) put(square(0.5, 2, -w + 17 * i, y + 2), "#ffffff");
  } else if (kind === "warn") {
    outline = [[-15.5, 12], [15.5, 12], [0, -15]]; put([[-14.2, 11.2], [14.2, 11.2], [0, -13.6]], RED); put([[-10.6, 9], [10.6, 9], [0, -9.6]], "#ffffff");
    many(FIGURES[arg] || [], INK, 0.72, 3.4);
  } else if (kind === "town" || kind === "townend") {
    outline = square(22, 7.5); put(square(21, 6.5), arg === "blue" ? BLUE : "#ffffff"); text("ԳՅՈՒՄՐԻ", 7.4, arg === "blue" ? "#ffffff" : INK);
    if (kind === "townend") put([[-20, 5.6], [-17.4, 6.4], [20, -5.6], [17.4, -6.4]], "#e23b2e");
  } else if (kind === "railx") {
    // railx:2 переезд через несколько путей, под крестом ещё один угол.
    if (arg) for (const [w, fill, l] of [[3.4, RED, 17], [2, "#ffffff", 15.4]]) for (const m of [-1, 1]) {
      const [c, d] = [Math.cos(0.42), Math.sin(0.42)];
      const [x, y] = [m * l * c, 12 + l * d];
      put([[0, 12 - w * 1.1], [x + m * w * d, y - w * c], [x - m * w * d, y + w * c], [0, 12 + w * 1.1]], fill);
    }
    outline = null; for (const q of [0.42, -0.42]) { const [c, d] = [Math.cos(q), Math.sin(q)]; const bar = (l, w) => [[-l * c - w * d, -l * d + w * c], [l * c - w * d, l * d + w * c], [l * c + w * d, l * d - w * c], [-l * c + w * d, -l * d - w * c]]; put(bar(17, 3.4), RED); put(bar(15.4, 2), "#ffffff"); }
  } else if (kind === "yield") { outline = [[-14, -10], [14, -10], [0, 14]]; put(outline, RED); put([[-7.8, -6.4], [7.8, -6.4], [0, 7]], "#ffffff"); }
  else if (kind === "main") { outline = circle(14, 0, 0, 4); put(circle(12.8, 0, 0, 4), "#ffffff"); put(circle(8.8, 0, 0, 4), "#f7bf00"); }
  else if (kind === "stop") { outline = circle(14, 0, 0, 8); put(circle(12.8, 0, 0, 8), RED); if (arg) { text("ԿԱՆԳ", 7.6, "#ffffff", -3.2); text("STOP", 5.4, "#ffffff", 5.4); } else text("STOP", 8.4, "#ffffff"); }
  else if (kind === "ring") { put(circle(13), BLUE); for (let i = 0; i < 3; i++) { const q = (i * 2 * Math.PI) / 3; const at = (a, d) => [Math.cos(q + a) * d, Math.sin(q + a) * d]; put([at(0, 9), at(-0.6, 9), at(-1.2, 9), at(-1.2, 6.2), at(-0.6, 6.2), at(0, 6.2)], "#ffffff"); put([at(-1.15, 11), at(-1.15, 4.4), at(-1.85, 7.8)], "#ffffff"); } }
  else if (kind === "dead") {
    outline = square(13); put(square(12), BLUE); put(square(1.8, 9.5), "#ffffff");
    const m = arg === "L" ? -1 : 1;
    put(square(3, 1.8, 4 * m, -2), "#ffffff"); put(square(1.6, 4.4, 8.2 * m, -2), "#e23b2e");
  } else if (kind === "laneend") {
    outline = square(13); put(square(12), BLUE);
    many([...stroke([[-4, 9], [-4, -3]], 1.6), [[-8, -2.6], [0, -2.6], [-4, -9.4]], ...stroke([[6, 9], [6, 3], [-2.6, -1.6]], 1.5)], "#ffffff");
  } else if (kind === "bars") {
    outline = square(6.5, 13); put(square(5.8, 12.3), "#ffffff");
    for (let i = 0; i < Number(arg); i++) { const y = -6 + i * 6.4; put([[-5.8, y + 2.6], [5.8, y - 3], [5.8, y], [-5.8, y + 5.6]], "#d3262c"); }
  }
  else if (kind === "sub") {
    outline = square(13, 6.5); put(square(12.2, 5.7), "#ffffff");
    if (FIGURES[arg]) many(FIGURES[arg], INK, 0.7, 0.4);
    else if (arg === "<>" || arg === "<" || arg === ">") { put(square(7, 1.1), INK); if (arg !== ">") put([[-6, -3.6], [-11, 0], [-6, 3.6]], INK); if (arg !== "<") put([[6, -3.6], [11, 0], [6, 3.6]], INK); }
    else if (arg === "^" || arg === "v" || arg === "^v") { outline = square(6.5, 12); out[0].points = square(5.7, 11.2); put(square(0.9, 6), INK); if (arg.includes("^")) put([[-3.4, -5], [3.4, -5], [0, -10]], INK); if (arg.includes("v")) put([[-3.4, 5], [3.4, 5], [0, 10]], INK); }
    else text(arg, Math.min(9, 27 / Math.max(2, arg.length * 0.62)), INK);
  } else throw new Error(`Нет знака ${code}`);
  return { outline, shapes: out };
}

// Столб со знаками. Лицом к дороге arm: видно тем, кто по ней едет, с других сторон изнанка.
function board(plan, item) {
  const { half, edge, scene } = plan;
  const arm = item.arm || "S";
  const a = ARMS[arm];
  const across = right(neg(a));
  const base = item.x !== undefined ? [item.x, item.y] : add([a[0] * (edge + 16), a[1] * (edge + 16)], across, half + 15 + (scene.signs?.[arm] || scene.lights?.[arm] ? 24 : 0));
  const facing = dot([...a, 0], sub(EYE, [...base, 40])) > 0;
  const K = 1.02;
  const shapes = [];
  const list = item.k.split(" ").map(design);
  const tall = list.map(({ outline }, i) => outline ? Math.max(...outline.map((q) => q[1])) - Math.min(...outline.map((q) => q[1])) : item.k.split(" ")[i] === "railx:2" ? 33 : 18);
  let v = 0;
  const top = 18 + tall.reduce((sum, q) => sum + q + 1.5, 0) * K;
  const pole = solid(([x, y, z]) => [base[0] + x, base[1] + y, z], [-1, 1, 1, 0], [-1, 1, 1, top], paint("#8b939a"));
  if (facing) shapes.push(...pole);
  list.forEach(({ outline, shapes: inner }, i) => {
    const high = outline ? Math.min(...outline.map((q) => q[1])) : -9;
    const at = (x, y, out = 1.2) => [...add(add(base, across, x * K), a, out), top - (v + y - high) * K];
    if (outline) {
      const back = !facing;
      shapes.push(poly(outline.map(([x, y]) => at(x, y, back ? -1 : 1)), back ? "#aab1b7" : item.k.startsWith("warn") || /^(stop|main)/.test(item.k) ? "#30363c" : "#f4f5f6"));
    }
    if (facing) for (const f of inner) {
      if (!f.text) shapes.push(poly(f.points.map(([x, y]) => at(x, y)), f.fill));
      else if (depth(at(0, 0)) > NEAR) {
        const [o, p, q] = [at(0, f.y), at(1, f.y), at(0, f.y + 1)].map(project);
        shapes.push({ text: f.text, x: 0, y: 0, size: f.size, fill: f.fill, matrix: [p[0] - o[0], p[1] - o[1], q[0] - o[0], q[1] - o[1], o[0], o[1]] });
      }
    }
    v += tall[i] + 1.5;
  });
  if (!facing) shapes.push(...pole);
  return { key: depth([...base, 0]), shapes };
}

// Фигурка человека. arms: out в стороны, fwd правая вперёд, up правая вверх; face: куда смотрит.
function person(x, y, { face: to = "S", arms = "", shirt = "#c33d4a", legs = "#2b3138", k = 1.25, cap, flag } = {}) {
  const f = DIRS[to];
  const side = right(f);
  const place = ([u, v, z]) => [...add(add([x, y], f, u * k), side, v * k), z * k];
  const shapes = [flat([[-3, -4], [5, -4], [5, 4], [-3, 4]].map((q) => place([...q, 0])).map(([p, q]) => [p + 3, q - 2]), "#14181c", 0.25)];
  shapes.push(...solid(place, [-1.7, 1.7, 2.4, 0], [-1.7, 1.7, 2.6, 9], paint(legs)), ...solid(place, [-2, 2, 3.2, 9], [-2, 2, 3.4, 18], paint(shirt)));
  const limb = (from, to2) => shapes.push(...solid(place, ...[from, to2], paint(shirt)));
  if (arms === "out") for (const m of [-1, 1]) shapes.push(...solid(([u, v, z]) => place([u, m * 8 + v, z]), [-1, 1, 5, 15], [-1, 1, 5, 17.4], paint(shirt)));
  if (arms === "fwd") limb([1, 14, 1, 15], [1, 14, 1, 17.4]);
  if (arms === "up") shapes.push(...solid(([u, v, z]) => place([u, v + 4, z]), [-1, 1, 1, 15], [-1, 1, 1, 27], paint(shirt)));
  if (arms === "fwd" || (arms === "out" && cap && !flag)) shapes.push(...solid(([u, v, z]) => place(arms === "fwd" ? [u + 14, v, z] : [u, v + 13, z]), [-1, 6, 0.8, 15.6], [-1, 6, 0.8, 17], paint("#ffffff")));
  if (flag) shapes.push(...solid(([u, v, z]) => place([u, v - 17, z]), [0, 0.6, 5, 6], [0, 0.6, 5, 17], paint("#e02020")));
  const head = place([0, 0, 21]);
  if (depth(head) > NEAR) {
    const [cx, cy] = project(head);
    shapes.push({ x: cx, y: cy, r: (3 * k * FOCAL) / depth(head), fill: "#e8b994", alpha: 1 });
  }
  if (cap) shapes.push(...solid(place, [-2.6, 3.4, 2.8, 22], [-2.2, 2.6, 2.4, 24.6], paint(cap)));
  return { key: depth([x, y, 0]), shapes };
}

function prop({ t: kind, x, y, w = 20, ...rest }) {
  const place = ([u, v, z]) => [x + u, y + v, z];
  const wrap = (shapes) => ({ key: depth([x, y, 0]), shapes });
  if (kind === "person") return person(x, y, rest);
  if (kind === "fence") return wrap([0, 1, 2, 3].flatMap((i) => solid(([u, v, z]) => [x + u - w + (i * w) / 2 + w / 4, y + v, z], [-w / 4, w / 4, 1.2, 5], [-w / 4, w / 4, 1.2, 14], paint(i % 2 ? "#ffffff" : "#d3262c"))));
  if (kind === "cone") return wrap(solid(place, [-4, 4, 4, 0], [-0.8, 0.8, 0.8, 13], paint("#ee7a1c")));
  if (kind === "triangle") return wrap([poly([[-7, 0, 0], [7, 0, 0], [0, 0, 12]].map(place), "#d3262c"), poly([[-3.6, 0.3, 2.4], [3.6, 0.3, 2.4], [0, 0.3, 8.4]].map(place), "#ffffff")]);
  if (kind === "goat") return wrap([...solid(place, [-7, 7, 2.6, 6], [-6, 6, 2.4, 12], paint("#f1efe8")), ...solid(place, [6, 11, 1.6, 11], [7, 11, 1.4, 16], paint("#e2dfd5")), ...[-5, 5].flatMap((u) => solid(([p, q, z]) => place([p + u, q, z]), [-1, 1, 2, 0], [-1, 1, 2, 6], paint("#cfccc2")))]);
  if (kind === "shelter") return wrap([...solid(place, [-7, 7, 20, 22], [-7, 7, 20, 24], paint("#5f7f98")), ...solid(place, [5, 7, 20, 0], [5, 7, 20, 22], paint("#9fb8c8"))]);
  if (kind === "wall") return wrap(solid(place, [-3, 3, w, 0], [-3, 3, w, rest.h || 10], paint(rest.color || "#9aa1a7")));
  if (kind === "pump") return wrap([...solid(place, [-34, 34, 24, 34], [-34, 34, 24, 39], paint("#2467c4")), ...[-20, 20].flatMap((u) => solid(([p, q, z]) => place([p + u, q, z]), [-3, 3, 3, 0], [-3, 3, 3, 34], paint("#e8ebed")))]);
  throw new Error(`Нет предмета ${kind}`);
}

// Переезд: светофоры, шлагбаум и поезд на путях.
function crossing(plan, t) {
  const { scene, half } = plan;
  const y = scene.rail;
  const out = [];
  if (scene.gate) {
    for (const [m, d] of [[1, 1], [-1, -1]]) {
      const base = [m * (half + 8), y + d * 32];
      const place = ([u, v, z]) => [base[0] + u, base[1] + v, z];
      const shapes = solid(place, [-2.5, 2.5, 2.5, 0], [-2.5, 2.5, 2.5, 13], paint("#e8ebed"));
      for (let i = 0; i < 6; i++) {
        const [p, q] = [i * 13, i * 13 + 13];
        const fill = i % 2 ? "#ffffff" : "#d3262c";
        shapes.push(...(scene.gate === "down"
          ? solid(place, m > 0 ? [-q, -p, 1, 11] : [p, q, 1, 11], m > 0 ? [-q, -p, 1, 14] : [p, q, 1, 14], paint(fill))
          : solid(place, [-m * p * 0.35 - 1.2, -m * p * 0.35 + 1.2, 1, 12 + p * 0.9], [-m * q * 0.35 - 1.2, -m * q * 0.35 + 1.2, 1, 12 + q * 0.9], paint(fill))));
      }
      out.push({ key: depth([...base, 0]), shapes });
    }
  }
  if (scene.flash) {
    const base = [half + 20, y + 34];
    const place = ([u, v, z]) => [base[0] + u, base[1] + v, z];
    const shapes = [...solid(place, [-1, 1, 1, 0], [-1, 1, 1, 34], paint("#8b939a")), ...solid(place, [-11, 11, 1.5, 26], [-11, 11, 1.5, 38], paint("#1b2026"))];
    const beat = Math.floor(t * 1.8) % 2;
    if (EYE[1] > base[1]) for (const i of [0, 1]) {
      const on = scene.flash === "red" ? beat === i : false;
      shapes.push(poly(circle(4.2, i ? 5.6 : -5.6, 0, 14).map(([u, v]) => place([u, 1.8, 32 - v])), on ? "#ff3b30" : "#3f474f"));
    }
    if (EYE[1] > base[1] && scene.flash === "white" && beat) shapes.push(poly(circle(3.6, 0, 0, 14).map(([u, v]) => place([u, 1.8, 43 - v])), "#ffffff"));
    out.push({ key: depth([...base, 0]), shapes });
  }
  if (scene.train) {
    for (let i = -4; i <= 4; i++) {
      // train: true стоит поперёк дороги, число: левый край поезда, после ответа он уезжает вправо.
      const x = scene.train === true ? i * 88 : scene.train + 42 + (i + 4) * 88 + (plan.steps.length ? travelled(t) * 0.45 : 0);
      const place = ([u, v, z]) => [x + u, y + v, z];
      out.push({ key: depth([x, y, 0]), shapes: [...solid(place, [-42, 42, 9, 3], [-42, 42, 9, 6], paint("#23272b")), ...solid(place, [-42, 42, 11, 6], [-42, 42, 11, 34], paint(i % 2 ? "#7d5a46" : "#5c6f7d"))] });
    }
  }
  return out;
}

function bridge(plan) {
  const [y0, y1] = plan.scene.bridge;
  const out = [];
  for (const m of [-1, 1]) for (let y = y0; y < y1; y += 24) {
    const x = m * (plan.half + (plan.scene.rural ? 20 : 26));
    const place = ([u, v, z]) => [x + u, y + 12 + v, z];
    out.push({ key: depth([x, y + 12, 0]), shapes: [...solid(place, [-1.2, 1.2, 12, 9], [-1.2, 1.2, 12, 12], paint("#c8ced3")), ...solid(place, [-1.4, 1.4, 1.4, 0], [-1.4, 1.4, 1.4, 12], paint("#aab1b7"))] });
  }
  return out;
}

/* Траектории */

const WAY = { idle: "#ffffff", ok: "#27c267", bad: "#f0373f" };

function wayShapes(plan, current) {
  const out = [];
  plan.ways.forEach((way) => {
    const known = way.ok !== undefined && current >= way.order;
    const now = current === way.order;
    const fill = known ? (way.ok ? WAY.ok : WAY.bad) : WAY.idle;
    const { path } = way;
    const size = now ? 7 : 5;
    const alpha = known || current < 0 ? 0.92 : 0.45;
    const from = Math.min(26, path.length * 0.3);
    out.push(...ribbon(path, from, path.length, 0, size, fill, alpha));
    const end = path.at(path.length);
    const { p, h } = path.back ? { p: end.p, h: neg(end.h) } : end;
    const side = right(h);
    out.push(flat([add(p, side, -size - 2), add(p, h, 15), add(p, side, size + 2)], fill, alpha));
  });
  return out;
}

function wayMarks(plan, current) {
  const out = [];
  plan.ways.forEach((way) => {
    const known = way.ok !== undefined && current >= way.order;
    const { p, h } = way.path.at(way.path.length);
    const spot = [...add(p, h, way.path.back ? -20 : 20), 6];
    if (depth(spot) < NEAR || (!way.label && !(known && !way.ok))) return;
    const [x, y] = project(spot);
    const fill = known ? (way.ok ? "#1d7f45" : "#c8171e") : "#20252b";
    out.push({ x, y, r: 10.5, fill: "#ffffff", alpha: 1 }, { x, y, r: 9, fill, alpha: 1 });
    if (way.label) out.push({ text: way.label, x, y, size: 12, fill: "#ffffff" });
    else for (const q of [1, -1]) out.push({ points: [[-4.6, -4.6 * q - 1.6], [-4.6, -4.6 * q + 1.6], [4.6, 4.6 * q + 1.6], [4.6, 4.6 * q - 1.6]].map(([u, v]) => [x + u, y + v]), fill: "#ffffff", alpha: 1 });
  });
  return out;
}

/* Машины */

const GLASS = "#33424f";

function wheel(place, x, w, r) {
  return [-1, 1].map((side) => face(Array.from({ length: 10 }, (_, i) =>
    place([x + r * Math.cos(i * 0.628), side * (w + 0.4), r + r * Math.sin(i * 0.628)])), "#23272b", place([x, 0, r]))).filter(Boolean);
}

function vehicleParts(v, t) {
  const color = PAINT[v.color];
  const list = bodies(v, t);
  const position = progress(v, t);
  const signal = v.blink || (v.path.turn && position < v.path.turnEnd + 10 ? v.path.turn : null);
  const blink = signal && Math.floor(t * 2.6) % 2 === 0;
  return list.map((b) => {
    const c = Math.cos(b.a);
    const s = Math.sin(b.a);
    const place = ([x, y, z]) => [b.x + x * c - y * s, b.y + x * s + y * c, z];
    const l = b.length / 2;
    const w = b.width / 2;
    const first = b.index === 0;
    const last = b.index === list.length - 1;
    const out = [flat([[-l - 1, -w - 1], [l + 1, -w - 1], [l + 1, w + 1], [-l - 1, w + 1]]
      .map(([x, y]) => place([x, y, 0])).map(([x, y]) => [x + 4, y - 3]), "#14181c", 0.3)];
    const center = place([0, 0, 10]);
    const patch = (points, fill) => {
      const f = face(points.map(place), fill, center);
      if (f) out.push({ ...f, fill });
    };
    const end = (x, y0, y1, z0, z1, fill) => patch([[x, y0, z0], [x, y1, z0], [x, y1, z1], [x, y0, z1]], fill);
    const flank = (x0, x1, z0, z1, fill) => [-1, 1].forEach((k) =>
      patch([[x0, k * w, z0], [x1, k * w, z0], [x1, k * w, z1], [x0, k * w, z1]], fill));
    let lamp = 7;
    const dot = ([x, y, z], radius, fill, alpha = 1) => {
      const spot = place([x, y, z]);
      if (depth(spot) < NEAR) return;
      const [cx, cy] = project(spot);
      out.push({ x: cx, y: cy, r: (radius * FOCAL) / depth(spot), fill, alpha });
    };

    if (v.type === "people") {
      out.length = 0;
      const step = position > 0 && position < v.path.stop ? Math.sin(t * 9) * 2 : 0;
      [[4, -6, "#2467c4", "#2b3138"], [-1, 0, "#c33d4a", "#46515c"], [3, 6, "#e0b13a", "#39424b"]]
        .sort((p, q) => depth(place([q[0], q[1], 0])) - depth(place([p[0], p[1], 0]))).forEach(([x, y, shirt, legs], i) => {
        const body = (points) => place([points[0] + x, points[1] + y, points[2]]);
        const stride = i % 2 ? step : -step;
        out.push(flat([[-2, -3], [5, -3], [5, 3], [-2, 3]].map(([p, q]) => body([p, q, 0])).map(([p, q]) => [p + 3, q - 2]), "#14181c", 0.25));
        out.push(...solid(body, [-1.6 + stride, 1.6 + stride, 1.2, 0], [-1.6, 1.6, 2, 8], paint(legs)),
          ...solid(body, [-1.6 - stride, 1.6 - stride, 1.2, 0], [-1.6, 1.6, 2, 8], paint(legs)),
          ...solid(body, [-2, 2, 3, 8], [-1.8, 1.8, 2.7, 16], paint(shirt)));
        dot([x, y, 18.4], 2.4, "#e8b994");
      });
    } else if (v.type === "moto" || v.type === "bike") {
      const motor = v.type === "moto";
      out.length = 0;
      out.push(flat([[-l, -3], [l, -3], [l, 3], [-l, 3]].map(([x, y]) => place([x, y, 0])).map(([x, y]) => [x + 3, y - 2]), "#14181c", 0.3));
      const tyre = (x) => {
        const radius = motor ? 5 : 5.2;
        const rim = (q) => Array.from({ length: 14 }, (_, i) => place([x + q * Math.cos(i * 0.449), 0, radius + q * Math.sin(i * 0.449)]));
        out.push(poly(rim(radius), "#23272b"), poly(rim(radius * (motor ? 0.45 : 0.76)), motor ? "#9aa2a9" : "#8d959b"));
      };
      const rider = () => {
        out.push(...solid(place, [-5, 2, 2.6, 9], [-3, 1, 3.4, 19], paint(motor ? "#2b3138" : "#c33d4a")),
          ...solid(place, [0, 6, 2.8, 6], [-3, 1, 2.8, 10], paint("#39424b")));
        dot([1, 0, 22], 3.1, motor ? color : "#f1f1ec");
      };
      tyre(depth(place([l, 0, 0])) > depth(place([-l, 0, 0])) ? l - 5 : -l + 5);
      if (motor) out.push(...solid(place, [-9, 9, 2.6, 4], [-10, 7, 2.2, 10], paint(color)));
      else out.push(...solid(place, [-7, 7, 0.7, 6], [-5, 7, 0.7, 9], paint(color)));
      tyre(depth(place([l, 0, 0])) > depth(place([-l, 0, 0])) ? -l + 5 : l - 5);
      rider();
      lamp = 10;
    } else if (v.type === "van") {
      const stripe = { ambulance: "#d3262c" }[v.livery];
      out.push(...solid(place, [-l, l, w, 3], [-l + 0.6, l - 1, w, 13], paint(color)),
        ...solid(place, [-l + 0.6, l - 3, w, 13], [-l + 1.2, l - 11, w - 1.4, 25], paint(color)));
      if (stripe) flank(-l + 1, l - 3, 8, 11.5, stripe);
      flank(l - 21, l - 12, 14, 21, GLASS);
      patch([[l - 3.4, -w + 2, 14], [l - 3.4, w - 2, 14], [l - 10, w - 3, 24], [l - 10, -w + 3, 24]], GLASS);
      end(-l + 0.2, -w + 3, w - 3, 14, 21, GLASS);
      out.push(...wheel(place, l - 11, w, 4.8), ...wheel(place, -l + 11, w, 4.8));
    } else if (v.type === "car") {
      out.push(...solid(place, [-l, l, w, 2.5], [-l + 0.8, l - 1.5, w - 0.6, 10.5], paint(color)));
      out.push(...wheel(place, 13, w, 4.4), ...wheel(place, -13, w, 4.4));
      if (v.livery === "police") flank(-l + 3, l - 4, 4.5, 8, "#2467c4");
      out.push(...solid(place, [-17, 9, w - 1.4, 10.5], [-11.5, 2.5, w - 3.4, 17.5], { front: GLASS, back: GLASS, side: GLASS, top: color }));
    } else if (v.type === "truck" || v.type === "tanker") {
      const cabin = v.type === "tanker" ? PAINT.white : color;
      const cab = () => out.push(
        ...solid(place, [l - 17, l, w - 0.6, 3], [l - 17, l, w - 0.6, 14], paint(cabin)),
        ...solid(place, [l - 17, l, w - 0.6, 14], [l - 16, l - 3.5, w - 1.8, 23], { front: GLASS, back: cabin, side: GLASS, top: cabin }));
      const box = () => out.push(...(v.type === "truck"
        ? solid(place, [-l, l - 19, w, 6], [-l, l - 19, w, 27], paint(color))
        : [...solid(place, [-l, l - 19, w - 4, 6], [-l, l - 19, w, 15], paint(color)), ...solid(place, [-l, l - 19, w, 15], [-l, l - 19, w - 5, 25], paint(color))]));
      // Дальняя от камеры часть рисуется первой.
      if (depth(place([l, 0, 0])) > depth(place([-l, 0, 0]))) { cab(); box(); } else { box(); cab(); }
      out.push(...wheel(place, l - 9, w, 5.4), ...wheel(place, -l + 11, w, 5.4), ...wheel(place, -l + 23, w, 5.4));
    } else {
      const bus = v.type !== "tram";
      const tall = bus ? 27 : 28;
      const floor = bus ? 3.5 : 2;
      out.push(...solid(place, [-l, l, w, floor], [-l + 0.6, l - 1, w, tall], { ...paint(color), top: bus ? color : "#e9e6dc" }));
      for (let x = -l + 5; x + 9 < l - 2; x += 12) flank(x, x + 9.5, 13, 22, GLASS);
      if (!bus) flank(-l, l, 23.5, 26.5, "#f2ead2");
      if (first) end(l + 0.2, -w + 2, w - 2, 12, 23, GLASS);
      if (last) end(-l - 0.2, -w + 3, w - 3, 14, 22, GLASS);
      if (bus) out.push(...wheel(place, l - 15, w, 5), ...wheel(place, -l + 17, w, 5));
      if (v.type === "trolley") for (const k of [-4, 4]) out.push(poly([[6, k - 0.6, 28], [6, k + 0.6, 28], [-l - 6, k + 0.6, 45], [-l - 6, k - 0.6, 45]].map(place), "#2b3138"));
    }
    if (first && v.hand) {
      const moto = v.type === "moto";
      const m = v.hand === "right" ? 1 : -1;
      const [y0, z0] = moto ? [m * 3, 15] : [m * (w - 1), 12];
      const arm = (x, y, z, dy, dz) => out.push(
        ...solid(([a, b1, c1]) => place([a, y + b1, c1]), [x - 1.3, x + 1.3, dy / 2, z], [x - 1.3, x + 1.3, dy / 2, z + dz], paint("#e8b994")));
      if (v.hand === "up") arm(0, y0 + m * 2, z0, 3, 16);
      else {
        arm(0, y0 + m * 6, z0, 13, 3);
        if (v.hand === "bent") arm(0, y0 + m * 11, z0 + 3, 3, 11);
      }
    }
    const small = v.type === "moto" || v.type === "bike" || v.type === "people";
    if (first && !small) for (const k of [-1, 1]) end(l + 0.3, k * (w - 5.5), k * (w - 1.5), lamp - 1.5, lamp + 2, "#fff2b0");
    if (last && !small) for (const k of [-1, 1]) end(-l - 0.3, k * (w - 5), k * (w - 1), lamp - 1.5, lamp + 2, "#e5352b");
    if (first && (v.siren || v.beacon)) {
      const roof = { car: [-4, 19], van: [6, 27], truck: [l - 10, 25], tanker: [l - 10, 25] }[v.type];
      const beat = Math.floor(t * 5) % 2;
      [-1, 1].forEach((k, i) => {
        const on = beat === i;
        const fill = v.siren || v.beacon === "blue" ? "#2f7bff" : "#ff9a1f";
        if (on) dot([roof[0], k * 5, roof[1]], 8, fill, 0.35);
        dot([roof[0], k * 5, roof[1]], 2.8, fill, on ? 1 : 0.7);
      });
    }
    if (blink && v.type !== "bike") {
      const sides = signal === "both" ? [-w, w] : [signal === "left" ? -w : w];
      for (const [x, y] of sides.flatMap((q) => [[first ? l - 2 : null, q], [last ? -l + 2 : null, q]])) {
        if (x === null || depth(place([x, y, lamp + 2])) < NEAR) continue;
        const [cx, cy] = project(place([x, y, lamp + 2]));
        out.push({ x: cx, y: cy, r: 6.5, fill: "#ffb000", alpha: 0.35 }, { x: cx, y: cy, r: 3, fill: "#ffc21a", alpha: 1 });
      }
    }
    return { key: depth([b.x, b.y, 0]), shapes: out };
  });
}

// Путь машины, которая едет сейчас: лента по асфальту со стрелкой на конце.
function route(plan, v, t) {
  const from = progress(v, t) + SIZES[v.type].length / 2 + 4;
  const to = v.path.halt ?? v.path.stop ?? (v.path.turnEnd ?? REACH) + (v.path.turn ? (plan.scene.ring ? 20 : 62) : plan.half + 62);
  if (from > to - 4) return [];
  const { p, h } = v.path.at(to);
  const side = right(h);
  return [...ribbon(v.path, from, to, 0, 8, "#ffd21f", 0.95),
    flat([add(p, side, -11), add(p, h, 19), add(p, side, 11)], "#ffd21f", 0.95)];
}

const HEIGHTS = { car: 20, moto: 27, bike: 27, people: 23, van: 27 };

function marker(plan, v, t, current) {
  const waiting = !v.trial && v.order && v.order - 1 >= current && current >= 0;
  const name = v.id === "you" ? "Դուք" : v.label;
  const b = bodies(v, t)[0];
  const top3d = [b.x, b.y, HEIGHTS[v.type] ?? 30];
  if (depth(top3d) < NEAR) return [];
  const [x, y] = project(top3d);
  const out = [];
  let top = y - 4;
  if (name && (v.trial || current < 0 || v.order - 1 >= current || !v.order)) {
    const w = 5 + name.length * 4;
    out.push({ points: [[x - 4, top - 1], [x + 4, top - 1], [x, y + 1]], fill: "#20252b", alpha: 1 },
      { points: [[x - w, top - 15], [x + w, top - 15], [x + w, top], [x - w, top]], fill: "#20252b", alpha: 1 },
      { text: name, x, y: top - 7.5, size: 12, fill: "#ffffff" });
    top -= 14;
  }
  if (v.flag && current >= v.flag.order) {
    const cy = top - 11;
    out.push({ x, y: cy, r: 11, fill: "#ffffff", alpha: 1 }, { x, y: cy, r: 9.5, fill: v.flag.ok ? "#1d7f45" : "#c8171e", alpha: 1 });
    const lines = v.flag.ok ? stroke([[-4.6, 0.4], [-1.4, 3.8], [5, -3.6]], 1.5) : [...stroke([[-4, -4], [4, 4]], 1.5), ...stroke([[4, -4], [-4, 4]], 1.5)];
    for (const points of lines) out.push({ points: points.map(([a, b1]) => [x + a, cy + b1]), fill: "#ffffff", alpha: 1 });
    return out;
  }
  if (!waiting) return out;
  const active = v.order - 1 === current;
  const r = active ? 11 : 8.5;
  const cy = top - r - 1;
  if (!name) out.push({ points: [[x - 4, cy + r - 2], [x + 4, cy + r - 2], [x, y]], fill: "#20252b", alpha: 1 });
  return [...out,
    { x, y: cy, r: r + 1.5, fill: "#20252b", alpha: 1 },
    { x, y: cy, r, fill: active ? "#ffd21f" : "#ffffff", alpha: 1 },
    { text: String(v.order), x, y: cy, size: active ? 15 : 11, fill: "#20252b" },
  ];
}

const backdrops = new WeakMap();

const onScreen = ({ points, text }) => {
  if (!points || text) return true;
  const inside = (axis, low, high) => points.some((p) => p[axis] > low) && points.some((p) => p[axis] < high);
  return points.length > 2 && inside(0, 0, WIDTH) && inside(1, 0, HEIGHT);
};

export function drawList(plan, t, camera = CAMERA) {
  aim(camera, LENS * (plan.scene.ring ? 0.84 : 1));
  let backdrop = backdrops.get(plan);
  if (backdrop?.turn !== camera.turn || backdrop?.tilt !== camera.tilt) {
    const things = city(plan).map((thing) => ({ ...thing, shapes: thing.shapes.filter(onScreen) }));
    backdrop = { turn: camera.turn, tilt: camera.tilt, ground: ground(plan).filter(onScreen), things };
    backdrops.set(plan, backdrop);
  }
  const current = stepAt(plan, t);
  const visible = plan.vehicles.filter((v) => shown(v, t) && bodies(v, t).every((b) => Math.max(Math.abs(b.x), Math.abs(b.y)) < 560));
  const posts = plan.arms.filter((arm) => plan.scene.signs?.[arm] || plan.scene.lights?.[arm]).map((arm) => post(plan, arm, t));
  const { scene } = plan;
  posts.push(...(scene.boards || []).map((item) => board(plan, item)), ...(scene.props || []).map(prop));
  if (scene.cop) posts.push(person(0, scene.cop.y || 0, { face: scene.cop.face, arms: scene.cop.arms, shirt: "#2b4f91", legs: "#1f3157", cap: "#1f3157", k: 1.6 }));
  if (scene.rail !== undefined) posts.push(...crossing(plan, t));
  if (scene.bridge) posts.push(...bridge(plan));
  const objects = [...backdrop.things, ...posts, ...visible.flatMap((v) => vehicleParts(v, t))].sort((a, b) => b.key - a.key);
  return [
    { points: rect(0, 0, WIDTH, HEIGHT), fill: GRASS, alpha: 1 },
    ...backdrop.ground,
    ...wayShapes(plan, current),
    ...visible.filter((v) => !v.trial && v.order - 1 === current).flatMap((v) => route(plan, v, t)),
    ...objects.flatMap((o) => o.shapes),
    ...wayMarks(plan, current),
    ...visible.flatMap((v) => marker(plan, v, t, current)),
  ].filter(onScreen);
}

export function paintCanvas(ctx, list) {
  for (const item of list) {
    ctx.globalAlpha = item.alpha ?? 1;
    ctx.fillStyle = item.fill;
    if (item.text) {
      ctx.font = `700 ${item.size}px "Noto Sans Armenian", Mshtakan, Arial, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";
      if (item.matrix) { ctx.save(); ctx.transform(...item.matrix); }
      ctx.fillText(item.text, item.x, item.y + item.size * 0.36);
      if (item.matrix) ctx.restore();
      continue;
    }
    ctx.beginPath();
    if (item.points) {
      item.points.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath();
    } else {
      ctx.arc(item.x, item.y, item.r, 0, Math.PI * 2);
    }
    ctx.fill();
  }
  ctx.globalAlpha = 1;
}

export function toSvg(list) {
  const items = list.map((i) => {
    if (i.text) return `<text${i.matrix ? ` transform="matrix(${i.matrix.map((v) => v.toFixed(4)).join(" ")})"` : ""} x="${n(i.x)}" y="${n(i.y + i.size * 0.36)}" text-anchor="middle" font-family="Arial, Mshtakan" font-weight="700" font-size="${n(i.size)}" fill="${i.fill}">${i.text}</text>`;
    if (i.points) return `<polygon points="${i.points.map((p) => p.map(n)).join(" ")}" fill="${i.fill}" opacity="${i.alpha}"/>`;
    return `<circle cx="${n(i.x)}" cy="${n(i.y)}" r="${i.r}" fill="${i.fill}" opacity="${i.alpha}"/>`;
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${WIDTH} ${HEIGHT}">${items.join("")}</svg>`;
}
