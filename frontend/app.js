// ===== State =====
const EXPIRY_OPTIONS = ['1h','3h','6h','12h','1d','3d','never'];
const state = {
  view: 'upload',
  telegram: { connected: false, username: null },
  defaultExpiry: localStorage.getItem('pawshare_default_expiry') || 'never',
  fileExpiry: localStorage.getItem('pawshare_default_expiry') || 'never',
  videoExpiry: localStorage.getItem('pawshare_default_expiry') || 'never',
  selectedFile: null,
  selectedVideo: null,
  uploadMode: 'local',
  videoUploadMode: 'vlocal',
  token: localStorage.getItem('pawshare_token') || '',
  username: localStorage.getItem('pawshare_username') || '',
  filesPage: 1,
  videosPage: 1,
  wizard: { step: 0, username: '', password: '' },
};

// ===== API =====
async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (state.token) headers['Authorization'] = `Bearer ${state.token}`;
  if (opts.json) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.json); delete opts.json; }
  const res = await fetch(path, Object.assign({}, opts, { headers }));
  if (!res.ok) {
    let msg;
    try { const j = await res.json(); msg = j.detail || JSON.stringify(j); } catch { msg = await res.text(); }
    throw new Error(msg || res.statusText);
  }
  return res.status === 204 ? null : res.json();
}
function uploadWithProgress(url, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.upload.addEventListener('progress', (e) => { if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100)); });
    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) { try { resolve(JSON.parse(xhr.responseText)); } catch (e) { reject(e); } }
      else { try { reject(new Error(JSON.parse(xhr.responseText).detail || xhr.statusText)); } catch { reject(new Error(xhr.responseText || xhr.statusText)); } }
    });
    xhr.addEventListener('error', () => reject(new Error('Network error')));
    xhr.open('POST', url);
    xhr.setRequestHeader('Authorization', `Bearer ${state.token}`);
    xhr.send(formData);
  });
}

// ===== Toast =====
function toast(msg, kind) {
  const wrap = document.getElementById('toast-wrap');
  const t = document.createElement('div');
  t.className = 'toast' + (kind ? ' ' + kind : '');
  t.textContent = msg;
  wrap.appendChild(t);
  setTimeout(() => { t.style.transition = 'opacity .25s'; t.style.opacity = '0'; }, 2400);
  setTimeout(() => t.remove(), 2800);
}

// ===== Confirm =====
function confirmDialog({ title = 'Are you sure?', message = '', okText = 'yes, del', cancelText = 'cancel', okKind = 'danger', icon = '!' } = {}) {
  return new Promise((resolve) => {
    const root = document.getElementById('confirm');
    document.getElementById('confirm-title').textContent = title;
    document.getElementById('confirm-msg').textContent = message;
    document.getElementById('confirm-icon').textContent = icon;
    const okBtn = document.getElementById('confirm-ok');
    const cancelBtn = document.getElementById('confirm-cancel');
    okBtn.textContent = okText;
    cancelBtn.textContent = cancelText;
    okBtn.classList.toggle('ok', okKind === 'ok');
    root.classList.remove('hidden');
    const cleanup = (val) => {
      root.classList.add('hidden');
      okBtn.onclick = null; cancelBtn.onclick = null;
      document.removeEventListener('keydown', onKey);
      resolve(val);
    };
    const onKey = (e) => {
      if (e.key === 'Escape') cleanup(false);
      if (e.key === 'Enter') cleanup(true);
    };
    okBtn.onclick = () => cleanup(true);
    cancelBtn.onclick = () => cleanup(false);
    root.querySelector('.confirm-backdrop').onclick = () => cleanup(false);
    document.addEventListener('keydown', onKey);
  });
}

// ===== Utils =====
function formatBytes(bytes) {
  if (!bytes && bytes !== 0) return '-';
  if (bytes < 1024) return bytes + ' B';
  const u = ['KB','MB','GB','TB']; let n = bytes/1024, i = 0;
  while (n >= 1024 && i < u.length-1) { n /= 1024; i++; }
  return n.toFixed(1) + ' ' + u[i];
}
function formatRelative(iso) {
  if (!iso) return 'never';
  const t = new Date(iso).getTime(); const diff = (Date.now()-t)/1000; const abs = Math.abs(diff); const past = diff > 0;
  let val, unit;
  if (abs < 60) { val = Math.round(abs); unit = 's'; }
  else if (abs < 3600) { val = Math.round(abs/60); unit = 'm'; }
  else if (abs < 86400) { val = Math.round(abs/3600); unit = 'h'; }
  else { val = Math.round(abs/86400); unit = 'd'; }
  return past ? `${val}${unit} ago` : `in ${val}${unit}`;
}
function expireText(iso) { if (!iso) return 'never'; if (new Date(iso).getTime() < Date.now()) return 'expired'; return formatRelative(iso); }
function copyText(text, btn) {
  navigator.clipboard.writeText(text).then(() => {
    if (btn) { const orig = btn.textContent; btn.textContent = '\u2713 copied'; btn.classList.add('flash');
      setTimeout(() => { btn.textContent = orig; btn.classList.remove('flash'); }, 1200); }
    toast('Copied to clipboard', 'success');
  });
}
function escapeHTML(s) { return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

// ===== Modal =====
function openModal(templateId, fillFn) {
  const m = document.getElementById('modal'); const body = document.getElementById('modal-body');
  body.innerHTML = '';
  body.appendChild(document.getElementById(templateId).content.cloneNode(true));
  m.classList.remove('hidden');
  if (fillFn) fillFn(body);
}
function closeModal() { document.getElementById('modal').classList.add('hidden'); }
document.getElementById('modal-close').onclick = closeModal;
document.querySelector('#modal .modal-backdrop').onclick = closeModal;

// ===== Boot =====
async function boot() {
  if (state.token) {
    try { await api('/auth/me'); bootApp(); return; }
    catch { state.token = ''; localStorage.removeItem('pawshare_token'); }
  }
  showLanding();
}
function showLanding() {
  document.getElementById('app').classList.add('hidden');
  document.getElementById('landing').classList.remove('hidden');
  document.getElementById('lp-login-btn').onclick = openLogin;
  document.getElementById('lp-setup-btn').onclick = openSetup;
}

// ===== Login =====
function openLogin() {
  openModal('tpl-login', () => {
    document.getElementById('li-go').onclick = doLogin;
    document.getElementById('li-pass').addEventListener('keydown', e => { if (e.key === 'Enter') doLogin(); });
    document.getElementById('li-to-setup').onclick = (e) => { e.preventDefault(); openSetup(); };
  });
}
async function doLogin() {
  const u = document.getElementById('li-user').value.trim();
  const p = document.getElementById('li-pass').value;
  const err = document.getElementById('li-err'); err.textContent = '';
  try {
    const r = await api('/auth/login', { method: 'POST', json: { username: u, password: p } });
    state.token = r.token; state.username = r.username;
    localStorage.setItem('pawshare_token', r.token); localStorage.setItem('pawshare_username', r.username);
    closeModal(); document.getElementById('landing').classList.add('hidden'); bootApp();
  } catch (e) { err.textContent = e.message; }
}

// ===== Setup wizard =====
function openSetup() {
  state.wizard = { step: 0, username: '', password: '', token: null };
  renderWizard();
}
function renderWizard() {
  const steps = ['tpl-step-creds','tpl-step-have-tg','tpl-step-channel','tpl-step-bot','tpl-step-channel-id','tpl-step-done'];
  const w = state.wizard;
  openModal(steps[w.step], () => bindWizardStep(w.step));
}
function bindWizardStep(step) {
  if (step === 0) {
    const userIn = document.getElementById('su-user');
    const status = document.getElementById('su-user-status');
    let timer = null;
    userIn.addEventListener('input', () => {
      const v = userIn.value.trim(); status.className = 'check-pill'; status.textContent = '';
      if (!v) return;
      status.classList.add('checking'); status.textContent = '...';
      clearTimeout(timer);
      timer = setTimeout(async () => {
        try {
          const r = await api('/auth/username-available?u=' + encodeURIComponent(v));
          if (!r.valid) { status.className = 'check-pill bad'; status.textContent = 'invalid'; return; }
          if (r.available) { status.className = 'check-pill ok'; status.textContent = 'available'; }
          else { status.className = 'check-pill bad'; status.textContent = 'taken'; }
        } catch { status.className = 'check-pill bad'; status.textContent = 'err'; }
      }, 250);
    });
    document.getElementById('su-next').onclick = async () => {
      const u = userIn.value.trim(); const p = document.getElementById('su-pass').value;
      const err = document.getElementById('su-err'); err.textContent = '';
      if (u.length < 3) { err.textContent = 'Username too short'; return; }
      if (p.length < 8) { err.textContent = 'Password must be ≥ 8 characters'; return; }
      try {
        const r = await api('/auth/signup', { method: 'POST', json: { username: u, password: p } });
        state.wizard.username = r.username; state.token = r.token; state.username = r.username;
        localStorage.setItem('pawshare_token', r.token); localStorage.setItem('pawshare_username', r.username);
        state.wizard.step = 1; renderWizard();
      } catch (e) { err.textContent = e.message; }
    };
  } else if (step === 1) {
    document.querySelectorAll('.big-choice').forEach(b => {
      b.onclick = () => {
        if (b.dataset.ans === 'no') { openModal('tpl-step-create-tg', () => {
          document.getElementById('su-tg-done').onclick = () => { state.wizard.step = 2; renderWizard(); };
        }); }
        else { state.wizard.step = 2; renderWizard(); }
      };
    });
  } else if (step === 2) {
    document.getElementById('su-chan-done').onclick = () => { state.wizard.step = 3; renderWizard(); };
  } else if (step === 3) {
    document.getElementById('su-bot-done').onclick = () => { state.wizard.step = 4; renderWizard(); };
  } else if (step === 4) {
    document.getElementById('su-finish').onclick = async () => {
      const tok = document.getElementById('su-bot-token').value.trim();
      const cid = document.getElementById('su-chan-id').value.trim();
      const err = document.getElementById('su-finish-err'); err.textContent = '';
      try {
        await api('/accounts/telegram', { method: 'POST', json: { bot_token: tok, channel_id: cid } });
        state.wizard.step = 5; renderWizard();
        setTimeout(() => { closeModal(); document.getElementById('landing').classList.add('hidden'); bootApp(); }, 1200);
      } catch (e) { err.textContent = e.message; }
    };
  }
}

// ===== App =====
async function bootApp() {
  document.getElementById('landing').classList.add('hidden');
  document.getElementById('app').classList.remove('hidden');
  document.getElementById('hdr-user').textContent = '@' + state.username;
  document.getElementById('hdr-logout').onclick = logout;
  bindNav();
  bindMobileMenu();
  await refreshStatus();
  await refreshStats();
  switchView(state.view);
}
function logout() {
  state.token = ''; state.username = '';
  localStorage.removeItem('pawshare_token'); localStorage.removeItem('pawshare_username');
  location.reload();
}
function bindMobileMenu() {
  const menu = document.getElementById('hdr-menu');
  const sb = document.getElementById('sidebar');
  const sc = document.getElementById('sidebar-scrim');
  const close = () => { sb.classList.remove('open'); sc.classList.remove('show'); };
  if (menu) menu.onclick = () => { sb.classList.toggle('open'); sc.classList.toggle('show'); };
  if (sc) sc.onclick = close;
}
function bindNav() {
  document.querySelectorAll('.nav-btn').forEach(btn => { btn.onclick = () => { switchView(btn.dataset.view); document.getElementById('sidebar').classList.remove('open'); document.getElementById('sidebar-scrim').classList.remove('show'); }; });
}
function switchView(view) {
  state.view = view;
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  if (view === 'upload') renderUpload();
  if (view === 'files') renderList('files');
  if (view === 'videos') renderList('videos');
  if (view === 'settings') renderSettings();
}

async function refreshStatus() {
  try {
    const s = await api('/accounts/status');
    state.telegram = { connected: s.telegram.connected, username: s.telegram.bot_username, channelId: s.telegram.channel_id };
  } catch { state.telegram = { connected: false }; }
  renderAccountStatus();
  if (state.view === 'upload') renderUpload();
}
async function refreshStats() {
  try {
    const s = await api('/dashboard/stats');
    document.getElementById('hdr-stats').textContent = `${s.total_files}f \u00b7 ${s.total_videos}v \u00b7 ${formatBytes(s.storage_used_bytes)}`;
  } catch {}
}

// ===== Telegram-style spoiler animation =====
function attachSpoilerAnimation(el) {
  const canvas = el.querySelector('.spoiler-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  let W = 0, H = 0, DPR = 1, raf = 0, running = true;
  const particles = [];
  function size() {
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    const r = el.getBoundingClientRect();
    W = Math.max(40, r.width); H = Math.max(16, r.height);
    canvas.width = W * DPR; canvas.height = H * DPR;
    canvas.style.width = W + 'px'; canvas.style.height = H + 'px';
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    const target = Math.max(40, Math.floor((W * H) / 26));
    while (particles.length < target) particles.push(spawn());
    while (particles.length > target) particles.pop();
  }
  function spawn() {
    return {
      x: Math.random() * W,
      y: Math.random() * H,
      vx: (Math.random() - 0.5) * 0.35,
      vy: (Math.random() - 0.5) * 0.35,
      life: Math.random(),
      r: 0.5 + Math.random() * 0.9,
    };
  }
  function frame() {
    if (!running) return;
    ctx.clearRect(0, 0, W, H);
    for (const p of particles) {
      p.x += p.vx; p.y += p.vy;
      p.life += 0.012;
      if (p.life > 1) { p.life = 0; p.x = Math.random() * W; p.y = Math.random() * H; }
      if (p.x < 0) p.x = W; if (p.x > W) p.x = 0;
      if (p.y < 0) p.y = H; if (p.y > H) p.y = 0;
      const alpha = Math.sin(p.life * Math.PI) * 0.85;
      ctx.fillStyle = `rgba(232,255,78,${alpha.toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    raf = requestAnimationFrame(frame);
  }
  size();
  const ro = new ResizeObserver(size); ro.observe(el);
  raf = requestAnimationFrame(frame);
  return () => { running = false; cancelAnimationFrame(raf); ro.disconnect(); };
}

function renderAccountStatus() {
  document.querySelector('#hdr-tg .dot').className = 'dot ' + (state.telegram.connected ? 'on' : 'off');
  const tg = document.getElementById('account-tg');
  if (state.telegram.connected) {
    const uname = state.telegram.username || 'connected';
    const handle = '@' + uname;
    tg.innerHTML = `
      <div class="top"><span class="dot on"></span><span class="label">TELEGRAM</span></div>
      <div class="meta">
        <span class="spoiler" id="tg-spoil" tabindex="0" role="button" aria-label="Reveal bot name">
          <span class="spoiler-text">${escapeHTML(handle)}</span>
          <canvas class="spoiler-canvas" aria-hidden="true"></canvas>
        </span>
        <button class="eye-btn" id="tg-eye" type="button" aria-label="Show bot name" title="Show">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3-8 10-8 10 8 10 8-3 8-10 8-10-8-10-8z"/><circle cx="12" cy="12" r="3"/></svg>
        </button>
      </div>
      <button class="link" id="tg-disc">Disconnect</button>`;
    const spoil = document.getElementById('tg-spoil');
    const eyeBtn = document.getElementById('tg-eye');
    const stop = attachSpoilerAnimation(spoil);
    let revealed = false;
    const toggle = () => {
      revealed = !revealed;
      spoil.classList.toggle('revealed', revealed);
      eyeBtn.classList.toggle('revealed', revealed);
    };
    spoil.onclick = toggle;
    eyeBtn.onclick = toggle;
    spoil.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } };
    document.getElementById('tg-disc').onclick = async () => {
      const ok = await confirmDialog({ title: 'Disconnect Telegram?', message: 'Your stored files will become unreachable until you reconnect.', okText: 'yes, disconnect', icon: '!' });
      if (!ok) return;
      await api('/accounts/telegram', { method: 'DELETE' }); await refreshStatus();
    };
  } else {
    tg.innerHTML = `
      <div class="top"><span class="dot off"></span><span class="label">TELEGRAM</span></div>
      <div class="meta">Not connected</div>
      <button class="link" id="tg-conn">Connect</button>`;
    document.getElementById('tg-conn').onclick = () => {
      tg.innerHTML += `
        <div class="form">
          <div class="label">BOT TOKEN</div><input id="tg-token" />
          <div class="label">CHANNEL ID</div><input id="tg-chan" placeholder="-1001234567890" />
          <div class="hint">Use a private channel. Add your bot as admin.</div>
          <button id="tg-save">Test &amp; Save</button>
          <div class="err" id="tg-err"></div>
        </div>`;
      document.getElementById('tg-save').onclick = async () => {
        const token = document.getElementById('tg-token').value.trim();
        const chan = document.getElementById('tg-chan').value.trim();
        const err = document.getElementById('tg-err'); err.textContent = '';
        try { await api('/accounts/telegram', { method: 'POST', json: { bot_token: token, channel_id: chan } }); await refreshStatus(); }
        catch (e) { err.textContent = e.message; }
      };
    };
  }
}

// ===== Expiry pills =====
function renderExpiry(container, current, onChange) {
  container.innerHTML = '';
  EXPIRY_OPTIONS.forEach(opt => {
    const b = document.createElement('button');
    b.className = 'expiry-btn' + (opt === current ? ' active' : '');
    b.textContent = opt === 'never' ? 'never' : opt;
    b.onclick = () => { onChange(opt); renderExpiry(container, opt, onChange); };
    container.appendChild(b);
  });
}

// ===== Upload =====
function renderUpload() {
  const main = document.getElementById('main');
  main.innerHTML = '';
  main.appendChild(document.getElementById('tpl-upload').content.cloneNode(true));

  // File panel tabs
  document.querySelectorAll('#panel-file .seg').forEach(s => {
    s.onclick = () => {
      document.querySelectorAll('#panel-file .seg').forEach(x => x.classList.toggle('active', x === s));
      document.querySelectorAll('#panel-file .seg-pane').forEach(p => p.classList.toggle('hidden', p.dataset.pane !== s.dataset.seg));
      state.uploadMode = s.dataset.seg;
    };
  });
  // Video panel tabs
  document.querySelectorAll('#panel-video .seg').forEach(s => {
    s.onclick = () => {
      document.querySelectorAll('#panel-video .seg').forEach(x => x.classList.toggle('active', x === s));
      document.querySelectorAll('#panel-video .seg-pane').forEach(p => p.classList.toggle('hidden', p.dataset.pane !== s.dataset.seg));
      state.videoUploadMode = s.dataset.seg;
    };
  });

  const fileStatus = document.getElementById('file-status');
  const fileDrop = document.getElementById('file-drop');
  const fileInput = document.getElementById('file-input');
  const fileBtn = document.getElementById('file-upload-btn');
  const fileMeta = document.getElementById('file-meta');
  const urlInput = document.getElementById('url-input');

  const setDisabled = (msg) => {
    fileStatus.textContent = 'Disconnected'; fileStatus.className = 'status-pill bad';
    fileDrop.classList.add('disabled'); fileBtn.disabled = true;
    fileDrop.innerHTML = `<div class="locked-panel"><div class="lock-ico">&#128274;</div><p>${msg}</p></div>`;
  };

  if (!state.telegram.connected) {
    setDisabled('Connect Telegram<br/>to upload');
  } else {
    fileStatus.textContent = 'Connected'; fileStatus.className = 'status-pill ok';
    fileDrop.onclick = () => fileInput.click();
    fileInput.onchange = () => {
      const f = fileInput.files[0]; if (!f) return;
      if ((f.type || '').startsWith('video/')) { toast('Use the video panel for videos.', 'error'); return; }
      state.selectedFile = f; fileMeta.textContent = `${f.name} \u2014 ${formatBytes(f.size)}`;
    };
    setupDrop(fileDrop, (f) => {
      if ((f.type || '').startsWith('video/')) { toast('Use the video panel for videos.', 'error'); return; }
      state.selectedFile = f; fileMeta.textContent = `${f.name} \u2014 ${formatBytes(f.size)}`;
    });
    fileBtn.onclick = async () => {
      if (state.uploadMode === 'url') {
        const url = (urlInput.value || '').trim();
        if (!/^https?:\/\//i.test(url)) { toast('Enter a valid http(s) URL.', 'error'); return; }
        const status = document.getElementById('url-status');
        status.textContent = 'Downloading & encrypting…'; fileBtn.disabled = true;
        try {
          const result = await api('/upload/url', { method: 'POST', json: { url, expires_in: state.fileExpiry } });
          showResult(document.querySelector('[data-pane="url"]'), result, 'file');
          status.textContent = ''; refreshStats();
        } catch (e) { status.textContent = ''; toast('URL upload failed: ' + e.message, 'error'); }
        finally { fileBtn.disabled = false; }
        return;
      }
      if (!state.selectedFile) { toast('Pick a file first.', 'error'); return; }
      const fd = new FormData();
      fd.append('file', state.selectedFile);
      fd.append('expires_in', state.fileExpiry);
      const totalChunks = Math.max(1, Math.ceil(state.selectedFile.size / (19 * 1024 * 1024)));
      fileDrop.classList.add('uploading');
      fileDrop.innerHTML = `<p class="dz-title">Uploading…</p><div class="progress-track"><div class="progress-fill" id="file-progress"></div></div><p class="dz-meta">${escapeHTML(state.selectedFile.name)} \u00b7 ${totalChunks} chunk(s)</p>`;
      fileBtn.disabled = true;
      try {
        const result = await uploadWithProgress('/upload/file', fd, (p) => { const el = document.getElementById('file-progress'); if (el) el.style.width = p+'%'; });
        showResult(fileDrop, result, 'file'); refreshStats();
      } catch (e) {
        fileDrop.innerHTML = `<p class="dz-title" style="color:var(--danger)">Failed</p><p class="dz-sub">${escapeHTML(e.message)}</p>`;
      } finally { fileBtn.disabled = false; }
    };
  }
  renderExpiry(document.querySelector('[data-target="file"]'), state.fileExpiry, (v) => state.fileExpiry = v);

  // Video panel
  const videoStatus = document.getElementById('video-status');
  const videoDrop = document.getElementById('video-drop');
  const videoInput = document.getElementById('video-input');
  const videoBtn = document.getElementById('video-upload-btn');
  const videoTitle = document.getElementById('video-title');
  const vurlInput = document.getElementById('vurl-input');

  if (!state.telegram.connected) {
    videoStatus.textContent = 'Disconnected'; videoStatus.className = 'status-pill bad';
    videoDrop.classList.add('disabled'); videoBtn.disabled = true;
    videoDrop.innerHTML = `<div class="locked-panel"><div class="lock-ico">&#128274;</div><p>Connect Telegram<br/>to upload videos</p></div>`;
  } else {
    videoStatus.textContent = 'Connected'; videoStatus.className = 'status-pill ok';
    videoDrop.onclick = () => videoInput.click();
    videoInput.onchange = () => {
      const f = videoInput.files[0]; if (!f) return;
      if (!(f.type || '').startsWith('video/')) { toast('Pick a video file.', 'error'); return; }
      state.selectedVideo = f;
      videoDrop.querySelector('.dz-meta').textContent = `${f.name} \u2014 ${formatBytes(f.size)}`;
    };
    setupDrop(videoDrop, (f) => {
      if (!(f.type || '').startsWith('video/')) { toast('Pick a video file.', 'error'); return; }
      state.selectedVideo = f;
      videoDrop.querySelector('.dz-meta').textContent = `${f.name} \u2014 ${formatBytes(f.size)}`;
    });
    videoBtn.onclick = async () => {
      if (state.videoUploadMode === 'vurl') {
        const url = (vurlInput.value || '').trim();
        if (!/^https?:\/\//i.test(url)) { toast('Enter a valid http(s) URL.', 'error'); return; }
        if (!videoTitle.value.trim()) { toast('Enter a title.', 'error'); return; }
        const status = document.getElementById('vurl-status');
        status.textContent = 'Downloading & encrypting…'; videoBtn.disabled = true;
        try {
          const result = await api('/upload/video-url', { method: 'POST', json: { url, title: videoTitle.value.trim(), expires_in: state.videoExpiry } });
          showResult(document.querySelector('[data-pane="vurl"]'), result, 'video');
          status.textContent = ''; refreshStats();
        } catch (e) { status.textContent = ''; toast('URL upload failed: ' + e.message, 'error'); }
        finally { videoBtn.disabled = false; }
        return;
      }
      if (!state.selectedVideo) { toast('Pick a video first.', 'error'); return; }
      if (!videoTitle.value.trim()) { toast('Enter a title.', 'error'); return; }
      const fd = new FormData();
      fd.append('file', state.selectedVideo);
      fd.append('title', videoTitle.value.trim());
      fd.append('expires_in', state.videoExpiry);
      const totalChunks = Math.max(1, Math.ceil(state.selectedVideo.size / (19 * 1024 * 1024)));
      videoDrop.classList.add('uploading');
      videoDrop.innerHTML = `<p class="dz-title">Uploading…</p><div class="progress-track"><div class="progress-fill" id="video-progress"></div></div><p class="dz-meta">${escapeHTML(state.selectedVideo.name)} \u00b7 ${totalChunks} chunk(s)</p>`;
      videoBtn.disabled = true;
      try {
        const result = await uploadWithProgress('/upload/video', fd, (p) => { const el = document.getElementById('video-progress'); if (el) el.style.width = p+'%'; });
        showResult(videoDrop, result, 'video'); refreshStats();
      } catch (e) {
        videoDrop.innerHTML = `<p class="dz-title" style="color:var(--danger)">Failed</p><p class="dz-sub">${escapeHTML(e.message)}</p>`;
      } finally { videoBtn.disabled = false; }
    };
  }
  renderExpiry(document.querySelector('[data-target="video"]'), state.videoExpiry, (v) => state.videoExpiry = v);
}

function setupDrop(zone, cb) {
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('drag'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('drag'); if (e.dataTransfer.files[0]) cb(e.dataTransfer.files[0]); });
}

function showResult(zone, result, kind) {
  zone.classList.remove('uploading'); zone.onclick = null;
  const expires = result.expires_at ? new Date(result.expires_at).toLocaleString() : 'never';
  const size = result.size_bytes ? formatBytes(result.size_bytes) : '';
  const chunks = result.size_bytes ? Math.max(1, Math.ceil(result.size_bytes / (19 * 1024 * 1024))) : 1;
  const encBadge = result.encrypted ? `<span class="enc-pill">\u2713 encrypted \u00b7 ${chunks} chunk${chunks === 1 ? '' : 's'}</span>` : '';
  zone.innerHTML = `<div class="result-card">
    <p class="ok">\u2713 Uploaded ${encBadge}</p>
    <div class="url-row"><input class="url" id="result-url" readonly value="${escapeHTML(result.url)}" /><button class="btn-mini" id="copy-result">copy</button></div>
    <p class="meta">Expires: ${expires}${size ? '  \u00b7  Size: ' + size : ''}</p>
    <div class="actions"><button class="btn-mini" id="upload-another">Upload another</button></div>
  </div>`;
  zone.querySelector('.result-card').addEventListener('click', e => e.stopPropagation());
  document.getElementById('copy-result').onclick = (e) => { e.stopPropagation(); copyText(document.getElementById('result-url').value, e.currentTarget); };
  document.getElementById('upload-another').onclick = (e) => { e.stopPropagation(); renderUpload(); };
}

// ===== List =====
async function renderList(kind) {
  const main = document.getElementById('main');
  main.innerHTML = ''; main.appendChild(document.getElementById('tpl-list').content.cloneNode(true));
  const page = kind === 'files' ? state.filesPage : state.videosPage;
  document.getElementById('list-title').textContent = kind === 'files' ? 'My files' : 'My videos';
  let data;
  try { data = await api(`/dashboard/${kind}?page=${page}&limit=50`); }
  catch (e) { document.getElementById('list-tbody').innerHTML = `<tr><td>${escapeHTML(e.message)}</td></tr>`; return; }
  document.getElementById('list-totals').textContent = `Total: ${data.total} ${kind}`;
  const thead = document.getElementById('list-thead');
  const tbody = document.getElementById('list-tbody');
  if (kind === 'files') {
    thead.innerHTML = `<tr><th>Filename</th><th>Type</th><th>Size</th><th>Uploaded</th><th>Expires</th><th>Actions</th></tr>`;
    tbody.innerHTML = data.items.map(f => {
      const ext = (f.filename.split('.').pop() || '').toLowerCase().slice(0,5);
      const exp = expireText(f.expires_at);
      const expCell = exp === 'expired' ? `<span class="expired-badge">EXPIRED</span>` : exp;
      return `<tr data-id="${f.shortid}" data-kind="files">
        <td><a href="${f.url}" target="_blank">${escapeHTML(f.filename)}</a></td>
        <td><span class="type-badge">${ext}</span></td>
        <td>${formatBytes(f.size_bytes)}</td>
        <td>${formatRelative(f.created_at)}</td>
        <td>${expCell}</td>
        <td class="row-actions">
          <button class="btn-mini" data-act="copy" data-url="${f.url}">copy</button>
          <button class="btn-mini danger" data-act="del">del</button>
        </td>
      </tr>`;
    }).join('') || `<tr><td colspan="6" class="muted">No files yet.</td></tr>`;
  } else {
    thead.innerHTML = `<tr><th>Title</th><th>Size</th><th>Uploaded</th><th>Expires</th><th>Actions</th></tr>`;
    tbody.innerHTML = data.items.map(v => {
      const exp = expireText(v.expires_at);
      const expCell = exp === 'expired' ? `<span class="expired-badge">EXPIRED</span>` : exp;
      return `<tr data-id="${v.shortid}" data-kind="videos" data-url="${v.url}" data-title="${escapeHTML(v.title)}">
        <td><a href="${v.url}" target="_blank">${escapeHTML(v.title)}</a></td>
        <td>${formatBytes(v.size_bytes)}</td>
        <td>${formatRelative(v.created_at)}</td>
        <td>${expCell}</td>
        <td class="row-actions">
          <button class="btn-mini" data-act="copy" data-url="${v.url}">copy</button>
          <button class="btn-mini" data-act="preview">preview</button>
          <button class="btn-mini danger" data-act="del">del</button>
        </td>
      </tr>`;
    }).join('') || `<tr><td colspan="5" class="muted">No videos yet.</td></tr>`;
  }
  tbody.addEventListener('click', async (e) => {
    const btn = e.target.closest('button'); if (!btn) return;
    const tr = btn.closest('tr'); const id = tr.dataset.id; const k = tr.dataset.kind; const act = btn.dataset.act;
    if (act === 'copy') copyText(btn.dataset.url, btn);
    if (act === 'preview') openOverlay(tr.dataset.url, tr.dataset.title);
    if (act === 'del') {
      const ok = await confirmDialog({
        title: 'Delete this item?',
        message: 'It will be permanently removed from your channel.',
        okText: 'yes, del',
        cancelText: 'cancel',
        icon: '×',
      });
      if (!ok) return;
      try { await api(`/dashboard/${k}/${id}`, { method: 'DELETE' }); tr.remove(); refreshStats(); toast('Deleted', 'success'); }
      catch (err) { toast(err.message, 'error'); }
    }
  });
  const pager = document.getElementById('list-pager');
  const pages = Math.max(1, Math.ceil(data.total / data.limit));
  pager.innerHTML = `<button class="btn-mini" id="prev">prev</button> page ${page} of ${pages} <button class="btn-mini" id="next">next</button>`;
  document.getElementById('prev').onclick = () => { if (page > 1) { if (kind==='files') state.filesPage--; else state.videosPage--; renderList(kind); } };
  document.getElementById('next').onclick = () => { if (page < pages) { if (kind==='files') state.filesPage++; else state.videosPage++; renderList(kind); } };
}

function openOverlay(url, title) {
  const o = document.getElementById('overlay');
  document.getElementById('overlay-video').src = url;
  document.getElementById('overlay-title').textContent = title || '';
  document.getElementById('overlay-url').textContent = url;
  o.classList.remove('hidden');
  document.getElementById('overlay-close').onclick = () => { o.classList.add('hidden'); document.getElementById('overlay-video').pause(); };
}

// ===== Settings =====
function renderSettings() {
  const main = document.getElementById('main');
  main.innerHTML = ''; main.appendChild(document.getElementById('tpl-settings').content.cloneNode(true));
  document.getElementById('set-user').textContent = '@' + state.username;
  renderExpiry(document.querySelector('[data-target="default"]'), state.defaultExpiry, (v) => {
    state.defaultExpiry = v; state.fileExpiry = v; state.videoExpiry = v;
    localStorage.setItem('pawshare_default_expiry', v);
  });
  document.getElementById('btn-disconnect-all').onclick = async () => {
    const ok = await confirmDialog({ title: 'Disconnect Telegram?', message: 'You can reconnect any time.', okText: 'yes, disconnect', icon: '!' });
    if (!ok) return;
    await api('/accounts/telegram', { method: 'DELETE' }); await refreshStatus(); renderSettings();
  };
  document.getElementById('btn-logout').onclick = logout;
}

boot();
