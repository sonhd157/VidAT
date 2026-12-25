/**
 * VidAT · cutaway-world.js — ngoại cảnh (biển, trời, mưa, sóng bắn, tia đèn), người có nét mặt và thẻ sơ đồ 2D
 * cho cutaway.js (không thuộc repo gốc explainer-video). Mọi chuyển động chỉ phụ thuộc thời gian t (dựng lại y hệt).
 */
import * as THREE from "/node_modules/three/build/three.module.js";
import { clamp, createRng } from "./motion.js";

const { PI, sin, cos, sqrt, max, min } = Math;
const TAU = PI * 2;
const C = (hex) => new THREE.Color(hex);

export const WEATHER = {
  // rough: độ cao sóng; top/low: trời; sea/crest: nước; sun/hemi: cường độ sáng; rain: số hạt
  overcast: { rough: 0.42, top: "#33505E", low: "#9DB0B6", sea: "#0E2B36", crest: "#2F6670", sun: 1.7, hemi: 1.05, rain: 0 },
  storm: { rough: 1.0, top: "#0F1B24", low: "#465A64", sea: "#06181F", crest: "#24505A", sun: 0.9, hemi: 0.7, rain: 520 },
};

/** Độ sáng chớp tại giây t của cảnh; at: các lần sét đánh (lab/cutaway.py strikes(), âm thanh dùng cùng danh sách). */
export function flashAt(t, at) {
  let f = 0;
  for (const s of at || []) { const d = t - s; if (d >= 0 && d < 0.6) f = Math.max(f, Math.exp(-d * 11) + (d > 0.17 ? 0.7 * Math.exp(-(d - 0.17) * 16) : 0)); }
  return min(1, f);
}

const NOISE_GLSL = `
float h2(vec2 p){ return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453); }
float n2(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f); return mix(mix(h2(i),h2(i+vec2(1,0)),f.x), mix(h2(i+vec2(0,1)),h2(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float s=0., a=.5; for(int i=0;i<5;i++){ s+=a*n2(p); p=p*2.03+17.3; a*=.5; } return s; }`;

// ---------------------------------------------------------------- trời mây
export function createSky(bg) {
  const u = { base: { value: C(bg) }, n: { value: 0 }, mode: { value: 0 }, top: { value: C("#000") }, low: { value: C("#000") }, t: { value: 0 }, flash: { value: 0 }, pInv: { value: new THREE.Matrix4() }, cw: { value: new THREE.Matrix4() } };
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ depthTest: false, depthWrite: false, uniforms: u,
    vertexShader: "varying vec2 vU; void main(){vU=uv; gl_Position=vec4(position.xy,1.,1.);}",
    fragmentShader: `varying vec2 vU; uniform vec3 base, top, low; uniform float n, mode, t, flash; uniform mat4 pInv, cw; ${NOISE_GLSL}
      void main(){
        if(mode<.5){ float g=1.-smoothstep(0.,.95,distance(vU,vec2(.5,.46))); gl_FragColor=vec4(base*mix(.55,2.1-1.1*n,g),1.); return; }
        vec4 v=pInv*vec4(vU*2.-1.,1.,1.); vec3 d=normalize(mat3(cw)*(v.xyz/v.w));
        float h=max(d.y,0.); vec2 q=d.xz/(h+.16);
        float cl=fbm(q*1.1+vec2(t*.025,t*.008)), cl2=fbm(q*2.7-vec2(t*.045,0.));
        vec3 col=mix(low,top,smoothstep(0.,.45,h));
        col*=mix(1.,.55+1.0*cl, smoothstep(.01,.14,h)); col+=low*.35*smoothstep(.55,.8,cl2)*smoothstep(.03,.2,h);
        gl_FragColor=vec4(col*(1.-.6*n)+vec3(.55,.62,.75)*flash*(.35+1.4*cl2*cl),1.);
      }` }));
  mesh.frustumCulled = false; mesh.renderOrder = -10;
  return { mesh, u };
}

// ---------------------------------------------------------------- biển nổi sóng
/** o: {y, r: bán kính chừa cho đảo đá/chân công trình, x, z} */
export function createSea(o = {}) {
  const shore = max(0, +o.r || 0), r0 = shore * 0.72, R = 5000, rings = 190, seg = 420, pos = [], idx = [];
  for (let i = 0; i <= rings; i++) {
    const k = i / rings, rr = r0 + (R - r0) * Math.pow(k, 3.2);
    for (let j = 0; j <= seg; j++) { const a = (j / seg) * TAU; pos.push(rr * sin(a), 0, rr * cos(a)); }
  }
  for (let i = 0; i < rings; i++) for (let j = 0; j < seg; j++) { const a = i * (seg + 1) + j, b = a + seg + 1; idx.push(a, b, a + 1, b, b + 1, a + 1); }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx);
  const u = { t: { value: 0 }, rough: { value: 0.4 }, deep: { value: C("#0E2B36") }, crest: { value: C("#2F6670") }, horizon: { value: C("#9DB0B6") }, sunDir: { value: new THREE.Vector3(0, 1, 0) }, night: { value: 0 }, flash: { value: 0 }, r0: { value: shore } };
  const mesh = new THREE.Mesh(g, new THREE.ShaderMaterial({ uniforms: u, side: THREE.DoubleSide,
    vertexShader: `uniform float t, rough, r0; varying vec3 wp, nr; varying float hh, rad;
      void wave(vec2 p, vec2 d, float L, float A, inout float y, inout vec2 gr){
        float k=6.2831/L, w=sqrt(9.81*k), ph=dot(d,p)*k-w*t, s=sin(ph);
        float e=exp(1.6*(s-1.));                       // đỉnh nhọn, đáy bằng
        y+=A*(2.*e-.55); gr+=d*(A*2.*e*1.6*cos(ph)*k);
      }
      void main(){
        vec3 p=position; vec2 q=p.xz; rad=length(q);
        float y=0.; vec2 gr=vec2(0.);
        float far=1.-smoothstep(160.,900.,rad), a=rough*far;
        vec2 b=q+vec2(sin(q.y*.071+q.x*.023)*7.+sin(q.y*.19)*2.2, sin(q.x*.063-q.y*.031)*7.+sin(q.x*.17)*2.2);   // bẻ cong đầu sóng
        wave(b, normalize(vec2(.92,.39)), 41., .68*a, y, gr);
        wave(b, normalize(vec2(.38,.92)), 27., .52*a, y, gr);
        wave(b, normalize(vec2(.97,-.26)), 17.3, .38*a, y, gr);
        wave(q, normalize(vec2(-.11,.99)), 11.2, .24*a, y, gr);
        wave(b, normalize(vec2(.71,-.7)), 7.1, .16*a, y, gr);
        wave(q, normalize(vec2(.55,.83)), 4.3, .09*a, y, gr);
        wave(q, normalize(vec2(-.62,.78)), 2.6, .05*a, y, gr);
        p.y+=y; hh=y/max(.05,rough); nr=normalize(vec3(-gr.x,1.,-gr.y));
        vec4 w=modelMatrix*vec4(p,1.); wp=w.xyz; gl_Position=projectionMatrix*viewMatrix*w;
      }`,
    fragmentShader: `uniform float t, rough, night, r0, flash; uniform vec3 deep, crest, horizon, sunDir; varying vec3 wp, nr; varying float hh, rad; ${NOISE_GLSL}
      void main(){
        vec2 q=wp.xz; float e=.35;
        vec2 f=q*.55+vec2(t*.9,t*.5); float n0=fbm(f);
        vec3 n=normalize(nr+vec3(n0-fbm(f+vec2(e,0.)),0.,n0-fbm(f+vec2(0.,e)))*(.9+rough)*exp(-rad/220.));
        vec3 v=normalize(cameraPosition-wp);
        float fr=pow(1.-clamp(dot(n,v),0.,1.),4.);
        vec3 col=mix(deep,crest,smoothstep(-.3,1.6,hh)*.85);
        col=mix(col,horizon,clamp(.06+.85*fr,0.,.9));
        col+=vec3(.9,.93,.95)*pow(max(dot(reflect(-sunDir,n),v),0.),90.)*.5;
        float fn=fbm(q*1.7+vec2(t*.6,-t*.35));
        float foam=smoothstep(1.25,2.2,hh+fn*1.1)*smoothstep(.2,.8,rough)*smoothstep(.3,.7,fbm(q*.21-t*.09))*(.35+.65*fbm(q*4.1));
        foam+=smoothstep(.45,.75,fbm(q*vec2(.09,.3)+t*.12))*smoothstep(.62,.8,fn)*.5*rough;
        if(r0>0.) foam+=(1.-smoothstep(r0,r0+1.+3.*rough,rad))*smoothstep(.25,.65,fbm(q*1.3+t*1.1));
        col=mix(col,vec3(.62,.7,.73),clamp(foam,0.,.95)*exp(-rad/600.));
        col=mix(col,horizon,smoothstep(60.,1400.,length(wp.xz-cameraPosition.xz)));
        gl_FragColor=vec4(col*(1.-.55*night)+vec3(.25,.3,.38)*flash*(.15+fr),1.);
      }` }));
  mesh.position.set(+o.x || 0, +o.y || 0, +o.z || 0); mesh.frustumCulled = false; mesh.renderOrder = 40;
  return { mesh, u, r: shore, y: +o.y || 0, x: +o.x || 0, z: +o.z || 0 };
}

// ---------------------------------------------------------------- sóng đập bắn cao
export function createSplash(n = 7000) {
  const r = createRng(77), seed = new Float32Array(n * 4);
  for (let i = 0; i < seed.length; i++) seed[i] = r();
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
  g.setAttribute("seed", new THREE.BufferAttribute(seed, 4));
  const u = { t: { value: 0 }, t0: { value: 0 }, base: { value: new THREE.Vector3() }, dir: { value: new THREE.Vector3(0, 0, 1) }, height: { value: 8 }, px: { value: 1000 } };
  const mesh = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: u, transparent: true, depthWrite: false,
    vertexShader: `attribute vec4 seed; uniform float t, t0, height, px; uniform vec3 base, dir; varying float al;
      void main(){
        float tt=mod(t-t0,4.6)-seed.x*.55;              // mỗi đợt sóng cách nhau 4,6 giây
        float vy=sqrt(2.*9.81*height)*(.35+.65*sqrt(seed.y));
        vec3 side=vec3(dir.z,0.,-dir.x);
        vec3 p=base + side*(seed.z-.5)*(1.2+tt*height*.32) + dir*(seed.w*.9+tt*(seed.w-.3)*height*.22);
        p.y+=vy*tt-4.905*tt*tt;
        al=(t<t0||tt<0.||p.y<base.y-.5)?0.:(1.-smoothstep(1.0,2.6,tt))*.22;
        vec4 mv=viewMatrix*vec4(p,1.); gl_Position=projectionMatrix*mv;
        gl_PointSize=al<=0.?0.:clamp(px*(.08+.5*seed.z*seed.z*min(tt,1.4))/-mv.z,1.,70.);
      }`,
    fragmentShader: "varying float al; void main(){ float d=length(gl_PointCoord-.5)*2.; if(d>1.) discard; gl_FragColor=vec4(.74,.82,.86,al*exp(-3.*d*d)); }" }));
  mesh.frustumCulled = false; mesh.renderOrder = 70; mesh.visible = false;
  return { mesh, u };
}

// ---------------------------------------------------------------- tia đèn quét
export function createBeam() {
  const group = new THREE.Group(), u = { col: { value: C("#FFE3A8") }, a: { value: 0.2 } };
  const mat = new THREE.ShaderMaterial({ uniforms: u, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: "varying float k, e; void main(){ k=uv.y; vec4 mv=modelViewMatrix*vec4(position,1.); e=abs(dot(normalize(normalMatrix*normal), normalize(-mv.xyz))); gl_Position=projectionMatrix*mv; }",
    fragmentShader: "uniform vec3 col; uniform float a; varying float k, e; void main(){ gl_FragColor=vec4(col*a*k*k*k*pow(e,3.),1.); }" });
  for (const s of [0, PI]) { // đỉnh nón ở tâm đèn, loe ra xa
    const m = new THREE.Mesh(new THREE.ConeGeometry(0.038, 1, 36, 1, true).translate(0, -0.5, 0).rotateZ(PI / 2), mat);
    m.rotation.y = s; m.renderOrder = 75; m.frustumCulled = false; group.add(m);
  }
  group.visible = false;
  return { group, u };
}

// ---------------------------------------------------------------- đèn lồng nhìn thấy được
export function createLantern(color) {
  const g = new THREE.Group();
  g.add(new THREE.Mesh(new THREE.SphereGeometry(0.055, 14, 10).scale(1, 1.5, 1), new THREE.MeshBasicMaterial({ color: C("#FFE2A6").multiplyScalar(5) })));
  const iron = new THREE.MeshStandardMaterial({ color: "#2A2620", roughness: 0.6, metalness: 0.5 });
  for (const y of [-0.11, 0.11]) g.add(new THREE.Mesh(new THREE.CylinderGeometry(y > 0 ? 0.05 : 0.09, y > 0 ? 0.11 : 0.07, 0.035, 14), iron).translateY(y));
  for (let i = 0; i < 4; i++) g.add(new THREE.Mesh(new THREE.CylinderGeometry(0.007, 0.007, 0.21, 6), iron).translateX(0.085 * cos(i * PI / 2 + PI / 4)).translateZ(0.085 * sin(i * PI / 2 + PI / 4)));
  g.add(new THREE.Mesh(new THREE.CylinderGeometry(0.006, 0.006, 0.45, 6), iron).translateY(0.35));
  g.add(new THREE.Mesh(new THREE.SphereGeometry(0.34, 16, 12), new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { c: { value: C(color) } },
    vertexShader: "varying float e; void main(){ vec4 mv=modelViewMatrix*vec4(position,1.); e=abs(dot(normalize(normalMatrix*normal), normalize(-mv.xyz))); gl_Position=projectionMatrix*mv; }",
    fragmentShader: "uniform vec3 c; varying float e; void main(){ gl_FragColor=vec4(c*.55*pow(e,4.),1.); }" })));
  return g;
}

// ---------------------------------------------------------------- mưa (vẽ lên lớp 2D)
export function drawRain(ctx, W, H, t, n) {
  if (!n) return;
  const r = createRng(9901);
  ctx.save(); ctx.lineCap = "round";
  for (let i = 0; i < n; i++) {
    const depth = r(), len = 16 + 34 * depth, sp = 900 + 900 * depth, x0 = r() * (W + 300), y0 = r() * (H + 200);
    const y = ((y0 + t * sp) % (H + 200)) - 100, x = ((x0 - t * sp * 0.22) % (W + 300) + W + 300) % (W + 300) - 150;
    ctx.strokeStyle = `rgba(200,218,228,${0.07 + 0.17 * depth})`; ctx.lineWidth = 0.8 + 1.4 * depth;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - len * 0.22, y + len); ctx.stroke();
  }
  ctx.restore();
}

// ---------------------------------------------------------------- người: mặt, quần áo, tư thế, cử động
const COATS = ["#2F4A78", "#7A4E2E", "#4D5F4A", "#6E2F2F", "#52524E", "#8A6A3A"];
const SKINS = ["#D9A583", "#C08A66", "#E3B596", "#AE7753"];
const HAIRS = ["#2B1D14", "#4A2F1B", "#14100E", "#6B4A26", "#8E8A84"];
export const POSES = ["stand", "sit", "walk", "point", "work", "talk"];
export const ACTIONS = ["idle", "talk", "eat", "stir"];
const UP = new THREE.Vector3(0, 1, 0);
const V = (x, y, z) => new THREE.Vector3(x, y, z);

/** Dựng người cao khoảng 1,75 m, mặt quay về +z khi ry = 0. make(hậu tố, chất liệu) tạo một Part; body là Part chính.
 *  Đầu, tay (trên, dưới), mí mắt, miệng là Part riêng để animatePerson() cử động. Trả bộ khung (rig). */
export function buildPerson(body, make, o, i) {
  const rng = createRng(31 + 97 * i), pick = (a) => a[Math.floor(rng() * a.length) % a.length];
  const pose = POSES.includes(o.pose) ? o.pose : "stand";
  const coat = o.coat || COATS[i % COATS.length], skin = o.skin || pick(SKINS), hair = o.hair || pick(HAIRS), trousers = o.trousers || "#33302C";
  const hat = ["cap", "brim", "none"].includes(o.hat) ? o.hat : pick(["cap", "none", "none"]);
  const beard = o.beard === true, woman = o.woman === true, old = hair === "#8E8A84";
  const mood = ["smile", "worried", "surprised", "neutral"].includes(o.mood) ? o.mood : pick(["neutral", "smile", "neutral"]);
  const action = ACTIONS.includes(o.action) ? o.action : pose === "work" ? "stir" : pose === "talk" ? "talk" : pose === "sit" ? (i % 2 ? "talk" : "eat") : "idle";
  const tall = 0.95 + 0.09 * rng(), girth = 0.93 + 0.17 * rng();
  const M = new THREE.Matrix4().makeRotationY((+o.ry || 0) * PI / 180).setPosition(+o.x || 0, +o.y || 0, +o.z || 0).multiply(new THREE.Matrix4().makeScale(tall, tall, tall));
  const put = (part, g, mat, tint) => { g.applyMatrix4(M); part.add(g, { mat, tint }, false); };

  /** Ống liền, cong mềm qua các điểm, bán kính thay đổi dần; wrinkle tạo nếp vải. */
  const tube = (part, pts, radii, mat, tint, seg = 20, ring = 16, wrinkle = 0) => {
    const curve = new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.35), fr = curve.computeFrenetFrames(seg, false);
    const rad = (u) => { const x = u * (radii.length - 1), k = min(radii.length - 2, Math.floor(x)); return radii[k] + (radii[k + 1] - radii[k]) * (x - k); };
    const pos = [], uv = [], idx = [];
    for (let s = 0; s <= seg; s++) { const u = s / seg, c = curve.getPointAt(u);
      for (let j = 0; j <= ring; j++) { const a = (j / ring) * TAU, n = fr.normals[s].clone().multiplyScalar(cos(a)).addScaledVector(fr.binormals[s], sin(a));
        const rr = rad(u) * (1 + wrinkle * sin(u * 31 + 3 * a) * max(0, sin(u * PI)) * (0.4 + 0.6 * sin(u * 9 + a) ** 2));
        pos.push(c.x + n.x * rr, c.y + n.y * rr, c.z + n.z * rr); uv.push(j / ring, u); } }
    for (let s = 0; s < seg; s++) for (let j = 0; j < ring; j++) { const q = s * (ring + 1) + j, w = q + ring + 1; idx.push(q, q + 1, w, w, q + 1, w + 1); }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx); g.computeVertexNormals();
    put(part, g, mat, tint);
    for (const [p, rr] of [[pts[0], radii[0]], [pts[pts.length - 1], radii[radii.length - 1]]]) put(part, new THREE.SphereGeometry(rr * 0.98, 12, 9).translate(p.x, p.y, p.z), mat, tint);
  };
  const ball = (part, r, s, p, mat, tint, ...arc) => put(part, new THREE.SphereGeometry(r, 20, 14, ...arc).scale(...s).translate(...p), mat, tint);
  /** Khối tiện tròn (thân áo...), ép dẹt theo z, có nếp vải nhẹ. */
  const lathe = (part, prof, sx, sz, mat, tint, from = 0, len = TAU, fold = 0) => {
    const g = new THREE.LatheGeometry(prof.map(([r, y]) => new THREE.Vector2(r, y)), 40, from, len), p = g.attributes.position;
    for (let k = 0; k < p.count; k++) { const x = p.getX(k), y = p.getY(k), z = p.getZ(k), a = Math.atan2(x, z), f = 1 + fold * sin(a * 9 + y * 14) * sin(y * 21 + a * 2); p.setXYZ(k, x * sx * f, y, z * sz * f); }
    g.computeVertexNormals(); put(part, g, mat, tint);
  };

  const sit = pose === "sit", hip = sit ? 0.52 : 0.9, sh = hip + 0.52, hy = sh + 0.215;
  const dark = "#" + C(coat).multiplyScalar(0.62).getHexString(), lip = "#" + C(skin).lerp(C("#8A2F2C"), woman ? 0.6 : 0.38).getHexString(), shade = "#" + C(skin).multiplyScalar(0.82).getHexString();
  // ---- chân + giày
  for (const s of [-1, 1]) {
    const h = V(s * 0.093 * girth, hip, 0);
    let knee, foot;
    if (sit) { knee = V(s * 0.125, hip + 0.015, 0.39); foot = V(s * 0.13, 0.09, 0.42); }
    else if (pose === "walk") { knee = V(s * 0.1, 0.49, s * 0.13 + 0.02); foot = V(s * 0.1, 0.09, s * 0.27); }
    else { knee = V(s * 0.1, 0.49, 0.015); foot = V(s * 0.11, 0.09, 0); }
    tube(body, [h, knee, foot], [0.086 * girth, 0.062, 0.05], "cloth", trousers, 24, 16, 0.07);
    ball(body, 0.06, [0.95, 0.8, 1.75], [foot.x, foot.y - 0.045, foot.z + 0.045], "cloth", "#1D1712");
    ball(body, 0.052, [1.05, 0.9, 1], [foot.x, foot.y + 0.005, foot.z], "cloth", "#241B14");                       // cổ giày
  }
  if (sit && o.seat !== false) put(body, new THREE.BoxGeometry(0.46, 0.06, 0.34).translate(0, hip - 0.11, 0), "timber");
  // ---- thân: vai xuôi, eo, vạt áo
  const prof = [[0.001, hip - 0.1], [0.13, hip - 0.085], [0.158, hip], [0.14, hip + 0.11], [0.157, sh - 0.24], [0.183, sh - 0.12], [0.187, sh - 0.055], [0.168, sh - 0.005], [0.126, sh + 0.035], [0.074, sh + 0.065], [0.048, sh + 0.09], [0.001, sh + 0.09]];
  lathe(body, prof, 1.12 * girth, 0.66 * girth, "cloth", coat, 0, TAU, 0.022);
  if (!woman) lathe(body, prof.slice(3, 9).map(([r, y]) => [r + 0.004, y]), 1.12 * girth, 0.66 * girth, "cloth", dark, -0.36, 0.72);   // áo gi-lê hở trước
  if (!sit) lathe(body, woman ? [[0.001, hip + 0.02], [0.152, hip + 0.02], [0.2, hip - 0.25], [0.29, hip - 0.74], [0.001, hip - 0.74]] : [[0.001, hip + 0.03], [0.16, hip + 0.03], [0.2, hip - 0.25], [0.001, hip - 0.24]], 1.08 * girth, 0.74 * girth, "cloth", coat, 0, TAU, woman ? 0.05 : 0.03);
  for (let b = 0; b < 4; b++) ball(body, 0.009, [1, 1, 0.6], [0.008, sh - 0.2 - 0.075 * b, 0.112 * girth + 0.004 - 0.004 * b], "cloth", "#C9A24B");
  lathe(body, [[0.146, hip + 0.035], [0.152, hip + 0.04], [0.152, hip + 0.085], [0.146, hip + 0.09]], 1.12 * girth, 0.68 * girth, "cloth", "#241A12");
  put(body, new THREE.BoxGeometry(0.045, 0.04, 0.012).translate(0, hip + 0.062, 0.106 * girth), "cloth", "#B48B3C");       // khóa thắt lưng
  put(body, new THREE.TorusGeometry(0.05, 0.0085, 10, 28).rotateX(PI / 2 + 0.2).scale(1.05, 1, 0.95).translate(0, sh + 0.088, 0.008), "cloth", pick(["#D9D2C0", "#C9C0AC", "#8E3B32"]));
  tube(body, [V(0, sh + 0.05, 0), V(0, sh + 0.15, 0.006)], [0.05, 0.046], "skin", skin, 4, 16);

  // ---- đầu
  const head = make("head", "skin"), lids = make("lids", "skin"), mouth = make("mouth", "cloth");
  head.noShadow = lids.noShadow = mouth.noShadow = true;   // bóng đổ tự thân làm lem mặt
  const R = 0.107;
  const face = (x, y) => { // điểm trên mặt trước của đầu (x, y tính từ tâm đầu)
    const low = clamp(-y / (R * 1.12), 0, 1), rx = R * 0.93 * (1 - 0.3 * low * low), rz = R * 0.98 * (1 - 0.1 * low), ry = R * 1.14;
    return rz * sqrt(max(0, 1 - (x / rx) ** 2 - (y / ry) ** 2)); };
  { // hộp sọ: hàm thon dần, cằm hơi nhô
    const g = new THREE.SphereGeometry(R, 36, 28), p = g.attributes.position;
    for (let k = 0; k < p.count; k++) { const x = p.getX(k), y = p.getY(k), z = p.getZ(k), low = clamp(-y / R, 0, 1);
      p.setXYZ(k, x * 0.93 * (1 - 0.3 * low * low), y * 1.14, z * 0.98 * (1 - 0.1 * low) + (z > 0 ? 0.012 * clamp((low - 0.55) / 0.45, 0, 1) : 0)); }
    g.computeVertexNormals(); g.translate(0, hy, 0); put(head, g, "skin", skin);
  }
  const P = (x, y, lift = 0) => V(x, hy + y, face(x, y) + lift);
  const iris = pick(["#3A2414", "#3D5566", "#1B120C", "#4A5A33"]), ey = 0.006, ex = 0.036;
  const open = mood === "surprised" ? 1.3 : 1;
  for (const s of [-1, 1]) {
    ball(head, 0.0135, [1.25, 0.72 * open, 0.55], [s * ex, hy + ey, face(ex, ey) - 0.004], "skin", "#EFEAE0");
    ball(head, 0.0072, [1, 1, 0.55], [s * ex, hy + ey, face(ex, ey) + 0.0035], "cloth", iris);
    ball(head, 0.0033, [1, 1, 0.6], [s * ex, hy + ey, face(ex, ey) + 0.0073], "cloth", "#0B0806");
    ball(head, 0.0018, [1, 1, 0.6], [s * ex + 0.003, hy + ey + 0.003, face(ex, ey) + 0.009], "skin", "#FFFFFF");                  // đốm sáng trong mắt
    tube(head, [P(s * 0.019, ey + 0.004, 0.002), P(s * ex, ey + 0.0115 * open, 0.006), P(s * 0.053, ey + 0.004, 0.001)], [0.002, 0.0032, 0.002], "cloth", shade, 8, 6);   // mí trên
    const inner = mood === "worried" ? 0.04 : mood === "surprised" ? 0.042 : 0.03, outer = mood === "worried" ? 0.027 : mood === "surprised" ? 0.042 : 0.031;
    tube(head, [P(s * 0.015, inner, 0.002), P(s * 0.036, max(inner, outer) + 0.006, 0.004), P(s * 0.058, outer, 0.001)], [0.0028, 0.0034, 0.0015], "cloth", hair, 10, 8);      // lông mày
    ball(lids, 0.0145, [1.3, 0.95, 0.6], [s * ex, hy + ey + 0.001, face(ex, ey) + 0.002], "skin", skin);                          // mí khép (chỉ hiện khi chớp)
    ball(head, 0.026, [0.42, 1, 0.72], [s * R * 0.93, hy - 0.006, -0.004], "skin", skin);
    ball(head, 0.012, [0.5, 1, 0.7], [s * R * 0.97, hy - 0.008, 0.002], "skin", shade);                                           // vành tai
  }
  tube(head, [P(0, 0.012, -0.004), P(0, -0.012, 0.009), P(0, -0.026, 0.019)], [0.0045, 0.0062, 0.0085], "skin", skin, 10, 10);     // sống mũi
  for (const s of [-1, 1]) ball(head, 0.0055, [1.1, 0.8, 0.9], [s * 0.008, hy - 0.029, face(0.008, -0.029) + 0.0075], "skin", skin);    // cánh mũi
  const my = -0.056, corner = mood === "smile" ? 0.008 : mood === "worried" ? -0.007 : -0.001;
  if (mood !== "surprised") {
    tube(head, [P(-0.025, my + corner, 0.001), P(-0.008, my + 0.003, 0.004), P(0.008, my + 0.003, 0.004), P(0.025, my + corner, 0.001)], [0.0018, 0.0038, 0.0038, 0.0018], "cloth", lip, 12, 8);
    tube(head, [P(-0.022, my + corner - 0.002, 0.001), P(0, my - 0.0075, 0.004), P(0.022, my + corner - 0.002, 0.001)], [0.0018, 0.0046, 0.0018], "cloth", lip, 10, 8);
  }
  ball(mouth, 0.012, [1.35, 0.9, 0.45], [0, hy + my - 0.002, face(0, my) + 0.003], "cloth", "#35110F");                              // miệng há
  if (old) for (const s of [-1, 1]) tube(head, [P(s * 0.02, -0.03, 0.001), P(s * 0.036, -0.055, 0.001)], [0.0016, 0.0012], "cloth", shade, 4, 6);   // nếp nhăn
  if (beard) {
    ball(head, R * 1.0, [0.82, 1.2, 1.0], [0, hy - 0.012, 0.006], "cloth", hair, 0.14 * PI, 0.72 * PI, 0.73 * PI, 0.27 * PI);
    for (const s of [-1, 1]) { tube(head, [P(s * 0.001, -0.043, 0.008), P(s * 0.022, -0.047, 0.006), P(s * 0.033, -0.062, 0.002)], [0.0052, 0.0048, 0.0018], "cloth", hair, 8, 8);
      tube(head, [V(s * 0.094, hy - 0.005, 0.02), P(s * 0.062, -0.07, 0.002), P(s * 0.028, -0.098, 0.002)], [0.009, 0.014, 0.012], "cloth", hair, 10, 8); }
  }
  // tóc: chỏm + gáy, có lọn
  const strands = (r, s, p, ...arc) => { const g = new THREE.SphereGeometry(r, 44, 26, ...arc), q = g.attributes.position;
    for (let k = 0; k < q.count; k++) { const x = q.getX(k), y = q.getY(k), z = q.getZ(k), f = 1 + 0.016 * sin(Math.atan2(x, z) * 22 + y * 90) * sin(y * 130 + x * 60); q.setXYZ(k, x * f, y * f, z * f); }
    g.computeVertexNormals(); put(head, g.scale(...s).translate(...p), "cloth", hair); };
  if (hat === "none") strands(R * 1.07, [0.95, 1.15, 1.02], [0, hy + 0.008, -0.008], 0, TAU, 0, 0.3 * PI);
  strands(R * 1.06, [0.95, 1.15, 1.02], [0, hy + 0.006, -0.01], 0.9 * PI, 1.2 * PI, 0.27 * PI, woman ? 0.55 * PI : 0.34 * PI);
  if (woman) ball(head, 0.055, [1, 0.9, 1], [0, hy + 0.035, -R - 0.02], "cloth", hair);
  if (hat === "cap") { ball(head, R * 1.12, [0.97, 1.04, 1.06], [0, hy + 0.028, -0.008], "cloth", "#20242B", 0, TAU, 0, 0.39 * PI);
    tube(head, [V(-0.07, hy + 0.082, 0.078), V(0, hy + 0.086, 0.132), V(0.07, hy + 0.082, 0.078)], [0.004, 0.008, 0.004], "cloth", "#15181D", 14, 8); }
  if (hat === "brim") { put(head, new THREE.CylinderGeometry(0.19, 0.19, 0.012, 32).translate(0, hy + 0.09, 0), "cloth", "#3A2E22"); lathe(head, [[0.001, hy + 0.09], [0.11, hy + 0.09], [0.096, hy + 0.17], [0.07, hy + 0.188], [0.001, hy + 0.19]], 1, 1, "cloth", "#3A2E22"); }

  // ---- tay: cánh tay trên, cẳng tay + bàn tay có ngón
  const arms = [];
  for (const s of [-1, 1]) {
    const side = s < 0 ? "l" : "r", a = V(s * 0.158 * girth, sh - 0.06, 0);
    let el = V(s * 0.25, sh - 0.3, 0.005), ha = V(s * 0.258, sh - 0.555, 0.055);
    if (sit) { el = V(s * 0.245, sh - 0.29, 0.08); ha = V(s * 0.13, hip + 0.1, 0.29); }
    if (pose === "walk") { el = V(s * 0.248, sh - 0.3, -s * 0.085); ha = V(s * 0.25, sh - 0.54, -s * 0.17); }
    if (pose === "work") { el = V(s * 0.255, sh - 0.27, 0.11); ha = V(s * 0.125, sh - 0.34, 0.36); }
    if (pose === "point" && s === 1) { el = V(0.29, sh - 0.11, 0.21); ha = V(0.31, sh + 0.01, 0.48); }
    if (pose === "talk" && s === 1) { el = V(0.275, sh - 0.28, 0.1); ha = V(0.215, sh - 0.17, 0.31); }
    const up = make("arm" + side, "cloth"), low = make("fore" + side, "cloth");
    tube(up, [a, a.clone().lerp(el, 0.5), el], [0.056 * girth, 0.052, 0.046], "cloth", coat, 16, 16, 0.06);
    tube(low, [el, el.clone().lerp(ha, 0.55), ha], [0.0455, 0.04, 0.031], "cloth", coat, 16, 16, 0.06);
    const d = ha.clone().sub(el).normalize(), across = V(-s, 0, 0).addScaledVector(d, -d.x * -s).normalize(), back = d.clone().cross(across).normalize();
    tube(low, [ha.clone().addScaledVector(d, -0.022), ha.clone().addScaledVector(d, -0.002)], [0.036, 0.035], "cloth", dark, 4, 14);       // gấu tay áo
    const at = (u, w, n = 0) => ha.clone().addScaledVector(d, u).addScaledVector(across, w).addScaledVector(back, n * s);
    tube(low, [ha.clone(), at(0.035, 0), at(0.058, 0)], [0.022, 0.028, 0.022], "skin", skin, 8, 12);                                        // lòng bàn tay
    for (let f = 0; f < 4; f++) { const w = (f - 1.5) * 0.0125, len = f === 0 || f === 3 ? 0.034 : 0.044;
      tube(low, [at(0.055, w), at(0.055 + len * 0.6, w * 1.08, -0.006), at(0.055 + len, w * 1.12, -0.017)], [0.0068, 0.0062, 0.005], "skin", skin, 8, 8); }
    tube(low, [at(0.018, 0.022), at(0.044, 0.04, -0.008), at(0.062, 0.04, -0.016)], [0.01, 0.0082, 0.006], "skin", skin, 8, 8);             // ngón cái
    arms.push({ s, up, low, a, el, ha });
  }
  return { M, tall, ry: (+o.ry || 0) * PI / 180, action, mood, head, lids, mouth, arms, sit, hy, sh, hip, my, mz: face(0, my),
    neck: V(0, sh + 0.11, 0), phase: rng() * TAU, speed: 0.5 + rng() * 0.45, blink: 3.1 + rng() * 2.4, sway: pose === "work" || pose === "walk" ? 0.1 : 0.24 };
}

const IDQ = new THREE.Quaternion();
/** Cử động tại giây clock: quay đầu, chớp mắt, nói, ăn, khuấy. Đặt vị trí/xoay cho các Part của người. */
export function animatePerson(rig, clock) {
  const { M, ry, phase } = rig, yaw = new THREE.Quaternion().setFromAxisAngle(UP, ry), t = clock + phase;
  const world = (v) => v.clone().applyMatrix4(M), turn = (q) => yaw.clone().multiply(q).multiply(yaw.clone().invert());
  const about = (pivot, q) => new THREE.Matrix4().makeTranslation(pivot.x, pivot.y, pivot.z).multiply(new THREE.Matrix4().makeRotationFromQuaternion(q)).multiply(new THREE.Matrix4().makeTranslation(-pivot.x, -pivot.y, -pivot.z));
  const set = (part, m) => m.decompose(part.group.position, part.group.quaternion, part.group.scale);
  const bell = (x, a, b) => clamp((x - a) / 0.5, 0, 1) * clamp((b - x) / 0.5, 0, 1), sm = (k) => k * k * (3 - 2 * k);
  // --- ăn: mỗi 4,2 giây đưa thìa lên miệng một lần
  const cyc = (t % 4.2), bite = rig.action === "eat" ? sm(bell(cyc, 0.6, 2.4)) : 0;
  const talking = rig.action === "talk" && sin(t * 0.85) > -0.25;
  // --- đầu
  const nod = talking ? sin(t * 3.1) * 0.045 : bite * 0.16, turnY = sin(clock * rig.speed + phase) * rig.sway * (1 - 0.7 * bite);
  const headM = about(world(rig.neck), turn(new THREE.Quaternion().setFromEuler(new THREE.Euler(nod, turnY, talking ? sin(t * 1.7) * 0.03 : 0, "YXZ"))));
  set(rig.head, headM); set(rig.lids, headM);
  rig.lids.group.visible = rig.head.group.visible && (t % rig.blink) < 0.14;
  // --- miệng
  const open = talking ? max(0, sin(t * 11.3) * 0.6 + sin(t * 6.7) * 0.4) : rig.action === "eat" ? max(0, sin(t * 8)) * clamp((cyc - 2.4) / 0.2, 0, 1) * clamp((3.8 - cyc) / 0.2, 0, 1) * 0.5 : rig.mood === "surprised" ? 0.9 : 0;
  const mc = world(V(0, rig.hy + rig.my, rig.mz));
  rig.mouth.group.visible = rig.head.group.visible && open > 0.12;
  set(rig.mouth, headM.clone().multiply(new THREE.Matrix4().makeTranslation(mc.x, mc.y, mc.z)).multiply(new THREE.Matrix4().makeScale(1, max(0.15, open), 1)).multiply(new THREE.Matrix4().makeTranslation(-mc.x, -mc.y, -mc.z)));
  // --- tay: đặt đích cho bàn tay rồi giải khớp khuỷu
  for (const arm of rig.arms) {
    const { s, a, el, ha } = arm, goal = ha.clone();
    if (rig.action === "eat" && s === 1) goal.lerp(V(0.035, rig.hy - 0.135, 0.17), bite);
    else if (rig.action === "talk" && s === 1) { const g = talking ? 1 : 0.25; goal.add(V(0.045 * sin(t * 2.3), 0.06 * sin(t * 3.4) + 0.05, 0.035 * sin(t * 1.9)).multiplyScalar(g)); }
    else if (rig.action === "stir") { const k = s === 1 ? 1 : 0.25; goal.add(V(0.055 * cos(t * 3.2) * k, 0.012 * sin(t * 6.4) * k, 0.055 * sin(t * 3.2) * k)); }
    else goal.y += 0.006 * sin(t * 1.6);
    const l1 = el.distanceTo(a), l2 = ha.distanceTo(el), to = goal.clone().sub(a), dist = clamp(to.length(), 0.08, l1 + l2 - 0.002), dir = to.normalize();
    const along = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist), off = sqrt(max(0, l1 * l1 - along * along));
    const pole = el.clone().sub(a); pole.addScaledVector(dir, -pole.dot(dir)).normalize();
    const elbow = a.clone().addScaledVector(dir, along).addScaledVector(pole, off), hand = a.clone().addScaledVector(dir, dist);
    const q1 = new THREE.Quaternion().setFromUnitVectors(el.clone().sub(a).normalize(), elbow.clone().sub(a).normalize());
    const carried = ha.clone().sub(el).applyQuaternion(q1).normalize(), q2 = new THREE.Quaternion().setFromUnitVectors(carried, hand.clone().sub(elbow).normalize());
    const up = about(world(a), turn(q1));
    set(arm.up, up);
    set(arm.low, about(world(elbow), turn(q2)).multiply(up));
  }
}

// ---------------------------------------------------------------- thẻ sơ đồ 2D
const SERIF = 'Georgia, "Times New Roman", serif';
const GOLD = "#F0B34A", CREAM = "#E9DEC3", INK = "#16241F", CLAY = "#C9764A";

export function drawCard(stage, card, k, W, H) {
  const ctx = stage.ctx, S = W > H ? 1 : 0.92, port = H > W, e = (a, b) => clamp((k - a) / (b - a), 0, 1), out = (x) => 1 - Math.pow(1 - x, 3);
  const text = (s, x, y, size, color = CREAM, align = "center", al = 1, weight = 400) => stage.drawText(String(s), x, y, { size: size * S, weight, family: SERIF, color, align, alpha: al });
  const wrap = (s, size, maxW) => { ctx.font = `400 ${size * S}px ${SERIF}`; const out_ = [""]; for (const w of String(s).split(/\s+/)) { const n = out_[out_.length - 1] ? out_[out_.length - 1] + " " + w : w; if (ctx.measureText(n).width > maxW && out_[out_.length - 1]) out_.push(w); else out_[out_.length - 1] = n; } return out_; };
  ctx.save();
  const g = ctx.createRadialGradient(W / 2, H * 0.45, 0, W / 2, H * 0.45, max(W, H) * 0.7);
  g.addColorStop(0, "#27443B"); g.addColorStop(1, "#14261F"); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
  const rng = createRng(5); for (let i = 0; i < 2600; i++) { ctx.fillStyle = `rgba(233,222,195,${0.025 * rng()})`; ctx.fillRect(rng() * W, rng() * H, 3, 3); }
  const top = port ? 330 : 140, mid = port ? H * 0.47 : H * 0.55;
  if (card.title) wrap(card.title, 58, W - 200).forEach((ln, i) => text(ln, W / 2, top + i * 66 * S, 58, GOLD, "center", e(0, 0.1), 700));
  const items = card.items || [], n = max(1, items.length);
  const slot = (i) => (port ? { x: W / 2, y: mid + (i - (n - 1) / 2) * min(360, 1000 / n), w: W - 240, h: min(360, 1000 / n) } : { x: W / 2 + (i - (n - 1) / 2) * min(560, 1600 / n), y: mid, w: min(560, 1600 / n), h: 560 });
  if (card.kind === "quote") {
    const lines = wrap(card.text, 62, W - (port ? 200 : 520)), y0 = mid - (lines.length - 1) * 42 * S;
    text("“", W / 2, y0 - 90 * S, 150, GOLD, "center", e(0, 0.15));
    lines.forEach((ln, i) => text(ln, W / 2, y0 + i * 84 * S, 62, CREAM, "center", e(0.06 + i * 0.08, 0.18 + i * 0.08)));
    if (card.by) text(card.by, W / 2, y0 + lines.length * 84 * S + 40, 38, GOLD, "center", e(0.4, 0.55));
  } else if (card.kind === "bars") {
    const hi = max(...items.map((q) => +q.value || 0), 1e-9);
    items.forEach((q, i) => {
      const s = slot(i), p = out(e(0.1 + i * 0.12, 0.45 + i * 0.12)), v = (+q.value || 0) / hi;
      if (port) { const bw = (W - 300) * v * p; ctx.fillStyle = i ? CREAM : GOLD; ctx.fillRect(150, s.y - 30, max(4, bw), 70); text(q.text || q.value, 150, s.y - 50, 52, GOLD, "left", p, 700); text(q.label, 150, s.y + 100, 36, CREAM, "left", p); }
      else { const base = H * 0.8, bh = 520 * v * p; ctx.fillStyle = i ? CREAM : GOLD; ctx.fillRect(s.x - 90, base - bh, 180, max(4, bh)); text(q.text || q.value, s.x, base - bh - 26, 52, GOLD, "center", p, 700); text(q.label, s.x, base + 58, 36, CREAM, "center", p); }
    });
  } else if (card.kind === "rings") { // mặt cắt ngang thân tháp: tường dày mỏng theo tầng
    const hi = max(...items.map((q) => +q.outer || 0), 1e-9), R = port ? 140 : 180;
    items.forEach((q, i) => {
      const s = slot(i), p = out(e(0.08 + i * 0.14, 0.4 + i * 0.14)), ro = R * (+q.outer || 0) / hi, ri = ro * clamp((+q.inner || 0) / (+q.outer || 1), 0, 0.95), cy = port ? s.y - 30 : s.y - 20;
      ctx.globalAlpha = p; ctx.fillStyle = CLAY; ctx.beginPath(); ctx.arc(s.x, cy, ro * p, 0, TAU); ctx.arc(s.x, cy, ri * p, 0, TAU, true); ctx.fill("evenodd");
      ctx.strokeStyle = INK; ctx.lineWidth = 2; for (let a = 0; a < 16; a++) { const an = (a / 16) * TAU; ctx.beginPath(); ctx.moveTo(s.x + cos(an) * ri * p, cy + sin(an) * ri * p); ctx.lineTo(s.x + cos(an) * ro * p, cy + sin(an) * ro * p); ctx.stroke(); }
      ctx.beginPath(); ctx.arc(s.x, cy, (ri + ro) / 2 * p, 0, TAU); ctx.stroke(); ctx.globalAlpha = 1;
      text(q.label, s.x, cy + R + 56, 44, CREAM, "center", p); if (q.text) text(q.text, s.x, cy + R + 104, 32, GOLD, "center", p);
    });
  } else if (card.kind === "people") {
    const total = items.reduce((a, q) => a + (q.count || 0), 0) || 1, gap = min(110, (W - (port ? 140 : 320)) / (total + items.length)), tints = ["#3D64A0", "#A8713F", "#6C8660", "#8E4A4A"];
    let x = W / 2 - (total * gap + (items.length - 1) * gap) / 2, j = 0;
    items.forEach((q, gi) => {
      const x0 = x;
      for (let m = 0; m < (q.count || 0); m++, x += gap, j++) {
        const p = out(e(0.08 + j * 0.035, 0.2 + j * 0.035)), cx = x + gap / 2, s = min(1, gap / 100), y = mid + 110 + (1 - p) * 30;
        ctx.globalAlpha = p; ctx.fillStyle = "#3A342E"; ctx.fillRect(cx - 22 * s, y - 90 * s, 18 * s, 90 * s); ctx.fillRect(cx + 4 * s, y - 90 * s, 18 * s, 90 * s);
        ctx.fillStyle = tints[gi % 4]; ctx.beginPath(); ctx.roundRect(cx - 34 * s, y - 196 * s, 68 * s, 116 * s, 20 * s); ctx.fill();
        ctx.fillStyle = "#E2B391"; ctx.beginPath(); ctx.arc(cx, y - 226 * s, 27 * s, 0, TAU); ctx.fill();
        ctx.fillStyle = "#3A2414"; ctx.beginPath(); ctx.arc(cx, y - 234 * s, 27 * s, PI, TAU); ctx.fill();
        ctx.fillStyle = INK; for (const d of [-9, 9]) { ctx.beginPath(); ctx.arc(cx + d * s, y - 224 * s, 3.2 * s, 0, TAU); ctx.fill(); }
        ctx.globalAlpha = 1;
      }
      ctx.fillStyle = CREAM; ctx.globalAlpha = e(0.3, 0.45); ctx.fillRect(x0, mid + 128, x - x0, 2); ctx.globalAlpha = 1;
      text(q.label, (x0 + x) / 2, mid + 186, 40, GOLD, "center", e(0.3 + gi * 0.1, 0.45 + gi * 0.1));
      x += gap;
    });
  } else if (card.kind === "list") {
    const rh = min(100, 620 / n), pw = min(1200, W - 160), x0 = (W - pw) / 2, y0 = mid - (n * rh) / 2;
    ctx.fillStyle = CREAM; ctx.globalAlpha = e(0, 0.12); ctx.beginPath(); ctx.roundRect(x0, y0 - 30, pw, n * rh + 60, 12); ctx.fill(); ctx.globalAlpha = 1;
    items.forEach((q, i) => {
      const y = y0 + i * rh, p = e(0.12 + i * 0.09, 0.24 + i * 0.09);
      if (q.hot) { ctx.fillStyle = "rgba(240,179,74,.75)"; ctx.fillRect(x0 + 20, y + 6, (pw - 40) * out(e(0.45, 0.7)), rh - 12); }
      ctx.fillStyle = "rgba(22,36,31,.25)"; if (i) ctx.fillRect(x0 + 40, y, pw - 80, 1.5);
      text(q.label, x0 + 60, y + rh * 0.66, 40, INK, "left", p); if (q.text) text(q.text, x0 + pw - 60, y + rh * 0.66, 40, INK, "right", p, 700);
    });
  }
  ctx.restore();
}
