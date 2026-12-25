/**
 * VidAT · cutaway.js — bộ dựng công trình 3D cắt lớp (không thuộc repo gốc explainer-video).
 *
 * Ý tưởng: MỘT mô hình (đơn vị mét) dùng chung cho cả video, viết bằng các hàm dựng bên dưới; mỗi cảnh chỉ là một
 * "cú máy" (JSON): góc máy, lát cắt, phần ẩn/hiện, nhãn ngắn. Mặt cắt được tô kín (stencil) như bản vẽ mặt cắt.
 *
 * Quy ước: y hướng lên, mặt đất y = 0. Góc phương vị `az` (độ): 0 = phía trước (+z, phía người xem), 90 = bên phải (+x).
 * Mọi khối phải kín (watertight) thì mặt cắt mới tô đúng; các hàm dựng ở đây đều tạo khối kín.
 */
import * as THREE from "/node_modules/three/build/three.module.js";
import { clamp, lerp, smoothstep, createRng, Easing } from "./motion.js";
import { WEATHER, createSky, createSea, createSplash, createBeam, drawRain, drawCard, buildPerson, animatePerson, createLantern, flashAt } from "./cutaway-world.js";

const { PI, sin, cos, abs, floor, max, min, hypot } = Math;
const TAU = PI * 2;
const RAD = PI / 180;
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const arr = (v) => (Array.isArray(v) ? v : v == null ? [] : [v]);
const num = (v, d) => (Number.isFinite(+v) && v !== null && v !== "" ? +v : d);
const dirOf = (az) => V(sin(az * RAD), 0, cos(az * RAD));

// ---------------------------------------------------------------- vật liệu (hoa văn tự sinh, tỉ lệ theo mét)
const PALETTE = { bg: "#1E342E", cream: "#E9DEC3", sand: "#D5C5A0", cut: "#A93A28", amber: "#F0B34A", earth: "#4A3A2C" };
const NOISE = (() => { const r = createRng(4711); return Float32Array.from({ length: 65536 }, () => r() - 0.5); })();
function grain(u, v, n) {
  const x = u * n, y = v * n, i = floor(x), j = floor(y), at = (a, b) => NOISE[(((a % n) + n) % n) + 256 * (((b % n) + n) % n)];
  const fx = x - i, fy = y - j;
  return lerp(lerp(at(i, j), at(i + 1, j), fx), lerp(at(i, j + 1), at(i + 1, j + 1), fx), fy);
}
const cloud = (u, v) => grain(u, v, 4) + 0.56 * grain(u, v, 16) + 0.33 * grain(u, v, 64);
const fract = (a) => a - floor(a);
function coursed(rows, cols, joint, vary) {
  return (u, v) => {
    const c = floor(rows * v), off = 0.5 * (c % 2) + 0.23 * NOISE[c * 31], bx = cols * u + off, b = floor(bx);
    const fx = fract(bx), fy = fract(rows * v), k = (cols / rows);
    const edge = min(min(fx, 1 - fx) / k, min(fy, 1 - fy));
    const tone = NOISE[(c * 57 + (((b % cols) + cols) % cols) * 13) & 65535];
    return (0.92 + vary * tone + 0.2 * cloud(u, v)) * (0.5 + 0.5 * smoothstep(0, joint, edge));
  };
}
function cells(n, joint) { // đá hộc: ô Voronoi lặp lại
  return (u, v) => {
    const x = u * n, y = v * n, i = floor(x), j = floor(y); let a = 9, b = 9, id = 0;
    for (let q = -1; q < 2; q++) for (let p = -1; p < 2; p++) {
      const k = (((i + p) % n) + n) % n + 97 * ((((j + q) % n) + n) % n);
      const d = hypot(i + p + 0.5 + 0.85 * NOISE[k] - x, (j + q + 0.5 + 0.85 * NOISE[k + 7000] - y));
      if (d < a) { b = a; a = d; id = k; } else if (d < b) b = d;
    }
    return (0.9 + 0.36 * NOISE[id + 2000] + 0.22 * cloud(u, v)) * (0.5 + 0.5 * smoothstep(0, joint, b - a));
  };
}
const plain = (k) => (u, v) => 0.93 + k * cloud(u, v);
const wood = (u, v) => (0.84 + 0.2 * cloud(u, v) + 0.16 * sin(TAU * (v * 14 + 0.9 * grain(u, v, 8))) + 0.18 * grain(u, v * 4, 32)) *
  (0.55 + 0.45 * smoothstep(0, 0.05, min(fract(v * 5), 1 - fract(v * 5))));
const tiles = (u, v) => { const r = floor(v * 10), x = fract(u * 12 + 0.5 * (r % 2)), y = fract(v * 10);
  return (0.88 + 0.3 * NOISE[(r * 41 + floor(u * 12 + 0.5 * (r % 2)) % 12) & 65535] + 0.15 * cloud(u, v)) * (0.5 + 0.5 * smoothstep(0, 0.2, y)) * (0.7 + 0.3 * smoothstep(0, 0.07, min(x, 1 - x))); };
// [màu, mét mỗi ô hoa văn, hàm hoa văn, độ nhám, nổi, nhóm mặt cắt, thêm]
const MATS = {
  ashlar: ["#DCCDA9", 3.2, coursed(8, 5, 0.07, 0.24), 0.88, 1.2, "masonry"],
  limestone: ["#E6DBC0", 3.6, coursed(8, 5, 0.05, 0.16), 0.84, 0.8, "masonry"],
  granite: ["#AEB0AC", 3.6, coursed(7, 4, 0.06, 0.2), 0.86, 1.1, "masonry"],
  sandstone: ["#CFA877", 3.2, coursed(8, 5, 0.07, 0.24), 0.88, 1.1, "masonry"],
  rubble: ["#B9AA8A", 3.0, cells(8, 0.13), 0.94, 1.6, "masonry"],
  brick: ["#B0654A", 1.8, coursed(20, 8, 0.12, 0.34), 0.9, 0.8, "masonry"],
  concrete: ["#A9ABA4", 5, plain(0.22), 0.92, 0.4, "masonry"],
  plaster: ["#EFE7D3", 6, plain(0.12), 0.95, 0.2, "masonry"],
  whitewash: ["#F1EEE4", 2.4, coursed(9, 5, 0.05, 0.05), 0.9, 0.5, "masonry"],
  timber: ["#8A5A36", 2.4, wood, 0.82, 0.8, "timber"],
  slate: ["#5B6670", 2.6, tiles, 0.7, 1.0, "timber"],
  tile: ["#A5533A", 2.6, tiles, 0.84, 1.0, "timber"],
  lead: ["#8E979C", 4, plain(0.16), 0.5, 0.2, "timber", { metalness: 0.45 }],
  iron: ["#4B5054", 2, plain(0.14), 0.5, 0.2, "timber", { metalness: 0.65 }],
  copper: ["#6FA08E", 3, plain(0.18), 0.6, 0.2, "timber", { metalness: 0.35 }],
  brass: ["#D9A441", 2, plain(0.1), 0.32, 0.1, "timber", { metalness: 0.75 }],
  glass: ["#BFE3EA", 4, plain(0.03), 0.08, 0, null, { transparent: true, opacity: 0.28, metalness: 0.1 }],
  earth: ["#6D5640", 5, plain(0.4), 1, 1.0, "earth"],
  grass: ["#5F7F4C", 6, plain(0.42), 1, 0.8, "earth"],
  gravel: ["#A79B86", 3, cells(20, 0.2), 1, 1.0, "earth"],
  rock: ["#7F7B72", 7, cells(5, 0.05), 0.96, 1.8, "earth"],
  skin: ["#E2B391", 1, plain(0.03), 0.72, 0, null],
  cloth: ["#4A4A48", 0.6, plain(0.1), 0.9, 0.2, null],
  water: ["#2F6F7E", 9, plain(0.22), 0.12, 0.5, null, { transparent: true, opacity: 0.8, metalness: 0.15 }],
};
const CAP = { masonry: PALETTE.cut, timber: "#D8963A", earth: PALETTE.earth };
const texCache = {};
function pattern(name) {
  if (texCache[name]) return texCache[name];
  const fn = MATS[name][2], n = 512, d = new Uint8Array(n * n * 4), r = createRng(name.length * 977 + 5);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const v = 255 * clamp(fn(x / n, y / n) + 0.05 * (r() - 0.5), 0, 1), i = 4 * (x + y * n);
    d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255;
  }
  const t = new THREE.DataTexture(d, n, n);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter;
  t.generateMipmaps = true; t.anisotropy = 8; t.repeat.set(1 / MATS[name][1], 1 / MATS[name][1]); t.needsUpdate = true;
  return (texCache[name] = t);
}
function material(name, tint) {
  const [color, , , roughness, bump, , extra] = MATS[name];
  const m = new THREE.MeshStandardMaterial({ color: tint || color, map: pattern(name), roughness, metalness: 0, ...(extra || {}) });
  if (bump) { m.bumpMap = pattern(name); m.bumpScale = bump; }
  if (m.transparent) m.depthWrite = false;
  m.side = THREE.FrontSide; m.shadowSide = THREE.DoubleSide; m.clipShadows = true;
  return m;
}
const matName = (m, d) => (MATS[m] ? m : d);

// ---------------------------------------------------------------- hình khối (UV theo mét, luôn kín)
class Geo {
  constructor() { this.p = []; this.n = []; this.uv = []; }
  tri(a, b, c, n, ua, ub, uc) {
    // chiều tam giác theo pháp tuyến mong muốn
    const nx = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]);
    const ny = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]);
    const nz = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    const m = Array.isArray(n[0]) ? n : [n, n, n], flip = nx * m[0][0] + ny * m[0][1] + nz * m[0][2] < 0;
    for (const [q, nn, u] of flip ? [[a, m[0], ua], [c, m[2], uc], [b, m[1], ub]] : [[a, m[0], ua], [b, m[1], ub], [c, m[2], uc]]) {
      this.p.push(...q); this.n.push(...nn); this.uv.push(...u);
    }
  }
  quad(a, b, c, d, n, ua, ub, uc, ud) {
    const m = Array.isArray(n[0]) ? n : [n, n, n, n];
    this.tri(a, b, c, [m[0], m[1], m[2]], ua, ub, uc); this.tri(a, c, d, [m[0], m[2], m[3]], ua, uc, ud);
  }
  done() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.p, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(this.n, 3));
    g.setAttribute("uv", new THREE.Float32BufferAttribute(this.uv, 2));
    return g;
  }
}
/** Tường tròn có thể thuôn, có lỗ cửa và lỗ châu mai/răng cưa. */
function ringGeo({ r, r2, ri = 0, ri2, y = 0, h, openings, crenel, seg = 96 }) {
  r2 = num(r2, r); ri2 = num(ri2, ri);
  const g = new Geo(), th = new Set(), ys = new Set([0, h]), op = [];
  const norm = (a) => ((a % TAU) + TAU) % TAU;
  for (let i = 0; i < seg; i++) th.add(+(i * TAU / seg).toFixed(6));
  for (const o of arr(openings)) {
    const half = min(num(o.w, 1) / 2 / max(0.5, r), 1.4), a0 = norm(num(o.az, 0) * RAD - half), y0 = max(0, num(o.sill, 0)), y1 = min(h, y0 + num(o.h, 2));
    op.push([a0, half * 2, y0, y1]); th.add(+a0.toFixed(6)); th.add(+norm(a0 + half * 2).toFixed(6)); ys.add(y0); ys.add(y1);
  }
  if (crenel) {
    const n = max(3, Math.round(num(crenel.n, 14))), gap = clamp(num(crenel.gap, 0.42), 0.1, 0.8), ch = num(crenel.h, 0.8);
    ys.add(h - ch);
    for (let i = 0; i < n; i++) { const a0 = norm(i * TAU / n), w = gap * TAU / n; op.push([a0, w, h - ch, h + 1]); th.add(+a0.toFixed(6)); th.add(+norm(a0 + w).toFixed(6)); }
  }
  const T = [...th].sort((a, b) => a - b), Y = [...ys].sort((a, b) => a - b), nt = T.length, ny = Y.length - 1;
  T.push(T[0] + TAU);
  const solid = (i, j) => {
    if (j < 0 || j >= ny) return false;
    i = (i + nt) % nt; const a = (T[i] + T[i + 1]) / 2, yy = (Y[j] + Y[j + 1]) / 2;
    return !op.some(([a0, w, y0, y1]) => norm(a - a0) < w && yy > y0 && yy < y1);
  };
  const R = (yy) => lerp(r, r2, yy / h), RI = (yy) => lerp(ri, ri2, yy / h), P = (a, rr, yy) => [sin(a) * rr, y + yy, cos(a) * rr];
  const so = (r - r2) / h, si = (ri - ri2) / h, len = hypot(1, so), leni = hypot(1, si);
  for (let i = 0; i < nt; i++) for (let j = 0; j < ny; j++) {
    if (!solid(i, j)) continue;
    const a = T[i], b = T[i + 1], y0 = Y[j], y1 = Y[j + 1], na = [sin(a) / len, so / len, cos(a) / len], nb = [sin(b) / len, so / len, cos(b) / len];
    const uo = max(r, r2);
    g.quad(P(a, R(y0), y0), P(b, R(y0), y0), P(b, R(y1), y1), P(a, R(y1), y1), [na, nb, nb, na], [a * uo, y0], [b * uo, y0], [b * uo, y1], [a * uo, y1]);
    if (RI(y0) > 1e-4 || RI(y1) > 1e-4) {
      const ia = [-sin(a) / leni, -si / leni, -cos(a) / leni], ib = [-sin(b) / leni, -si / leni, -cos(b) / leni], ui = max(ri, ri2);
      g.quad(P(a, RI(y0), y0), P(b, RI(y0), y0), P(b, RI(y1), y1), P(a, RI(y1), y1), [ia, ib, ib, ia], [a * ui, y0], [b * ui, y0], [b * ui, y1], [a * ui, y1]);
    }
    for (const [jj, yy, s] of [[j + 1, y1, 1], [j - 1, y0, -1]]) if (!solid(i, jj)) {
      const A = P(a, R(yy), yy), B = P(b, R(yy), yy), C = P(b, RI(yy), yy), D = P(a, RI(yy), yy);
      g.quad(A, B, C, D, [0, s, 0], [A[0], A[2]], [B[0], B[2]], [C[0], C[2]], [D[0], D[2]]);
    }
    for (const [ii, aa, s] of [[i + 1, b, 1], [i - 1, a, -1]]) if (!solid(ii, j))
      g.quad(P(aa, R(y0), y0), P(aa, RI(y0), y0), P(aa, RI(y1), y1), P(aa, R(y1), y1), [s * cos(aa), 0, -s * sin(aa)], [R(y0), y0], [RI(y0), y0], [RI(y1), y1], [R(y1), y1]);
  }
  return g.done();
}
/** Khối tròn xoay từ một đa giác kín [[bán kính, y], ...]. */
function latheGeo(pts, seg = 72, wobble) {
  const g = new Geo(), n = pts.length;
  let area = 0; for (let i = 0; i < n; i++) { const [a, b] = pts[i], [c, d] = pts[(i + 1) % n]; area += a * d - c * b; }
  const sg = area > 0 ? 1 : -1, P = (a, r, y) => { const w = wobble ? wobble(a, r, y) : 1; return [sin(a) * r * w, y, cos(a) * r * w]; };
  for (let e = 0; e < n; e++) {
    const [r0, y0] = pts[e], [r1, y1] = pts[(e + 1) % n], L = hypot(r1 - r0, y1 - y0);
    if (L < 1e-6 || (r0 < 1e-6 && r1 < 1e-6)) continue;
    const nr = sg * (y1 - y0) / L, nyy = -sg * (r1 - r0) / L, rm = max(r0, r1);
    for (let i = 0; i < seg; i++) {
      const a = i * TAU / seg, b = (i + 1) * TAU / seg, na = [sin(a) * nr, nyy, cos(a) * nr], nb = [sin(b) * nr, nyy, cos(b) * nr];
      const flat = abs(nyy) > 0.9, A = P(a, r0, y0), B = P(b, r0, y0), C = P(b, r1, y1), D = P(a, r1, y1);
      const uv = flat ? [A, B, C, D].map((q) => [q[0], q[2]]) : [[a * rm, 0], [b * rm, 0], [b * rm, L], [a * rm, L]];
      if (r0 < 1e-6) g.tri(A, C, D, [na, nb, na], uv[0], uv[2], uv[3]);
      else if (r1 < 1e-6) g.tri(A, B, D, [na, nb, na], uv[0], uv[1], uv[3]);
      else g.quad(A, B, C, D, [na, nb, nb, na], ...uv);
    }
  }
  return g.done();
}
function shapeOf(pts, holes) {
  // viền ngoài ngược chiều kim đồng hồ, lỗ thuận chiều: sai chiều thì khối không kín, mặt cắt bị tô lem
  const vec = (q, cw) => { const v = q.map(([x, y]) => new THREE.Vector2(x, y)); return THREE.ShapeUtils.isClockWise(v) === cw ? v : v.reverse(); };
  const s = new THREE.Shape(vec(pts, false));
  for (const h of holes || []) s.holes.push(new THREE.Path(vec(h, true)));
  return s;
}
const extrude = (shape, depth) => new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 20 });
/** Đa giác nằm ngang (x, z) -> tấm dày t, mặt trên ở y. */
function plate(pts, y, t, holes) {
  const flip = (q) => q.map(([x, z]) => [x, -z]);
  return extrude(shapeOf(flip(pts), (holes || []).map(flip)), t).rotateX(-PI / 2).translate(0, y - t, 0);
}
const rect = (x, z, w, d) => [[x - w / 2, z - d / 2], [x + w / 2, z - d / 2], [x + w / 2, z + d / 2], [x - w / 2, z + d / 2]];
const circle = (x, z, r, n = 48) => Array.from({ length: n }, (_, i) => [x + r * cos(i * TAU / n), z + r * sin(i * TAU / n)]);
const holePts = (h) => (h.r ? circle(num(h.x, 0), num(h.z, 0), h.r) : rect(num(h.x, 0), num(h.z, 0), num(h.w, 1), num(h.d, 1)));
function archPts(x, y, w, h, kind) { // ô cửa: đáy (x giữa, y), rộng w, cao tổng h
  const r = w / 2, p = [[x - r, y], [x + r, y]];
  if (kind === "pointed") {
    const rise = min(h, w * 0.866), sp = y + h - rise;
    for (let i = 0; i <= 10; i++) { const a = (i / 10) * PI / 3; p.push([x - r + w * cos(a), sp + rise / 0.866 * sin(a)]); }
    for (let i = 9; i >= 0; i--) { const a = (i / 10) * PI / 3; p.push([x + r - w * cos(a), sp + rise / 0.866 * sin(a)]); }
  } else if (kind) {
    const rise = min(h, r), sp = y + h - rise;
    for (let i = 0; i <= 20; i++) { const a = (i / 20) * PI; p.push([x + r * cos(a), sp + rise * sin(a)]); }
  } else p.push([x + r, y + h], [x - r, y + h]);
  return p;
}

// ---------------------------------------------------------------- mô hình: các phần có tên
const LIMIT_TRI = 900000;
class Part {
  constructor(kit, id, o) {
    this.kit = kit; this.id = id; this.name = o.name || id; this.mat = matName(o.mat, "ashlar"); this.tint = o.tint; this.anchor = o.anchor;
    this.order = kit.parts.size; this.group = new THREE.Group(); this.group.name = id; this.geos = {}; this.bounds = new THREE.Box3();
    this.solidFor = {}; kit.scene.add(this.group);
  }
  /** thêm hình khối; o: {x,y,z,ry,rx,rz,mat,tint} là vị trí đặt */
  add(geo, o = {}, place = true) {
    if (place) {
      if (o.rx) geo.rotateX(o.rx * RAD); if (o.rz) geo.rotateZ(o.rz * RAD); if (o.ry) geo.rotateY(o.ry * RAD);
      geo.translate(num(o.x, 0), num(o.y, 0), num(o.z, 0));
    }
    const g = geo.index ? geo.toNonIndexed() : geo, m = matName(o.mat, this.mat), key = m + "|" + (o.tint || this.tint || "");
    if (!g.getAttribute("position").array.every(Number.isFinite)) throw new Error(`part "${this.id}": số đo không hợp lệ (NaN)`);
    (this.geos[key] = this.geos[key] || []).push(g); this.kit.tris += g.getAttribute("position").count / 3;
    if (this.kit.tris > LIMIT_TRI) throw new Error("mô hình quá nặng: giảm số chi tiết lặp lại");
    return this;
  }
  // ---- khối cơ bản
  box_(w, h, d) { return plate(rect(0, 0, w, d), h, h); }
  box(o) { return this.add(this.box_(o.w, o.h, o.d), o); }                                       // đáy ở y, tâm ở x,z
  cyl(o) { return this.add(latheGeo([[0, 0], [o.r, 0], [num(o.r2, o.r), o.h], [0, o.h]], o.seg || 48), o); }
  lathe(o) { return this.add(latheGeo(o.pts, o.seg || 72), o); }                                 // pts đa giác KÍN [[bán kính,y]...]
  extrude(o) { return this.add(extrude(shapeOf(o.pts, o.holes), o.depth).translate(0, 0, -o.depth / 2), o); } // pts trong mặt x,y
  // ---- xây dựng
  ring(o) { return this.add(ringGeo({ ...o, y: 0 }), o); }                                         // tường tròn: r,r2,ri,ri2,h,openings,crenel
  wall(o) {
    const [x0, z0] = o.from, [x1, z1] = o.to, L = hypot(x1 - x0, z1 - z0), h = o.h, t = num(o.t, 1);
    let top = [[L, h], [0, h]];
    if (o.gable) top = [[L, h], [L / 2, h + num(o.gable, 3)], [0, h]];
    if (o.crenel) {
      const mw = num(o.crenel.w, 1.2), gap = num(o.crenel.gap, 0.8), ch = num(o.crenel.h, 0.9), n = max(1, floor((L + gap) / (mw + gap))), s0 = (L - (n * mw + (n - 1) * gap)) / 2;
      top = [[L, h]];
      for (let i = n - 1; i >= 0; i--) { const a = s0 + i * (mw + gap); top.push([min(a + mw, L), h], [min(a + mw, L), h + ch], [max(a, 0), h + ch], [max(a, 0), h]); }
      top.push([0, h]);
      top = top.filter((q, i) => !i || q[0] !== top[i - 1][0] || q[1] !== top[i - 1][1]);
    }
    const holes = [];
    const pts = [[0, 0]]; const doors = arr(o.openings).slice().sort((a, b) => a.at - b.at);
    for (const q of doors) {
      const p = archPts(num(q.at, L / 2), num(q.sill, 0), num(q.w, 1), min(num(q.h, 2), h - num(q.sill, 0) - 0.05), q.arch === true ? "round" : q.arch);
      if (num(q.sill, 0) <= 0.001) pts.push(p[0], ...p.slice(2).reverse(), p[1]); else holes.push(p); // cửa sát đất: khoét vào mép dưới
    }
    pts.push([L, 0], ...top);
    const clean = pts.filter((q, i) => !i || hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 1e-5);
    const g = extrude(shapeOf(clean, holes), t).translate(0, 0, -t / 2);
    g.rotateY(-Math.atan2(z1 - z0, x1 - x0)).translate(x0, num(o.y, 0), z0);
    return this.add(g, { mat: o.mat, tint: o.tint }, false);
  }
  room(o) { // 4 tường, w,d kích thước NGOÀI; openings:{front,back,left,right}; at tính từ trái sang khi nhìn từ ngoài vào
    const { w, d, h } = o, t = num(o.t, 1), x = num(o.x, 0), z = num(o.z, 0), op = o.openings || {}, c = { h, t, y: o.y, mat: o.mat, tint: o.tint, crenel: o.crenel };
    const g = o.gable ? { gable: o.gable } : {}, gx = o.ridge === "x" ? {} : g, gz = o.ridge === "x" ? g : {};
    const shift = (l) => arr(l).map((q) => ({ ...q, at: num(q.at, (d) / 2) - t }));
    this.wall({ ...c, ...gx, from: [x - w / 2, z + d / 2 - t / 2], to: [x + w / 2, z + d / 2 - t / 2], openings: op.front });
    this.wall({ ...c, ...gx, from: [x + w / 2, z - d / 2 + t / 2], to: [x - w / 2, z - d / 2 + t / 2], openings: op.back });
    this.wall({ ...c, ...gz, from: [x + w / 2 - t / 2, z + d / 2 - t], to: [x + w / 2 - t / 2, z - d / 2 + t], openings: shift(op.right) });
    return this.wall({ ...c, ...gz, from: [x - w / 2 + t / 2, z - d / 2 + t], to: [x - w / 2 + t / 2, z + d / 2 - t], openings: shift(op.left) });
  }
  slab(o) { // sàn: w,d hoặc r hoặc pts; mặt TRÊN ở y; hole(s) {x,z,r}|{x,z,w,d}
    const x = num(o.x, 0), z = num(o.z, 0), p = o.pts || (o.r ? circle(x, z, o.r, 72) : rect(x, z, o.w, o.d));
    return this.add(plate(p, num(o.y, 0), num(o.t, 0.3), arr(o.holes || o.hole).map(holePts)), { mat: o.mat, tint: o.tint }, false);
  }
  vault(o) { // vòm: span (thông thủy), len theo trục z, t dày, kind round|pointed|segmental, rise; fill: lấp phẳng tới mặt sàn trên
    const s = o.span / 2, t = num(o.t, 0.4), n = 24, inn = [], out = [], kind = o.kind || "round", rise = num(o.rise, kind === "pointed" ? o.span * 0.866 : s);
    const f = (k, a, b) => { const u = k / n; // 0..1 từ phải sang trái
      if (kind === "pointed") { const m = abs(2 * u - 1), sg = u < 0.5 ? 1 : -1, an = (1 - m) * PI / 3; return [sg * (2 * a * cos(an) - a), b * sin(an) / 0.866]; }
      return [a * cos(u * PI), b * sin(u * PI)]; };
    for (let k = 0; k <= n; k++) { inn.push(f(k, s, rise)); out.push(f(k, s + t, rise + t)); }
    const o2 = o.fill ? [[s + t, 0], [s + t, rise + t], [-s - t, rise + t], [-s - t, 0]] : out;
    return this.add(extrude(shapeOf([...o2, ...inn.reverse()]), o.len).translate(0, 0, -o.len / 2), o);
  }
  arch(o) { return this.vault({ ...o, len: num(o.d, 1) }); }                                      // một vành vòm đứng
  dome(o) { // r trong, t dày; rise (mặc định bán cầu)
    const n = 18, a = [], b = [], ri = num(o.rise, o.r), t = num(o.t, 0.4), oc = num(o.oculus, 0);
    const a1 = oc ? Math.acos(min(0.95, oc / o.r)) : PI / 2;
    for (let i = 0; i <= n; i++) { const q = (i / n) * a1; a.push([max(0, o.r * cos(q)), ri * sin(q)]); b.push([i === n && !oc ? 0 : (o.r + t) * cos(q), (ri + t) * sin(q)]); }
    return this.add(latheGeo([...b, ...a.reverse()]), o);
  }
  cone(o) { const t = num(o.t, 0.25); return this.add(latheGeo([[o.r, 0], [0, o.h], [0, o.h - t * o.h / o.r], [max(0.01, o.r - t), 0]]), o); } // mái nón rỗng
  gable(o) { // mái dốc rỗng: w (ngang), d (dọc nóc), h cao, t dày; ridge "x"|"z" (mặc định z)
    const s = o.w / 2, t = num(o.t, 0.25), k = t * hypot(s, o.h) / s;
    const g = extrude(shapeOf([[-s, 0], [0, o.h], [s, 0], [s, -k], [0, o.h - k], [-s, -k]].reverse()), o.d).translate(0, 0, -o.d / 2);
    if (o.ridge === "x") g.rotateY(PI / 2);
    return this.add(g, o);
  }
  pyramid(o) { const w = o.w / 2, d = num(o.d, o.w) / 2, g = new Geo(), A = [-w, 0, d], B = [w, 0, d], C = [w, 0, -d], D = [-w, 0, -d], T = [0, o.h, 0];
    for (const [a, b] of [[A, B], [B, C], [C, D], [D, A]]) { const L = hypot(b[0] - a[0], b[2] - a[2]), mid = [(a[0] + b[0]) / 2, 0, (a[2] + b[2]) / 2], ml = hypot(mid[0], mid[2]), sl = hypot(ml, o.h);
      g.tri(a, b, T, [mid[0] / ml * o.h / sl, ml / sl, mid[2] / ml * o.h / sl], [0, 0], [L, 0], [L / 2, sl]); }
    g.quad(A, B, C, D, [0, -1, 0], [A[0], A[2]], [B[0], B[2]], [C[0], C[2]], [D[0], D[2]]); return this.add(g.done(), o); }
  spiral(o) { // cầu thang xoắn: r ngoài, ri trụ giữa, h cao tổng, turns, steps, start(az), dir 1|-1, t dày bậc
    const n = min(400, Math.round(num(o.steps, o.h / 0.2))), rise = o.h / n, t = max(num(o.t, rise * 1.6), rise * 1.02), da = num(o.turns, 2) * TAU / n * (o.dir === -1 ? -1 : 1), a0 = num(o.start, 0) * RAD, ri = num(o.ri, 0.15);
    for (let i = 0; i < n; i++) { const a = a0 + i * da, b = a + da * 1.02, pts = [[sin(a) * ri, cos(a) * ri], [sin(a) * o.r, cos(a) * o.r], [sin((a + b) / 2) * o.r, cos((a + b) / 2) * o.r], [sin(b) * o.r, cos(b) * o.r], [sin(b) * ri, cos(b) * ri]];
      this.add(plate(pts, (i + 1) * rise, t), { ...o, ry: 0 }); }
    if (o.newel !== false && ri > 0.03) this.cyl({ ...o, r: ri, r2: ri, ry: 0, h: o.h + num(o.newelUp, 0.9) });
    return this;
  }
  stairs(o) { // cầu thang thẳng đi lên theo hướng +z cục bộ (xoay bằng ry); w rộng, n bậc, rise, run; solid=false: bản mỏng
    const n = min(200, o.n), r = num(o.rise, 0.18), u = num(o.run, 0.28), p = [[0, 0]];
    for (let i = 0; i < n; i++) p.push([i * u, (i + 1) * r], [(i + 1) * u, (i + 1) * r]);
    if (o.solid === false) p.push([n * u, (n - 1.6) * r], [0.6 * u, -0.001]); else p.push([n * u, 0]);
    return this.add(extrude(shapeOf(p.reverse()), o.w).translate(0, 0, -o.w / 2).rotateY(-PI / 2), o);
  }
  corbels(o) { // n công-xon đỡ quanh vòng tròn bán kính r, nhô ra out, cao h, rộng w, đáy ở y
    for (let i = 0; i < min(80, o.n); i++) { const a = (num(o.start, 0) + i * 360 / o.n);
      const g = extrude(shapeOf([[-0.15, 0], [o.out * 0.35, 0], [o.out, o.h * 0.6], [o.out, o.h], [-0.15, o.h]]), num(o.w, 0.35)).translate(0, 0, -num(o.w, 0.35) / 2).rotateY(-PI / 2 + PI).translate(0, 0, 0);
      g.rotateY(PI).translate(0, 0, o.r).rotateY(a * RAD); this.add(g, { ...o, ry: 0 }); }
    return this;
  }
  row(o) { // lặp n hộp w,h,d từ điểm from tới to (dầm sàn, cột, chấn song)
    const n = max(2, min(120, o.n)); for (let i = 0; i < n; i++) { const k = i / (n - 1), q = [0, 1, 2].map((j) => lerp(o.from[j], o.to[j], k));
      if (o.r) this.cyl({ ...o, x: q[0], y: q[1], z: q[2] }); else this.box({ ...o, x: q[0], y: q[1], z: q[2] }); }
    return this;
  }
  around(o) { // lặp n hộp/trụ quanh vòng tròn bán kính R
    for (let i = 0; i < min(120, o.n); i++) { const a = num(o.start, 0) + i * 360 / o.n, q = dirOf(a).multiplyScalar(o.R).add(V(num(o.x, 0), num(o.y, 0), num(o.z, 0)));
      if (o.r) this.cyl({ ...o, x: q.x, y: q.y, z: q.z }); else this.box({ ...o, x: q.x, y: q.y, z: q.z, ry: a }); }
    return this;
  }
  beam(o) { // thanh thẳng nối a -> b, tiết diện w x h
    const a = V(...o.a), b = V(...o.b), L = a.distanceTo(b), g = this.box_(num(o.w, 0.3), L, num(o.h, 0.3));
    g.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(V(0, 1, 0), b.clone().sub(a).normalize())); g.translate(a.x, a.y, a.z);
    return this.add(g, { mat: o.mat, tint: o.tint }, false);
  }
  truss(o) { // vì kèo gỗ: w nhịp, h cao, tại z; quá giang + 2 kèo + trụ
    const s = o.w / 2, y = num(o.y, 0), x = num(o.x, 0), z = num(o.z, 0), k = { w: num(o.b, 0.25), h: num(o.b, 0.25), mat: o.mat || "timber" };
    const P = (u, v) => (o.ridge === "x" ? [x + 0, y + v, z + u] : [x + u, y + v, z]);
    const q = o.ridge === "x" ? (p) => [num(o.x, 0), p[1], p[2]] : (p) => p;
    for (const [a, b] of [[P(-s, 0), P(s, 0)], [P(-s, 0), P(0, o.h)], [P(s, 0), P(0, o.h)], [P(0, 0), P(0, o.h)], [P(0, o.h * 0.2), P(-s / 2, o.h / 2)], [P(0, o.h * 0.2), P(s / 2, o.h / 2)]]) this.beam({ ...k, a: q(a), b: q(b) });
    return this;
  }
}

class Kit {
  constructor(scene) { this.scene = scene; this.parts = new Map(); this.tris = 0; this.lamps = []; this.people = []; this.waterMeshes = []; this.size = 0; }
  part(id, o = {}) {
    id = String(id); if (this.parts.has(id)) return this.parts.get(id);
    const p = new Part(this, id, o); this.parts.set(id, p); return p;
  }
  /** Khối đất quanh công trình (đế sa bàn). holes: móng/hào/tầng hầm {x,z,r}|{x,z,w,d} khoét xuyên hết chiều dày. */
  ground(o = {}) {
    const p = this.part("ground", { name: "Ground", mat: "earth" }), w = num(o.w, num(o.size, 40)), d = num(o.d, num(o.size, w)), depth = num(o.depth, 4), y = num(o.y, 0), h = arr(o.holes || o.hole);
    const base = o.round ? circle(num(o.x, 0), num(o.z, 0), w / 2, 96) : rect(num(o.x, 0), num(o.z, 0), w, d);
    p.add(plate(base, y - 0.25, depth - 0.25, h.map(holePts)), { mat: matName(o.under, "earth") }, false);
    p.add(plate(base, y, 0.25, h.map(holePts)), { mat: matName(o.mat, "grass") }, false);
    return p;
  }
  /** Mỏm đá tự nhiên hình tròn xoay méo: r đáy, r2 đỉnh (phẳng), từ y-h tới y. */
  rock(o = {}) {
    const p = this.part(o.id || "rock", { name: "Rock", mat: "rock" }), r = o.r, r2 = num(o.r2, r * 0.8), h = o.h, s = num(o.seed, 3), n = 7, pts = [[0, -h], [r, -h]];
    for (let i = 1; i < n; i++) pts.push([lerp(r, r2, i / n) * (1 + 0.1 * NOISE[s * 50 + i]), -h + h * i / n]);
    pts.push([r2, 0], [0, 0]);
    const wob = (a, rr, y) => 1 + 0.09 * sin(a * 3 + s) + 0.05 * sin(a * 7 + s * 2 + y * 0.6) + 0.03 * sin(a * 13 + y);
    return p.add(latheGeo(pts, 96, wob), o);
  }
  water(o = {}) { // mặt nước: size, y; hole {x,z,r}|{x,z,w,d}
    const p = this.part("water", { name: "Water", mat: "water" }), s = num(o.size, 60), t = num(o.t, 0.6);
    return p.add(plate(o.round ? circle(0, 0, s / 2, 96) : rect(num(o.x, 0), num(o.z, 0), num(o.w, s), num(o.d, s)), num(o.y, 0), t, arr(o.holes || o.hole).map(holePts)), {}, false);
  }
  /** Biển nổi sóng (ngoại cảnh): y mực nước, r bán kính chừa cho đảo đá/chân công trình. */
  sea(o = {}) { this.ocean = createSea(o); this.scene.add(this.ocean.mesh); }
  /** Người 1,75 m có mặt, quần áo, tư thế: {x,y,z,ry,pose,mood,coat,hat,beard,woman}. y là mặt sàn. */
  person(o = {}) {
    const id = "people" + (this.people.length + 1), p = this.part(id, { name: "Person", mat: "cloth" }), subs = [];
    const make = (suffix, mat) => { const q = this.part(`${id}_${suffix}`, { name: suffix, mat }); q.person = true; q.body = p; subs.push(q); return q; };
    p.person = true; p.subs = subs; this.people.push(p); p.rig = buildPerson(p, make, o, this.people.length - 1);
    return p;
  }
  tree(o = {}) {
    const p = this.part("trees", { name: "Trees", mat: "grass", tint: "#46683F" }), h = num(o.h, 7), r = createRng(Math.round(1000 * (num(o.x, 0) * 3.1 + num(o.z, 0))) + 9);
    p.cyl({ r: h * 0.03, r2: h * 0.02, h: h * 0.4, x: o.x, y: o.y, z: o.z, mat: "timber", seg: 10 });
    for (let i = 0; i < 3; i++) p.cyl({ r: h * (0.24 - 0.05 * i) * (0.9 + 0.2 * r()), r2: 0.01, h: h * 0.38, x: o.x, y: num(o.y, 0) + h * (0.28 + 0.2 * i), z: o.z, seg: 12 });
    return p;
  }
  /** Đèn ấm trong phòng (tối đa 6), để mặt cắt nhìn rõ bên trong. */
  lamp(o = {}) { if (this.lamps.length < 6) this.lamps.push({ pos: V(num(o.x, 0), num(o.y, 2), num(o.z, 0)), power: num(o.power, 1), range: num(o.range, 9), color: o.color || "#FFB45E" }); }
}

// ---------------------------------------------------------------- sân khấu
const AO_FRAG = `
varying vec2 vUv; uniform sampler2D tColor, tDepth; uniform vec2 px; uniform mat4 pInv, pMat; uniform float radius, amount, dim; uniform vec3 fogA;
vec3 vp(vec2 uv){ float d=texture2D(tDepth,uv).x; vec4 q=pInv*vec4(vec3(uv,d)*2.-1.,1.); return q.xyz/q.w; }
void main(){
  vec4 c=texture2D(tColor,vUv); float d=texture2D(tDepth,vUv).x; float ao=0.;
  if(d<.99999){
    vec3 p=vp(vUv); vec3 dx1=vp(vUv+vec2(px.x,0.))-p, dx2=p-vp(vUv-vec2(px.x,0.)), dy1=vp(vUv+vec2(0.,px.y))-p, dy2=p-vp(vUv-vec2(0.,px.y));
    vec3 n=normalize(cross(abs(dx1.z)<abs(dx2.z)?dx1:dx2, abs(dy1.z)<abs(dy2.z)?dy1:dy2));
    float rot=6.2831*fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
    float rs=radius*pMat[1][1]*.5/max(.1,-p.z);
    for(int i=0;i<20;i++){ float k=(float(i)+.5)/20.; float a=rot+float(i)*2.39996; vec2 o=vec2(cos(a)*px.x/px.y,sin(a))*rs*sqrt(k);
      vec3 v=vp(vUv+o)-p; float l=length(v); ao+=max(0.,dot(n,v)/(l+1e-3)-.06)*smoothstep(radius*1.6,radius*.3,l); }
    ao=clamp(ao/20.*amount,0.,.82);
  }
  vec3 col=c.rgb*(1.-ao);
  gl_FragColor=vec4(col,1.);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
  vec2 q=vUv-.5; gl_FragColor.rgb*=1.-dim*dot(q,q); gl_FragColor.rgb+=(fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5)*2.4/255.;
}`;

const ease = (k) => Easing.easeInOutCubic ? Easing.easeInOutCubic(clamp(k, 0, 1)) : smoothstep(0, 1, k);
const angLerp = (a, b, k) => a + (b - a) * k; // góc có dấu: cho phép quay quá 180 độ có chủ ý

export function createCutaway(stage, { build, view = {}, bg = PALETTE.bg } = {}) {
  const { W, H } = stage;
  const renderer = new THREE.WebGLRenderer({ antialias: false, alpha: false, stencil: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(1); renderer.setSize(W, H, false);
  renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap; renderer.localClippingEnabled = true; renderer.autoClear = false;
  Object.assign(renderer.domElement.style, { width: "100%", height: "100%", display: "block" });
  stage.glContainer.replaceChildren(renderer.domElement);

  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(32, W / H, 0.1, 2000);
  const kit = new Kit(scene);
  build(kit, THREE);
  if (!kit.parts.size) throw new Error("mô hình rỗng: chưa có phần nào");

  // gộp hình theo phần + vật liệu; mỗi phần có bản vật liệu riêng (cắt/mờ riêng)
  const groupsUsed = new Set();
  const all = new THREE.Box3(), core = new THREE.Box3();
  for (const p of kit.parts.values()) {
    p.meshes = []; p.stencils = [];
    for (const [key, list] of Object.entries(p.geos)) {
      const [m, tint] = key.split("|"), n = list.reduce((s, g) => s + g.getAttribute("position").count, 0), g = new THREE.BufferGeometry();
      for (const [a, k] of [["position", 3], ["normal", 3], ["uv", 2]]) { const out = new Float32Array(n * k); let o = 0; for (const q of list) { out.set(q.getAttribute(a).array, o); o += q.getAttribute(a).array.length; } g.setAttribute(a, new THREE.BufferAttribute(out, k)); }
      g.computeBoundingBox(); g.computeBoundingSphere(); p.bounds.union(g.boundingBox);
      const mesh = new THREE.Mesh(g, material(m, tint || undefined)); mesh.castShadow = !mesh.material.transparent; mesh.receiveShadow = !p.noShadow; mesh.renderOrder = mesh.material.transparent ? 60 : 50;
      mesh.userData = { base: mesh.material.color.clone(), opacity: mesh.material.opacity, transparent: mesh.material.transparent, cap: MATS[m][5] };
      p.group.add(mesh); p.meshes.push(mesh);
      if (MATS[m][5]) groupsUsed.add(MATS[m][5]);
    }
    p.geos = null;
    if (p.bounds.isEmpty()) throw new Error(`part "${p.id}" không có khối nào`);
    all.union(p.bounds); if (!p.person && !["ground", "water", "rock", "trees"].includes(p.id)) core.union(p.bounds);
  }
  if (core.isEmpty()) core.copy(all);
  const center = core.getCenter(V(0, 0, 0)), radius = core.getSize(V(0, 0, 0)).length() / 2, reach = all.getSize(V(0, 0, 0)).length();

  // lát cắt mặc định đi qua tâm khối chính (phần phụ nằm xa không kéo lệch lát cắt)
  const vol = (p) => { const q = p.bounds.getSize(V(0, 0, 0)); return q.y * q.y * Math.sqrt(q.x * q.z); }; // ưu tiên khối cao, không tính sân hay móng phẳng rộng
  const mains = [...kit.parts.values()].filter((p) => !p.person && !["ground", "water", "rock", "trees"].includes(p.id));
  const mainBox = mains.length ? mains.reduce((a, b) => (vol(b) > vol(a) ? b : a)).bounds : core, hub = mainBox.getCenter(V(0, 0, 0));
  // khung hình mặc định: khối chính và những phần sát nó, bỏ qua phần phụ nằm xa
  const frame = new THREE.Box3(), near = 0.65 * hypot(mainBox.max.x - mainBox.min.x, mainBox.max.z - mainBox.min.z);
  for (const p of mains) { const q = p.bounds.getCenter(V(0, 0, 0)); if (hypot(q.x - hub.x, q.z - hub.z) <= near) frame.union(p.bounds); }
  if (frame.isEmpty()) frame.copy(core);

  // ---- ánh sáng: nắng ấm thấp + trời dịu; hướng nắng theo lát cắt để lòng công trình luôn sáng
  const hemi = new THREE.HemisphereLight("#DCE9EC", "#6B5A45", 1.15), sun = new THREE.DirectionalLight("#FFE2B4", 3.6), rim = new THREE.DirectionalLight("#9FC7D6", 0.9);
  sun.castShadow = true; sun.shadow.mapSize.set(3072, 3072); const ex = max(radius * 1.5, min(reach * 0.6, radius * 2.4));
  Object.assign(sun.shadow.camera, { left: -ex, right: ex, top: ex, bottom: -ex, near: 0.5, far: ex * 6 }); sun.shadow.bias = -0.0004; sun.shadow.normalBias = ex / 1100; sun.shadow.radius = 3;
  scene.add(hemi, sun, sun.target, rim, rim.target);
  const lamps = kit.lamps.map((l) => { const p = new THREE.PointLight(l.color, 0, l.range, 1.6); p.position.copy(l.pos); scene.add(p); return { p, ...l }; });
  for (const l of lamps) { l.p.shadow.mapSize.set(1024, 1024); l.p.shadow.bias = -0.003; l.p.shadow.normalBias = 0.03; l.p.shadow.radius = 4; l.lantern = createLantern(l.color); l.lantern.position.copy(l.pos); scene.add(l.lantern); }
  const fill = new THREE.PointLight("#FFC182", 0, 9, 1.6); scene.add(fill);   // bù sáng khi phòng đang quay không có đèn

  // nền phòng trưng bày (chuyển sắc quanh màu kênh) hoặc trời mây khi cảnh có thời tiết
  const skyBox = createSky(bg), sky = skyBox.mesh, sea = kit.ocean || null, splash = createSplash(), beam = createBeam(), extras = [splash.mesh, beam.group, ...(sea ? [sea.mesh] : [])];
  scene.add(sky, splash.mesh, beam.group);
  const weatherOf = (shot) => WEATHER[shot.weather] || (sea && shot.weather !== "clear" ? WEATHER.overcast : null);

  // ---- lát cắt: tối đa 2 mặt phẳng; mỗi nhóm vật liệu có màu mặt cắt riêng
  const planes = [new THREE.Plane(), new THREE.Plane()], caps = [];
  const hatch = (() => { const n = 128, d = new Uint8Array(n * n * 4); for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) { const k = ((x + y) % 32) < 3 ? 255 : 205 + 14 * NOISE[x + y * 256], i = 4 * (x + y * n); d[i] = d[i + 1] = d[i + 2] = k; d[i + 3] = 255; }
    const t = new THREE.DataTexture(d, n, n); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.anisotropy = 8; t.colorSpace = THREE.SRGBColorSpace; t.needsUpdate = true; return t; })();
  const capSize = reach * 3, hatchM = clamp(radius / 9, 0.4, 3); hatch.repeat.set(capSize / hatchM, capSize / hatchM);
  let order = 1;
  for (const grp of ["earth", "timber", "masonry"]) if (groupsUsed.has(grp)) for (let pi = 0; pi < 2; pi++, order++) {
    const sm = (side, op) => new THREE.MeshBasicMaterial({ side, colorWrite: false, depthWrite: false, depthTest: false, stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, stencilFail: op, stencilZFail: op, stencilZPass: op, clippingPlanes: [planes[pi]] });
    const back = sm(THREE.BackSide, THREE.IncrementWrapStencilOp), front = sm(THREE.FrontSide, THREE.DecrementWrapStencilOp), stencils = [];
    for (const p of kit.parts.values()) for (const mesh of p.meshes) if (mesh.userData.cap === grp) for (const m of [back, front]) {
      const s = new THREE.Mesh(mesh.geometry, m); s.renderOrder = order; p.group.add(s); stencils.push({ s, p, mesh });
    }
    const mat = new THREE.MeshStandardMaterial({ color: CAP[grp], map: hatch, roughness: 0.95, emissive: CAP[grp], emissiveIntensity: 0.1, side: THREE.DoubleSide, stencilWrite: true, stencilRef: 0, stencilFunc: THREE.NotEqualStencilFunc, stencilFail: THREE.ReplaceStencilOp, stencilZFail: THREE.ReplaceStencilOp, stencilZPass: THREE.ReplaceStencilOp, clippingPlanes: [], polygonOffset: true, polygonOffsetFactor: -0.5, polygonOffsetUnits: -1 });
    const cap = new THREE.Mesh(new THREE.PlaneGeometry(capSize, capSize), mat); cap.renderOrder = order + 0.1; cap.receiveShadow = true; cap.onAfterRender = (r) => r.clearStencil(); scene.add(cap);
    caps.push({ cap, stencils, pi, mat });
  }

  // ---- kết xuất qua ảnh trung gian để thêm bóng khe (AO) theo đúng hình đã cắt
  const dt = new THREE.DepthTexture(W, H, THREE.UnsignedInt248Type); dt.format = THREE.DepthStencilFormat;
  const rt = new THREE.WebGLRenderTarget(W, H, { samples: 4, type: THREE.HalfFloatType, stencilBuffer: true, depthTexture: dt });
  const post = new THREE.ShaderMaterial({ depthTest: false, depthWrite: false, vertexShader: "varying vec2 vUv; void main(){vUv=uv; gl_Position=vec4(position.xy,0.,1.);}", fragmentShader: AO_FRAG,
    uniforms: { tColor: { value: rt.texture }, tDepth: { value: dt }, px: { value: new THREE.Vector2(1 / W, 1 / H) }, pInv: { value: new THREE.Matrix4() }, pMat: { value: new THREE.Matrix4() }, radius: { value: 1 }, amount: { value: 2.2 }, dim: { value: 0.75 }, fogA: { value: new THREE.Color(bg) } } });
  const postScene = new THREE.Scene(), postCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1); const pq = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), post); pq.frustumCulled = false; postScene.add(pq);

  // vùng dành cho hình (chừa phụ đề, logo, nhãn AI do VidAT đặt)
  const area = { x0: 90, x1: W - 90, y0: 90, y1: H - 90, ...view };
  let lift = 0;
  const partBox = (look) => {
    if (Array.isArray(look) && typeof look[0] === "number") { const c = V(...look), s = radius * 0.35; return new THREE.Box3(c.clone().subScalar(s), c.clone().addScalar(s)); }
    const b = new THREE.Box3(); for (const id of arr(look)) { const p = kit.parts.get(id); if (p) b.union(p.bounds); }
    const r = b.isEmpty() ? frame.clone() : b; if (lift) r.max.y += lift; return r;
  };
  /** cú máy {look, az, el, zoom} -> vị trí; hoặc {pos, look:[x,y,z]} cho góc nhìn trong phòng */
  function camAt(k) {
    if (Array.isArray(k.pos)) return { pos: V(...k.pos), tgt: Array.isArray(k.look) && typeof k.look[0] === "number" ? V(...k.look) : partBox(k.look).getCenter(V(0, 0, 0)), fov: num(k.fov, 52) };
    const b = partBox(k.look), tgt = b.getCenter(V(0, 0, 0)), az = num(k.az, 30), el = clamp(num(k.el, 18), -20, 88), fov = 32;
    const f = dirOf(az).multiplyScalar(cos(el * RAD)).add(V(0, sin(el * RAD), 0)), rx = dirOf(az + 90), up = V(0, 0, 0).crossVectors(f, rx), th = Math.tan(fov * RAD / 2);
    const fw = (area.x1 - area.x0) / W, fh = (area.y1 - area.y0) / H; let dist = 1;
    for (let i = 0; i < 8; i++) { const c = V(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).sub(tgt), dep = c.dot(f);
      dist = max(dist, dep + abs(c.dot(up)) / (th * fh), dep + abs(c.dot(rx)) / (th * (W / H) * fw)); }
    return { pos: tgt.clone().addScaledVector(f, dist * 1.06 / clamp(num(k.zoom, 1), 0.3, 4)), tgt, fov };
  }

  const project = (v) => { const q = v.clone().project(camera); return { x: (q.x * 0.5 + 0.5) * W, y: (-q.y * 0.5 + 0.5) * H, ok: q.z > -1 && q.z < 1 }; };
  const clipped = (v) => active.n && (active.both ? planes[0].distanceToPoint(v) < 0 && planes[1].distanceToPoint(v) < 0 : planes[0].distanceToPoint(v) < 0);
  const active = { n: 0, both: false };

  /** Vẽ một thời điểm của một cú máy. k = 0..1 tiến độ cảnh, t giây. */
  function pose(shot, t, dur) {
    const k = clamp(t / max(0.1, dur), 0, 1), keys = arr(shot.cam).length ? arr(shot.cam) : [{ az: 25, el: 16 }, { az: 45, el: 18 }];
    lift = shot.explode ? num(shot.explode.amount ?? shot.explode, 0) * radius * 0.45 : 0;
    // --- máy quay
    const T = keys.map((q, i) => (q.t == null ? i / max(1, keys.length - 1) : clamp(+q.t, 0, 1))); let i = 0; while (i < keys.length - 2 && k > T[i + 1]) i++;
    const A = keys[i], B = keys[min(i + 1, keys.length - 1)], u = keys.length === 2 ? lerp(k, ease(k), 0.7) : ease((k - T[i]) / max(1e-3, (T[i + 1] ?? 1) - T[i]));
    const a = camAt(A), b = camAt(B); let pos, tgt = a.tgt.clone().lerp(b.tgt, u);
    if (!A.pos && !B.pos) { // nội suy theo góc để máy lượn quanh, không cắt xuyên nhà
      const az = angLerp(num(A.az, 30), num(B.az, 30), u), el = lerp(num(A.el, 18), num(B.el, 18), u), D = lerp(a.pos.distanceTo(a.tgt), b.pos.distanceTo(b.tgt), u);
      pos = tgt.clone().add(dirOf(az).multiplyScalar(D * cos(el * RAD))).add(V(0, D * sin(el * RAD), 0));
    } else pos = a.pos.clone().lerp(b.pos, u);
    camera.fov = lerp(a.fov, b.fov, u); camera.position.copy(pos); camera.up.set(0, 1, 0); const dist = pos.distanceTo(tgt);
    camera.near = max(0.05, dist * 0.02); camera.far = weatherOf(shot) ? 9000 : dist + reach * 3 + 50; camera.lookAt(tgt);
    camera.setViewOffset(W, H, W / 2 - (area.x0 + area.x1) / 2, H / 2 - (area.y0 + area.y1) / 2, W, H); camera.updateProjectionMatrix(); camera.updateMatrixWorld();

    // --- lát cắt
    const c = shot.cut || {}, type = ["half", "quarter", "level"].includes(c.type) ? c.type : "none", caz = num(c.az, 0), keep = new Set(arr(c.keep));
    const t0 = num(c.t0, 0.05), t1 = max(t0 + 0.02, num(c.t1, 0.45)), prog = lerp(num(c.from, 0), num(c.to, 1), ease((k - t0) / (t1 - t0)));
    active.n = type === "none" || (prog <= 0.001) ? 0 : type === "quarter" ? 2 : 1; active.both = active.n === 2;
    if (type === "level") { const y1 = num(c.y, center.y); planes[0].set(V(0, -1, 0), lerp(core.max.y + 0.5, y1, prog)); }
    else if (active.n) {
      const at = Array.isArray(c.at) ? V(num(c.at[0], hub.x), 0, num(c.at[1], hub.z)) : V(hub.x, 0, hub.z);
      const slab = (n) => { const far = max(...[0, 1, 2, 3].map((q) => V(q & 1 ? core.max.x : core.min.x, 0, q & 2 ? core.max.z : core.min.z).sub(at).dot(n))) + 0.6; return at.dot(n) + lerp(far, 0.001, prog); };
      const dirs = type === "quarter" ? [dirOf(caz - 45), dirOf(caz + 45)] : [dirOf(caz)];
      dirs.forEach((n, q) => planes[q].set(n.clone().negate(), slab(n)));
    }
    const mainPlanes = active.n ? planes.slice(0, active.n) : [];

    // --- phần ẩn/hiện, mờ, dựng dần, tách rời
    const show = shot.show && shot.show !== "all" ? new Set(arr(shot.show)) : null, hide = new Set(arr(shot.hide)), ghost = new Set(arr(shot.ghost)), focus = arr(shot.focus).length ? new Set(arr(shot.focus)) : null;
    const grow = arr(shot.build).filter((id) => kit.parts.has(id)), exp = shot.explode ? num(shot.explode.amount ?? shot.explode, 0) : 0, eids = shot.explode && shot.explode.ids ? new Set(arr(shot.explode.ids)) : null;
    for (const p of kit.parts.values()) {
      const base = ["ground", "water", "rock"].includes(p.id); const has = (q) => q.has(p.id) || (p.person && q.has("people")); let vis = !has(hide) && (!show || has(show) || base), y = 0;
      if (p.person && ((active.n && clipped((p.body || p).bounds.getCenter(V(0, 0, 0)))) || exp || grow.length)) vis = false; // người đứng trong phần đã cắt/đang tách thì ẩn
      const gi = grow.indexOf(p.id); let g = 1;
      if (gi >= 0) { const s = 0.05 + 0.75 * gi / max(1, grow.length); g = ease((k - s) / (0.75 / max(1, grow.length) * 0.9 + 0.04)); vis = vis && g > 0.002; }
      if (exp && !base && (!eids || eids.has(p.id))) y = exp * radius * 0.45 * ease((k - 0.1) / 0.45) * max(0, (p.bounds.getCenter(V(0, 0, 0)).y - core.min.y) / max(0.1, core.max.y - core.min.y));
      p.group.visible = vis; p.group.scale.y = max(0.002, g); p.group.position.y = p.bounds.min.y * (1 - max(0.002, g)) + y;
      const cutThis = !keep.has(p.id) && !p.person && !(p.id === "water" && type === "level"); p.cut = cutThis;
      const isGhost = ghost.has(p.id), dimIt = focus && !focus.has(p.id) && !base;
      for (const m of p.meshes) {
        const mt = m.material, ud = m.userData; mt.clippingPlanes = cutThis ? mainPlanes : null; mt.clipIntersection = active.both;
        mt.transparent = ud.transparent || isGhost; mt.opacity = isGhost ? 0.16 : ud.opacity; mt.depthWrite = !mt.transparent; m.castShadow = !mt.transparent; m.renderOrder = mt.transparent ? 60 : 50;
        mt.color.copy(ud.base); if (dimIt) mt.color.lerp(new THREE.Color("#3A4A45"), 0.62);
      }
      p.ghost = isGhost;
    }
    for (const { cap, stencils, pi, mat } of caps) {
      const on = pi < active.n; cap.visible = on;
      for (const { s, p } of stencils) s.visible = on && p.cut && !p.ghost;
      if (on) { planes[pi].coplanarPoint(cap.position); cap.position.add(tgt.clone().sub(cap.position).projectOnPlane(planes[pi].normal)); cap.lookAt(cap.position.clone().add(planes[pi].normal));
        // hoa văn bám theo thế giới thay vì theo máy quay: neo vào tâm công trình
        cap.position.copy(center).addScaledVector(planes[pi].normal, -planes[pi].distanceToPoint(center));
        mat.clippingPlanes = active.both ? [flipped[1 - pi].copy(planes[1 - pi]).negate()] : []; }
    }

    // --- ánh sáng
    const night = shot.light === "night" ? 1 : 0, camAz = Math.atan2(pos.x - tgt.x, pos.z - tgt.z) / RAD, saz = num(shot.sun, active.n && type !== "level" ? caz + (active.both ? 12 : 38) : camAz + 48), sel = 40;
    const sd = dirOf(saz).multiplyScalar(cos(sel * RAD)).add(V(0, sin(sel * RAD), 0));
    sun.target.position.copy(center); sun.position.copy(center).addScaledVector(sd, ex * 3); rim.position.copy(center).addScaledVector(dirOf(camAz + 170), ex).add(V(0, ex * 0.8, 0)); rim.target.position.copy(center);
    const wx = weatherOf(shot), inside = indoor(shot);
    sun.intensity = night ? 0.5 : wx ? wx.sun : 3.6; sun.color.set(night ? "#8FB4E8" : "#FFE2B4"); hemi.intensity = night ? 0.34 : wx ? wx.hemi : 1.15;
    // --- ngoại cảnh
    const clock = t + num(shot.clock, 0), su = skyBox.u;
    su.n.value = night; su.mode.value = wx ? 1 : 0; su.t.value = clock; su.pInv.value.copy(camera.projectionMatrixInverse); su.cw.value.copy(camera.matrixWorld);
    if (wx) { su.top.value.set(wx.top); su.low.value.set(wx.low); }
    if (sea) {
      const w = wx || WEATHER.overcast, u = sea.u; sea.mesh.visible = !!wx; u.t.value = clock; u.rough.value = w.rough; u.deep.value.set(w.sea); u.crest.value.set(w.crest);
      u.horizon.value.set(w.low); u.night.value = night; u.sunDir.value.copy(sd);
    }
    const sp = shot.splash; splash.mesh.visible = !!(sp && sea);
    if (splash.mesh.visible) {
      const d = dirOf(num(sp.az, 0)), u = splash.u;
      // đập vào chân công trình (không phải mép đảo đá, kẻo cột nước đứng tách giữa biển)
      const foot = Math.min(sea.r > 0 ? sea.r : 1e9, Math.abs(d.x) * (mainBox.max.x - mainBox.min.x) / 2 + Math.abs(d.z) * (mainBox.max.z - mainBox.min.z) / 2 + 0.3);
      u.base.value.set(hub.x, sea.y, hub.z).addScaledVector(d, foot); u.dir.value.copy(d); u.height.value = clamp(num(sp.height, 10), 1, 60);
      u.t.value = t; u.t0.value = clamp(num(sp.t, 0.15), 0, 0.9) * dur; u.px.value = H / (2 * Math.tan(camera.fov * RAD / 2));
    }
    const bm = shot.beam; beam.group.visible = !!(bm && Array.isArray(bm.at));
    if (beam.group.visible) { beam.group.position.set(...bm.at); beam.group.scale.setScalar(clamp(num(bm.len, radius * 4), 5, 600)); beam.group.rotation.y = clock * TAU / 9; beam.u.a.value = night || shot.weather === "storm" ? 0.42 : 0.16; }
    // trong phòng: người đứng sát máy, chắn khung thì ẩn (xét cả đầu và cuối cảnh để không chớp tắt giữa chừng)
    if (inside) { const ends = [keys[0], keys[keys.length - 1]].map((q) => camAt(q));
      for (const p of kit.parts.values()) if (p.person) { const c = (p.body || p).bounds.getCenter(V(0, 0, 0));
        if (ends.some((e) => Math.hypot(c.x - e.pos.x, c.z - e.pos.z) < Math.min(1.7, 0.55 * e.pos.distanceTo(e.tgt)) && Math.abs(c.y - e.tgt.y) < 2.5)) p.group.visible = false; } }
    // người cử động: đầu, mắt, miệng, tay
    for (const p of kit.people) { for (const q of p.subs) q.group.visible = p.group.visible; animatePerson(p.rig, clock); }
    const flash = shot.weather === "storm" ? flashAt(t, shot.strikes) : 0;
    su.flash.value = flash; if (sea) sea.u.flash.value = flash;
    hemi.intensity += flash * (inside ? 0.5 : 2.2); rim.intensity = inside ? 0.12 : 0.9;
    let near = null;
    if (inside) { // trong phòng: nến và đèn là nguồn chính, góc tối dần, một đèn đổ bóng
      sun.intensity = 0.06; hemi.intensity = 0.36 + flash * 0.5;
      near = lamps.reduce((b, l) => (!b || l.pos.distanceTo(tgt) < b.pos.distanceTo(tgt) ? l : b), null);
      if (near && near.pos.distanceTo(tgt) > 6) near = null;
    }
    const flick = (l) => 0.93 + 0.04 * sin(clock * 9 + l.pos.x * 3) + 0.03 * sin(clock * 23 + l.pos.y);
    for (const l of lamps) { l.p.castShadow = l === near; l.p.intensity = l.power * (inside ? 13 : night ? 46 : wx ? 30 : 20) * flick(l); }
    fill.intensity = inside && !near ? 9 : 0; fill.position.set(tgt.x + 0.7, tgt.y + 1.5, tgt.z + 0.7);
    post.uniforms.amount.value = inside ? 3.0 : 2.2; post.uniforms.dim.value = inside ? 1.25 : 0.75;

    return { k, dist };
  }
  // máy đứng trong công trình: không có mưa, giảm phơi sáng để tường không cháy sáng
  const indoor = (shot) => arr(shot.cam).some((q) => Array.isArray(q.pos) && q.pos[0] > core.min.x && q.pos[0] < core.max.x && q.pos[2] > core.min.z && q.pos[2] < core.max.z);
  function render(shot, t, dur) {
    renderer.toneMappingExposure = indoor(shot) ? 0.92 : 1.0;
    if (shot.card) { drawCard(stage, shot.card, clamp(t / max(0.1, dur), 0, 1), W, H); return; }
    const marks = anchors(shot, dur), { k, dist } = pose(shot, t, dur);
    renderer.setRenderTarget(rt); renderer.clear(true, true, true); renderer.render(scene, camera);
    renderer.setRenderTarget(null); post.uniforms.pInv.value.copy(camera.projectionMatrixInverse); post.uniforms.pMat.value.copy(camera.projectionMatrix); post.uniforms.radius.value = clamp(dist * 0.035, 0.12, 2.2);
    renderer.clear(true, true, true); renderer.render(postScene, postCam);
    overlay(shot, k, t, marks);
  }
  const flipped = [new THREE.Plane(), new THREE.Plane()];

  // ---------------------------------------------------------------- lớp 2D: nhãn ngắn, kích thước, đường đi
  const FONT = 'Inter, "Segoe UI", Arial, sans-serif';
  const avoid = arr(view.avoid);
  const hits = (r, q) => r[0] < q[2] && r[2] > q[0] && r[1] < q[3] && r[3] > q[1];
  // Điểm neo nhãn: vẽ một ảnh nhỏ, mỗi phần một mã màu, ở lúc nhãn đang hiện; chọn điểm nằm sâu nhất trong vùng nhìn thấy của phần đó.
  // Nhìn xuyên mặt cắt sẽ gặp mặt sau của chính khối bị cắt, nên mã màu ở đó đúng là phần có mặt cắt ấy.
  const IW = Math.round(W / 4), IH = Math.round(H / 4), idRT = new THREE.WebGLRenderTarget(IW, IH), idBuf = new Uint8Array(IW * IH * 4), ray = new THREE.Raycaster(), markCache = new WeakMap(), warns = [];
  const ids = [...kit.parts.values()]; ids.forEach((p, i) => { p.num = i + 1; p.idMat = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, toneMapped: false }); p.idMat.color.setRGB((i + 1) / 255, 0, 0, THREE.LinearSRGBColorSpace); });
  function anchors(shot, dur) {
    if (markCache.has(shot)) return markCache.get(shot);
    const out = [], used = [], spots = [], jobs = []; out.spot = []; markCache.set(shot, out);
    
    arr(shot.labels).slice(0, 3).forEach((l, li) => {
      if (Array.isArray(l.at)) { out[li] = V(...l.at); return; }
      const p = kit.parts.get(l.part); if (!p) { warns.push(`nhãn "${l.text}": không có phần "${l.part}"`); return; }
      const kl = clamp(num(l.t, 0.3), 0, 0.9); pose(shot, dur * (kl + (1 - kl) * 0.55), dur);
      const saved = [], hiddenObjs = [sky, ...extras, ...lamps.map((l) => l.lantern), ...caps.map((c) => c.cap)].map((o) => [o, o.visible]); hiddenObjs.forEach(([o]) => (o.visible = false));
      for (const { stencils } of caps) for (const { s } of stencils) { hiddenObjs.push([s, s.visible]); s.visible = false; }
      for (const q of ids) for (const m of q.meshes) { saved.push([m, m.material]); q.idMat.clippingPlanes = m.material.clippingPlanes; q.idMat.clipIntersection = m.material.clipIntersection; if (m.material.transparent && q !== p) { hiddenObjs.push([m, m.visible]); m.visible = false; } m.material = q.idMat; }
      const sh = renderer.shadowMap.autoUpdate; renderer.shadowMap.autoUpdate = false; renderer.setRenderTarget(idRT); renderer.setClearColor(0, 1); renderer.clear(true, true, true); renderer.render(scene, camera);
      renderer.readRenderTargetPixels(idRT, 0, 0, IW, IH, idBuf); renderer.setRenderTarget(null); renderer.shadowMap.autoUpdate = sh;
      saved.forEach(([m, mt]) => (m.material = mt)); hiddenObjs.forEach(([o, v]) => (o.visible = v));
      const at = (x, y) => x >= 0 && y >= 0 && x < IW && y < IH && idBuf[4 * (x + y * IW)] === p.num; let best = null, bs = -1, cnt = 0;
      const [ax0, ax1, ay0, ay1] = [area.x0 / 4, area.x1 / 4, IH - area.y1 / 4, IH - area.y0 / 4];
      for (let y = 2; y < IH; y += 3) for (let x = 2; x < IW; x += 3) { if (!at(x, y)) continue; cnt++; if (x < ax0 || x > ax1 || y < ay0 || y > ay1) continue;
        let d = 0; while (d < 12 && at(x - d - 1, y) && at(x + d + 1, y) && at(x, y - d - 1) && at(x, y + d + 1)) d++;
        const near = min(60, ...used.map(([u, v]) => hypot(u - x, v - y))), sc = d * 5 + near * 0.8 - 0.03 * abs(y - IH / 2); if (sc > bs) { bs = sc; best = [x, y]; } }
      if (!best || cnt < 3) { warns.push(`nhãn "${l.text}": phần "${l.part}" không nhìn thấy trong cú máy này`); return; }
      used.push(best); ray.setFromCamera(new THREE.Vector2((best[0] + 0.5) / IW * 2 - 1, (best[1] + 0.5) / IH * 2 - 1), camera);
      let hit = null; scene.updateMatrixWorld(true);
      for (const h of p.meshes.flatMap((m) => { const sd = m.material.side; m.material.side = THREE.DoubleSide; const r = ray.intersectObject(m, false); m.material.side = sd; return r; }).sort((a, b) => a.distance - b.distance)) if (!(p.cut && clipped(h.point))) { hit = h; break; }
      if (!hit) return; let pt = hit.point.clone();
      const sx = best[0] * 4, sy = H - best[1] * 4; jobs.push([l, li, sx, sy]);
      if (hit.face && hit.face.normal.dot(ray.ray.direction) > 0 && active.n && p.cut) { // mặt sau: điểm nằm trên mặt cắt
        let bd = -1; for (let i = 0; i < active.n; i++) { const q = ray.ray.intersectPlane(planes[i], V(0, 0, 0)); if (q) { const d = q.distanceTo(camera.position); if (d < hit.distance && d > bd) { bd = d; pt = q; } } } }
      out[li] = pt;
    });
    // đặt nhãn sau khi biết hết điểm neo, để nhãn này không che điểm mà nhãn kia đang chỉ
    for (const [l, li, sx, sy] of jobs) out.spot[li] = findSpot(String(l.text || ""), sx, sy, [...spots, ...jobs.map(([, , x, y]) => [x - 30, y - 30, x + 30, y + 30])], spots);
    return out;
  }
  const busy = (r) => { let n = 0, m = 0; for (let y = r[1]; y <= r[3]; y += 12) for (let x = r[0]; x <= r[2]; x += 16) { const i = 4 * (clamp(Math.round(x / 4), 0, IW - 1) + clamp(Math.round((H - y) / 4), 0, IH - 1) * IW); m++; const q = ids[idBuf[i] - 1]; if (q) n += ["ground", "water", "rock"].includes(q.id) ? 0.25 : 1; } return n / max(1, m); };
  const labelSize = (text) => { const S = W > H ? 1 : 1.12, size = 40 * S; stage.ctx.font = `700 ${size}px ${FONT}`; return { S, size, w: stage.ctx.measureText(text).width + 40 * S, h: 62 * S }; };
  function findSpot(text, px, py, taken, spots) {
    const { w, h, S } = labelSize(text); let best = null, bc = 1e9;
    for (const s of [1, -1]) for (const dx of [90, 150, 220, 300, 390, 490]) for (const dy of [-150, -80, -20, 50, 120]) {
      const x = s > 0 ? px + dx * S : px - dx * S - w, y = py + dy * S - h / 2, r = [x - 14, y - 14, x + w + 14, y + h + 14];
      if (r[0] < area.x0 || r[2] > area.x1 || r[1] < area.y0 || r[3] > area.y1 || taken.some((q) => hits(r, q)) || avoid.some((q) => hits(r, q))) continue;
      const c = busy(r) * 900 + dx + abs(dy) * 0.6; if (c < bc) { bc = c; best = [x - px, y - py, r]; } }
    if (!best) return null; spots.push(best[2]); return best;
  }
  function overlay(shot, k, t, marks) {
    const { ctx } = stage, S = W > H ? 1 : 1.12, placed = [];
    const wx = weatherOf(shot); if (wx && !indoor(shot)) drawRain(ctx, W, H, t + num(shot.clock, 0), wx.rain);
    ctx.save(); ctx.lineCap = "round"; ctx.lineJoin = "round";
    // đường đi (người, nước, khói, lực): mũi tên chạy dọc đường
    const path = shot.path; if (path && arr(path.pts).length > 1) {
      const col = { people: PALETTE.amber, water: "#6FC3D6", smoke: "#C9CDCB", force: "#FF6A4D", light: "#FFE08A" }[path.kind] || PALETTE.amber;
      const curve = new THREE.CatmullRomCurve3(path.pts.map((p) => V(...p)), false, "catmullrom", 0.2), pr = ease((k - num(path.t0, 0.15)) / 0.5), n = 70, q = [];
      for (let i = 0; i <= n * pr; i++) { const s = project(curve.getPointAt(min(1, i / n))); if (s.ok) q.push(s); }
      if (q.length > 1) { ctx.strokeStyle = "rgba(10,18,16,.55)"; ctx.lineWidth = 13 * S; stroke(ctx, q); ctx.strokeStyle = col; ctx.lineWidth = 6.5 * S; ctx.setLineDash([22 * S, 15 * S]); ctx.lineDashOffset = -t * 60; stroke(ctx, q); ctx.setLineDash([]);
        const e = q[q.length - 1], f = q[max(0, q.length - 4)], an = Math.atan2(e.y - f.y, e.x - f.x); ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(e.x + cos(an) * 20 * S, e.y + sin(an) * 20 * S); ctx.lineTo(e.x + cos(an + 2.5) * 19 * S, e.y + sin(an + 2.5) * 19 * S); ctx.lineTo(e.x + cos(an - 2.5) * 19 * S, e.y + sin(an - 2.5) * 19 * S); ctx.fill(); }
    }
    // kích thước: đường gióng hai đầu + số
    for (const m of arr(shot.measure).slice(0, 2)) {
      const al = fade(k, num(m.t, 0.45)), a = project(V(...m.a)), b = project(V(...m.b)); if (al <= 0 || !a.ok || !b.ok) continue;
      const an = Math.atan2(b.y - a.y, b.x - a.x), g = ease(al), mx = lerp(a.x, b.x, 0.5), my = lerp(a.y, b.y, 0.5), nx = -sin(an) * 15 * S, ny = cos(an) * 15 * S;
      const p = (u) => ({ x: lerp(mx, u ? b.x : a.x, g), y: lerp(my, u ? b.y : a.y, g) }), A = p(0), B = p(1);
      ctx.globalAlpha = al; for (const [c, w] of [["rgba(10,18,16,.6)", 9 * S], [PALETTE.amber, 4.5 * S]]) { ctx.strokeStyle = c; ctx.lineWidth = w; stroke(ctx, [A, B]); for (const e of [A, B]) stroke(ctx, [{ x: e.x + nx, y: e.y + ny }, { x: e.x - nx, y: e.y - ny }]); }
      if (m.text) tag(String(m.text), mx, my, al, placed, S, true);
    }
    // nhãn: tên ngắn + đường kéo
    for (const [li, l] of arr(shot.labels).slice(0, 3).entries()) {
      const al = fade(k, num(l.t, 0.3)), w = marks[li]; if (al <= 0 || !w) continue; const p = project(w); if (!p.ok || p.x < 0 || p.x > W || p.y < 0 || p.y > H) continue;
      tag(String(l.text || ""), p.x, p.y, al, placed, S, false, marks.spot[li]);
    }
    ctx.restore();
  }
  const fade = (k, t0) => clamp((k - t0) / 0.06, 0, 1);
  function stroke(ctx, q) { ctx.beginPath(); q.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y))); ctx.stroke(); }
  function tag(text, px, py, al, placed, S, onLine, spot) {
    const { ctx } = stage, size = 40 * S, padX = 20 * S, h = 62 * S; ctx.font = `700 ${size}px ${FONT}`; const w = ctx.measureText(text).width + padX * 2;
    const cand = onLine ? [[34, -h - 14], [-w - 34, -h - 14], [34, 22], [-w - 34, 22], [-w / 2, -h - 40], [-w / 2, 40]] : spot ? [spot, [spot[0], spot[1] - h - 24], [spot[0], spot[1] + h + 24]] : [];
    const right = px >= (area.x0 + area.x1) / 2;
    for (const dy of [-120, -40, 60, -210, 150]) for (const dx of [130, 210]) for (const s of right ? [1, -1] : [-1, 1]) cand.push(s > 0 ? [dx * S, dy * S - h / 2] : [-dx * S - w, dy * S - h / 2]);
    let box = null;
    for (const [dx, dy] of cand) { const x = clamp(px + dx, area.x0, area.x1 - w), y = clamp(py + dy, area.y0, area.y1 - h), r = [x - 10, y - 10, x + w + 10, y + h + 10];
      if (placed.some((q) => hits(r, q)) || avoid.some((q) => hits(r, q)) || (!onLine && px > r[0] && px < r[2] && py > r[1] && py < r[3])) continue; box = [x, y]; break; }
    if (!box) return; // không có chỗ sạch: bỏ nhãn còn hơn đè lên hình
    const [x, y] = box; placed.push([x - 10, y - 10, x + w + 10, y + h + 10]);
    ctx.save(); ctx.globalAlpha = al;
    if (!onLine) { const ex2 = clamp(px, x, x + w) === px ? px : px < x ? x : x + w, ey = clamp(px, x, x + w) === px ? (py < y ? y : y + h) : y + h / 2;
      const g = ease(al), qx = lerp(px, ex2, g), qy = lerp(py, ey, g); for (const [c, lw] of [["rgba(10,18,16,.6)", 7 * S], [PALETTE.cream, 3 * S]]) { ctx.strokeStyle = c; ctx.lineWidth = lw; stroke(ctx, [{ x: px, y: py }, { x: qx, y: qy }]); }
      ctx.fillStyle = PALETTE.amber; ctx.strokeStyle = "rgba(10,18,16,.7)"; ctx.lineWidth = 3 * S; ctx.beginPath(); ctx.arc(px, py, 8 * S, 0, TAU); ctx.fill(); ctx.stroke(); }
    ctx.fillStyle = onLine ? PALETTE.amber : "rgba(18,33,29,.92)"; ctx.beginPath(); ctx.roundRect(x, y, w, h, 8 * S); ctx.fill(); ctx.restore();
    stage.drawText(text, x + w / 2, y + h / 2 + size * 0.36, { size, weight: 700, family: FONT, color: onLine ? "#16241F" : PALETTE.cream, align: "center", alpha: al });
  }

  return { render, kit, THREE, warns, info: () => ({ tris: Math.round(kit.tris), size: core.getSize(V(0, 0, 0)).toArray().map((x) => +x.toFixed(2)), parts: [...kit.parts.values()].filter((p) => !p.body).map((p) => ({ id: p.id, name: p.name, min: p.bounds.min.toArray().map((x) => +x.toFixed(2)), max: p.bounds.max.toArray().map((x) => +x.toFixed(2)) })) }) };
}
