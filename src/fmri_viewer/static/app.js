import { Niivue, NVMesh, NVMeshUtilities, SLICE_TYPE, SHOW_RENDER } from '/static/vendor/niivue.js';

// ------------------------------------------------------------------ helpers
const $ = (s) => document.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) e.append(kid);
  return e;
};
const enc = (p) => p.split('/').map(encodeURIComponent).join('/');
async function api(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
// Desktop window (pywebview) exposes Python functions as window.pywebview.api
const desktop = () => window.pywebview?.api || null;
const desktopReady = new Promise((resolve) => {
  window.addEventListener('pywebviewready', () => resolve(true));
  let n = 0;
  const poll = setInterval(() => {
    if (window.pywebview?.api?.choose_folder) { clearInterval(poll); resolve(true); }
    else if (++n > 30) { clearInterval(poll); resolve(false); }
  }, 100);
});
function openReport(path, title) {
  if (desktop()) desktop().open_window(`/raw/${enc(path)}`, title || 'Report');
  else window.open(`/raw/${enc(path)}`, '_blank');
}
function toast(msg, kind = '', ms = 5000) {
  const d = el('div', { class: kind }, msg);
  $('#toast').append(d);
  setTimeout(() => d.remove(), ms);
}
function fmtSize(b) {
  if (b > 1e9) return (b / 1e9).toFixed(1) + ' GB';
  if (b > 1e6) return (b / 1e6).toFixed(1) + ' MB';
  if (b > 1e3) return (b / 1e3).toFixed(0) + ' KB';
  return b + ' B';
}
const fmtNum = (v) => {
  if (v === undefined || v === null || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  if (a !== 0 && (a < 0.01 || a >= 1e5)) return v.toExponential(2);
  if (Number.isInteger(v)) return String(v);
  return v.toFixed(a < 10 ? 3 : 1);
};
let loadingCount = 0;
function busy(on, text = 'Loading…') {
  loadingCount += on ? 1 : -1;
  $('#loading-text').textContent = text;
  $('#loading').classList.toggle('hidden', loadingCount <= 0);
}
function spaceGroup(space) {
  if (!space) return 'native';
  const s = space.toLowerCase();
  if (s.includes('mni')) return 'mni';
  if (s.startsWith('fsaverage')) return 'fsaverage';
  return 'native';
}
const SPACE_NAMES = { native: 'subject space', mni: 'MNI template space', fsaverage: 'fsaverage template' };
const KIND_ICON = {
  dir: '▸', anat: 'T1', func: 'fM', labels: 'Lb', prob: 'P', mask: 'M', volume: '3D', stat: 'St',
  surface: 'S', surfdata: 'SD', surfatlas: 'At', surffunc: 'fM', surflabel: 'Rg', report: '↗',
  transform: 'Tx', table: 'Tb', json: '{}', other: '·',
};
const KIND_NAME = {
  anat: 'Anatomical image', func: 'fMRI time series (4D)', labels: 'Segmentation / atlas', prob: 'Probability map',
  mask: 'Mask', volume: '3D image', stat: 'Map', surface: 'Cortical surface mesh', surfdata: 'Values on the cortex',
  surfatlas: 'Cortical atlas', surffunc: 'fMRI on the cortex (time series)', surflabel: 'Cortical region',
  report: 'Report / figure', transform: 'Spatial transform', table: 'Table', json: 'Metadata', other: 'Other file',
};
const VOL_KINDS = new Set(['anat', 'func', 'labels', 'prob', 'mask', 'volume', 'stat']);
const VDATA_KINDS = new Set(['surfdata', 'surffunc', 'surfatlas', 'surflabel']);
const OVERLAY_KINDS = new Set(['labels', 'prob', 'mask', 'stat', 'surfdata', 'surfatlas', 'surflabel', 'surface']);
const COLORMAPS = ['gray', 'hot', 'warm', 'redyell', 'inferno', 'viridis', 'plasma', 'magma', 'turbo', 'jet',
  'cool', 'blue', 'red', 'green', 'bluegrn', 'violet', 'gold'];

// ------------------------------------------------------------------ viewer
const nv = new Niivue({
  backColor: [0, 0, 0, 1],
  show3Dcrosshair: false,
  isColorbar: true,
  dragAndDropEnabled: false,
  isDepthPickMesh: true,
  meshThicknessOn2D: 1.5,
  crosshairColor: [0.25, 0.8, 1, 1],
  crosshairWidth: 1,
  multiplanarShowRender: SHOW_RENDER.NEVER,
  loadingText: '',
  logLevel: 'error',
  showLegend: false,
  isResizeCanvas: true,
});
await nv.attachTo('gl');
nv.setSliceType(SLICE_TYPE.MULTIPLANAR);

// Everything shown, in drawing order. Volumes: {type:'vol', entry, obj}. Meshes: {type:'mesh', entry, obj, children:[...]}.
const items = [];
let uidCounter = 0;
const lutCache = {};
let currentView = 'multi';
let appLoading = 0;

function refresh() {
  updateInflateUi();
  $('#empty').classList.toggle('hidden', items.length > 0 || nv.volumes.length > 0 || nv.meshes.length > 0);
  renderLayers();
  setupTime();
}

function setView(v) {
  currentView = v;
  document.querySelectorAll('#view-buttons button').forEach((b) => b.classList.toggle('active', b.dataset.view === v));
  nv.opts.multiplanarShowRender = v === 'all' ? SHOW_RENDER.ALWAYS : SHOW_RENDER.NEVER;
  const st = { axial: SLICE_TYPE.AXIAL, coronal: SLICE_TYPE.CORONAL, sagittal: SLICE_TYPE.SAGITTAL,
    multi: SLICE_TYPE.MULTIPLANAR, all: SLICE_TYPE.MULTIPLANAR, render: SLICE_TYPE.RENDER }[v];
  nv.setSliceType(st);
  $('#cam-buttons').classList.toggle('hidden', !(v === 'render' || v === 'all'));
  updateInflateUi();
}
document.querySelectorAll('#cam-buttons button').forEach((b) => b.addEventListener('click', () => {
  const [a, e] = b.dataset.cam.split(',').map(Number);
  nv.setRenderAzimuthElevation(a, e);
}));

async function clearAll() {
  stopPlay();
  for (const v of [...nv.volumes]) nv.removeVolume(v);
  for (const m of [...nv.meshes]) nv.removeMesh(m);
  items.length = 0;
  nv.drawScene();
  $('#status-vals').textContent = '';
  $('#status-pos').textContent = '';
  refresh();
}

function baseSpace() {
  const first = items[0];
  return first ? spaceGroup(first.entry.space) : null;
}
function checkSpace(entry) {
  const base = baseSpace();
  if (!base) return;
  const mine = spaceGroup(entry.space);
  if (mine !== base) {
    toast(`Careful: "${entry.title}" is in ${SPACE_NAMES[mine]}, but what is shown is in ${SPACE_NAMES[base]}. They will not line up.`, 'warn', 9000);
  }
}

async function getLut(name, path) {
  const key = `${name}|${path}`;
  if (!lutCache[key]) lutCache[key] = await api(`/api/lut/${name}?path=${encodeURIComponent(path)}`);
  return lutCache[key];
}

// ---- volumes
async function addVolume(entry, opts = {}) {
  const isBase = nv.volumes.length === 0;
  if (!isBase) checkSpace(entry);
  const k = entry.kind;
  const o = { url: `/raw/${enc(entry.path)}`, name: entry.name, colormap: 'gray', opacity: 1 };
  if (k === 'labels' && /\.nii(\.gz)?$/.test(entry.name)) {
    // served as integers; keeps .nii.gz/.nii working when the file is already integer
    o.url = `/labelvol/${enc(entry.path)}.nii`;
    o.name = entry.name.replace(/\.nii(\.gz)?$/, '') + '.nii';
  }
  if (k === 'func' || k === 'anat' || k === 'volume') {
    o.colormap = 'gray';
    if (!isBase) o.opacity = 0.5;
  } else if (k === 'prob') {
    Object.assign(o, { colormap: 'warm', opacity: 0.6, cal_min: 0.25, cal_max: 1 });
  } else if (k === 'mask') {
    Object.assign(o, { colormap: 'red', opacity: 0.35, cal_min: 0.5, cal_max: 1 });
  } else if (k === 'stat') {
    o.colormap = isBase ? 'inferno' : 'warm';
    if (!isBase) o.opacity = 0.7;
  } else if (k === 'labels') {
    o.opacity = isBase ? 1 : 0.5;
  }
  if (opts.colormap) o.colormap = opts.colormap;
  if (opts.opacity !== undefined) o.opacity = opts.opacity;
  const big = entry.size > 50e6;
  busy(true, big ? `Loading ${entry.title} (${fmtSize(entry.size)}) (large file, please wait)…` : `Loading ${entry.title}…`);
  appLoading++;
  try {
    const vol = await nv.addVolumeFromUrl(o);
    vol.colorbarVisible = ['prob', 'stat'].includes(k) || (k === 'volume' && !isBase);
    if (k === 'labels') {
      vol.setColormapLabel(await getLut(entry.lut || 'freesurfer', entry.path));
      vol.colorbarVisible = false;
      nv.updateGLVolume();
    }
    const item = { uid: ++uidCounter, type: 'vol', entry, obj: vol };
    if (vol.nFrame4D > 1 && entry.kind !== 'transform') {
      try { Object.assign(entry, await api(`/api/info?path=${encodeURIComponent(entry.path)}`)); } catch (e) { /* ignore */ }
    }
    items.push(item);
    nv.updateGLVolume();
    return item;
  } finally {
    appLoading--;
    busy(false);
  }
}

// ---- meshes
function meshItemByKey(key) {
  return items.find((it) => it.type === 'mesh' && it.key === key);
}
async function addMesh({ url, name, key, entry, color, sulcUrl, surf }) {
  if (nv.volumes.length) checkSpace(entry);
  busy(true, `Loading surface ${name}…`);
  try {
    const rgba = color ? [...color, 255] : [235, 228, 222, 255];
    const mesh = await nv.addMeshFromUrl({ url, name: name.endsWith('.gii') ? name : name + '.gii', rgba255: rgba });
    const item = { uid: ++uidCounter, type: 'mesh', key, entry, obj: mesh, children: [] };
    items.push(item);
    await setupMorph(item, surf || entry.surf || key.split(/[.:]/).pop());
    if (sulcUrl && !nv.volumes.length) {
      try {
        await addMeshLayer(item, { url: sulcUrl, name: 'sulc.mgh', role: 'underlay', entry: { title: 'Folding (background shading)' } });
      } catch (e) { /* no folding shading: fine */ }
    }
    return item;
  } finally {
    busy(false);
  }
}

// ---- inflation: blend each surface between its folded (pial) and inflated shape
let inflation = 1;
async function setupMorph(item, surf) {
  if (!['pial', 'inflated', 'infl'].includes(surf)) return;
  let src;
  try { src = await api(`/api/morph?key=${encodeURIComponent(item.key)}`); } catch (e) { return; }
  if (!src.folded) return;
  try {
    const [f, i] = await Promise.all([src.folded, src.inflated].map((u) => fetch(u).then((r) => r.arrayBuffer())));
    const folded = new Float32Array(f), inflated = new Float32Array(i);
    const mesh = item.obj;
    if (folded.length !== mesh.pts.length || inflated.length !== mesh.pts.length) return;
    item.morph = { folded, inflated, buf: new Float32Array(folded.length) };
  } catch (e) { return; }
  const others = items.some((it) => it !== item && it.morph);
  if (!others) inflation = surf === 'pial' ? 0 : 1;
  morphItem(item, inflation);
  fitMorphExtents();
  nv.updateGLVolume();
  updateInflateUi();
}
// The camera framing follows the surfaces' bounds; refresh them once the slider is released.
function fitMorphExtents() {
  for (const it of items) {
    if (!it.morph) continue;
    const e = NVMeshUtilities.getExtents(it.morph.buf);
    it.obj.extentsMin = e.extentsMin; it.obj.extentsMax = e.extentsMax;
    it.obj.furthestVertexFromOrigin = e.mxDx;
  }
}
function morphItem(item, t) {
  const { folded, inflated, buf } = item.morph;
  for (let k = 0; k < buf.length; k++) buf[k] = folded[k] + t * (inflated[k] - folded[k]);
  item.obj.pts = buf;
  item.obj.updateMesh(nv.gl);
}
let morphPending = false;
function setInflation(t) {
  inflation = t;
  if (morphPending) return;
  morphPending = true;
  requestAnimationFrame(() => {
    morphPending = false;
    for (const it of items) if (it.morph) morphItem(it, inflation);
    nv.updateGLVolume();
  });
}
function updateInflateUi() {
  const has = items.some((it) => it.morph);
  $('#inflate-box').classList.toggle('hidden', !has || !(currentView === 'render' || currentView === 'all'));
  $('#inflate').value = Math.round(inflation * 100);
}
$('#inflate').addEventListener('input', (e) => setInflation(e.target.value / 100));
$('#inflate').addEventListener('change', () => {
  requestAnimationFrame(() => { fitMorphExtents(); nv.updateGLVolume(); });
});

function robustRange(values, n, lo = 0.02, hi = 0.98) {
  const step = Math.max(1, Math.floor(n / 20000));
  const s = [];
  for (let i = 0; i < n; i += step) { const v = values[i]; if (Number.isFinite(v)) s.push(v); }
  s.sort((a, b) => a - b);
  if (!s.length) return [0, 1];
  return [s[Math.floor(lo * (s.length - 1))], s[Math.floor(hi * (s.length - 1))]];
}

async function addMeshLayer(meshItem, { url, name, role = 'data', entry, colormap, opacity, cal_min, cal_max }) {
  const mesh = meshItem.obj;
  const before = mesh.layers.length;
  await NVMesh.loadLayer({ url, name, opacity: opacity ?? 1, colormap: colormap ?? 'warm',
    cal_min: cal_min ?? null, cal_max: cal_max ?? null, colormapNegative: 'cool' }, mesh);
  if (mesh.layers.length === before) throw new Error(`Could not read ${entry.title}: the number of points does not match the surface.`);
  const layer = mesh.layers[mesh.layers.length - 1];
  const nVert = mesh.pts.length / 3;
  if (role === 'underlay') {
    const [a, b] = robustRange(layer.values, nVert, 0.05, 0.95);
    const r = Math.max(Math.abs(a), Math.abs(b)) || 1;
    Object.assign(layer, { colormap: 'gray', colormapInvert: true, cal_min: -2.2 * r, cal_max: 2.2 * r,
      isTransparentBelowCalMin: false, colorbarVisible: false, opacity: 1 });
  } else if (!layer.colormapLabel) {
    // FreeSurfer convention: sulc/curv are positive in sulci; show sulci dark.
    if (/(^|\.)(sulc|curv)/.test(entry.name || '') && colormap === 'gray') layer.colormapInvert = true;
    if (cal_min === undefined || cal_min === null) {
      const [a, b] = robustRange(layer.values, nVert);
      layer.cal_min = a; layer.cal_max = b > a ? b : a + 1;
    }
  } else {
    layer.colorbarVisible = false;
  }
  const child = { uid: ++uidCounter, layer, role, entry, nVert };
  meshItem.children.push(child);
  mesh.updateMesh(nv.gl);
  nv.updateGLVolume();
  return child;
}

function surfDataDefaults(entry) {
  const n = entry.name;
  if (entry.kind === 'surflabel') return { colormap: 'red', opacity: 0.8, cal_min: 0.5, cal_max: 1 };
  if (entry.kind === 'surfatlas') return { colormap: 'gray', opacity: 1 };
  if (entry.kind === 'surffunc') return { colormap: 'inferno', opacity: 1 };
  if (/thickness/.test(n)) return { colormap: 'plasma', opacity: 1, cal_min: 1, cal_max: 4 };
  if (/sulc|curv/.test(n)) return { colormap: 'gray', opacity: 1 };
  return { colormap: 'viridis', opacity: 1 };
}

async function addSurfaceData(entry, opts = {}, both = true, stale = () => false) {
  busy(true, `Finding the matching surface for ${entry.title}…`);
  let pair;
  // On top of slices use an anatomical surface; alone, the inflated one shows the data best.
  const surf = nv.volumes.length ? 'white' : 'inflated';
  try { pair = await api(`/api/pair?path=${encodeURIComponent(entry.path)}&surf=${surf}`); } finally { busy(false); }
  if (!pair.mesh) {
    toast(`No matching surface was found for "${entry.title}". Open a surface with ${pair.n_vert} points first.`, 'err', 9000);
    return;
  }
  if (stale()) return;
  let meshItem = meshItemByKey(pair.mesh.key);
  if (!meshItem) {
    const side = pair.hemi === 'L' ? 'Left hemisphere' : pair.hemi === 'R' ? 'Right hemisphere' : 'Surface';
    const where = pair.mesh.template ? `${pair.mesh.template} template` : 'this subject';
    meshItem = await addMesh({ url: pair.mesh.url, name: pair.mesh.name, key: pair.mesh.key, surf: pair.mesh.surf,
      entry: { kind: 'surface', name: pair.mesh.name, path: pair.mesh.key, title: `${side} · ${pair.mesh.surf} (${where})`,
        space: pair.mesh.template || entry.space }, sulcUrl: pair.sulc });
  }
  const url = entry.name.endsWith('.annot') || entry.name.endsWith('.label.gii')
    ? `/raw/${enc(entry.path)}`
    : `/vdata/${enc(entry.path)}.mgh?n=${pair.n_vert || 0}`;
  const name = entry.name.endsWith('.annot') || entry.name.endsWith('.gii') && entry.kind === 'surfatlas' ? entry.name : entry.name + '.mgh';
  busy(true, `Loading ${entry.title}…`);
  try {
    if (entry.kind === 'surffunc') {
      try { Object.assign(entry, await api(`/api/info?path=${encodeURIComponent(entry.path)}`)); } catch (e) { /* ignore */ }
    }
    if (stale()) { if (!meshItem.children.length) removeItem(meshItem); return; }
    await addMeshLayer(meshItem, { url, name, entry, ...surfDataDefaults(entry), ...opts });
  } finally {
    busy(false);
  }
  if (stale()) { if (items.includes(meshItem)) removeItem(meshItem); return; }
  if (both && pair.other && !items.some((it) => it.children?.some((c) => c.entry.path === pair.other))) {
    const other = await api(`/api/info?path=${encodeURIComponent(pair.other)}`);
    await addSurfaceData(other, opts, false, stale);
  }
}

// ---- opening files
async function infoFor(path) {
  return api(`/api/info?path=${encodeURIComponent(path)}`);
}

async function openEntry(entry, { add = false, opts = {}, quiet = false, gen = null } = {}) {
  const k = entry.kind;
  if (k === 'report') { openReport(entry.path, entry.name); return; }
  if (!entry.viewable) {
    if (!quiet) toast(k === 'transform' ? 'This is a spatial transform: it is used by software to move images between spaces. It is not an image to look at.'
      : 'This file type cannot be displayed. See its details on the right.');
    return;
  }
  // Smart add: overlays go on top of what is shown, if it is compatible.
  if (!add && OVERLAY_KINDS.has(k) && items.length && spaceGroup(entry.space) === baseSpace()) {
    const hasMesh = items.some((i) => i.type === 'mesh');
    const compatible = VOL_KINDS.has(k) ? nv.volumes.length > 0 : k === 'surface' ? true : hasMesh;
    if (compatible) {
      add = true;
      if (!quiet) toast('Added on top of the current view. Use "Clear" to start fresh.', '', 3500);
    }
  }
  if (!add) { if (gen === null) gen = ++generation; await clearAll(); }
  if (gen === null) gen = generation;
  const stale = () => gen !== generation;
  try {
    if (VOL_KINDS.has(k)) {
      const it = await addVolume(entry, opts);
      if (stale()) { removeItem(it); return; }
    } else if (k === 'surface') {
      const url = `/mesh/${enc(entry.path)}.gii`;
      if (meshItemByKey(entry.path)) return;
      let color = opts.color;
      if (!color && nv.volumes.length) color = /white/.test(entry.name) ? [255, 220, 0] : /pial/.test(entry.name) ? [255, 60, 60] : [0, 200, 255];
      let sulcUrl = null;
      if (/^(lh|rh)\./.test(entry.name)) sulcUrl = `/vdata/${enc(entry.path.replace(/[^/]+$/, entry.name.slice(0, 3) + 'sulc'))}.mgh`;
      const it = await addMesh({ url, name: entry.name, key: entry.path, entry, color, sulcUrl });
      if (stale()) { removeItem(it); return; }
    } else if (VDATA_KINDS.has(k)) {
      if (items.some((it) => it.children?.some((c) => c.entry.path === entry.path))) return;
      await addSurfaceData(entry, opts, !add || opts.both, stale);
    }
  } catch (e) {
    console.error(e);
    toast(`Could not open "${entry.title}": ${e.message}`, 'err', 9000);
  }
  if (!add) {
    setView(nv.volumes.length ? 'multi' : 'render');
    if (!nv.volumes.length) nv.setRenderAzimuthElevation(90, 10);
  }
  refresh();
}

let generation = 0; // bumps each time the view is replaced, so older loads stop
async function openPreset(preset) {
  const gen = ++generation;
  await clearAll();
  let first = true;
  busy(true, 'Loading…');
  try {
    for (const it of preset.items) {
      if (gen !== generation) return;
      try {
        const entry = await infoFor(it.path);
        if (gen !== generation) return;
        await openEntry(entry, { add: !first, opts: { ...it, both: false }, quiet: true, gen });
        first = false;
      } catch (e) {
        toast(`Could not open ${it.path}: ${e.message}`, 'err');
      }
    }
  } finally {
    busy(false);
  }
  if (gen !== generation) return;
  setView(preset.view === '3d' ? 'render' : (preset.view || 'multi'));
  if (preset.view === '3d') nv.setRenderAzimuthElevation(90, 10);
  refresh();
}

// ------------------------------------------------------------------ layers panel
function rangeRow(label, min, max, step, value, onInput) {
  const r = el('input', { type: 'range', min, max, step, value });
  r.addEventListener('input', () => onInput(parseFloat(r.value)));
  return el('div', { class: 'row' }, el('span', {}, label), r);
}
function cmapRow(value, onChange) {
  const s = el('select', {});
  const list = COLORMAPS.includes(value) ? COLORMAPS : [value, ...COLORMAPS];
  for (const c of list) s.append(el('option', { value: c, selected: c === value }, c));
  s.addEventListener('change', () => onChange(s.value));
  return el('div', { class: 'row' }, el('span', {}, 'Colors'), s);
}
function minmaxRow(lo, hi, onChange) {
  const a = el('input', { type: 'number', step: 'any', value: +fmtNum(lo) });
  const b = el('input', { type: 'number', step: 'any', value: +fmtNum(hi) });
  const fire = () => onChange(parseFloat(a.value), parseFloat(b.value));
  a.addEventListener('change', fire); b.addEventListener('change', fire);
  return el('div', { class: 'row', title: 'Values below the first number are dark/transparent, above the second are brightest' },
    el('span', {}, 'Range'), a, el('span', { class: 'muted' }, 'to'), b);
}

function renderLayers() {
  const box = $('#layers');
  box.innerHTML = '';
  if (!items.length) { box.append(el('p', { class: 'muted small' }, 'Nothing loaded.')); return; }
  for (const it of [...items].reverse()) {
    const isVol = it.type === 'vol';
    const obj = it.obj;
    const visible = isVol ? obj.opacity > 0 || it.hiddenOpacity === undefined : obj.visible !== false;
    const card = el('div', { class: 'layer' + (it.hiddenOpacity !== undefined || obj.visible === false ? ' off' : '') });
    const eye = el('button', { title: 'Show / hide' }, it.hiddenOpacity !== undefined || obj.visible === false ? '◌' : '●');
    eye.addEventListener('click', () => {
      if (isVol) {
        if (it.hiddenOpacity === undefined) { it.hiddenOpacity = obj.opacity; nv.setOpacity(nv.getVolumeIndexByID(obj.id), 0); }
        else { nv.setOpacity(nv.getVolumeIndexByID(obj.id), it.hiddenOpacity); it.hiddenOpacity = undefined; }
      } else {
        nv.setMeshProperty(obj.id, 'visible', obj.visible === false);
      }
      renderLayers();
    });
    const rm = el('button', { title: 'Remove' }, '✕');
    rm.addEventListener('click', () => removeItem(it));
    card.append(el('div', { class: 'head' }, eye, el('div', { class: 'name', title: it.entry.name || '' }, it.entry.title || it.entry.name), rm));
    card.append(el('div', { class: 'sub', title: it.entry.path || '' }, `${KIND_NAME[it.entry.kind] || ''}${it.entry.name ? ' · ' + it.entry.name : ''}`));
    if (isVol) {
      const idx = () => nv.getVolumeIndexByID(obj.id);
      card.append(rangeRow('Opacity', 0, 1, 0.01, it.hiddenOpacity ?? obj.opacity, (v) => {
        it.hiddenOpacity = undefined; nv.setOpacity(idx(), v);
      }));
      if (!obj.colormapLabel) {
        card.append(cmapRow(obj.colormap, (c) => { nv.setColormap(obj.id, c); }));
        card.append(minmaxRow(obj.cal_min, obj.cal_max, (a, b) => {
          if (Number.isFinite(a)) obj.cal_min = a;
          if (Number.isFinite(b)) obj.cal_max = b;
          nv.updateGLVolume();
        }));
      } else {
        card.append(el('div', { class: 'row small muted' }, 'Region colors from the atlas. Click on the image to see region names.'));
      }
      if (obj.nFrame4D > 1) card.append(el('div', { class: 'row small muted' }, `${obj.nFrame4D} time points. Use the time slider below the image.`));
    } else {
      card.append(rangeRow('Opacity', 0, 1, 0.01, obj.opacity, (v) => nv.setMeshProperty(obj.id, 'opacity', v)));
      for (const ch of it.children) card.append(renderMeshLayer(it, ch));
    }
    box.append(card);
  }
}

function renderMeshLayer(it, ch) {
  const mesh = it.obj;
  const L = ch.layer;
  const idx = () => mesh.layers.indexOf(L);
  const set = (k, v) => nv.setMeshLayerProperty(mesh.id, idx(), k, v);
  const box = el('div', { class: 'child' });
  const rm = el('button', { title: 'Remove this layer' }, '✕');
  rm.addEventListener('click', () => {
    mesh.layers.splice(idx(), 1);
    it.children = it.children.filter((c) => c !== ch);
    mesh.updateMesh(nv.gl); nv.updateGLVolume(); refresh();
  });
  box.append(el('div', { class: 'head' }, el('div', { class: 'name', style: 'font-weight:500' }, ch.entry.title), rm));
  box.append(rangeRow('Opacity', 0, 1, 0.01, L.opacity, (v) => set('opacity', v)));
  if (ch.role === 'underlay') return box;
  if (!L.colormapLabel) {
    box.append(cmapRow(L.colormap, (c) => { L.colormap = c; mesh.updateMesh(nv.gl); nv.updateGLVolume(); }));
    box.append(minmaxRow(L.cal_min, L.cal_max, (a, b) => {
      if (Number.isFinite(a)) L.cal_min = a;
      if (Number.isFinite(b)) L.cal_max = b;
      mesh.updateMesh(nv.gl); nv.updateGLVolume();
    }));
  } else {
    box.append(el('div', { class: 'row small muted' }, 'Click the brain to see region names.'));
  }
  if (L.nFrame4D > 1) {
    const s = el('select', {});
    s.append(el('option', { value: 'raw', selected: !ch.pct }, 'raw signal'));
    s.append(el('option', { value: 'pct', selected: !!ch.pct }, '% change from average'));
    s.addEventListener('change', () => setPercent(it, ch, s.value === 'pct'));
    box.append(el('div', { class: 'row', title: 'Raw signal looks mostly still. % change shows moment-to-moment fluctuations (not activation statistics).' },
      el('span', {}, 'Show'), s));
  }
  return box;
}

function setPercent(it, ch, on) {
  const L = ch.layer;
  const n = ch.nVert;
  const nf = L.nFrame4D;
  if (!ch.raw) ch.raw = Float32Array.from(L.values);
  if (on) {
    const out = new Float32Array(ch.raw.length);
    for (let v = 0; v < n; v++) {
      let m = 0;
      for (let f = 0; f < nf; f++) m += ch.raw[f * n + v];
      m /= nf;
      for (let f = 0; f < nf; f++) out[f * n + v] = m > 1e-6 ? (100 * (ch.raw[f * n + v] - m)) / m : 0;
    }
    L.values = out;
    Object.assign(L, { colormap: 'warm', colormapNegative: 'cool', useNegativeCmap: true, cal_min: 0.5, cal_max: 3,
      cal_minNeg: -3, cal_maxNeg: -0.5 });
  } else {
    L.values = ch.raw;
    const [a, b] = robustRange(L.values, n);
    Object.assign(L, { colormap: 'inferno', useNegativeCmap: false, cal_min: a, cal_max: b });
  }
  ch.pct = on;
  // apply to the other hemisphere too
  for (const other of items) {
    for (const c of other.children || []) {
      if (c !== ch && c.layer.nFrame4D === nf && !!c.pct !== on) setPercent(other, c, on);
    }
  }
  it.obj.updateMesh(nv.gl); nv.updateGLVolume();
  renderLayers();
}

function removeItem(it) {
  if (!items.includes(it)) return;
  if (it.type === 'vol') nv.removeVolume(it.obj); else nv.removeMesh(it.obj);
  items.splice(items.indexOf(it), 1);
  nv.drawScene();
  refresh();
}

// ------------------------------------------------------------------ time series
let timeTargets = [];
let nFrames = 0;
let frame = 0;
let tr = null;
let lastSeries = null;
let playing = null;

function setupTime() {
  timeTargets = [];
  for (const it of items) {
    if (it.type === 'vol' && it.obj.nFrame4D > 1 && it.entry.kind !== 'transform') {
      timeTargets.push({ n: it.obj.nFrame4D, tr: it.entry.tr, set: (f) => nv.setFrame4D(it.obj.id, f), item: it });
    }
    for (const ch of it.children || []) {
      if (ch.layer.nFrame4D > 1) {
        timeTargets.push({ n: ch.layer.nFrame4D, tr: ch.entry.tr, item: it,
          set: (f) => nv.setMeshLayerProperty(it.obj.id, it.obj.layers.indexOf(ch.layer), 'frame4D', f) });
      }
    }
  }
  const has = timeTargets.length > 0;
  $('#time').classList.toggle('hidden', !has);
  if (!has) { stopPlay(); lastSeries = null; return; }
  nFrames = Math.max(...timeTargets.map((t) => t.n));
  tr = timeTargets.find((t) => t.tr)?.tr ?? null;
  frame = Math.min(frame, nFrames - 1);
  $('#frame').max = nFrames - 1;
  $('#frame').value = frame;
  updateFrameLabel();
  if (!lastSeries) $('#plot-hint').textContent = 'Click a point in the brain to plot its signal over time.';
  drawPlot();
}
function updateFrameLabel() {
  $('#frame-label').textContent = `time point ${frame + 1} / ${nFrames}` + (tr ? `  (${(frame * tr).toFixed(1)} s)` : '');
}
let frameBusy = false;
async function setFrame(f) {
  frame = Math.max(0, Math.min(nFrames - 1, f));
  $('#frame').value = frame;
  updateFrameLabel();
  drawPlot();
  if (frameBusy) return;
  frameBusy = true;
  try { for (const t of timeTargets) await t.set(Math.min(frame, t.n - 1)); } finally { frameBusy = false; }
}
function stopPlay() {
  if (playing) clearInterval(playing);
  playing = null;
  $('#play').textContent = '▶';
}
$('#play').addEventListener('click', () => {
  if (playing) return stopPlay();
  $('#play').textContent = '❚❚';
  playing = setInterval(() => { if (!frameBusy) setFrame((frame + 1) % nFrames); }, 120);
});
$('#frame').addEventListener('input', (e) => { stopPlay(); setFrame(parseInt(e.target.value, 10)); });
$('#pct').addEventListener('change', drawPlot);

function drawPlot() {
  const c = $('#plot');
  const dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight;
  if (!W) return;
  c.width = W * dpr; c.height = H * dpr;
  const g = c.getContext('2d');
  g.scale(dpr, dpr);
  g.clearRect(0, 0, W, H);
  const padL = 56, padR = 10, padT = 8, padB = 18;
  g.font = '11px -apple-system, sans-serif';
  g.fillStyle = '#6b7280';
  g.strokeStyle = '#e5e7eb';
  g.strokeRect(padL, padT, W - padL - padR, H - padT - padB);
  const xOf = (i) => padL + (i / Math.max(1, nFrames - 1)) * (W - padL - padR);
  if (lastSeries) {
    let ys = lastSeries.values;
    const pct = $('#pct').checked;
    if (pct) {
      const m = ys.reduce((a, b) => a + b, 0) / ys.length;
      ys = ys.map((v) => (m ? (100 * (v - m)) / m : 0));
    }
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (hi === lo) { hi += 1; lo -= 1; }
    const yOf = (v) => padT + (1 - (v - lo) / (hi - lo)) * (H - padT - padB);
    g.strokeStyle = '#7c3aed';
    g.lineWidth = 1.4;
    g.beginPath();
    ys.forEach((v, i) => (i ? g.lineTo(xOf(i), yOf(v)) : g.moveTo(xOf(i), yOf(v))));
    g.stroke();
    g.fillStyle = '#6b7280';
    g.textAlign = 'right';
    g.fillText(fmtNum(hi) + (pct ? '%' : ''), padL - 4, padT + 9);
    g.fillText(fmtNum(lo) + (pct ? '%' : ''), padL - 4, H - padB);
  }
  g.textAlign = 'left';
  g.fillText(tr ? '0 s' : '1', padL, H - 4);
  g.textAlign = 'right';
  g.fillText(tr ? `${((nFrames - 1) * tr).toFixed(0)} s` : String(nFrames), W - padR, H - 4);
  g.strokeStyle = '#ef4444';
  g.lineWidth = 1;
  g.beginPath(); g.moveTo(xOf(frame), padT); g.lineTo(xOf(frame), H - padB); g.stroke();
}
$('#plot').addEventListener('click', (e) => {
  const r = e.target.getBoundingClientRect();
  const padL = 56, padR = 10;
  const f = Math.round(((e.clientX - r.left - padL) / (r.width - padL - padR)) * (nFrames - 1));
  stopPlay();
  setFrame(f);
});
new ResizeObserver(drawPlot).observe($('#plot'));

// ------------------------------------------------------------------ location / values
function nearestVertex(mesh, mm) {
  const p = mesh.pts;
  let best = -1, bd = Infinity;
  for (let i = 0; i < p.length; i += 3) {
    const dx = p[i] - mm[0], dy = p[i + 1] - mm[1], dz = p[i + 2] - mm[2];
    const d = dx * dx + dy * dy + dz * dz;
    if (d < bd) { bd = d; best = i / 3; }
  }
  return [best, Math.sqrt(bd)];
}
function labelOf(lut, v) {
  if (!lut || !lut.labels) return null;
  const i = Math.round(v) - (lut.min ?? 0);
  return lut.labels[i] ?? null;
}

function volumeValues(mm) {
  return nv.volumes.map((v) => {
    const vox = v.mm2vox(mm);
    return { value: v.getValue(vox[0], vox[1], vox[2], v.frame4D), vox };
  });
}
function handleLocation(mm) {
  if (!mm) return;
  $('#status-pos').textContent = `Position: x ${mm[0].toFixed(1)}, y ${mm[1].toFixed(1)}, z ${mm[2].toFixed(1)} mm`;
  const parts = [];
  let series = null;
  volumeValues(mm).forEach((v, i) => {
    const vol = nv.volumes[i];
    const it = items.find((x) => x.obj === vol);
    if (!vol || !it) return;
    const name = it.entry.title || vol.name;
    let lab = vol.colormapLabel ? labelOf(vol.colormapLabel, v.value) : null;
    if (lab === 'Unknown' || lab === 'Background') lab = 'no region';
    if (lab) parts.push(el('span', {}, `${name}: `, el('span', { class: 'region' }, lab.replace(/-/g, ' '))));
    else parts.push(el('span', {}, `${name}: `, el('b', {}, fmtNum(v.value))));
    if (vol.nFrame4D > 1 && it.entry.kind !== 'transform' && !series) {
      const [x, y, z] = v.vox;
      if (x >= 0 && y >= 0 && z >= 0 && x < vol.dimsRAS[1] && y < vol.dimsRAS[2] && z < vol.dimsRAS[3]) {
        const vals = [];
        for (let f = 0; f < vol.nFrame4D; f++) vals.push(vol.getValue(x, y, z, f));
        series = { values: vals, where: `voxel ${x}, ${y}, ${z}` };
      }
    }
  });
  if (mm) {
    for (const it of items) {
      if (it.type !== 'mesh' || !it.children.length || it.obj.visible === false) continue;
      const [vi, dist] = nearestVertex(it.obj, mm);
      if (vi < 0 || dist > 3) continue;
      for (const ch of it.children) {
        if (ch.role === 'underlay') continue;
        const L = ch.layer;
        const f = L.nFrame4D > 1 ? Math.min(L.frame4D || 0, L.nFrame4D - 1) : 0;
        const val = L.values[f * ch.nVert + vi];
        let lab = L.colormapLabel ? labelOf(L.colormapLabel, val) : null;
        if (L.colormapLabel && (!lab || lab === 'unknown' || lab === 'Unknown')) lab = 'no region';
        if (lab) parts.push(el('span', {}, `${ch.entry.title}: `, el('span', { class: 'region' }, lab)));
        else parts.push(el('span', {}, `${ch.entry.title}: `, el('b', {}, fmtNum(val) + (ch.entry.unit ? ' ' + ch.entry.unit : ''))));
        if (L.nFrame4D > 1 && !series) {
          const src = ch.raw || L.values;
          const vals = [];
          for (let k = 0; k < L.nFrame4D; k++) vals.push(src[k * ch.nVert + vi]);
          series = { values: vals, where: `point ${vi} of the ${it.entry.title || 'surface'}` };
        }
      }
    }
  }
  $('#status-vals').replaceChildren(...parts.flatMap((p, i) => (i ? [' · ', p] : [p])));
  if (series) {
    lastSeries = series;
    $('#plot-hint').textContent = `Signal over time at ${series.where}. Click the plot to jump to a time point.`;
    drawPlot();
  }
}
nv.onLocationChange = (data) => handleLocation(data.mm);
// In the 3D view NiiVue picks a point on double-click only; make a single click do it.
{
  let down = null;
  const cv = $('#gl');
  cv.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
  cv.addEventListener('click', (e) => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
    const dpr = nv.uiData.dpr || window.devicePixelRatio || 1;
    if (nv.inRenderTile(e.offsetX * dpr, e.offsetY * dpr) >= 0) nv.resetBriCon(e);
  });
}


// ------------------------------------------------------------------ file browser
let currentDir = '';
let selectedPath = null;
let lastPresetSubject = undefined;

async function loadDir(dir) {
  currentDir = dir;
  $('#search').value = '';
  let res;
  try { res = await api(`/api/list?dir=${encodeURIComponent(dir)}`); } catch (e) { toast(e.message, 'err'); return; }
  renderCrumbs(res.dir);
  renderFiles(res.entries);
  loadPresets(dir);
}
function renderCrumbs(dir) {
  const box = $('#crumbs');
  box.innerHTML = '';
  const parts = dir ? dir.split('/') : [];
  const rootA = el('a', {}, rootName || 'data');
  rootA.addEventListener('click', () => loadDir(''));
  box.append(rootA);
  parts.forEach((p, i) => {
    const a = el('a', {}, p);
    a.addEventListener('click', () => loadDir(parts.slice(0, i + 1).join('/')));
    box.append(el('span', { class: 'sep' }, '/'), a);
  });
}
function renderFiles(entries) {
  const ul = $('#file-list');
  ul.innerHTML = '';
  const showAll = $('#show-all').checked;
  let hidden = 0;
  for (const e of entries) {
    const isDir = e.type === 'dir';
    const useful = isDir || e.viewable || e.kind === 'report';
    if (!useful && !showAll) { hidden++; continue; }
    const kind = isDir ? 'dir' : e.kind;
    const li = el('li', { class: (useful ? '' : 'dim') + (e.path === selectedPath ? ' selected' : ''), title: isDir ? e.path : `${e.desc || ''}\n${e.name}` },
      el('div', { class: `ic k-${kind}` }, KIND_ICON[kind] || '·'),
      el('div', { class: 'txt' },
        el('div', { class: 't' }, isDir ? e.name : e.title),
        isDir ? null : el('div', { class: 'n' }, `${e.name} · ${fmtSize(e.size)}`)));
    if (!isDir && e.viewable) {
      const add = el('button', { class: 'add', title: 'Add on top of the current view' }, '＋');
      add.addEventListener('click', (ev) => { ev.stopPropagation(); select(e, li); openEntry(e, { add: true }); });
      li.append(add);
    }
    li.addEventListener('click', () => {
      if (isDir) return loadDir(e.path);
      select(e, li);
      openEntry(e);
    });
    ul.append(li);
  }
  if (hidden) ul.append(el('li', { class: 'dim small', style: 'cursor:default' }, `${hidden} other file(s) hidden (reports, tables, logs…)`));
  if (!entries.length) ul.append(el('li', { class: 'dim small' }, 'Empty folder'));
}
let lastEntries = [];
async function select(e, li) {
  selectedPath = e.path;
  document.querySelectorAll('#file-list li.selected').forEach((x) => x.classList.remove('selected'));
  li?.classList.add('selected');
  showInfo(e);
}
async function showInfo(e) {
  const box = $('#info');
  box.innerHTML = '';
  box.append(el('div', { class: 'ttl' }, e.title), el('p', { class: 'muted' }, e.desc || ''));
  let info = e;
  try { info = await api(`/api/info?path=${encodeURIComponent(e.path)}`); } catch (err) { /* keep basic */ }
  const dl = el('dl');
  const row = (k, v) => { if (v !== undefined && v !== null && v !== '') dl.append(el('dt', {}, k), el('dd', {}, String(v))); };
  row('Type', KIND_NAME[info.kind] || info.kind);
  row('File', info.name);
  row('Size', fmtSize(info.size || 0));
  if (info.shape) row('Dimensions', info.shape.slice(0, 3).join(' × ') + ' voxels');
  if (info.voxel_mm) row('Voxel size', info.voxel_mm.map((v) => v.toFixed(2)).join(' × ') + ' mm');
  if (info.n_frames > 1) row('Time points', info.n_frames);
  if (info.tr) row('Repetition time', `${info.tr} s per time point`);
  if (info.n_frames > 1 && info.tr) row('Duration', `${((info.n_frames * info.tr) / 60).toFixed(1)} min`);
  if (info.n_vert) row('Surface points', info.n_vert.toLocaleString());
  if (info.hemi) row('Hemisphere', info.hemi === 'L' ? 'Left' : 'Right');
  if (info.space) row('Space', info.space);
  row('Folder', info.path?.split('/').slice(0, -1).join('/'));
  box.append(dl);
  if (info.kind === 'report') {
    const b = el('button', { class: 'primary' }, 'Open report');
    b.addEventListener('click', () => openReport(info.path, info.name));
    box.append(b);
  }
  if (info.sidecar) {
    box.append(el('details', {}, el('summary', {}, 'Acquisition details (JSON)'), el('pre', {}, JSON.stringify(info.sidecar, null, 2))));
  }
  if (info.error) box.append(el('p', { class: 'warnline' }, info.error));
}

let searchTimer = null;
$('#search').addEventListener('input', (e) => {
  clearTimeout(searchTimer);
  const q = e.target.value.trim();
  searchTimer = setTimeout(async () => {
    if (!q) return loadDir(currentDir);
    const res = await api(`/api/search?q=${encodeURIComponent(q)}`);
    renderFiles(res.entries.map((x) => ({ ...x, title: x.title })));
  }, 250);
});
$('#show-all').addEventListener('change', () => loadDir(currentDir));

// ------------------------------------------------------------------ quick views
async function loadPresets(dir) {
  let res;
  try { res = await api(`/api/presets?dir=${encodeURIComponent(dir)}`); } catch (e) { return; }
  if (res.subject && res.subject === lastPresetSubject) return;
  lastPresetSubject = res.subject;
  const body = $('#quick-body');
  body.innerHTML = '';
  if (res.subjects) {
    $('#quick-head').textContent = `${res.subjects.length} subject(s) found. Choose one:`;
    for (const s of res.subjects) {
      const c = el('div', { class: 'qcard' }, el('div', { class: 't' }, s.name), el('div', { class: 'd' }, s.path));
      c.addEventListener('click', () => loadDir(s.path));
      body.append(c);
    }
    return;
  }
  $('#quick-head').textContent = res.subject ? `Subject ${res.subject}` : 'This folder';
  if (res.subject) {
    const back = el('a', { style: 'margin-left:8px;cursor:pointer;color:var(--accent)' }, '(other subjects)');
    back.addEventListener('click', () => loadDir(''));
    $('#quick-head').append(back);
  }
  if (!res.groups.length) {
    body.append(el('p', { class: 'muted small' }, 'No ready-made views here. Use the Files tab.'));
  }
  for (const g of res.groups) {
    const grp = el('div', { class: 'qgroup' }, el('h4', {}, g.group));
    for (const p of g.presets) {
      if (p.variants) {
        const card = el('div', { class: 'qcard static' }, el('div', { class: 't' }, p.title), el('div', { class: 'd' }, p.desc));
        const vs = el('div', { class: 'variants' });
        for (const v of p.variants) {
          const b = el('button', {}, v.label);
          b.addEventListener('click', () => openPreset(v));
          vs.append(b);
        }
        card.append(vs);
        grp.append(card);
      } else {
        const card = el('div', { class: 'qcard' }, el('div', { class: 't' }, p.title), el('div', { class: 'd' }, p.desc));
        card.addEventListener('click', () => openPreset(p));
        grp.append(card);
      }
    }
    body.append(grp);
  }
  if (res.reports?.length) {
    const grp = el('div', { class: 'qgroup' }, el('h4', {}, 'Reports'));
    for (const r of res.reports) {
      const card = el('div', { class: 'qcard' }, el('div', { class: 't' }, r.title), el('div', { class: 'd' }, 'Opens in a new window.'));
      card.addEventListener('click', () => openReport(r.path, r.title));
      grp.append(card);
    }
    body.append(grp);
  }
}

// ------------------------------------------------------------------ toolbar & misc
document.querySelectorAll('#view-buttons button').forEach((b) => b.addEventListener('click', () => setView(b.dataset.view)));
$('#btn-reset').addEventListener('click', () => {
  nv.setPan2Dxyzmm([0, 0, 0, 1]);
  nv.setRenderAzimuthElevation(90, 10);
  for (const v of nv.volumes) {
    if (!v.colormapLabel && v.robust_min !== undefined && !['prob', 'mask'].includes(items.find((i) => i.obj === v)?.entry.kind)) {
      v.cal_min = v.robust_min; v.cal_max = v.robust_max;
    }
  }
  nv.updateGLVolume();
  renderLayers();
});
$('#btn-shot').addEventListener('click', async () => {
  if (!desktop()) return nv.saveScene('brain-viewer.png');
  nv.drawScene();
  const data = nv.canvas.toDataURL('image/png');
  const saved = await desktop().save_image(data);
  if (saved) toast(`Image saved: ${saved}`);
});
$('#btn-clear').addEventListener('click', clearAll);
document.querySelectorAll('.tabs button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('.tabs button').forEach((x) => x.classList.toggle('active', x === b));
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === `tab-${b.dataset.tab}`));
}));
$('#help-btn').addEventListener('click', () => $('#help').classList.remove('hidden'));
$('#help-close').addEventListener('click', () => $('#help').classList.add('hidden'));
$('#help').addEventListener('click', (e) => { if (e.target.id === 'help') $('#help').classList.add('hidden'); });

nv.onImageLoaded = () => {
  // drag-and-dropped files
  if (appLoading > 0) return;
  if (nv.volumes.length > items.filter((i) => i.type === 'vol').length) {
    for (const v of nv.volumes) {
      if (!items.some((i) => i.obj === v)) items.push({ uid: ++uidCounter, type: 'vol', entry: { title: v.name, name: v.name, kind: 'volume' }, obj: v });
    }
    refresh();
  }
};

let rootName = null;
async function setRoot(path) {
  const r = await api('/api/root', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) });
  rootName = r.name;
  $('#folder-input').value = r.root;
  lastPresetSubject = undefined;
  await clearAll();
  await loadDir('');
}
async function chooseFolder() {
  const path = await desktop()?.choose_folder();
  if (path) {
    try { await setRoot(path); } catch (err) { toast(err.message, 'err'); }
  }
}
$('#choose-folder').addEventListener('click', chooseFolder);
$('#folder-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  try { await setRoot($('#folder-input').value.trim()); } catch (err) { toast(err.message, 'err'); }
});

// ------------------------------------------------------------------ start
const cfg = await api('/api/config');
const isDesktop = await desktopReady;
$('#choose-folder').classList.toggle('hidden', !isDesktop);
if (cfg.root) {
  rootName = cfg.name;
  $('#folder-input').value = cfg.root;
  await loadDir('');
} else if (isDesktop) {
  $('#quick-head').textContent = 'Start by choosing the folder with your data.';
  const b = el('button', { class: 'primary', style: 'margin-top:10px' }, 'Choose a folder…');
  b.addEventListener('click', chooseFolder);
  $('#quick-body').replaceChildren(b);
} else {
  $('#quick-head').textContent = 'Type the path of your data folder at the top and press Open.';
  $('#folder-input').focus();
}
refresh();
window.nv = nv; // handy for debugging in the browser console
window.viewerItems = items;
window.viewer = { openEntry, openPreset, clearAll };
