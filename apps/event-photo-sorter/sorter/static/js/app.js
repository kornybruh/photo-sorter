let currentFile = null;
let cooldownUntil = 0;
let bulkMode = false;
let bulkSelected = new Set();
const preloadedUrls = new Set();
let mySection = 1, mySections = 1;
let isHost = false;
let setupModalInstance = null;
let welcomeModalInstance = null;

// ---------- small helpers ----------
function icon(name, cls = 'ico ico-sm') {
  return `<svg class="${cls}"><use href="#i-${name}"/></svg>`;
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

// ---------- theme (dark-first, like GGF Studio) ----------
function applyTheme(theme) {
  theme = theme === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', theme);
  document.documentElement.setAttribute('data-bs-theme', theme);
  // the button shows what you'd switch TO
  document.getElementById('themeIcon').setAttribute('href', theme === 'light' ? '#i-moon' : '#i-sun');
  document.getElementById('themeText').textContent = theme === 'light' ? 'Dark' : 'Light';
  localStorage.setItem('theme', theme);
}
function toggleTheme() {
  const cur = document.documentElement.getAttribute('data-theme') || 'dark';
  applyTheme(cur === 'light' ? 'dark' : 'light');
}
applyTheme(document.documentElement.getAttribute('data-theme') || 'dark');

// ---------- collapsible sidebar ----------
function toggleSidebar() {
  const el = document.getElementById('appLayout');
  const collapsed = !el.classList.contains('sidebar-collapsed');
  el.classList.toggle('sidebar-collapsed', collapsed);
  localStorage.setItem('sidebarCollapsed', collapsed ? '1' : '');
}
if (localStorage.getItem('sidebarCollapsed')) document.getElementById('appLayout').classList.add('sidebar-collapsed');

// ---------- multiplayer: server-assigned player numbers ----------
function getClientId() {
  let id = localStorage.getItem('clientId');
  if (!id) {
    id = (crypto.randomUUID ? crypto.randomUUID() :
      'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
        const r = Math.random() * 16 | 0;
        return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
      }));
    localStorage.setItem('clientId', id);
  }
  return id;
}

async function joinRoom(requestedSections) {
  const body = {client_id: getClientId()};
  if (requestedSections !== undefined) body.requested_sections = requestedSections;
  const r = await api('/api/join', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  });
  // only ever upgrade isHost, never downgrade it based on a later poll --
  // request.remote_addr can vary slightly between requests on machines with
  // multiple network adapters/VPNs, and letting a later poll flip a real
  // host back to false made the host-only controls silently disappear
  if (r.is_host) isHost = true;
  if (!r.room_full) {
    mySection = r.section; mySections = r.sections;
  }
  return r;
}

async function bootMultiplayer() {
  const r = await joinRoom();
  if (r.room_full) {
    new bootstrap.Modal(document.getElementById('roomFullModal')).show();
    return;
  }
  updateSectionBadge();
  document.getElementById('clearAllBtn').classList.toggle('d-none', !isHost);
  if (isHost) {
    document.getElementById('setupSections').value = mySections;
    setupModalInstance = new bootstrap.Modal(document.getElementById('setupModal'));
    setupModalInstance.show();
  } else if (mySections > 1) {
    document.getElementById('welcomePlayerLabel').textContent = `Player ${mySection} of ${mySections}`;
    welcomeModalInstance = new bootstrap.Modal(document.getElementById('welcomeModal'));
    welcomeModalInstance.show();
  } else {
    refreshState();
  }
}

function retryJoin() {
  const el = bootstrap.Modal.getInstance(document.getElementById('roomFullModal'));
  if (el) el.hide();
  bootMultiplayer();
}

async function confirmSetup(forcedSections) {
  let sections = forcedSections !== undefined
    ? forcedSections
    : parseInt(document.getElementById('setupSections').value, 10) || 1;
  sections = Math.max(1, Math.min(16, sections));
  await joinRoom(sections);  // saves server-side, never errors -- reassigns anyone who no longer fits
  if (setupModalInstance) setupModalInstance.hide();
  updateSectionBadge();
  refreshState();
}

function confirmWelcome() {
  if (welcomeModalInstance) welcomeModalInstance.hide();
  refreshState();
}

function updateSectionBadge() {
  const el = document.getElementById('sectionBadge');
  if (mySections > 1) {
    el.textContent = `P${mySection}/${mySections}`;
    el.classList.remove('d-none');
  } else {
    el.classList.add('d-none');
    document.getElementById('myProgressBadge').classList.add('d-none');
    document.getElementById('sideMineRow').classList.add('d-none');
  }
}

function updateMyProgress(reviewed, total) {
  const el = document.getElementById('myProgressBadge');
  const row = document.getElementById('sideMineRow');
  if (mySections <= 1 || total === undefined) {
    el.classList.add('d-none');
    row.classList.add('d-none');
    return;
  }
  const pct = total ? Math.round((reviewed / total) * 100) : 0;
  el.innerHTML = `${icon('user', 'ico ico-xs')} Player ${mySection} <span class="mono">${reviewed}/${total}</span>`;
  el.classList.remove('d-none');
  row.classList.remove('d-none');
  document.getElementById('sideMineFill').style.width = pct + '%';
  document.getElementById('sideMineVal').textContent = pct + '%';
}

// ---------- resizable main preview (+/- buttons) ----------
function applyPhotoSize(vh) {
  vh = Math.max(30, Math.min(85, vh));
  document.documentElement.style.setProperty('--photo-h', vh + 'vh');
  localStorage.setItem('photoH', vh);
}
function changePhotoSize(delta) {
  const cur = parseInt(localStorage.getItem('photoH'), 10) || 58;
  applyPhotoSize(cur + delta);
}
applyPhotoSize(parseInt(localStorage.getItem('photoH'), 10) || 58);

// ---------- layout switcher ----------
// panel:  photo in the middle, categories in a right-hand panel (default)
// top:    categories strip above the photo
// bottom: categories strip below the photo
const LAYOUT_MODES = ['panel', 'top', 'bottom'];
const LAYOUT_LABELS = {panel: 'Panel', top: 'Top', bottom: 'Bottom'};
function applyLayout(mode) {
  if (!LAYOUT_MODES.includes(mode)) mode = 'panel';
  const el = document.getElementById('layoutFlex');
  el.classList.remove(...LAYOUT_MODES.map(m => 'layout-' + m));
  el.classList.add('layout-' + mode);
  localStorage.setItem('layout', mode);
  document.getElementById('layoutLabel').textContent = LAYOUT_LABELS[mode];
}
function toggleLayout() {
  const cur = localStorage.getItem('layout') || 'panel';
  const next = LAYOUT_MODES[(LAYOUT_MODES.indexOf(cur) + 1) % LAYOUT_MODES.length];
  applyLayout(next);
  const labels = {panel: 'categories panel on the right', top: 'categories above the photo', bottom: 'categories below the photo'};
  setStatus(`Layout: ${labels[next]}`);
}
// stored under a new key on purpose, so everyone lands on the new panel layout once
applyLayout(localStorage.getItem('layout') || 'panel');

// ---------- resizable bulk-mode thumbnails (+/- buttons) ----------
function applyBulkThumbSize(w) {
  w = Math.max(60, Math.min(260, w));
  const h = Math.round(w * 0.82);
  document.documentElement.style.setProperty('--bulk-thumb-w', w + 'px');
  document.documentElement.style.setProperty('--bulk-thumb-h', h + 'px');
  localStorage.setItem('bulkThumbW', w);
}
function changeBulkThumbSize(delta) {
  const cur = parseInt(localStorage.getItem('bulkThumbW'), 10) || 110;
  applyBulkThumbSize(cur + delta);
}
applyBulkThumbSize(parseInt(localStorage.getItem('bulkThumbW'), 10) || 110);

// ---------- resizable categories panel (drag its left edge) ----------
function applyPanelWidth(px) {
  px = Math.max(240, Math.min(Math.max(320, window.innerWidth * 0.5), px));
  document.documentElement.style.setProperty('--panel-w', px + 'px');
  localStorage.setItem('panelW', px);
}

function initSideResize() {
  const saved = parseInt(localStorage.getItem('panelW'), 10);
  if (Number.isFinite(saved)) applyPanelWidth(saved);

  const handle = document.getElementById('sideResizeHandle');
  const flexEl = document.getElementById('layoutFlex');
  let dragging = false;

  function pointerX(e) { return e.touches ? e.touches[0].clientX : e.clientX; }

  function onStart(e) {
    dragging = true;
    handle.classList.add('dragging-active');
    document.body.style.cursor = 'ew-resize';
    e.preventDefault();
  }
  function onMove(e) {
    if (!dragging) return;
    const rect = flexEl.getBoundingClientRect();
    applyPanelWidth(rect.right - pointerX(e));
    e.preventDefault();
  }
  function onEnd() {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove('dragging-active');
    document.body.style.cursor = '';
  }

  handle.addEventListener('mousedown', onStart);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onEnd);
  handle.addEventListener('touchstart', onStart, {passive: false});
  window.addEventListener('touchmove', onMove, {passive: false});
  window.addEventListener('touchend', onEnd);
}

// ---------- resizable category strip (drag the handle up/down) ----------
function applyStripSize(thumbH) {
  thumbH = Math.max(50, Math.min(240, thumbH));
  const cardW = Math.round(thumbH * 1.35 + 20);
  document.documentElement.style.setProperty('--cat-thumb-h', thumbH + 'px');
  document.documentElement.style.setProperty('--cat-card-w', cardW + 'px');
  localStorage.setItem('stripThumbH', thumbH);
}

function initStripResize() {
  const saved = parseInt(localStorage.getItem('stripThumbH'), 10);
  applyStripSize(Number.isFinite(saved) ? saved : 90);

  const handle = document.getElementById('stripResizeHandle');
  let dragging = false, startY = 0, startH = 90;

  function pointerY(e) { return e.touches ? e.touches[0].clientY : e.clientY; }

  function onStart(e) {
    dragging = true;
    startY = pointerY(e);
    startH = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--cat-thumb-h'), 10) || 90;
    e.preventDefault();
  }
  function onMove(e) {
    if (!dragging) return;
    const delta = pointerY(e) - startY;
    applyStripSize(startH + delta);
  }
  function onEnd() { dragging = false; }

  handle.addEventListener('mousedown', onStart);
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onEnd);
  handle.addEventListener('touchstart', onStart, {passive: false});
  window.addEventListener('touchmove', onMove, {passive: false});
  window.addEventListener('touchend', onEnd);
}

// ---------- live category sync: pick up categories/people created by others ----------
function startCategoryAutoSync() {
  setInterval(async () => {
    if (document.hidden) return;
    // re-confirm our own player number every tick -- if the host changed
    // the room size, our cached mySection/mySections would otherwise stay
    // stale forever (this used to require reloading the page to pick up)
    const joinResult = await joinRoom();
    if (joinResult.room_full) {
      bootstrap.Modal.getOrCreateInstance(document.getElementById('roomFullModal')).show();
      return;
    }
    updateSectionBadge();
    const s = await api(`/api/state?${partitionParams()}`);
    updateProgressBar(s.reviewed, s.total);
    updateMyProgress(s.section_reviewed, s.section_total);
    renderStrip(s.categories);
  }, 3000);
}

// ---------- multiplayer progress modal (polls every 2s while open) ----------
const SECTION_COLORS = ['#38bdf8', '#f472b6', '#facc15', '#4ade80', '#a78bfa',
                         '#fb923c', '#f87171', '#2dd4bf', '#60a5fa', '#e879f9',
                         '#fbbf24', '#34d399', '#c084fc', '#fda4af', '#a3e635', '#7dd3fc'];
let mpInterval = null;
let serverLanUrl = null;

async function getServerLanUrl() {
  if (serverLanUrl) return serverLanUrl;
  const r = await api('/api/server_info');
  serverLanUrl = r.lan_url;
  return serverLanUrl;
}

async function copyMpLanUrl() {
  const el = document.getElementById('mpLanUrlInput');
  el.select();
  navigator.clipboard && navigator.clipboard.writeText(el.value);
}

document.getElementById('multiplayerModal').addEventListener('shown.bs.modal', async () => {
  const url = await getServerLanUrl();
  document.getElementById('mpLanUrlInput').value = url;
  const canvas = document.getElementById('mpQrCanvas');
  if (window.QRCode) {
    QRCode.toCanvas(canvas, url, {width: 140, margin: 1}, (err) => {
      if (err) console.error('QR code generation failed:', err);
    });
  } else {
    console.error('QRCode library did not load -- check network/CDN access');
  }
  refreshMultiplayer();
  mpInterval = setInterval(refreshMultiplayer, 2000);
});
document.getElementById('multiplayerModal').addEventListener('hidden.bs.modal', () => {
  if (mpInterval) clearInterval(mpInterval);
  mpInterval = null;
});

async function refreshMultiplayer() {
  const hostControls = document.getElementById('mpHostControls');
  hostControls.classList.toggle('d-none', !isHost);
  document.getElementById('mpCurrentSize').textContent = mySections;

  const r = await api(`/api/sections_progress?sections=${mySections}`);
  const grandPct = r.grand_total ? Math.round((r.grand_reviewed / r.grand_total) * 100) : 0;
  document.getElementById('mpGrandLabel').textContent = `${r.grand_reviewed} / ${r.grand_total} (${grandPct}%)`;

  const segBar = document.getElementById('mpSegmentedBar');
  const cards = document.getElementById('mpCards');
  segBar.innerHTML = '';
  cards.innerHTML = '';

  for (const s of r.sections) {
    const color = SECTION_COLORS[(s.section - 1) % SECTION_COLORS.length];
    const pct = s.total ? Math.round((s.reviewed / s.total) * 100) : 0;
    const shareOfGrand = r.grand_total ? (s.reviewed / r.grand_total) * 100 : 0;

    const seg = document.createElement('div');
    seg.className = 'seg';
    seg.style.width = shareOfGrand + '%';
    seg.style.background = color;
    seg.title = `Section ${s.section}: ${s.reviewed}/${s.total} (${pct}%)`;
    seg.textContent = shareOfGrand > 8 ? s.reviewed : '';
    segBar.appendChild(seg);

    const isMe = s.section === mySection;
    const youTag = isMe ? '<span class="mp-you">you</span>' : '';
    const card = document.createElement('div');
    card.className = 'mp-card' + (isMe ? ' is-me' : '');
    card.style.setProperty('--seat', color);
    const kickBtn = (isHost && !isMe)
      ? `<button class="btn btn-danger-ghost btn-sm w-100" onclick="kickPlayer(${s.section})">${icon('user-x')}Kick</button>`
      : '';
    card.innerHTML = `
      <div class="mp-card-head"><span class="mp-swatch"></span>Player ${s.section}${youTag}</div>
      <div class="mp-stat">${s.reviewed} / ${s.total} &middot; ${pct}%</div>
      <div class="mp-bar-wrap"><div class="mp-bar-fill" style="width:${pct}%"></div></div>
      <div class="mp-current">${s.current ? escapeHtml(s.current) : 'all done'}</div>
      ${kickBtn}
    `;
    cards.appendChild(card);
  }

  if (r.sections.length <= 1) {
    const hint = document.createElement('div');
    hint.className = 'hint mp-hint';
    hint.innerHTML = isHost
      ? 'Solo mode right now — use <b>Refresh</b> above and set "how many people total" to add more players.'
      : 'Solo mode right now — ask whoever is running the server to add more players.';
    cards.appendChild(hint);
  }
}

async function kickPlayer(section) {
  if (!confirm(`Kick whoever is in section ${section}? They'll be reassigned to a new slot automatically -- no action needed on their end.`)) return;
  await api('/api/kick', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({section})
  });
  refreshMultiplayer();
}

function partitionParams() {
  return `section=${mySection}&sections=${mySections}`;
}

// ---------- settings ----------
function getCooldownMs() {
  const v = parseInt(localStorage.getItem('cooldownMs'), 10);
  return Number.isFinite(v) ? v : 100;
}
function saveSettings() {
  const v = parseInt(document.getElementById('cooldownInput').value, 10);
  localStorage.setItem('cooldownMs', Number.isFinite(v) ? v : 100);
}
function copyLanUrl() {
  const el = document.getElementById('lanUrlInput');
  el.select();
  navigator.clipboard && navigator.clipboard.writeText(el.value);
}

// ---------- click-cooldown guard ----------
function canAct() {
  const now = performance.now();
  const cd = getCooldownMs();
  if (now < cooldownUntil) return false;
  cooldownUntil = now + cd;
  flashCooldown(cd);
  return true;
}
function flashCooldown(ms) {
  if (ms <= 0) return;
  document.querySelectorAll('.toolbar .btn, .cat-card').forEach(el => el.classList.add('is-cooling'));
  setTimeout(() => {
    document.querySelectorAll('.toolbar .btn, .cat-card').forEach(el => el.classList.remove('is-cooling'));
  }, ms);
}

let connectionFailures = 0;
let hostGoneModalInstance = null;

function setConnDot(ok) {
  document.getElementById('connDot').className = 'status-dot ' + (ok ? 'online' : 'offline');
  document.getElementById('connText').textContent = ok ? 'Online' : 'Offline';
}

function onConnectionOk() {
  connectionFailures = 0;
  setConnDot(true);
  if (hostGoneModalInstance) hostGoneModalInstance.hide();
}

function onConnectionFail() {
  connectionFailures++;
  setConnDot(false);
  if (connectionFailures >= 2) {
    hostGoneModalInstance = bootstrap.Modal.getOrCreateInstance(document.getElementById('hostGoneModal'));
    hostGoneModalInstance.show();
  }
}

async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (err) {
    onConnectionFail();
    throw err;
  }
  if (!res.ok && res.status >= 500) {
    onConnectionFail();
    throw new Error(`server error ${res.status}`);
  }
  onConnectionOk();
  return res.json();
}

function retryConnection() {
  refreshState().catch(() => {});
}
async function apiPost(path, body) {
  return api(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({...body, section: mySection, sections: mySections})
  });
}

// status pill in the top bar: messages light up, then settle back to "Ready"
let statusResetTimer = null;
function setStatus(text, sticky) {
  const el = document.getElementById('statusBar');
  const pill = el.closest('.system-status-pill');
  el.textContent = text;
  el.title = text;
  pill.classList.add('flash');
  clearTimeout(statusResetTimer);
  if (!sticky) {
    statusResetTimer = setTimeout(() => {
      el.textContent = 'Ready'; el.title = '';
      pill.classList.remove('flash');
    }, 4000);
  }
}

function updateProgressBar(reviewed, total) {
  const pct = total ? Math.round((reviewed / total) * 100) : 0;
  document.getElementById('progressBarFill').style.width = pct + '%';
  document.getElementById('progressBarPct').textContent = `${reviewed}/${total} · ${pct}%`;
  document.getElementById('sideEventFill').style.width = pct + '%';
  document.getElementById('sideEventVal').textContent = pct + '%';
}

async function refreshState() {
  const s = await api(`/api/state?${partitionParams()}`);
  updateProgressBar(s.reviewed, s.total);
  updateSectionBadge();
  updateMyProgress(s.section_reviewed, s.section_total);
  currentFile = s.current;
  const img = document.getElementById('photo');
  const doneMsg = document.getElementById('doneMsg');
  if (s.current) {
    img.classList.remove('d-none');
    doneMsg.classList.add('d-none');
    img.src = `/api/photo/${encodeURIComponent(s.current)}?size=1600`;
    document.getElementById('crumbFile').textContent = s.current;
    loadPhotoDetails(s.current);
  } else {
    img.classList.add('d-none');
    doneMsg.classList.remove('d-none');
    document.getElementById('crumbFile').textContent = 'done';
    setStatus('Done! Progress saved.', true);
    document.getElementById('photoDetails').innerHTML = '';
  }
  renderStrip(s.categories);
  preloadUpcoming(s.upcoming || []);
  if (bulkMode) loadBulkGrid();
}

function formatBytes(n) {
  if (!n) return null;
  return n > 1024 * 1024 ? (n / 1024 / 1024).toFixed(1) + ' MB' : Math.round(n / 1024) + ' KB';
}

async function loadPhotoDetails(fname) {
  const el = document.getElementById('photoDetails');
  const info = await api(`/api/photo_info/${encodeURIComponent(fname)}`);
  const chips = [];
  if (info.date) chips.push(`${icon('calendar')}${escapeHtml(info.date)}`);
  if (info.width && info.height) chips.push(`${icon('ratio')}${info.width}&times;${info.height}`);
  const sizeStr = formatBytes(info.size_bytes);
  if (sizeStr) chips.push(`${icon('disk')}${sizeStr}`);
  if (info.camera) chips.push(`${icon('camera')}${escapeHtml(info.camera)}`);
  if (info.iso) chips.push(`ISO ${info.iso}`);
  if (info.exposure) chips.push(info.exposure);
  if (info.fnumber) chips.push(info.fnumber);
  if (info.focal_length) chips.push(info.focal_length);
  el.innerHTML = chips.map(c => `<span>${c}</span>`).join('');
}

function preloadUpcoming(upcoming) {
  for (const fname of upcoming) {
    const url = `/api/photo/${encodeURIComponent(fname)}?size=1600`;
    if (preloadedUrls.has(url)) continue;
    preloadedUrls.add(url);
    const img = new Image();
    img.src = url;
  }
}

function categoryLabel(name) {
  if (name.startsWith('people_')) return '#' + name.split('_')[1];
  if (name === 'atmosphere') return 'Atmosphere';
  return name;
}

function buildCategoryCard(c) {
  const card = document.createElement('div');
  card.className = 'cat-card';
  card.onclick = (e) => {
    if (e.target.closest('.mini-btns')) return;
    if (bulkMode) bulkAssignToCategory(c.name);
    else assign(c.name);
  };
  card.addEventListener('mouseenter', (e) => showHoverPreview(c.thumb, e));
  card.addEventListener('mousemove', positionHoverPreview);
  card.addEventListener('mouseleave', hideHoverPreview);
  // touchscreens have no hover -- hold the card to preview it instead of tapping straight through
  let touchPreviewTimer = null, touchPreviewShown = false;
  card.addEventListener('touchstart', (e) => {
    touchPreviewShown = false;
    const t = e.touches[0];
    touchPreviewTimer = setTimeout(() => {
      touchPreviewShown = true;
      showHoverPreview(c.thumb, {clientX: t.clientX, clientY: t.clientY});
    }, 400);
  }, {passive: true});
  card.addEventListener('touchmove', () => clearTimeout(touchPreviewTimer));
  card.addEventListener('touchend', (e) => {
    clearTimeout(touchPreviewTimer);
    hideHoverPreview();
    if (touchPreviewShown) e.preventDefault();  // long-press previewed it, don't also fire the tap
  });
  card.addEventListener('dragover', (e) => { e.preventDefault(); card.classList.add('drag-over'); });
  card.addEventListener('dragleave', () => card.classList.remove('drag-over'));
  card.addEventListener('drop', (e) => {
    e.preventDefault(); card.classList.remove('drag-over');
    if (e.dataTransfer.getData('text/plain') === 'current-photo') assign(c.name);
  });

  const thumbHtml = c.thumb
    ? `<img src="/api/photo/${encodeURIComponent(c.thumb)}?size=200" loading="lazy">`
    : `<div class="noimg">${icon('image', 'ico ico-lg')}</div>`;

  card.innerHTML = `
    ${thumbHtml}
    <div class="cat-meta"><span class="cat-name"></span><span class="cat-count"></span></div>
    <div class="mini-btns">
      <button class="icon-btn" onclick="openFolder('${escapeJs(c.name)}')" title="Open in Explorer">${icon('folder')}</button>
      <button class="icon-btn" onclick="renameCategory('${escapeJs(c.name)}')" title="Rename">${icon('pencil')}</button>
      <button class="icon-btn danger" onclick="deleteCategory('${escapeJs(c.name)}')" title="Delete whole category (back to unsorted)">${icon('trash')}</button>
    </div>`;

  const nameEl = card.querySelector('.cat-name');
  nameEl.textContent = categoryLabel(c.name);
  nameEl.title = c.name;
  const labelEl = card.querySelector('.cat-count');
  labelEl.textContent = c.count;

  return {el: card, labelEl, thumb: c.thumb, count: c.count};
}

let stripState = {};       // category name -> {el, labelEl, thumb, count}
let stripOrderCache = [];  // category names, in display order

function renderStrip(categories) {
  const outer = document.getElementById('stripOuter');
  const select = document.getElementById('bulkCategorySelect');

  select.innerHTML = '';
  for (const c of categories) {
    const opt = document.createElement('option');
    opt.value = c.name; opt.textContent = categoryLabel(c.name);
    select.appendChild(opt);
  }

  document.getElementById('catCount').textContent = categories.length ? categories.length : '';
  if (!categories.length) {
    if (stripOrderCache.length !== 0 || !outer.children.length) {
      outer.innerHTML = '<div class="strip-empty">No categories yet — hit <b>New</b> to make your first one.</div>';
    }
    stripOrderCache = [];
    stripState = {};
    return;
  }

  const newOrder = categories.map(c => c.name);
  const sameShape = newOrder.length === stripOrderCache.length &&
                     newOrder.every((n, i) => n === stripOrderCache[i]);

  if (sameShape) {
    // nothing was added/removed/reordered -- patch only what changed,
    // in place, so nothing flickers
    for (const c of categories) {
      const prev = stripState[c.name];
      if (!prev) continue;
      if (prev.count !== c.count) {
        prev.labelEl.textContent = c.count;
        prev.count = c.count;
      }
      if (prev.thumb !== c.thumb && c.thumb) {
        const imgEl = prev.el.querySelector('img');
        const url = `/api/photo/${encodeURIComponent(c.thumb)}?size=200`;
        if (imgEl) {
          imgEl.src = url;
        } else {
          const noimg = prev.el.querySelector('.noimg');
          if (noimg) noimg.outerHTML = `<img src="${url}" loading="lazy">`;
        }
        prev.thumb = c.thumb;
      }
    }
    return;
  }

  // categories were added/removed/reordered -- rebuild (rare, so any
  // flicker here is acceptable; routine picks stay on the fast path above)
  const scrollPos = outer.scrollLeft;
  outer.innerHTML = '';
  stripState = {};
  stripOrderCache = newOrder;
  for (const c of categories) {
    const card = buildCategoryCard(c);
    outer.appendChild(card.el);
    stripState[c.name] = card;
  }
  outer.scrollLeft = scrollPos;
}

function escapeJs(s) { return s.replace(/'/g, "\\'"); }

// ---------- hover preview ----------
function showHoverPreview(thumbFile, e) {
  if (!thumbFile) return;
  const box = document.getElementById('hoverPreview');
  document.getElementById('hoverPreviewImg').src = `/api/photo/${encodeURIComponent(thumbFile)}?size=500`;
  box.style.display = 'block';
  positionHoverPreview(e);
}
function positionHoverPreview(e) {
  // flip to the cursor's left / top when it would run off-screen -- the
  // categories panel sits on the right edge, so this matters a lot there
  const box = document.getElementById('hoverPreview');
  const w = box.offsetWidth || 340, h = box.offsetHeight || 340, gap = 20;
  let x = e.clientX + gap, y = e.clientY + gap;
  if (x + w > window.innerWidth - 8) x = e.clientX - gap - w;
  if (y + h > window.innerHeight - 8) y = window.innerHeight - 8 - h;
  box.style.left = Math.max(8, x) + 'px';
  box.style.top = Math.max(8, y) + 'px';
}
function hideHoverPreview() {
  document.getElementById('hoverPreview').style.display = 'none';
}

// ---------- lightbox ----------
function openLightbox() {
  if (!currentFile) return;
  document.getElementById('lightboxImg').src = `/api/photo/${encodeURIComponent(currentFile)}?size=2400`;
  new bootstrap.Modal(document.getElementById('lightboxModal')).show();
}

// ---------- drag and drop of the current photo ----------
document.getElementById('photo').addEventListener('dragstart', (e) => {
  e.dataTransfer.setData('text/plain', 'current-photo');
});

// ---------- actions ----------
async function assign(category) {
  if (!currentFile || !canAct()) return;
  await apiPost('/api/assign', {category});
  await refreshState();
}

async function customCategory() {
  const name = prompt('Category / folder name:');
  if (!name) return;
  if (bulkMode) {
    // bulkAssignToCategory does its own cooldown check -- don't also
    // consume it here, or the second check fails right after the first
    await bulkAssignToCategory(name);
    return;
  }
  if (!canAct()) return;
  await apiPost('/api/assign', {category: name});
  await refreshState();
}

async function skip() {
  if (!canAct()) return;
  await apiPost('/api/skip', {});
  await refreshState();
}

async function undo() {
  if (!canAct()) return;
  await apiPost('/api/undo', {});
  await refreshState();
}

async function renameCategory(oldName) {
  const newName = prompt('Edit the name and press OK:', oldName);
  if (!newName || newName === oldName) return;
  await api('/api/rename', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({old: oldName, new: newName})
  });
  await refreshState();
}

async function deleteCategory(category) {
  if (!confirm(`Delete the whole "${category}" category? Every photo in it goes back to unsorted.`)) return;
  await api('/api/delete_category', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({category})
  });
  await refreshState();
}

async function openFolder(category) {
  await api('/api/open_folder', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({category})
  });
}

async function syncFromDisk() {
  const r = await api('/api/sync', {method: 'POST'});
  setStatus(r.changed ? 'Synced -- some photos went back into the queue.' : 'Sync: nothing to reconcile, all good.');
  await refreshState();
}

async function clearAll() {
  if (!canAct()) return;
  if (!confirm('Clear EVERYTHING? This wipes every sorted folder and all progress for the whole event -- for everyone, on every device. Only the copies get deleted, your original photos are safe. This cannot be undone.')) return;
  const r = await api('/api/clear_all', {method: 'POST'});
  if (r.ok === false) {
    setStatus(r.error || 'Clear All is only allowed from the host machine.');
    return;
  }
  await refreshState();
}

// ---------- bulk mode ----------
function toggleBulkMode() {
  bulkMode = !bulkMode;
  document.getElementById('singleView').classList.toggle('d-none', bulkMode);
  document.getElementById('bulkView').classList.toggle('d-none', !bulkMode);
  document.getElementById('singleModeBtn').classList.toggle('active', !bulkMode);
  document.getElementById('bulkModeBtn').classList.toggle('active', bulkMode);
  document.getElementById('stageTitle').textContent = bulkMode ? 'Bulk select' : 'One by one';
  document.getElementById('stageHint').textContent = bulkMode
    ? 'Tap or press-and-drag to select, then click a category'
    : 'Click a category, or drag the photo onto one';
  if (bulkMode) loadBulkGrid();
}
function setBulkMode(on) {
  if (bulkMode !== on) toggleBulkMode();
}

async function loadBulkGrid() {
  const r = await api(`/api/undecided_list?limit=200&${partitionParams()}`);
  const grid = document.getElementById('bulkGrid');
  grid.innerHTML = '';
  bulkSelected.clear();
  updateBulkSelectedCount();
  for (const fname of r.files) {
    const wrap = document.createElement('div');
    wrap.className = 'bulk-thumb';
    wrap.dataset.fname = fname;
    wrap.innerHTML = `<img src="/api/photo/${encodeURIComponent(fname)}?size=220" loading="lazy" onclick="toggleBulkSelect('${escapeJs(fname)}')">`;
    grid.appendChild(wrap);
  }
  if (!r.files.length) {
    grid.innerHTML = '<div class="strip-empty">Nothing left to sort in your section right now.</div>';
  }
}

function toggleBulkSelect(fname) {
  const el = document.querySelector(`.bulk-thumb[data-fname="${CSS.escape(fname)}"]`);
  if (bulkSelected.has(fname)) {
    bulkSelected.delete(fname);
    el && el.classList.remove('selected');
  } else {
    bulkSelected.add(fname);
    el && el.classList.add('selected');
  }
  updateBulkSelectedCount();
}

function updateBulkSelectedCount() {
  document.getElementById('bulkSelectedCount').textContent = `${bulkSelected.size} selected`;
}

function deselectAllBulk() {
  for (const fname of bulkSelected) {
    const el = document.querySelector(`.bulk-thumb[data-fname="${CSS.escape(fname)}"]`);
    el && el.classList.remove('selected');
  }
  bulkSelected.clear();
  updateBulkSelectedCount();
}

// ---------- press-and-drag multi-select (touch and mouse, like Photos/Gallery) ----------
function setupBulkDragSelect() {
  const grid = document.getElementById('bulkGrid');
  const box = document.getElementById('bulkSelectionBox');
  const LONG_PRESS_MS = 220;
  let pressTimer = null;
  let dragging = false;
  let dragMode = 'add';
  let startX = 0, startY = 0;
  let dragStartSelection = new Set();  // snapshot of what was selected before this drag

  function updateBox(curX, curY) {
    const left = Math.min(startX, curX), top = Math.min(startY, curY);
    const right = Math.max(startX, curX), bottom = Math.max(startY, curY);
    box.style.left = left + 'px';
    box.style.top = top + 'px';
    box.style.width = (right - left) + 'px';
    box.style.height = (bottom - top) + 'px';

    // true marquee semantics: whatever the rectangle currently overlaps is
    // selected (or deselected, in remove mode) on top of whatever was
    // already selected before the drag started -- shrinking the box lets
    // go of items it no longer covers, same as Photos/Gallery apps
    document.querySelectorAll('.bulk-thumb').forEach((el) => {
      const r = el.getBoundingClientRect();
      const overlaps = !(r.right < left || r.left > right || r.bottom < top || r.top > bottom);
      const fname = el.dataset.fname;
      const wasSelected = dragStartSelection.has(fname);
      const shouldSelect = dragMode === 'add' ? (wasSelected || overlaps) : (wasSelected && !overlaps);
      if (shouldSelect && !bulkSelected.has(fname)) {
        bulkSelected.add(fname);
        el.classList.add('selected');
      } else if (!shouldSelect && bulkSelected.has(fname)) {
        bulkSelected.delete(fname);
        el.classList.remove('selected');
      }
    });
    updateBulkSelectedCount();
  }

  let activePointerId = null;

  grid.addEventListener('pointerdown', (e) => {
    const thumb = e.target.closest('.bulk-thumb');
    if (!thumb) return;
    startX = e.clientX; startY = e.clientY;
    const pointerId = e.pointerId;
    pressTimer = setTimeout(() => {
      // only capture once a long-press drag actually starts: keeps every
      // event for this finger/cursor routed to the grid even once it strays
      // outside the grid's box (otherwise dragging near the edge hands
      // control back to the browser and it starts scrolling again). Capturing
      // on pointerdown instead made Chrome retarget the plain click to the
      // grid, so a quick tap on a thumbnail never selected it.
      try { grid.setPointerCapture(pointerId); activePointerId = pointerId; } catch (err) {}
      dragging = true;
      dragMode = bulkSelected.has(thumb.dataset.fname) ? 'remove' : 'add';
      dragStartSelection = new Set(bulkSelected);
      grid.classList.add('dragging');
      box.style.display = 'block';
      updateBox(startX, startY);
      if (navigator.vibrate) navigator.vibrate(15);  // small haptic tick, phones only
    }, LONG_PRESS_MS);
  });

  grid.addEventListener('pointermove', (e) => {
    if (dragging) {
      e.preventDefault();
      updateBox(e.clientX, e.clientY);
      return;
    }
    if (!pressTimer) return;
    // still inside the long-press window -- block native scroll from
    // hijacking the gesture before our timer gets a chance to fire
    e.preventDefault();
    // moved too far before the long-press fired -- treat as a scroll/flick, cancel
    if (Math.abs(e.clientX - startX) > 8 || Math.abs(e.clientY - startY) > 8) {
      clearTimeout(pressTimer);
      pressTimer = null;
    }
  });

  function endPress() {
    clearTimeout(pressTimer);
    pressTimer = null;
    dragging = false;
    grid.classList.remove('dragging');
    box.style.display = 'none';
    if (activePointerId !== null) {
      try { grid.releasePointerCapture(activePointerId); } catch (err) {}
      activePointerId = null;
    }
  }
  grid.addEventListener('pointerup', endPress);
  grid.addEventListener('pointercancel', endPress);
  grid.addEventListener('pointerleave', () => { if (!dragging) clearTimeout(pressTimer); });
}

async function bulkAssignToCategory(category) {
  if (!canAct()) return;
  if (bulkSelected.size === 0) {
    setStatus('Select at least one photo first, then click a category to file them all.');
    return;
  }
  const r = await api('/api/bulk_assign', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({category, files: Array.from(bulkSelected)})
  });
  setStatus(`Filed ${r.count} photos into ${category}.`);
  await refreshState();
}

async function bulkAssignSelected() {
  const category = document.getElementById('bulkCategorySelect').value;
  if (!category) { setStatus('Pick a category first.'); return; }
  await bulkAssignToCategory(category);
}

// ---------- session timer ----------
function startSessionTimer() {
  const start = Date.now();
  const el = document.getElementById('sessionTimer');
  setInterval(() => {
    const secs = Math.floor((Date.now() - start) / 1000);
    const h = String(Math.floor(secs / 3600)).padStart(2, '0');
    const m = String(Math.floor((secs % 3600) / 60)).padStart(2, '0');
    const s = String(secs % 60).padStart(2, '0');
    el.textContent = `${h}:${m}:${s}`;
  }, 1000);
}

// ---------- pick-folder gate: nothing else starts until a folder is chosen ----------
let pickFolderPoll = null;

function setFolderCrumb(folder) {
  if (!folder) return;
  const name = folder.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || folder;
  const el = document.getElementById('crumbFolder');
  el.textContent = name;
  el.title = folder;
}

async function bootApp() {
  const info = await api('/api/current_folder');
  setFolderCrumb(info.folder);
  if (info.folder) {
    bootMultiplayer();
    return;
  }
  bootstrap.Modal.getOrCreateInstance(document.getElementById('pickFolderModal')).show();
  pickFolderPoll = setInterval(async () => {
    const info2 = await api('/api/current_folder');
    if (info2.folder) {
      setFolderCrumb(info2.folder);
      clearInterval(pickFolderPoll);
      pickFolderPoll = null;
      const m = bootstrap.Modal.getInstance(document.getElementById('pickFolderModal'));
      if (m) m.hide();
      bootMultiplayer();
    }
  }, 2000);
}

async function choosePhotoFolder() {
  const statusEl = document.getElementById('pickFolderStatus');
  statusEl.textContent = 'Opening the folder picker on the host computer...';
  const r = await api('/api/pick_folder', {method: 'POST'});
  if (r.ok) {
    statusEl.textContent = '';
    api('/api/current_folder').then(i => setFolderCrumb(i.folder)).catch(() => {});
    if (pickFolderPoll) { clearInterval(pickFolderPoll); pickFolderPoll = null; }
    const m = bootstrap.Modal.getInstance(document.getElementById('pickFolderModal'));
    if (m) m.hide();
    bootMultiplayer();
  } else if (r.error === 'cancelled') {
    statusEl.textContent = '';
  } else {
    statusEl.textContent = r.error || 'Could not pick a folder.';
  }
}

// ---------- boot ----------
document.getElementById('cooldownInput').value = getCooldownMs();
document.getElementById('lanUrlInput').value = window.location.origin;
initStripResize();
initSideResize();
setupBulkDragSelect();
bootApp();
startCategoryAutoSync();
startSessionTimer();
