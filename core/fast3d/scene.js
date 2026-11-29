// Rendu 3D rapide ClipRoll (three.js dans Chrome sans fenêtre).
// Lit /job/<id>/job.json (décor décrit en JSON par core/scene_designer.py + plans calés sur la voix) et
// construit la scène avec les modèles GLB de assets/blender_kit. AUCUN code écrit par l'IA n'est exécuté :
// la description n'est que des données (même contrat que core/blender_kit/scene_kit_bpy.py, style « roblox »).
// Chaque image est calculée à partir du temps t seul (aucun état accumulé) : on peut rendre n'importe quelle image.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';

window.__errors = [];
window.addEventListener('error', (e) => window.__errors.push(String(e.message || e)));
window.addEventListener('unhandledrejection', (e) => window.__errors.push(String((e.reason && e.reason.message) || e.reason)));

const q = new URLSearchParams(location.search);
const JOB = await (await fetch(`/job/${q.get('job')}/job.json`)).json();
const WW = JOB.w || 720, HH = JOB.h || 1280, FPS = JOB.fps || 24;
const SPEC = JOB.spec || {};
const SHOTS = JOB.shots || [];
const WORDS = JOB.words || [];
const WARN = [];
// styles : roblox (GLB 3D) · paper2d = Stickman (persos 2D, décor cerné d'encre, caméra continue)
// explainer2d = Explainer 2D (aplats pastel vus de face) · flat_vector = Fête en folie (aplats ultra saturés)
const STYLE = ['roblox', 'paper2d', 'explainer2d', 'flat_vector'].includes(JOB.style) ? JOB.style : 'roblox';
const FLAT = STYLE === 'explainer2d' || STYLE === 'flat_vector';
const TWO_D = STYLE !== 'roblox';
const INKED = STYLE === 'paper2d';

let _seed = JOB.seed || 7;
const rnd = () => { _seed = (_seed * 16807) % 2147483647; return (_seed - 1) / 2147483646; };
const pick = (a) => a[Math.floor(rnd() * a.length) % a.length];
const B = (x, y, z = 0) => new THREE.Vector3(x, z, -y);   // repère Blender (z en haut) -> three.js (y en haut)
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => t * t * (3 - 2 * t);
const hex = (v, d) => (typeof v === 'string' && /^#[0-9a-fA-F]{6}$/.test(v) ? v : d);

// ---------------------------------------------------------------- moteur
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.setSize(WW, HH);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NeutralToneMapping;
renderer.shadowMap.enabled = !FLAT;
renderer.shadowMap.type = THREE.PCFShadowMap;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const BASE_FOV = 62;   // objectif 30 mm de la caméra Blender, image verticale
const cam = new THREE.PerspectiveCamera(BASE_FOV, WW / HH, 0.1, 600);
scene.add(cam);

const TOD = ['day', 'sunset', 'night'].includes(SPEC.time_of_day) ? SPEC.time_of_day : 'day';
const PAL = SPEC.palette || {};
const NIGHT = TOD === 'night';
const SKY = hex(PAL.sky, NIGHT ? '#0f1a33' : (TOD === 'sunset' ? '#f2905a' : '#4da3ff'));
const GROUND = hex(PAL.ground, '#5dbb63');
const ACCENT = hex(PAL.accent, '#ffd23f');

const hemi = new THREE.HemisphereLight('#ffffff', GROUND, 1.0);
scene.add(hemi);
const sun = new THREE.DirectionalLight('#fff3e0', 2.4);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.bias = -0.0004;
sun.shadow.normalBias = 0.03;
Object.assign(sun.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 1, far: 220 });
scene.add(sun, sun.target);
const SUN_DIR = B(0.45, -0.55, 0.75).normalize();
const AMB = {
  day: { hemi: ['#ffffff', 1.05], sun: ['#fff3e0', 2.5], exp: 1.0 },
  sunset: { hemi: ['#ffe0c8', 0.85], sun: ['#ffb070', 2.3], exp: 1.03 },
  night: { hemi: ['#7d92cc', 0.95], sun: ['#b4c6ff', 0.8], exp: 1.15 },
  indoor: { hemi: ['#fff1e0', 0.8], sun: ['#fff3e0', 0.6], exp: 1.0 },   // lumières allumées dedans, même la nuit
};
function ambiance(tod) {
  const a = AMB[tod] || AMB.day;
  hemi.color.set(a.hemi[0]); hemi.intensity = a.hemi[1];
  sun.color.set(a.sun[0]); sun.intensity = a.sun[1];
  renderer.toneMappingExposure = a.exp;
}

function makeSky(top) {
  const c = new THREE.Color(top);
  const hor = c.clone().lerp(new THREE.Color(NIGHT ? '#2a3a66' : '#ffffff'), NIGHT ? 0.35 : 0.6);
  const m = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: { top: { value: c }, hor: { value: hor } },
    vertexShader: 'varying vec3 vP; void main(){ vP = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
    fragmentShader: 'uniform vec3 top, hor; varying vec3 vP; void main(){ float k = clamp(vP.y * 1.6 + 0.05, 0.0, 1.0); gl_FragColor = vec4(mix(hor, top, k), 1.0); }',
  });
  const s = new THREE.Mesh(new THREE.SphereGeometry(400, 32, 16), m);
  s.renderOrder = -10;
  return { mesh: s, hor };
}
const SKYM = makeSky(SKY_SAFE());
scene.add(SKYM.mesh);
function SKY_SAFE() {
  // ciel trop sombre (noir pur demandé par l'IA) : bleu nuit lisible
  const c = new THREE.Color(SKY), hsl = {}; c.getHSL(hsl);
  if (hsl.l < 0.12) c.setHSL(hsl.s < 0.1 ? 0.62 : hsl.h, Math.max(0.45, hsl.s), 0.14);
  return '#' + c.getHexString();
}
if (NIGHT || new THREE.Color(SKY_SAFE()).getHSL({}).l < 0.25) {
  const n = 500, pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { const a = rnd() * Math.PI * 2, e = 0.12 + rnd() * 1.3, r = 380; pos[i * 3] = Math.cos(a) * Math.cos(e) * r; pos[i * 3 + 1] = Math.sin(e) * r; pos[i * 3 + 2] = Math.sin(a) * Math.cos(e) * r; }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const stars = new THREE.Points(g, new THREE.PointsMaterial({ color: '#fff8e0', size: 2.2, sizeAttenuation: false, fog: false }));
  stars.frustumCulled = false; scene.add(stars); SKYM.stars = stars;
}
scene.fog = new THREE.Fog(SKYM.hor, 45, 260);
ambiance(TOD);

// ---------------------------------------------------------------- matières et formes simples (style blocs)
const _mats = new Map();
function mat(color, opts = {}) {
  const key = color + JSON.stringify(opts);
  if (!_mats.has(key)) _mats.set(key, styledMat(color, opts));
  return _mats.get(key);
}
// aplats (Explainer, Fête en folie) : couleur pure sans lumière ; Stickman : ombrage en 3 tons façon dessin animé
const TOON_GRAD = (() => { const d = new Uint8Array([90, 170, 255]); const t = new THREE.DataTexture(d, 3, 1, THREE.RedFormat); t.minFilter = t.magFilter = THREE.NearestFilter; t.needsUpdate = true; return t; })();
function styledMat(color, opts = {}, map = null) {
  if (FLAT) {
    const c = new THREE.Color(opts.emissive && opts.emissiveIntensity > 1 ? opts.emissive : color);
    return new THREE.MeshBasicMaterial({ color: c, map, transparent: !!(map && opts.transparent), alphaTest: map ? 0.35 : 0 });
  }
  if (INKED) return new THREE.MeshToonMaterial({ color, map, gradientMap: TOON_GRAD, emissive: opts.emissive || '#000000', emissiveIntensity: opts.emissiveIntensity || 0, alphaTest: map ? 0.35 : 0 });
  return new THREE.MeshStandardMaterial({ color, map, roughness: 0.62, metalness: 0.0, ...opts });
}
// Stickman : contour encre épais autour du décor (coque gonflée le long des normales, faces arrière)
const INK_HULL = new THREE.ShaderMaterial({
  side: THREE.BackSide, uniforms: { col: { value: new THREE.Color('#1e1a33') }, th: { value: 0.026 } },
  // contour d'épaisseur constante à l'écran : la coque est poussée dans l'espace de l'image, pas du monde
  vertexShader: 'uniform float th; void main(){ vec4 p = projectionMatrix * modelViewMatrix * vec4(position, 1.0); vec3 n = normalize(normalMatrix * normal); vec2 d = (projectionMatrix * vec4(n, 0.0)).xy; if (length(d) > 1e-5) p.xy += normalize(d) * th * p.w * vec2(1.0, ' + (WW / HH).toFixed(4) + '); gl_Position = p; }',
  fragmentShader: 'uniform vec3 col; void main(){ gl_FragColor = vec4(col, 1.0); }',
});
// normales lissées (sommets fusionnés) : sans ça, la coque d'un cube s'ouvre aux arêtes et le trait se détache de l'objet
const HULL_GEO = new WeakMap();
function hullGeometry(geo) {
  if (HULL_GEO.has(geo)) return HULL_GEO.get(geo);
  let h = geo;
  try {
    h = new THREE.BufferGeometry();
    h.setAttribute('position', geo.attributes.position);
    if (geo.index) h.setIndex(geo.index);
    h = mergeVertices(h, 1e-3);
    h.computeVertexNormals();
  } catch (e) { h = geo; }
  HULL_GEO.set(geo, h);
  return h;
}
function inkOutline(root) {
  if (!INKED) return root;
  const meshes = [];
  root.traverse((m) => { if (m.isMesh && !m.userData.noInk && m.geometry && m.geometry.attributes.normal) meshes.push(m); });
  for (const m of meshes) { const h = new THREE.Mesh(hullGeometry(m.geometry), INK_HULL); h.userData.noInk = true; h.castShadow = false; m.add(h); }
  return root;
}
function shadowed(o) { o.traverse((m) => { if (m.isMesh) { m.castShadow = true; m.receiveShadow = true; } }); return o; }
function box(w, h, d, color, x = 0, y = 0, z = 0, opts) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color, opts));
  m.position.set(x, y + h / 2, z);
  return shadowed(m);
}
function cyl(r, h, color, x = 0, y = 0, z = 0, seg = 16, r2 = null) {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(r2 == null ? r : r2, r, h, seg), mat(color));
  m.position.set(x, y + h / 2, z);
  return shadowed(m);
}
function cone(r, h, color, x = 0, y = 0, z = 0, seg = 7) {
  const m = new THREE.Mesh(new THREE.ConeGeometry(r, h, seg), mat(color));
  m.position.set(x, y + h / 2, z);
  return shadowed(m);
}
function sphere(r, color, x = 0, y = 0, z = 0, opts) {
  const m = new THREE.Mesh(new THREE.SphereGeometry(r, 20, 14), mat(color, opts));
  m.position.set(x, y, z);
  return shadowed(m);
}
// couleur adoucie : saturation plafonnée, luminosité minimale (murs et sols d'intérieur)
function soften(col, maxS, minL) {
  const c = new THREE.Color(col), h = {}; c.getHSL(h);
  c.setHSL(h.h, Math.min(h.s, maxS), Math.max(h.l, minL));
  return '#' + c.getHexString();
}
function group(...kids) { const g = new THREE.Group(); kids.forEach((k) => k && g.add(k)); return g; }

function textCanvas(text, color, opts = {}) {
  const fs = opts.size || 150;
  const c = document.createElement('canvas');
  const ctx = c.getContext('2d');
  const font = `${opts.weight || 900} ${fs}px ${opts.font || 'Montserrat, Arial Black, sans-serif'}`;
  ctx.font = font;
  const tw = Math.ceil(ctx.measureText(text).width);
  c.width = Math.max(64, tw + fs * 0.8); c.height = Math.ceil(fs * 1.5);
  ctx.font = font; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  if (opts.bg) { ctx.fillStyle = opts.bg; ctx.fillRect(0, 0, c.width, c.height); }
  if (opts.stroke !== false) {
    ctx.lineJoin = 'round'; ctx.lineWidth = fs * 0.16; ctx.strokeStyle = opts.strokeColor || '#111111';
    ctx.strokeText(text, c.width / 2, c.height / 2);
  }
  ctx.fillStyle = color; ctx.fillText(text, c.width / 2, c.height / 2);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return { tex: t, aspect: c.width / c.height };
}
function signBoard(text, color, lift = 0) {
  const txt = (text || 'INFO').toUpperCase().slice(0, 24);
  const { tex, aspect } = textCanvas(txt, '#ffffff', { bg: color || '#c0392b', stroke: false, size: 110 });
  const w = clamp(0.4 * aspect, 1.2, 2.6), h = w / aspect;
  // texte éclairé (MeshBasic) : lisible même la nuit ; lift = enseigne haute, au-dessus des têtes
  const face = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: tex, fog: false }));
  face.position.set(0, 1.4 + lift + h / 2, 0.08);
  return group(box(w + 0.15, h + 0.15, 0.12, '#3b2a20', 0, 1.4 + lift, 0), face, box(0.14, 1.45 + lift, 0.14, '#5a4030', 0, 0, 0));
}

// ---------------------------------------------------------------- objets : GLB d'abord, sinon formes en blocs
const GLB_PROPS = {
  house: [['batiments/maison_bleue.glb', 'batiments/maison_rose.glb', 'batiments/maison_menthe.glb', 'batiments/maison_jaune_tuiles.glb', 'batiments/maison_creme_ardoise.glb'], 6.5],
  townhall: [['batiments/mairie.glb'], 7.5],
  tree: [['decor/arbre.glb'], 4.6],
  lamp: [['decor/lampadaire.glb'], 3.8],
  car: [['accessoires/voiture_doree.glb'], 1.7],
  fountain: [['decor/fontaine.glb'], 1.6],
  castle: [['decor/chateau.glb'], 9.0],
  mountain: [['decor/montagne.glb'], 16.0],
  market: [['decor/etal_marche.glb'], 3.2],
  gate: [['decor/portail_marche.glb'], 4.2],
  stock_screen: [['accessoires/ecran_bourse.glb'], 2.6],
  price_sign: [['accessoires/panneau_prix.glb'], 2.2],
  subscribe: [['accessoires/bouton_abonne_toi.glb'], 1.2],
  coins: [['accessoires/piece_or.glb'], 0.9],
};
const CHAR_MODELS = {
  marcel_vieux: 'personnages/marcel_vieux.glb', marcel_riche: 'personnages/marcel_riche.glb',
  ours: 'personnages/ours.glb', docteur_shark: 'personnages/docteur_shark.glb',
};
for (let i = 1; i <= 10; i++) CHAR_MODELS['villageois_' + String(i).padStart(2, '0')] = `personnages/villageois_${String(i).padStart(2, '0')}.glb`;

const loader = new GLTFLoader();
const LIB = new Map();   // chemin -> { scene, height, minY } | null
async function loadGlb(rel) {
  if (LIB.has(rel)) return LIB.get(rel);
  let v = null;
  try {
    const g = await loader.loadAsync('/kit/' + rel);
    const root = g.scene;
    root.updateMatrixWorld(true);
    const bb = new THREE.Box3().setFromObject(root);
    root.traverse((m) => {
      if (m.isMesh) {
        m.castShadow = true; m.receiveShadow = true;
        for (const mm of [].concat(m.material)) if (mm && mm.map) { mm.alphaTest = Math.max(mm.alphaTest || 0, 0.35); mm.transparent = false; }
        if (TWO_D) {
          const conv = (mm) => (mm && mm.color ? styledMat(mm.color, {}, mm.map || null) : mm);
          m.material = Array.isArray(m.material) ? m.material.map(conv) : conv(m.material);
        }
      }
    });
    v = { scene: root, height: Math.max(0.01, bb.max.y - bb.min.y), minY: bb.min.y };
  } catch (e) {
    WARN.push('modèle absent : ' + rel);
  }
  LIB.set(rel, v);
  return v;
}
function glbInstance(rel, height) {
  const t = LIB.get(rel);
  if (!t) return null;
  const o = t.scene.clone(true);
  const s = height / t.height;
  o.scale.setScalar(s);
  o.position.y = -t.minY * s;
  return group(o);
}

const BIG = new Set(['house', 'townhall', 'castle', 'mountain', 'tower', 'market', 'gate', 'stage', 'bus']);
const SIGNS = new Set(['sign', 'price_sign', 'stock_screen', 'subscribe']);
const SMALL = new Set(['coins', 'mug', 'plate', 'pancakes', 'star', 'moon', 'box', 'subscribe', 'snowman', 'monitor', 'tv', 'frame', 'mirror']);

function procProp(kind, color, text) {
  const c = color;
  switch (kind) {
    case 'house': case 'townhall': case 'castle': case 'market': case 'gate': {
      const wall = c || pick(['#f4d58d', '#9ad1ff', '#ffb3c1', '#b8f2c9', '#f1e3cf']);
      const h = 3 + rnd() * 1.6;
      return group(box(5, h, 4.5, wall), cone(3.9, 2.2, pick(['#a63d40', '#3d5a80', '#6d597a']), 0, h, 0, 4),
        box(1.0, 1.9, 0.1, '#6b4226', 0, 0, 2.27), box(0.9, 0.9, 0.1, NIGHT ? '#ffd27a' : '#bfe3ff', -1.5, 1.6, 2.27, NIGHT ? { emissive: '#ffb84a', emissiveIntensity: 1.2 } : undefined),
        box(0.9, 0.9, 0.1, NIGHT ? '#ffd27a' : '#bfe3ff', 1.5, 1.6, 2.27, NIGHT ? { emissive: '#ffb84a', emissiveIntensity: 1.2 } : undefined));
    }
    case 'tower': {
      const h = 9 + rnd() * 14, g = group(box(4, h, 4, c || pick(['#7f8fa6', '#a4b0be', '#57606f', '#dfe4ea'])));
      for (let y = 1.2; y < h - 1; y += 1.6) for (const x of [-1.1, 0, 1.1]) {
        const lit = NIGHT && rnd() < 0.55;
        g.add(box(0.7, 0.8, 0.05, lit ? '#ffd27a' : '#2f3542', x, y, 2.01, lit ? { emissive: '#ffb84a', emissiveIntensity: 1.1 } : undefined));
      }
      return g;
    }
    case 'tree': return group(box(0.35, 1.5, 0.35, '#6b4226'), cone(1.3, 2.8, c || '#2e8b57', 0, 1.3, 0));
    case 'pine': return group(box(0.3, 1.0, 0.3, '#5a3a22'), cone(1.4, 1.8, c || '#1e6b45', 0, 0.9), cone(1.1, 1.6, c || '#237a4f', 0, 1.9), cone(0.75, 1.4, c || '#2a8a58', 0, 2.8));
    case 'lamp': return group(cyl(0.08, 3.4, '#2f3542'), box(0.45, 0.45, 0.45, '#fff3c4', 0, 3.4, 0, { emissive: '#ffd27a', emissiveIntensity: NIGHT ? 2.5 : 0.3 }));
    case 'lamp_floor': return group(cyl(0.05, 1.6, '#2f3542'), cyl(0.32, 0.4, '#fff3c4', 0, 1.6, 0, 12, 0.18));
    case 'car': return group(box(3.6, 0.9, 1.7, c || '#e84118', 0, 0.35), box(2.0, 0.7, 1.5, c || '#e84118', -0.2, 1.25), box(1.9, 0.5, 1.55, '#9fd3ff', -0.2, 1.3),
      ...[[-1.2, 0.86], [1.2, 0.86], [-1.2, -0.86], [1.2, -0.86]].map(([x, z]) => { const w = cyl(0.38, 0.3, '#1e1e1e', x, 0.0, z); w.rotation.x = Math.PI / 2; w.position.y = 0.38; return w; }));
    case 'bus': return group(box(8, 2.6, 2.4, c || '#fbc531', 0, 0.4), box(7.6, 0.9, 2.45, '#9fd3ff', 0, 1.6));
    case 'fountain': return group(cyl(1.6, 0.6, '#d9d2c5', 0, 0, 0, 24), cyl(1.4, 0.15, '#4aa3df', 0, 0.55, 0, 24), cyl(0.25, 1.4, '#d9d2c5', 0, 0, 0, 12));
    case 'mountain': return group(cone(14, 22, c || '#6d8a7a', 0, 0, 0, 6), cone(4.5, 6, '#ffffff', 0, 16, 0, 6));
    case 'table': return group(box(2.2, 0.12, 1.2, c || '#a0703c', 0, 0.85), ...[[-1, -0.5], [1, -0.5], [-1, 0.5], [1, 0.5]].map(([x, z]) => box(0.12, 0.85, 0.12, '#7a5230', x, 0, z)));
    case 'desk': return group(box(2.0, 0.12, 1.0, c || '#c8a27a', 0, 0.8), box(0.1, 0.8, 0.9, '#8d6e4f', -0.9), box(0.1, 0.8, 0.9, '#8d6e4f', 0.9));
    case 'bed': return group(box(2.0, 0.5, 3.0, '#8d6e4f'), box(1.9, 0.3, 2.9, '#ffffff', 0, 0.5), box(1.9, 0.12, 1.9, c || '#5f9df7', 0, 0.8, 0.5), box(1.4, 0.25, 0.6, '#f5f6fa', 0, 0.8, -1.1));
    case 'sofa': return group(box(3.0, 0.6, 1.2, c || '#6c5ce7', 0, 0.2), box(3.0, 0.9, 0.3, c || '#6c5ce7', 0, 0.5, -0.45), box(0.3, 0.6, 1.2, c || '#5b4bd5', -1.4, 0.6), box(0.3, 0.6, 1.2, c || '#5b4bd5', 1.4, 0.6));
    case 'armchair': return group(box(1.3, 0.6, 1.2, c || '#e17055', 0, 0.2), box(1.3, 0.9, 0.3, c || '#e17055', 0, 0.5, -0.45));
    case 'tv': return group(box(2.4, 1.4, 0.12, '#111111', 0, 0.9), box(2.2, 1.2, 0.02, '#3a7bd5', 0, 1.0, 0.07, { emissive: '#3a7bd5', emissiveIntensity: 0.8 }), box(1.6, 0.9, 0.5, '#6b4226'));
    case 'monitor': return group(box(1.1, 0.7, 0.08, '#111111', 0, 0.35), box(1.0, 0.6, 0.02, '#55efc4', 0, 0.4, 0.05, { emissive: '#55efc4', emissiveIntensity: 0.7 }), box(0.1, 0.35, 0.1, '#333333'));
    case 'fridge': return group(box(1.0, 2.0, 0.9, c || '#dfe6e9'), box(0.06, 0.6, 0.06, '#636e72', 0.4, 1.1, 0.47));
    case 'door': return group(box(1.3, 2.4, 0.15, c || '#8d5524'), sphere(0.07, '#f1c40f', 0.45, 1.2, 0.1));
    case 'window': return group(box(2.0, 1.5, 0.1, '#ffffff', 0, 1.3), box(1.8, 1.3, 0.12, NIGHT ? '#1b2a4a' : '#bfe3ff', 0, 1.4, 0.01, { emissive: NIGHT ? '#000000' : '#bfe3ff', emissiveIntensity: 0.6 }));
    case 'frame': return group(box(1.1, 0.8, 0.06, '#6b4226', 0, 1.6), box(0.95, 0.65, 0.07, c || pick(['#fd79a8', '#74b9ff', '#ffeaa7']), 0, 1.675, 0.01));
    case 'mirror': return group(box(0.9, 1.6, 0.06, '#d4af37', 0, 0.6), box(0.75, 1.45, 0.07, '#dff9fb', 0, 0.675, 0.01, { metalness: 0.6, roughness: 0.1 }));
    case 'rug': return group(box(3.2, 0.03, 2.2, c || '#d63031'));
    case 'bookshelf': case 'shelf': {
      const g = group(box(2.0, 2.4, 0.5, '#8d6e4f'));
      for (let y = 0.3; y < 2.2; y += 0.55) for (let x = -0.8; x < 0.85; x += 0.22) g.add(box(0.16, 0.4, 0.35, pick(['#e17055', '#0984e3', '#00b894', '#fdcb6e', '#6c5ce7']), x, y, 0.05));
      return g;
    }
    case 'bench': return group(box(2.2, 0.1, 0.6, c || '#a0703c', 0, 0.5), box(2.2, 0.5, 0.1, c || '#a0703c', 0, 0.6, -0.28), box(0.1, 0.5, 0.5, '#2f3542', -0.9), box(0.1, 0.5, 0.5, '#2f3542', 0.9));
    case 'fence': { const g = group(box(4, 0.12, 0.08, '#f5f6fa', 0, 0.8)); for (let x = -1.8; x <= 1.81; x += 0.6) g.add(box(0.14, 1.1, 0.1, '#f5f6fa', x)); return g; }
    case 'rock': { const r = sphere(0.7 + rnd() * 0.5, c || '#8395a7', 0, 0.35); r.scale.y = 0.6; return group(r); }
    case 'box': return group(box(0.9, 0.9, 0.9, c || '#c69c6d'));
    case 'coins': { const g = group(); for (let i = 0; i < 6; i++) { const m = cyl(0.3, 0.08, '#f9ca24', (rnd() - 0.5) * 0.8, i * 0.09, (rnd() - 0.5) * 0.4, 20); g.add(m); } return g; }
    case 'ladder': { const g = group(box(0.1, 3, 0.1, '#a0703c', -0.4), box(0.1, 3, 0.1, '#a0703c', 0.4)); for (let y = 0.3; y < 3; y += 0.45) g.add(box(0.8, 0.08, 0.08, '#a0703c', 0, y)); return g; }
    case 'stage': return group(box(9, 0.9, 5, c || '#2d3436'), box(9, 5, 0.3, '#b33939', 0, 0.9, -2.4));
    case 'moon': return group(sphere(2.2, '#f5f6fa', 0, 0, 0, { emissive: '#f5f6fa', emissiveIntensity: 0.8 }));
    case 'star': { const s = new THREE.Mesh(new THREE.OctahedronGeometry(0.6), mat(c || '#f9ca24', { emissive: c || '#f9ca24', emissiveIntensity: 0.6 })); s.position.y = 0.6; return group(shadowed(s)); }
    case 'umbrella': return group(cyl(0.05, 2.4, '#ffffff'), cone(1.6, 0.7, c || '#ff7675', 0, 2.1, 0, 10));
    case 'pancakes': { const g = group(cyl(0.55, 0.05, '#ffffff', 0, 0, 0, 24)); for (let i = 0; i < 4; i++) g.add(cyl(0.42, 0.09, '#e1a95f', 0, 0.05 + i * 0.09, 0, 24)); g.add(box(0.2, 0.06, 0.2, '#fff3a0', 0, 0.42)); return g; }
    case 'plate': return group(cyl(0.5, 0.05, c || '#ffffff', 0, 0, 0, 24));
    case 'mug': return group(cyl(0.22, 0.42, c || '#e84393', 0, 0, 0, 16));
    case 'snowman': return group(sphere(0.8, '#ffffff', 0, 0.8), sphere(0.55, '#ffffff', 0, 1.9), sphere(0.38, '#ffffff', 0, 2.7), cone(0.08, 0.4, '#e67e22', 0, 2.7, 0.4));
    case 'sign': case 'price_sign': case 'stock_screen': case 'subscribe': return signBoard(text || (kind === 'subscribe' ? 'ABONNE-TOI' : ''), c || (kind === 'subscribe' ? '#e74c3c' : '#c0392b'));
    default: return group(box(0.9, 0.9, 0.9, c || ACCENT));
  }
}
function makeProp(kind, color, text) {
  const g = GLB_PROPS[kind];
  if (g && !(kind === 'sign' && text)) {
    const inst = glbInstance(pick(g[0]), g[1] * (0.92 + rnd() * 0.16));
    if (inst) return inst;
  }
  return procProp(kind, hex(color, null), text);
}

// ---------------------------------------------------------------- lieux
const LOC_DEFAULT_PROPS = {
  street: ['house', 'house', 'house', 'house', 'tree', 'lamp', 'car'], city: ['tower', 'tower', 'tower', 'tower', 'tower', 'car', 'lamp'],
  house: ['sofa', 'tv', 'rug', 'frame', 'window', 'table', 'lamp_floor', 'bookshelf'], room: ['bed', 'rug', 'window', 'frame', 'lamp_floor', 'box'],
  school: ['desk', 'desk', 'desk', 'desk', 'sign'], shop: ['shelf', 'shelf', 'table', 'coins'], office: ['desk', 'desk', 'monitor', 'monitor'],
  hospital: ['bed', 'monitor', 'door'], forest: ['pine', 'pine', 'pine', 'tree', 'pine', 'rock', 'tree'], park: ['tree', 'tree', 'bench', 'lamp', 'fence'],
  field: ['fence', 'tree', 'rock'], beach: ['umbrella', 'rock', 'box'], lake: ['pine', 'pine', 'rock', 'sign'], space: ['star', 'moon'],
  stage: ['stage', 'lamp', 'lamp'], vertical_city: ['tower', 'tower', 'tower', 'tower', 'tower', 'tower', 'box', 'box'],
  village: ['house', 'house', 'house', 'house', 'tree', 'tree', 'lamp', 'fountain'], market: ['market', 'market', 'gate', 'lamp', 'house', 'house'],
};
const INDOOR = new Set(['house', 'room', 'school', 'shop', 'office', 'hospital']);
const GROUND_BY_TYPE = { beach: '#f6e3a1', lake: '#7fb77e', space: '#2d2f45', stage: '#3d3d3d', city: '#9aa3ad', vertical_city: '#9aa3ad', street: '#8fbf6a', market: '#c9b38f' };
const LOCS = new Map();
const LAMP_LIGHTS = [];

function buildLocation(L, i) {
  const ox = i * 160;
  const g = new THREE.Group();
  g.position.x = ox;
  scene.add(g);
  const indoor = INDOOR.has(L.type);
  let groundCol = hex(L.ground, indoor ? '#c89f73' : (GROUND_BY_TYPE[L.type] || GROUND));
  if (indoor) groundCol = soften(groundCol, 0.45, 0.6);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(indoor ? 18 : 240, indoor ? 16 : 240), mat(groundCol, { roughness: 0.9 }));
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  if (indoor) floor.position.z = -2.5;
  g.add(floor);
  const slotsBig = [], slotsMid = [], slotsSmall = [];
  if (indoor) {
    // murs adoucis (les couleurs très saturées de l'IA faisaient de grands aplats criards), plafond fermé
    const wall = soften(hex(L.wall, '#f1e3cf'), 0.4, 0.78);
    g.add(box(18, 8, 0.3, wall, 0, 0, -8));
    g.add(box(0.3, 8, 13, wall, -8.5, 0, -2.5));
    g.add(box(0.3, 8, 13, wall, 8.5, 0, -2.5));
    g.add(box(18, 0.3, 13, '#' + new THREE.Color(wall).lerp(new THREE.Color('#ffffff'), 0.5).getHexString(), 0, 8, -2.5));
    g.add(box(18, 1.0, 0.32, '#' + new THREE.Color(wall).multiplyScalar(0.85).getHexString(), 0, 0, -7.82));
    g.add(box(18, 0.25, 0.32, '#ffffff', 0, 0, -7.82));
    const lamp = new THREE.PointLight('#ffd9a0', NIGHT ? 14 : 6, 22, 1.6);
    lamp.position.set(0, 5, -1.5);
    g.add(lamp);
    for (const x of [-5.5, -2.8, 2.8, 5.5, 0]) slotsMid.push([x, -6.9, 0]);
    for (const z of [-4.5, -1.8]) { slotsMid.push([-7.0, z, Math.PI / 2]); slotsMid.push([7.0, z, -Math.PI / 2]); }
    slotsSmall.push(...[[-3.5, -5.2, 0], [3.5, -5.2, 0], [0, -4.6, 0]]);
  } else {
    if (['street', 'city', 'vertical_city', 'village', 'market'].includes(L.type)) {
      const road = new THREE.Mesh(new THREE.PlaneGeometry(240, 5), mat(L.type === 'village' || L.type === 'market' ? '#cdb892' : '#4b4f58', { roughness: 0.95 }));
      road.rotation.x = -Math.PI / 2; road.position.set(0, 0.01, -6.5); road.receiveShadow = true;
      g.add(road);
    }
    if (L.type === 'lake' || L.type === 'beach') {
      const water = new THREE.Mesh(new THREE.PlaneGeometry(240, 60), mat('#3d8fd6', { roughness: 0.15, metalness: 0.1 }));
      water.rotation.x = -Math.PI / 2; water.position.set(0, 0.02, -42);
      g.add(water);
    }
    for (let k = 0; k < 10; k++) slotsBig.push([(k % 2 ? 1 : -1) * (5.5 + 7.5 * Math.floor(k / 2)), -(13 + rnd() * 3), 0]);
    for (let k = 0; k < 12; k++) slotsMid.push([(k % 2 ? 1 : -1) * (4.2 + 2.6 * Math.floor(k / 2)), -(8.5 + rnd() * 1.8), 0]);
    for (let k = 0; k < 6; k++) slotsSmall.push([(k % 2 ? 1 : -1) * (3.0 + 1.6 * Math.floor(k / 2)), -(4.8 + rnd()), 0]);
  }
  let kinds = [];
  for (const p of L.props || []) for (let n = 0; n < (p.count || 1); n++) kinds.push(p);
  if (kinds.length < 5) for (const k of LOC_DEFAULT_PROPS[L.type] || LOC_DEFAULT_PROPS.street) kinds.push({ kind: k });
  kinds = kinds.slice(0, 22);
  const lamps = [];
  const TABLETOP = new Set(['monitor', 'mug', 'plate', 'pancakes', 'coins']);
  const onTable = kinds.filter((p) => TABLETOP.has(p.kind)).slice(0, 6);
  kinds = kinds.filter((p) => !TABLETOP.has(p.kind));
  if (onTable.length && !kinds.some((p) => p.kind === 'table' || p.kind === 'desk')) kinds.unshift({ kind: indoor ? 'desk' : 'table' });
  const tops = [];
  for (const p of kinds) {
    let pos;
    if (p.kind === 'mountain') pos = [(rnd() - 0.5) * 60, -(55 + rnd() * 20), 0];
    else if (p.kind === 'moon') pos = [8, -60, 0];
    else if (BIG.has(p.kind)) pos = slotsBig.shift() || slotsMid.shift();
    else if (SMALL.has(p.kind)) pos = slotsSmall.shift() || slotsMid.shift();
    else pos = slotsMid.shift() || slotsSmall.shift();
    if (!pos) continue;
    const o = makeProp(p.kind, p.color, p.text);
    o.position.set(pos[0], p.kind === 'moon' ? 26 : (p.kind === 'window' || p.kind === 'frame' ? 0 : 0), pos[1]);
    o.rotation.y = pos[2] + (BIG.has(p.kind) || INDOOR.has(L.type) ? 0 : (rnd() - 0.5) * 0.5);
    if (indoor && (p.kind === 'window' || p.kind === 'frame')) o.position.z = -7.8;
    g.add(o);
    if (p.kind === 'table' || p.kind === 'desk') tops.push({ x: o.position.x, z: o.position.z, y: p.kind === 'table' ? 0.97 : 0.92, n: 0 });
    if ((p.kind === 'lamp' || p.kind === 'lamp_floor') && lamps.length < 3) lamps.push(o.position.clone().add(new THREE.Vector3(0, p.kind === 'lamp' ? 3.4 : 1.7, 0.3)));
  }
  onTable.forEach((p, k) => {
    const t = tops[k % tops.length];
    if (!t) return;
    const o = makeProp(p.kind, p.color, p.text);
    o.scale.multiplyScalar(p.kind === 'monitor' ? 1 : (p.kind === 'mug' ? 0.55 : 0.7));
    o.position.set(t.x + (t.n % 3 - 1) * 0.9, t.y, t.z + (p.kind === 'monitor' ? -0.15 : 0.2));
    t.n++;
    g.add(o);
  });
  if (L.sign_text) {
    const s = signBoard(L.sign_text, ACCENT, indoor ? 0 : 2.4); if (!indoor) s.scale.setScalar(1.35);
    // enseigne haute derrière les persos : visible au-dessus des têtes dans les plans larges et moyens
    s.position.set(indoor ? 0 : -0.6, indoor ? 2.2 : 0, indoor ? -7.6 : -5.2);
    g.add(s);
  }
  const tod = L.time_of_day || TOD;
  if (tod === 'night' || NIGHT) for (const p of lamps) { const l = new THREE.PointLight('#ffc98a', 18, 14, 1.6); l.position.copy(p); g.add(l); LAMP_LIGHTS.push(l); }
  if (L.type === 'space') { g.remove(floor); }
  if (FLAT && !indoor && L.type !== 'space') {
    // décor d'illustration : collines arrondies et soleil (Explainer), tours néon au loin (Fête en folie)
    const hc = new THREE.Color(groundCol);
    for (let k = 0; k < 5; k++) {
      const h = new THREE.Mesh(new THREE.SphereGeometry(1, 24, 12), styledMat(hc.clone().offsetHSL(0, 0, (k % 2 ? 0.06 : -0.05))));
      h.scale.set(22 + rnd() * 14, 7 + rnd() * 6, 10); h.position.set((k - 2) * 26 + (rnd() - 0.5) * 8, -1, -48 - k * 3);
      g.add(h);
    }
    if (STYLE === 'explainer2d') { const sunD = new THREE.Mesh(new THREE.CircleGeometry(5, 32), new THREE.MeshBasicMaterial({ color: '#fff2b0', fog: false })); sunD.position.set(14, 30, -90); g.add(sunD); }
    else for (let k = 0; k < 9; k++) { const tw = procProp('tower', pick(['#7b2ff7', '#f72fb3', '#2fd0f7', '#3df78a', '#f7c22f'])); tw.position.set((k - 4) * 9, 0, -38 - rnd() * 8); tw.scale.y = 1.4 + rnd(); g.add(tw); }
  }
  floor.userData.noInk = true;
  inkOutline(g);
  LOCS.set(L.id, { group: g, x: ox, indoor, tod, type: L.type, spots: new Map() });
}

// ---------------------------------------------------------------- visages (texture dessinée, une par émotion)
const INK = '#140d0d';
const FACE_TEX = new Map();
function faceTexture(emotion, variant) {
  const key = emotion + ':' + variant;
  if (FACE_TEX.has(key)) return FACE_TEX.get(key);
  const S = 256, c = document.createElement('canvas'); c.width = c.height = S;
  drawFace(c.getContext('2d'), S / 2, S / 2, S, emotion, variant);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  FACE_TEX.set(key, t);
  return t;
}
// visage dessiné dans un carré de côté S centré sur (cx, cy) ; dots = yeux « points » du Stickman
function drawFace(x, cx, cy, S, emotion, variant, dots = false) {
  const P = (u, v) => [cx + u * S, cy - v * S];   // repère du visage : u, v dans [-0.5, 0.5]
  const oval = (u, v, ru, rv, col) => { const [px, py] = P(u, v); x.fillStyle = col; x.beginPath(); x.ellipse(px, py, ru * S, rv * S, 0, 0, Math.PI * 2); x.fill(); };
  const seg = (u0, v0, u1, v1, w, col) => { x.strokeStyle = col; x.lineWidth = w * S; x.lineCap = 'round'; x.beginPath(); x.moveTo(...P(u0, v0)); x.lineTo(...P(u1, v1)); x.stroke(); };
  const arc = (u, v, hw, depth, w, col) => { x.strokeStyle = col; x.lineWidth = w * S; x.lineCap = 'round'; x.beginPath(); x.moveTo(...P(u - hw, v)); x.quadraticCurveTo(...P(u, v + depth * 2), ...P(u + hw, v)); x.stroke(); };
  const big = emotion === 'surprised' || emotion === 'scared';
  const ex = 0.2, ez = 0.06, er = [0.075 * (big ? 1.35 : 1) * (dots ? 0.75 : 1), 0.1 * (big ? 1.35 : 1) * (dots ? 0.75 : 1)];
  for (const sx of [-1, 1]) {
    if (variant === 'blink' && emotion !== 'happy') seg(sx * ex - er[0], ez, sx * ex + er[0], ez, 0.035, INK);
    else if (emotion === 'happy') arc(sx * ex, ez + 0.02, er[0], 0.05, 0.035, INK);
    else if (emotion === 'scared') { oval(sx * ex, ez, er[0] * 1.2, er[1] * 1.15, '#fafafa'); oval(sx * ex, ez, er[0] * 0.45, er[1] * 0.45, INK); }
    else { oval(sx * ex, ez, er[0], er[1], INK); oval(sx * ex - 0.025, ez + 0.035, er[0] * 0.32, er[1] * 0.3, '#ffffff'); }
    const bz = ez + 0.21 + (big ? 0.05 : 0), inner = sx * 0.09, outer = sx * 0.3;
    if (['sad', 'cry', 'scared'].includes(emotion)) seg(inner, bz + 0.05, outer, bz - 0.03, 0.03, INK);
    else if (emotion === 'angry') seg(inner, bz - 0.06, outer, bz + 0.04, 0.04, INK);
    else if (emotion !== 'happy') seg(inner, bz, outer, bz + 0.015, 0.028, '#59382a');
    if (['happy', 'cry', 'smirk'].includes(emotion)) oval(sx * 0.33, -0.1, 0.07, 0.045, '#fa9a9e');
    if (emotion === 'cry') { x.fillStyle = '#8cccff'; const [px, py] = P(sx * (ex + 0.03), ez - 0.17); x.fillRect(px - 0.022 * S, py - 0.16 * S, 0.045 * S, 0.32 * S); }
  }
  const mz = -0.24;
  if (variant === 'talk' && !['scared', 'surprised'].includes(emotion)) { oval(0, mz - 0.02, 0.09, 0.07, INK); oval(0, mz - 0.05, 0.05, 0.025, '#e05a6a'); }
  else if (emotion === 'happy') arc(0, mz + 0.03, 0.17, -0.09, 0.035, INK);
  else if (emotion === 'sad' || emotion === 'cry') arc(0, mz - 0.05, 0.13, 0.06, 0.032, INK);
  else if (emotion === 'surprised') oval(0, mz - 0.02, 0.07, 0.09, INK);
  else if (emotion === 'scared') oval(0, mz - 0.02, 0.05, 0.05, INK);
  else if (emotion === 'angry') arc(0, mz - 0.03, 0.12, 0.03, 0.035, INK);
  else if (emotion === 'smirk') { seg(-0.12, mz, 0.05, mz, 0.032, INK); seg(0.05, mz, 0.15, mz + 0.05, 0.032, INK); }
  else arc(0, mz, 0.11, -0.03, 0.03, INK);
}

// ---------------------------------------------------------------- personnages (modèles GLB articulés, sinon avatar en blocs)
function boxOf(o) { return new THREE.Box3().setFromObject(o); }
function pivotFor(parent, g, bb) {
  const piv = new THREE.Object3D();
  const ctr = bb.getCenter(new THREE.Vector3());
  const top = new THREE.Vector3(ctr.x, bb.max.y - 0.1 * (bb.max.y - bb.min.y), ctr.z);
  parent.add(piv);
  parent.updateMatrixWorld(true);
  piv.position.copy(parent.worldToLocal(top));
  piv.updateMatrixWorld(true);
  piv.attach(g);
  return piv;
}
function rigGlb(root) {
  root.updateMatrixWorld(true);
  let base = root;
  for (let d = 0; d < 6 && base.children.length < 6; d++) {
    const nxt = base.children.find((c) => c.children.length >= 1);
    if (!nxt) break;
    base = nxt;
  }
  const info = [];
  for (const g of base.children) {
    let has = false; g.traverse((m) => { if (m.isMesh) has = true; });
    if (!has) continue;
    const bb = boxOf(g);
    info.push({ g, bb, c: bb.getCenter(new THREE.Vector3()) });
  }
  if (info.length < 6) return null;
  info.sort((a, b) => a.c.y - b.c.y);
  const legs = info.slice(0, 2), head = info[info.length - 1];
  const rx = boxOf(root).getCenter(new THREE.Vector3()).x;
  const mid = info.slice(2, -1).sort((a, b) => Math.abs(a.c.x - rx) - Math.abs(b.c.x - rx));
  const arms = mid.slice(1, 3).sort((a, b) => a.c.x - b.c.x);
  legs.sort((a, b) => a.c.x - b.c.x);
  // visage : l'autocollant d'origine est caché, remplacé par un visage dessiné qui change d'émotion
  let solid = null;
  head.g.traverse((m) => {
    if (!m.isMesh) return;
    const mats = [].concat(m.material);
    if (mats.some((mm) => mm && mm.map)) { m.visible = false; return; }
    const bb = boxOf(m), sz = bb.getSize(new THREE.Vector3());
    if (Math.min(sz.x, sz.y, sz.z) > 0.08 && (!solid || bb.getCenter(new THREE.Vector3()).y < solid.getCenter(new THREE.Vector3()).y)) solid = bb;
  });
  const parts = { armL: arms[0] ? pivotFor(base, arms[0].g, arms[0].bb) : null, armR: arms[1] ? pivotFor(base, arms[1].g, arms[1].bb) : null,
    legL: pivotFor(base, legs[0].g, legs[0].bb), legR: pivotFor(base, legs[1].g, legs[1].bb), head: head.g, face: null };
  if (solid) {
    const sz = solid.getSize(new THREE.Vector3()), c = solid.getCenter(new THREE.Vector3());
    parts.face = facePlane(head.g, new THREE.Vector3(c.x, c.y - 0.03 * sz.y, solid.max.z + 0.012), sz.x * 0.95, sz.y * 0.95);
  }
  return parts;
}
function facePlane(parent, worldPos, w, h) {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: faceTexture('neutral', ''), transparent: true, alphaTest: 0.3, polygonOffset: true, polygonOffsetFactor: -2 }));
  m.position.copy(worldPos);
  scene.add(m);
  m.updateMatrixWorld(true);
  parent.attach(m);
  return m;
}
function blockAvatar(c) {
  const root = new THREE.Group();
  const skin = hex(c.skin, '#f5d142'), shirt = hex(c.shirt, '#3b7ddd'), pants = hex(c.pants, '#252b3d');
  root.add(box(1.05, 1.15, 0.55, shirt, 0, 1.1));
  const head = box(0.72, 0.72, 0.72, skin, 0, 2.24);
  root.add(head);
  const hat = c.hat && c.hat !== 'none' ? c.hat : null;
  if (hat) root.add(box(0.78, 0.28, 0.78, hex(hat, '#222222'), 0, 2.9));
  else if (c.hair) root.add(box(0.76, 0.18, 0.76, hex(c.hair, '#3b2a20'), 0, 2.92));
  const limb = (x, y, col) => { const p = new THREE.Object3D(); p.position.set(x, y, 0); const m = box(0.42, 1.1, 0.45, col, 0, -1.05, 0); p.add(m); root.add(p); return p; };
  const parts = { armL: limb(-0.75, 2.15, shirt), armR: limb(0.75, 2.15, shirt), legL: limb(-0.27, 1.1, pants), legR: limb(0.27, 1.1, pants), head };
  parts.legL.children[0].position.y = -1.1; parts.legR.children[0].position.y = -1.1;
  root.updateMatrixWorld(true);
  parts.face = facePlane(head, new THREE.Vector3(0, 2.6, 0.372), 0.68, 0.68);
  return { root, parts };
}
// ---------------------------------------------------------------- personnages 2D (Stickman, Explainer, Fête en folie)
// Découpes papier toujours tournées vers la caméra : chaque morceau est un plan dessiné (contour encre), bras et jambes articulés.
const PX = 220;   // pixels par mètre des dessins
const SKINS = ['#f6d3b3', '#e8b48f', '#c98d63', '#8d5a3b', '#f3c9a5'];
function drawnPlane(w, h, ax, ay, draw, layer, cache) {
  // plan de w x h mètres ; (ax, ay) = point d'ancrage (pivot) en mètres depuis le coin bas-gauche
  let tex = cache && DRAWN.get(cache);
  if (!tex) {
    const c = document.createElement('canvas'); c.width = Math.ceil(w * PX); c.height = Math.ceil(h * PX);
    const g = c.getContext('2d');
    const M = (x, y) => [(x + ax) * PX, (h - (y + ay)) * PX];   // repère local (mètres, origine au pivot) -> pixels
    draw(g, M);
    tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4;
    if (cache) DRAWN.set(cache, tex);
  }
  const geo = new THREE.PlaneGeometry(w, h);
  geo.translate(w / 2 - ax, h / 2 - ay, 0);
  const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: tex, transparent: true, alphaTest: 0.3, fog: false }));
  m.position.z = layer * 0.012;
  m.userData.noInk = true;
  return m;
}
const DRAWN = new Map();
function capsule(g, M, x0, y0, x1, y1, w, fill, ink, line) {
  g.lineCap = 'round';
  if (ink) { g.strokeStyle = ink; g.lineWidth = (w * 2 + line * 2) * PX; g.beginPath(); g.moveTo(...M(x0, y0)); g.lineTo(...M(x1, y1)); g.stroke(); }
  g.strokeStyle = fill; g.lineWidth = w * 2 * PX; g.beginPath(); g.moveTo(...M(x0, y0)); g.lineTo(...M(x1, y1)); g.stroke();
}
function ellipse(g, M, x, y, rx, ry, fill, ink, line, a0 = 0, a1 = Math.PI * 2) {
  const [px, py] = M(x, y);
  if (ink) { g.fillStyle = ink; g.beginPath(); g.ellipse(px, py, (rx + line) * PX, (ry + line) * PX, 0, -a1, -a0); g.fill(); }
  g.fillStyle = fill; g.beginPath(); g.ellipse(px, py, rx * PX, ry * PX, 0, -a1, -a0); g.fill();
}
function build2D(c, idx) {
  const stick = STYLE === 'paper2d';
  const ink = stick ? '#1e1a33' : '#2b2233', L = stick ? 0.05 : 0.028;
  // nuit dehors : liseré clair derrière bras et jambes (sinon traits noirs invisibles) ; plan séparé, caché ailleurs
  const RIM = '#dfe6ff', rims = [];
  const rim = (pv, w, h, ax, ay, draw, layer, key) => { if (!stick) return; const r = drawnPlane(w, h, ax, ay, draw, layer, key); r.visible = false; pv.add(r); rims.push(r); };
  const shirt = hex(c.shirt, pick(['#3d61a0', '#e8553d', '#f2b134', '#5bb37a', '#e86fa3']));
  const pants = hex(c.pants, '#2f3550');
  const skin = stick ? '#ffffff' : hex(c.skin, SKINS[idx % SKINS.length]);
  const hat = c.hat && c.hat !== 'none' ? hex(c.hat, null) : null;
  const hairCol = c.hair_style === 'bald' ? null : hex(c.hair, stick ? null : '#3b2a20');
  const root = new THREE.Group(); root.rotation.order = 'YXZ';
  const body = new THREE.Group(); root.add(body);
  const id = 'c' + idx;
  const legs = [-1, 1].map((sx) => {
    const pv = new THREE.Object3D(); pv.position.set(sx * (stick ? 0.11 : 0.16), stick ? 1.0 : 0.95, 0); body.add(pv);
    pv.add(drawnPlane(0.6, 1.15, 0.3, 1.1, (g, M) => {
      if (stick) { capsule(g, M, 0, 0, sx * 0.03, -0.9, 0.034, ink); ellipse(g, M, sx * 0.09, -0.94, 0.11, 0.05, ink); }
      else { capsule(g, M, 0, 0, 0, -0.82, 0.12, pants, ink, L); ellipse(g, M, sx * 0.06, -0.9, 0.16, 0.08, '#3a2c2a', ink, L); }
    }, 1, id + 'leg' + sx));
    rim(pv, 0.6, 1.15, 0.3, 1.1, (g, M) => { capsule(g, M, 0, 0, sx * 0.03, -0.9, 0.06, RIM); ellipse(g, M, sx * 0.09, -0.94, 0.14, 0.08, RIM); }, 0.9, id + 'legrim' + sx);
    return pv;
  });
  const torso = drawnPlane(1.2, 1.0, 0.6, 0, (g, M) => {
    if (stick) { if (c.pants) capsule(g, M, 0, 0.04, 0, 0.12, 0.24, pants, ink, L); capsule(g, M, 0, 0.2, 0, 0.62, 0.27, shirt, ink, L); }
    else capsule(g, M, 0, 0.18, 0, 0.72, 0.3, shirt, ink, L);
  }, 2, id + 'torso');
  torso.position.y = stick ? 1.0 : 0.92;
  body.add(torso);
  const arms = [-1, 1].map((sx) => {
    const pv = new THREE.Object3D(); pv.position.set(sx * (stick ? 0.22 : 0.33), stick ? 1.72 : 1.7, 0); body.add(pv);
    pv.add(drawnPlane(0.7, 1.0, 0.35, 0.92, (g, M) => {
      if (stick) { capsule(g, M, 0, 0, sx * 0.17, -0.7, 0.032, ink); ellipse(g, M, sx * 0.18, -0.74, 0.06, 0.06, ink); }
      else { capsule(g, M, 0, 0, sx * 0.1, -0.62, 0.1, shirt, ink, L); ellipse(g, M, sx * 0.11, -0.72, 0.09, 0.09, skin, ink, L); }
    }, 3, id + 'arm' + sx));
    rim(pv, 0.7, 1.0, 0.35, 0.92, (g, M) => { capsule(g, M, 0, 0, sx * 0.17, -0.7, 0.058, RIM); ellipse(g, M, sx * 0.18, -0.74, 0.09, 0.09, RIM); }, 2.9, id + 'armrim' + sx);
    return pv;
  });
  // tête : un dessin par émotion (yeux, sourcils, bouche qui parle, clignement)
  const hy = stick ? 2.55 : 2.35, rx = stick ? 0.58 : 0.6, ry = stick ? 0.7 : 0.58;
  const headTex = (emotion, variant) => {
    const key = id + 'head' + emotion + variant;
    if (DRAWN.has(key)) return DRAWN.get(key);
    const cv = document.createElement('canvas'), W = 1.8, H = 2.6; cv.width = W * PX; cv.height = H * PX;
    const g = cv.getContext('2d'), M = (x, y) => [(x + W / 2) * PX, (H / 2 - y) * PX];
    if (!stick && hairCol && c.hair_style === 'long') { capsule(g, M, -rx + 0.05, 0.1, -rx + 0.1, -0.55, 0.13, hairCol, ink, L); capsule(g, M, rx - 0.05, 0.1, rx - 0.1, -0.55, 0.13, hairCol, ink, L); }
    ellipse(g, M, 0, 0, rx, ry, skin, ink, stick ? 0.06 : L);
    if (!hat && hairCol) ellipse(g, M, 0, 0, rx + 0.03, ry + 0.03, hairCol, ink, L, 0.55, Math.PI - 0.55);
    if (!stick) { ellipse(g, M, -rx * 0.62, -ry * 0.25, 0.09, 0.055, '#f59aa0'); ellipse(g, M, rx * 0.62, -ry * 0.25, 0.09, 0.055, '#f59aa0'); }
    const [fx, fy] = M(0, hat ? -0.13 : -0.05);
    drawFace(g, fx, fy, rx * 1.7 * PX, emotion, variant, stick);
    if (hat) {
      // bonnet dessiné APRÈS le visage : calotte pleine posée sur le bandeau (pas de bande de tête entre les deux)
      const by = ry * 0.36, bh = 0.2, cap = ry * 0.78;
      ellipse(g, M, 0, by + bh, rx + 0.02, cap, hat, ink, L, 0, Math.PI);
      ellipse(g, M, 0, by + bh + cap + 0.06, 0.12, 0.12, '#ffffff', ink, L);
      const [bx, bty] = M(-rx - 0.08, by + bh);
      g.fillStyle = ink; g.fillRect(bx - L * PX, bty - L * PX, (rx * 2 + 0.16 + 2 * L) * PX, (bh + 2 * L) * PX);
      g.fillStyle = new THREE.Color(hat).multiplyScalar(0.82).getStyle(); g.fillRect(bx, bty, (rx * 2 + 0.16) * PX, bh * PX);
    }
    if (c.accessory === 'glasses') for (const sx of [-1, 1]) { g.strokeStyle = ink; g.lineWidth = 0.03 * PX; const [gx, gy] = M(sx * rx * 0.36, (hat ? -0.13 : -0.05) + ry * 0.12); g.beginPath(); g.arc(gx, gy, 0.15 * PX, 0, 7); g.stroke(); }
    const t = new THREE.CanvasTexture(cv); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 4;
    DRAWN.set(key, t);
    return t;
  };
  const head = new THREE.Mesh(new THREE.PlaneGeometry(1.8, 2.6), new THREE.MeshBasicMaterial({ map: headTex('neutral', ''), transparent: true, alphaTest: 0.3, fog: false }));
  head.position.set(0, hy, 0.06); head.userData.noInk = true;
  body.add(head);
  return { root, parts: { armL: arms[0], armR: arms[1], legL: legs[0], legR: legs[1], head, face: head, faceTex: headTex, flat: true, rims } };
}

const CHARS = new Map();
function buildCharacter(c, idx) {
  const sc = clamp(+c.scale || 1, 0.5, 2.5);
  const rel = CHAR_MODELS[c.model];
  let root = null, parts = null;
  if (TWO_D) {
    const d = build2D(c, idx); root = d.root; parts = d.parts;
    root.scale.setScalar(sc * (STYLE === 'paper2d' ? 1.0 : 1.12));
    scene.add(root);
  } else if (rel && LIB.get(rel)) {
    root = glbInstance(rel, 3.4 * sc);
    scene.add(root);
    parts = rigGlb(root);
    if (!parts) WARN.push('personnage non articulé : ' + c.model);
  }
  if (!root) { const a = blockAvatar(c); root = a.root; parts = a.parts; root.scale.setScalar(sc * 1.15); scene.add(root); }
  parts = parts || {};
  root.visible = false;
  CHARS.set(c.id, { root, parts, base: new THREE.Vector3(), phase: rnd() * 6.28, blinkOff: rnd() * 3 });
}

// ---------------------------------------------------------------- « show » : ce que dit la phrase, montré à l'image
const textHolder = new THREE.Group();
cam.add(textHolder);
function makeShow(sh, idx) {
  if (!sh) return null;
  if (sh.kind === 'text') {
    const { tex, aspect } = textCanvas(sh.text, hex(sh.color, ACCENT), { font: '"Luckiest Guy", Montserrat, Arial Black', weight: 400, size: 170 });
    const w = Math.min(1.3, 0.34 * aspect), h = w / aspect;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false, fog: false }));
    m.renderOrder = 50;
    m.position.set(0, 1.25, -3);
    m.visible = false;
    textHolder.add(m);
    return { obj: m, text: true, side: idx % 2 ? -1 : 1 };
  }
  const o = inkOutline(makeProp(sh.kind, sh.color, sh.text));
  o.visible = false;
  scene.add(o);
  return { obj: o, text: false, big: BIG.has(sh.kind), small: SMALL.has(sh.kind), sign: SIGNS.has(sh.kind), side: idx % 2 ? -1 : 1 };
}

// ---------------------------------------------------------------- météo
let weather = null;
if (SPEC.weather === 'snow' || SPEC.weather === 'rain') {
  const n = SPEC.weather === 'snow' ? 1800 : 2400, pos = new Float32Array(n * 3), seed = new Float32Array(n * 3);
  for (let i = 0; i < n * 3; i++) seed[i] = rnd();
  const geo = new THREE.BufferGeometry(); geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const dot = document.createElement('canvas'); dot.width = dot.height = 32;
  const dg = dot.getContext('2d'), grd = dg.createRadialGradient(16, 16, 0, 16, 16, 16);
  grd.addColorStop(0, 'rgba(255,255,255,1)'); grd.addColorStop(0.6, 'rgba(255,255,255,0.8)'); grd.addColorStop(1, 'rgba(255,255,255,0)');
  dg.fillStyle = grd; dg.fillRect(0, 0, 32, 32);
  const pts = new THREE.Points(geo, new THREE.PointsMaterial({ color: SPEC.weather === 'snow' ? '#ffffff' : '#a8c8ff', map: new THREE.CanvasTexture(dot), size: SPEC.weather === 'snow' ? 0.07 : 0.04, transparent: true, opacity: 0.9, depthWrite: false }));
  pts.frustumCulled = false;
  scene.add(pts);
  weather = { pts, pos, seed, n, speed: SPEC.weather === 'snow' ? 1.1 : 14 };
}
function updateWeather(t, center) {
  if (!weather) return;
  const { pos, seed, n, speed } = weather;
  for (let i = 0; i < n; i++) {
    const sx = seed[i * 3], sy = seed[i * 3 + 1], sz = seed[i * 3 + 2];
    pos[i * 3] = center.x + (sx - 0.5) * 30 + (speed < 5 ? Math.sin(t * 0.9 + sy * 20) * 0.4 : 0);
    pos[i * 3 + 1] = 14 - (((sy * 14 + t * speed * (0.7 + sz * 0.6)) % 14 + 14) % 14);
    pos[i * 3 + 2] = center.z + (sz - 0.5) * 26 + 4;
  }
  weather.pts.geometry.attributes.position.needsUpdate = true;
}

// ---------------------------------------------------------------- caméra (cadrages identiques au kit Blender)
const CAM_OFF = {
  drone: [[0.0, -14.0, 11.0], [0.0, -9.0, 8.0], 1.0], wide: [[1.5, -9.0, 3.2], [0.5, -7.0, 3.0], 1.6],
  medium: [[0.8, -5.6, 2.7], [0.3, -4.6, 2.7], 2.1], close: [[0.3, -3.1, 2.95], [0.1, -2.6, 2.95], 2.85],
  face: [[0.12, -1.95, 2.85], [0.04, -1.6, 2.85], 2.8], back: [[0.9, -3.6, 3.1], [0.6, -3.1, 3.0], 2.4],
  high: [[2.6, -5.5, 8.5], [1.9, -4.6, 7.6], 1.0], low: [[1.1, -4.4, 0.6], [0.7, -4.0, 0.8], 2.5],
  pov: [[2.4, -4.4, 3.0], [1.8, -3.8, 2.9], 1.9], tilt: [[0.0, -9.0, 0.5], [0.0, -9.0, 4.6], 1.3],
};
if (STYLE === 'paper2d') Object.assign(CAM_OFF, {   // caméra à hauteur d'yeux, persos grands dans le cadre (kit Blender)
  wide: [[1.2, -8.0, 2.4], [0.5, -6.8, 2.3], 1.7], medium: [[0.7, -4.6, 2.35], [0.25, -4.0, 2.35], 2.0],
  close: [[0.25, -2.9, 2.6], [0.08, -2.5, 2.6], 2.4], face: [[0.1, -1.9, 2.6], [0.03, -1.6, 2.6], 2.55],
  back: [[0.7, -4.6, 2.35], [0.25, -4.0, 2.35], 2.0], low: [[0.9, -3.6, 0.9], [0.5, -3.2, 1.0], 2.2],
});
// Explainer : décor vu de face, jamais de plongée ni de vue de dos
const CAM_MAP = STYLE === 'explainer2d' ? { drone: 'wide', high: 'wide', back: 'medium', pov: 'medium', low: 'medium', tilt: 'wide' } : (TWO_D ? { back: 'medium' } : {});
function camPose(S, u) {
  const off = CAM_OFF[S.cam], e = ease(u), f = S.pos[0] || new THREE.Vector3(S.loc.x, 0, -2);
  return { pos: f.clone().add(B(...off[0]).lerp(B(...off[1]), e)), aim: new THREE.Vector3(f.x, off[2] - (S.cam === 'close' ? 0.35 : (S.cam === 'face' ? 0.18 : 0)), f.z) };
}
const CHAR_SPOT = [[0.0, 2.0], [-1.8, 2.8], [1.8, 2.8], [-3.2, 3.6], [3.2, 3.6]];

// ---------------------------------------------------------------- préparation : chargement des modèles puis construction
const needed = new Set();
for (const c of SPEC.characters || []) if (CHAR_MODELS[c.model]) needed.add(CHAR_MODELS[c.model]);
const kindsUsed = new Set();
for (const L of SPEC.locations || []) { for (const p of L.props || []) kindsUsed.add(p.kind); for (const k of LOC_DEFAULT_PROPS[L.type] || []) kindsUsed.add(k); }
for (const s of SHOTS) if (s.show && s.show.kind) kindsUsed.add(s.show.kind);
for (const k of kindsUsed) if (GLB_PROPS[k]) GLB_PROPS[k][0].forEach((f) => needed.add(f));
await Promise.all([...needed].map(loadGlb));
await Promise.race([Promise.all(['900 80px Montserrat', '80px "Luckiest Guy"'].map((f) => document.fonts.load(f).catch(() => null))), new Promise((r) => setTimeout(r, 4000))]);

(SPEC.locations || []).forEach(buildLocation);
if (!LOCS.size) buildLocation({ id: 'l0', type: 'village', props: [] }, 0);
(SPEC.characters || []).forEach(buildCharacter);

const PLAN = SHOTS.map((s, i) => {
  const loc = LOCS.get(s.location) || [...LOCS.values()][0];
  const who = [s.focus, ...(s.others || [])].filter((id, k, a) => CHARS.has(id) && a.indexOf(id) === k).slice(0, 4);
  if (!who.length && CHARS.size) who.push([...CHARS.keys()][0]);
  const pos = who.map((id) => {
    if (!loc.spots.has(id)) { const sp = CHAR_SPOT[loc.spots.size % CHAR_SPOT.length]; loc.spots.set(id, B(sp[0], sp[1])); }
    return loc.spots.get(id).clone().add(new THREE.Vector3(loc.x, 0, 0));
  });
  let camName = CAM_MAP[s.camera] || (CAM_OFF[s.camera] ? s.camera : 'medium');
  if (loc.indoor && (camName === 'drone' || camName === 'high')) camName = 'wide';   // plafond : pas de vue aérienne dedans
  return { ...s, i, loc, who, pos, cam: camName, show: makeShow(s.show, i) };
});

// ---------------------------------------------------------------- effets (occlusion ambiante + étalonnage)
let composer = null, gradePass = null;
{
  const { EffectComposer } = await import('three/addons/postprocessing/EffectComposer.js');
  const { RenderPass } = await import('three/addons/postprocessing/RenderPass.js');
  const { OutputPass } = await import('three/addons/postprocessing/OutputPass.js');
  const { ShaderPass } = await import('three/addons/postprocessing/ShaderPass.js');
  composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(WW, HH, { type: THREE.HalfFloatType, samples: 4 }));
  composer.setSize(WW, HH);
  composer.addPass(new RenderPass(scene, cam));
  if (JOB.ao) {
    try {
      const { GTAOPass } = await import('three/addons/postprocessing/GTAOPass.js');
      const ao = new GTAOPass(scene, cam, WW, HH);
      ao.updateGtaoMaterial({ radius: 1.0, distanceExponent: 1.5, thickness: 1.5, scale: 1.0, samples: 8 });
      ao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 8 });
      ao.blendIntensity = 0.8;
      composer.addPass(ao);
      ao.setSize(WW * 0.5, HH * 0.5);
    } catch (e) { WARN.push('occlusion ambiante indisponible'); }
  }
  composer.addPass(new OutputPass());
  gradePass = new ShaderPass({
    uniforms: { tDiffuse: { value: null }, uVig: { value: 0.22 } },
    vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
    fragmentShader: `uniform sampler2D tDiffuse; uniform float uVig; varying vec2 vUv;
      void main(){ vec4 c = texture2D(tDiffuse, vUv); vec3 x = c.rgb; x = mix(x, x*x*(3.0-2.0*x), 0.15);
        float l = dot(x, vec3(0.299,0.587,0.114)); x = mix(vec3(l), x, 1.12);
        vec2 d = vUv - 0.5; d.x *= 0.5625; x *= 1.0 - uVig * smoothstep(0.25, 0.75, length(d)*1.6);
        gl_FragColor = vec4(clamp(x,0.0,1.0), c.a); }`,
  });
  composer.addPass(gradePass);
}

// ---------------------------------------------------------------- une image au temps t
const speaking = (t) => WORDS.some((w) => t >= w[0] && t <= w[1]);
function shotAt(t) { let k = 0; for (let i = 0; i < PLAN.length; i++) if (PLAN[i].start <= t + 1e-6) k = i; return PLAN[k]; }
function setFace(ch, emotion, variant) { if (ch.parts.face) { const tx = ch.parts.faceTex ? ch.parts.faceTex(emotion, variant) : faceTexture(emotion, variant); if (ch.parts.face.material.map !== tx) { ch.parts.face.material.map = tx; ch.parts.face.material.needsUpdate = true; } } }
function limbs(ch, al, ar, ll, lr) {
  const p = ch.parts;
  if (p.flat) {   // découpe 2D : les membres tournent dans le plan du dessin
    if (p.armL) p.armL.rotation.z = al * 0.8; if (p.armR) p.armR.rotation.z = -ar * 0.8;
    if (p.legL) p.legL.rotation.z = ll * 0.5; if (p.legR) p.legR.rotation.z = -lr * 0.5;
    return;
  }
  if (p.armL) p.armL.rotation.x = al; if (p.armR) p.armR.rotation.x = ar;
  if (p.legL) p.legL.rotation.x = ll; if (p.legR) p.legR.rotation.x = lr;
}
function renderAt(t) {
  const S = shotAt(t);
  const dur = Math.max(0.2, S.end - S.start), u = clamp((t - S.start) / dur, 0, 1), lt = t - S.start;
  for (const [, L] of LOCS) L.group.visible = L === S.loc;
  for (const l of LAMP_LIGHTS) l.visible = l.parent === S.loc.group;
  ambiance(S.loc.indoor ? 'indoor' : (S.loc.tod || TOD));
  for (const [, ch] of CHARS) ch.root.visible = false;
  for (const P of PLAN) if (P.show) P.show.obj.visible = false;
  const focusPos = S.pos[0] ? S.pos[0].clone() : new THREE.Vector3(S.loc.x, 0, -2);
  S.who.forEach((id, k) => {
    const ch = CHARS.get(id);
    const p = S.pos[k].clone();
    ch.root.visible = true;
    ch.root.rotation.set(0, 0, 0);
    if (ch.parts.rims) { const on = !S.loc.indoor && (S.loc.tod || TOD) === 'night'; for (const r of ch.parts.rims) r.visible = on; }
    let al = 0, ar = 0, ll = 0, lr = 0;
    const ph = ch.phase;
    if (k === 0) {
      const act = S.action || 'idle';
      if (act === 'walk' || act === 'run') {
        const dist = act === 'walk' ? 1.2 : 2.4, f = act === 'walk' ? 1.6 : 3.0, a = act === 'walk' ? 0.5 : 0.8;
        p.x += lerp(-dist / 2, dist / 2, u);
        const sw = Math.sin(lt * f * Math.PI * 2) * a;
        al = sw; ar = -sw; ll = -sw; lr = sw;
        p.y += Math.abs(Math.sin(lt * f * Math.PI * 2)) * (act === 'run' ? 0.12 : 0.05);
        ch.root.rotation.y = act === 'run' ? 0.35 : 0.2;
      } else if (act === 'jump') {
        p.y += Math.abs(Math.sin(lt * Math.PI * 2.2)) * 0.8;
        al = ar = -2.6 * Math.abs(Math.sin(lt * Math.PI * 2.2));
      } else if (act === 'point') {
        ar = -1.4 * ease(clamp(lt / 0.25, 0, 1));
      } else if (act === 'fall') {
        if (ch.parts.flat) { const k = ease(clamp(lt / 0.6, 0, 1)); ch.root.rotation.z = 1.1 * k; p.x += 1.5 * k; }   // bascule en restant dans le cadre
        else ch.root.rotation.x = -1.4 * ease(clamp(lt / 0.6, 0, 1));
      } else if (act === 'sit') {
        if (ch.parts.flat) { ll = lr = -0.25; } else { p.y -= 0.5; ll = lr = -1.4; }
      } else {
        al = Math.sin(t * 2.2 + ph) * 0.12 - 0.04; ar = -Math.sin(t * 1.9 + ph) * 0.08;
      }
      if (S.cam === 'back' && !ch.parts.flat) ch.root.rotation.y = Math.PI;
      const talk = speaking(t) && Math.floor(t * 8) % 2 === 0;
      setFace(ch, S.emotion || 'neutral', talk ? 'talk' : ((t + ch.blinkOff) % 3.2 < 0.12 ? 'blink' : ''));
    } else {
      al = Math.sin(t * 2.0 + ph) * 0.1; ar = -Math.sin(t * 1.7 + ph) * 0.1;
      ch.root.rotation.y = Math.atan2(focusPos.x - p.x, 3.0) * 0.5;
      const react = ['surprised', 'scared', 'happy', 'sad'].includes(S.emotion) ? S.emotion : 'neutral';
      setFace(ch, react, (t + ch.blinkOff) % 2.9 < 0.12 ? 'blink' : '');
    }
    ch.root.scale.y = ch.root.scale.x * (1 + Math.sin(t * 3 + ph) * 0.008);   // respiration
    limbs(ch, al, ar, ll, lr);
    ch.root.position.copy(p);
  });
  // caméra : Stickman = un seul vol continu (glissé de 0,6 s d'un cadrage à l'autre dans le même lieu), sinon coupe nette
  let pose = camPose(S, u);
  const prev = PLAN[S.i - 1];
  const glide = STYLE === 'paper2d' && prev && prev.loc === S.loc && lt < 0.6;
  if (glide) { const p0 = camPose(prev, 1), k = ease(lt / 0.6); pose = { pos: p0.pos.lerp(pose.pos, k), aim: p0.aim.lerp(pose.aim, k) }; }
  pose.pos.x += Math.sin(t * 1.3) * 0.03; pose.pos.y += Math.sin(t * 1.7 + 1) * 0.02;
  cam.position.copy(pose.pos);
  cam.lookAt(pose.aim);
  SKYM.mesh.position.copy(cam.position); if (SKYM.stars) SKYM.stars.position.copy(cam.position);
  cam.fov = BASE_FOV * (glide ? 1 : 1 + 0.05 * (1 - ease(clamp(lt / 0.22, 0, 1))));   // petit « punch » à chaque coupe
  cam.updateProjectionMatrix();
  // découpes 2D : toujours face caméra (rotation autour de l'axe vertical seulement)
  for (const id of S.who) {
    const ch = CHARS.get(id);
    if (ch.parts.flat) ch.root.rotation.y = Math.atan2(cam.position.x - ch.root.position.x, cam.position.z - ch.root.position.z);
  }
  // ombres centrées sur le plan
  sun.target.position.copy(focusPos);
  sun.position.copy(focusPos).addScaledVector(SUN_DIR, 80);
  // objet ou mot du plan
  if (S.show) {
    const o = S.show.obj, k = clamp(lt / 0.28, 0, 1);
    const pop = k < 1 ? 1 + Math.sin(k * Math.PI) * 0.25 - (1 - k) : 1;
    o.visible = lt >= 0;
    if (S.show.text) {
      o.scale.setScalar(Math.max(0.001, pop));
      o.position.y = 1.25 + Math.sin(lt * 3) * 0.01;
    } else {
      // à côté du perso (gros décor : derrière lui, sinon il le cache)
      const dx = S.show.side * (S.show.big ? 2.4 : (S.show.sign ? 1.3 : 1.9)), dz = S.show.big ? -2.6 : (S.show.sign ? -1.4 : 0.6);
      o.position.set(focusPos.x + dx, S.show.small ? 1.1 + Math.sin(lt * 2.5) * 0.08 : 0, focusPos.z + dz);
      o.rotation.y = S.show.small ? lt * 1.2 : 0;
      o.scale.setScalar(Math.max(0.001, pop));
    }
  }
  if (weather) weather.pts.visible = !S.loc.indoor;
  if (!S.loc.indoor) updateWeather(t, focusPos);
  composer.render();
}

window.__info = { shots: PLAN.map((p) => ({ start: p.start, end: p.end, camera: p.cam, location: p.loc && [...LOCS].find(([, v]) => v === p.loc)[0], who: p.who })), warnings: WARN };
window.__renderFrame = (f) => { renderAt(f / FPS); return renderer.domElement.toDataURL('image/jpeg', 0.92); };
window.__renderBatch = (a, n) => { const out = []; for (let f = a; f < a + n; f++) { renderAt(f / FPS); out.push(renderer.domElement.toDataURL('image/jpeg', 0.92)); } return out; };
renderAt(0);
window.__scene = scene;
window.__ready = true;
