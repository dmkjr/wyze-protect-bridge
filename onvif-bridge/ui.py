"""Modern Light/Dark Web Dashboard HTML/CSS/JS for Wyze Protect Bridge."""

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Wyze Protect Bridge</title>
  <script>
    (() => {
      const saved = localStorage.getItem('wpb-theme');
      const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      const theme = saved || (prefersDark ? 'dark' : 'light');
      document.documentElement.dataset.theme = theme;
    })();
  </script>
  <style>
    :root {
      color-scheme: light dark;
      --bg: #f4f6f9;
      --bg-mesh: radial-gradient(900px 420px at 15% -10%, rgba(37, 99, 235, 0.10), transparent 60%),
                 radial-gradient(700px 360px at 88% -8%, rgba(16, 185, 129, 0.08), transparent 60%);
      --surface: #ffffff;
      --surface-2: #f8fafc;
      --surface-hover: #f1f5f9;
      --border: rgba(15, 23, 42, 0.09);
      --border-strong: rgba(15, 23, 42, 0.16);
      --ink: #0f172a;
      --ink-muted: #5b677d;
      --accent: #2563eb;
      --accent-soft: rgba(37, 99, 235, 0.10);
      --accent-hover: #1d4ed8;
      --ok: #059669;
      --ok-soft: rgba(5, 150, 105, 0.12);
      --warn: #d97706;
      --warn-soft: rgba(217, 119, 6, 0.12);
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
      --shadow-md: 0 10px 28px -12px rgba(15, 23, 42, 0.14);
      --radius: 14px;
      --radius-sm: 9px;
      --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      --cols: 3;
    }

    html[data-theme="dark"] {
      --bg: #090c12;
      --bg-mesh: radial-gradient(900px 440px at 14% -12%, rgba(59, 130, 246, 0.16), transparent 60%),
                 radial-gradient(760px 380px at 88% -8%, rgba(16, 185, 129, 0.11), transparent 60%);
      --surface: #111622;
      --surface-2: #161d2d;
      --surface-hover: #1b2437;
      --border: rgba(255, 255, 255, 0.08);
      --border-strong: rgba(255, 255, 255, 0.16);
      --ink: #f1f5f9;
      --ink-muted: #8b97ad;
      --accent: #3b82f6;
      --accent-soft: rgba(59, 130, 246, 0.15);
      --accent-hover: #60a5fa;
      --ok: #10b981;
      --ok-soft: rgba(16, 185, 129, 0.16);
      --warn: #f59e0b;
      --warn-soft: rgba(245, 158, 11, 0.16);
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.35);
      --shadow-md: 0 18px 38px -16px rgba(0, 0, 0, 0.65);
    }

    * { box-sizing: border-box; }
    html, body {
      margin: 0;
      padding: 0;
      min-height: 100%;
      background: var(--bg);
      background-image: var(--bg-mesh);
      background-attachment: fixed;
      color: var(--ink);
      font-family: var(--font-sans);
      -webkit-font-smoothing: antialiased;
    }

    :focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }

    .shell {
      max-width: 1480px;
      margin: 0 auto;
      padding: 20px 24px 48px;
    }

    /* Top bar */
    header.topbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 16px 20px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow-sm);
      margin-bottom: 18px;
    }

    .brand {
      display: flex;
      align-items: center;
      gap: 13px;
    }

    .brand-mark {
      width: 40px;
      height: 40px;
      border-radius: 11px;
      background: linear-gradient(135deg, var(--accent), var(--ok));
      display: grid;
      place-items: center;
      color: #fff;
      font-weight: 700;
      box-shadow: 0 8px 20px -6px rgba(37, 99, 235, 0.55);
      flex-shrink: 0;
    }

    .brand h1 {
      margin: 0;
      font-size: 1.08rem;
      font-weight: 700;
      letter-spacing: -0.02em;
      line-height: 1.2;
    }

    .brand-sub {
      font-size: 0.78rem;
      color: var(--ink-muted);
      margin-top: 2px;
    }

    .metrics {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }

    .pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 600;
      background: var(--surface-2);
      border: 1px solid var(--border);
      color: var(--ink);
      font-variant-numeric: tabular-nums;
    }

    .pill.ok { background: var(--ok-soft); border-color: transparent; color: var(--ok); }
    .pill.accent { background: var(--accent-soft); border-color: transparent; color: var(--accent); }

    .dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--ok);
      box-shadow: 0 0 0 3px var(--ok-soft);
    }

    .actions {
      display: flex;
      align-items: center;
      gap: 8px;
    }

    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 7px;
      height: 36px;
      padding: 0 13px;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--ink);
      font-family: inherit;
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
      transition: background 140ms ease, border-color 140ms ease, transform 100ms ease;
    }

    .btn:hover { background: var(--surface-hover); border-color: var(--border-strong); }
    .btn:active { transform: translateY(1px); }

    .btn.primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }
    .btn.primary:hover { background: var(--accent-hover); border-color: var(--accent-hover); }

    .btn.icon-only { width: 36px; padding: 0; }

    /* Control bar */
    .controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 18px;
    }

    .controls-left, .controls-right {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }

    .search {
      height: 36px;
      width: 240px;
      padding: 0 12px;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--ink);
      font-family: inherit;
      font-size: 0.84rem;
    }

    .seg {
      display: inline-flex;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius-sm);
      padding: 3px;
      gap: 2px;
    }

    .seg button {
      border: 0;
      background: transparent;
      color: var(--ink-muted);
      font-family: inherit;
      font-size: 0.78rem;
      font-weight: 600;
      padding: 5px 10px;
      border-radius: 6px;
      cursor: pointer;
      transition: background 120ms ease, color 120ms ease;
    }

    .seg button.active {
      background: var(--accent-soft);
      color: var(--accent);
    }

    /* Camera Grid */
    .grid {
      display: grid;
      grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
      gap: 16px;
    }

    @media (max-width: 1120px) { .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    @media (max-width: 700px)  { .grid { grid-template-columns: 1fr; } .shell { padding: 14px; } }

    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
      transition: transform 180ms ease, box-shadow 180ms ease, border-color 180ms ease;
    }

    .card:hover {
      transform: translateY(-2px);
      box-shadow: var(--shadow-md);
      border-color: var(--border-strong);
    }

    .media {
      position: relative;
      aspect-ratio: 16 / 9;
      background: #06080d;
      overflow: hidden;
    }

    .media img, .media iframe {
      width: 100%;
      height: 100%;
      object-fit: cover;
      border: 0;
      display: block;
    }

    .media-badges {
      position: absolute;
      top: 10px;
      left: 10px;
      right: 10px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      pointer-events: none;
    }

    .chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 9px;
      border-radius: 999px;
      font-size: 0.7rem;
      font-weight: 700;
      letter-spacing: 0.02em;
      backdrop-filter: blur(8px);
      background: rgba(9, 12, 18, 0.72);
      color: #f8fafc;
      border: 1px solid rgba(255, 255, 255, 0.12);
      font-family: var(--font-mono);
    }

    .chip.live { color: #34d399; }
    .chip.ptz { color: #93c5fd; }
    .chip.warn { color: #fbbf24; }
    .chip.protect { color: #60a5fa; }

    .media-off {
      position: absolute;
      inset: 0;
      display: flex;
      align-items: center;
      justify-content: center;
      background: repeating-linear-gradient(135deg, #0b0f16 0 12px, #0e141d 12px 24px);
    }

    .media-off-inner {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      color: #64748b;
      font-size: 0.8rem;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }

    .media-off-icon { font-size: 1.6rem; color: #475569; }

    .card-body {
      padding: 14px 16px 15px;
      display: flex;
      flex-direction: column;
      gap: 11px;
    }

    .card-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
    }

    .cam-title {
      margin: 0;
      font-size: 0.96rem;
      font-weight: 700;
      letter-spacing: -0.01em;
    }

    .cam-meta {
      font-family: var(--font-mono);
      font-size: 0.73rem;
      color: var(--ink-muted);
      margin-top: 3px;
    }

    .endpoints {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 7px;
    }

    .copy-btn {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      padding: 7px 10px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--ink);
      font-family: var(--font-mono);
      font-size: 0.72rem;
      cursor: pointer;
      text-align: left;
      transition: background 120ms ease, border-color 120ms ease;
    }

    .copy-btn:hover { background: var(--surface-hover); border-color: var(--accent); }
    .copy-btn span.lbl { color: var(--ink-muted); font-weight: 600; }

    /* PTZ Control Pad */
    .ptz-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding-top: 10px;
      border-top: 1px solid var(--border);
    }

    .ptz-label {
      font-size: 0.72rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--ink-muted);
    }

    .ptz-pad {
      display: inline-flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 5px;
    }

    .ptz-btn {
      width: 30px;
      height: 30px;
      border-radius: 7px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--ink);
      font-size: 0.85rem;
      cursor: pointer;
      display: grid;
      place-items: center;
      transition: background 120ms ease, border-color 120ms ease, color 120ms ease;
    }

    .ptz-btn:hover { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }

    /* Modal */
    dialog {
      max-width: 660px;
      width: calc(100% - 32px);
      border: 1px solid var(--border-strong);
      border-radius: var(--radius);
      background: var(--surface);
      color: var(--ink);
      padding: 22px 24px;
      box-shadow: var(--shadow-md);
    }

    dialog::backdrop {
      background: rgba(5, 8, 15, 0.65);
      backdrop-filter: blur(4px);
    }

    dialog h2 { margin: 0 0 6px; font-size: 1.1rem; }
    dialog p { margin: 0 0 14px; font-size: 0.86rem; color: var(--ink-muted); line-height: 1.5; }

    .kv-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.8rem;
      margin-bottom: 16px;
    }

    .kv-table th, .kv-table td {
      text-align: left;
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
    }

    .kv-table th { color: var(--ink-muted); font-weight: 600; font-size: 0.72rem; text-transform: uppercase; }
    .kv-table td.mono { font-family: var(--font-mono); }

    .toast {
      position: fixed;
      bottom: 20px;
      right: 20px;
      padding: 10px 15px;
      border-radius: 10px;
      background: var(--ink);
      color: var(--surface);
      font-size: 0.82rem;
      font-weight: 600;
      box-shadow: var(--shadow-md);
      opacity: 0;
      transform: translateY(8px);
      pointer-events: none;
      transition: opacity 160ms ease, transform 160ms ease;
      z-index: 99;
    }

    .toast.show { opacity: 1; transform: translateY(0); }

    .empty {
      grid-column: 1 / -1;
      text-align: center;
      padding: 48px 20px;
      color: var(--ink-muted);
      background: var(--surface);
      border: 1px dashed var(--border-strong);
      border-radius: var(--radius);
    }

    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { transition: none !important; animation: none !important; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <div class="brand-mark" aria-hidden="true">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/>
            <circle cx="12" cy="13" r="3"/>
          </svg>
        </div>
        <div>
          <h1>Wyze Protect Bridge</h1>
          <div class="brand-sub" id="subtitle">ONVIF · PTZ · UniFi Protect &amp; Keystone AI</div>
        </div>
      </div>

      <div class="metrics" aria-live="polite">
        <span class="pill ok"><span class="dot"></span><span id="m-count">0 Cameras</span></span>
        <span class="pill accent" id="m-slots">0 discoverable</span>
        <span class="pill" id="m-audio">AAC Audio</span>
        <span class="pill" id="m-rtsp">RTSP :8555</span>
        <span class="pill" id="m-wsd">WS-Discovery</span>
      </div>

      <div class="actions">
        <button class="btn primary" id="btn-adopt" type="button">Protect &amp; Keystone Setup</button>
        <button class="btn icon-only" id="btn-theme" type="button" aria-label="Toggle light and dark theme" title="Toggle Light / Dark Mode">◐</button>
      </div>
    </header>

    <section class="controls" aria-label="Camera filters and display controls">
      <div class="controls-left">
        <input class="search" id="search" type="search" placeholder="Filter cameras by name or model…" aria-label="Filter cameras" />
        <div class="seg" role="group" aria-label="Camera filter">
          <button class="active" data-filter="all" type="button">All</button>
          <button data-filter="enabled" type="button">ONVIF enabled</button>
          <button data-filter="off" type="button">Off</button>
          <button data-filter="ptz" type="button">PTZ</button>
        </div>
      </div>

      <div class="controls-right">
        <div class="seg" role="group" aria-label="Preview mode">
          <button class="active" data-mode="live" type="button">Live Video</button>
          <button data-mode="snapshot" type="button">Snapshots</button>
        </div>
        <div class="seg" role="group" aria-label="Grid columns">
          <button data-cols="2" type="button">2</button>
          <button class="active" data-cols="3" type="button">3</button>
          <button data-cols="4" type="button">4</button>
        </div>
        <button class="btn" id="btn-refresh" type="button">Refresh</button>
      </div>
    </section>

    <main class="grid" id="grid"></main>
  </div>

  <dialog id="adopt-modal">
    <h2>Adopt into UniFi Protect &amp; Keystone AI</h2>
    <p>Enable <strong>Discover Third-Party Cameras</strong> in UniFi Protect → Settings → System → Advanced. For cameras configured for automatic discovery, turning ONVIF on requests a local DHCP address. Wait for Discoverable, then select the camera in Protect to adopt it. Discoverable means the bridge can advertise it to Protect. Adoption dates reflect the last recorder check. For cameras marked “Needs separate IP”, assign a dedicated address before adoption. For discoverable cameras, use the <strong>?</strong> icon → <strong>Try Advanced Adoption</strong> with the endpoints below. Pair adopted cameras with your <strong>Keystone virtual AI Port</strong> for local smart detections, descriptions, faces, Smart Audio, and Find Anything search.</p>
    <p id="keystone-summary" style="font-size: 0.82rem; font-weight: 600;"></p>
    <table class="kv-table">
      <thead><tr><th>Camera</th><th>ONVIF Address</th><th>RTSP Stream</th><th>Keystone AI</th><th>PTZ</th></tr></thead>
      <tbody id="adopt-rows"></tbody>
    </table>
    <p id="adopt-creds" style="font-family: var(--font-mono); font-size: 0.78rem;"></p>
    <div style="display:flex; justify-content:flex-end; gap:8px;">
      <button class="btn primary" id="btn-close-modal" type="button">Done</button>
    </div>
  </dialog>

  <div class="toast" id="toast" role="status" aria-live="polite"></div>

  <script>
    const state = {
      data: null,
      filter: 'all',
      mode: localStorage.getItem('wpb-mode') || 'live',
      cols: Number(localStorage.getItem('wpb-cols') || 3),
      query: '',
    };

    function esc(str) {
      return String(str ?? '').replace(/[&<>"']/g, ch => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[ch]));
    }

    const toastEl = document.getElementById('toast');
    let toastTimer;
    function toast(msg) {
      toastEl.textContent = msg;
      toastEl.classList.add('show');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => toastEl.classList.remove('show'), 2200);
    }

    async function copyText(text, label) {
      try {
        await navigator.clipboard.writeText(text);
        toast(`Copied ${label}`);
      } catch {
        toast(text);
      }
    }

    document.getElementById('btn-theme').addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      localStorage.setItem('wpb-theme', next);
    });

    function applyCols(n) {
      state.cols = n;
      localStorage.setItem('wpb-cols', String(n));
      document.documentElement.style.setProperty('--cols', String(n));
      document.querySelectorAll('[data-cols]').forEach(b => b.classList.toggle('active', Number(b.dataset.cols) === n));
    }

    function applyMode(mode) {
      state.mode = mode;
      localStorage.setItem('wpb-mode', mode);
      document.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('active', b.dataset.mode === mode));
      render();
    }

    document.querySelectorAll('[data-cols]').forEach(b => b.addEventListener('click', () => applyCols(Number(b.dataset.cols))));
    document.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => applyMode(b.dataset.mode)));
    document.querySelectorAll('[data-filter]').forEach(b => b.addEventListener('click', () => {
      state.filter = b.dataset.filter;
      document.querySelectorAll('[data-filter]').forEach(x => x.classList.toggle('active', x === b));
      render();
    }));

    document.getElementById('search').addEventListener('input', e => {
      state.query = e.target.value.trim().toLowerCase();
      render();
    });

    const modal = document.getElementById('adopt-modal');
    document.getElementById('btn-adopt').addEventListener('click', () => modal.showModal());
    document.getElementById('btn-close-modal').addEventListener('click', () => modal.close());

    const ptzPrepared = new Map();
    function preparePtz(event) {
      const cam = event.target.closest('[data-direct-ptz]')?.dataset.directPtz;
      if (!cam || document.hidden || ptzBusy.has(cam)) return;
      const now = performance.now();
      if (now - (ptzPrepared.get(cam) ?? -Infinity) < 90000) return;
      ptzPrepared.set(cam, now);
      // Only warm the connection. A button click always makes its own request.
      fetch(`/api/ptz/${encodeURIComponent(cam)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prepare: true })
      }).catch(() => ptzPrepared.delete(cam));
    }
    const ptzBusy = new Set();
    const ptzPending = new Map();
    const ptzStopping = new Set();
    for (const type of ['pointerover', 'focusin']) {
      document.getElementById('grid').addEventListener(type, preparePtz);
    }

    async function sendPtz(cam, pan, tilt, home = false, preset = '') {
      const stop = !home && !preset && pan === 0 && tilt === 0;
      if (ptzStopping.has(cam)) return;
      if (stop) {
        ptzPending.delete(cam);
        ptzStopping.add(cam);
      } else if (ptzBusy.has(cam)) {
        if (!home && !preset) ptzPending.set(cam, { pan, tilt, time: performance.now() });
        else toast('Wait for the current move to finish');
        return;
      }
      if (!stop) ptzBusy.add(cam);
      let accepted = false;
      try {
        const res = await fetch(`/api/ptz/${encodeURIComponent(cam)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pan, tilt, home, preset })
        });
        const reply = await res.json().catch(() => null);
        if (res.status === 403) toast('PTZ denied. Check the trusted dashboard address.');
        else if (res.ok && reply?.ok) {
          toast(`PTZ command accepted for ${cam}`);
          accepted = !stop && !home && !preset;
          // Give the camera time to update its position before another relative step.
          if (accepted) await new Promise(resolve => setTimeout(resolve, 300));
        }
        else toast(reply?.error || `PTZ failed (${res.status})`);
      } catch {
        toast('PTZ request failed');
      } finally {
        if (stop) {
          ptzStopping.delete(cam);
        } else {
          ptzBusy.delete(cam);
          const next = ptzPending.get(cam);
          ptzPending.delete(cam);
          if (next && accepted && !document.hidden && performance.now() - next.time < 1200) {
            sendPtz(cam, next.pan, next.tilt);
          } else if (next) toast('Move skipped. Try again.');
        }
      }
    }

    async function restartStream(cam) {
      try {
        const res = await fetch(`/api/restart-stream/${encodeURIComponent(cam)}`, { method: 'POST', headers: { 'Content-Type': 'application/json' } });
        const reply = await res.json().catch(() => null);
        toast(res.ok && reply?.ok ? `Refresh requested for ${cam}` : reply?.error || `Refresh failed (${res.status})`);
        setTimeout(load, 2500);
      } catch {
        toast('Reset request failed');
      }
    }

    async function toggleProtect(cam, nextEnabled) {
      try {
        const res = await fetch(`/api/cameras/${encodeURIComponent(cam)}/onvif`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: nextEnabled })
        });
        if (res.status === 403) toast('Use the authorized bridge dashboard to change ONVIF.');
        else toast(res.ok ? `${cam} ${nextEnabled ? 'ONVIF enabled' : 'ONVIF disabled'}` : `Toggle failed (${res.status})`);
        load();
      } catch {
        toast('Toggle request failed');
      }
    }

    async function testMotion(cam) {
      try {
        const res = await fetch(`/api/events/${encodeURIComponent(cam)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind: 'motion', active: true })
        });
        toast(res.ok ? `Sent ONVIF motion event for ${cam}` : `Motion trigger failed (${res.status})`);
      } catch {
        toast('Motion trigger failed');
      }
    }

    async function wakeCamera(cam) {
      try {
        const res = await fetch(`/api/cameras/${encodeURIComponent(cam)}/wake`, { method: 'POST' });
        toast(res.ok ? `Wakeup sent to ${cam}` : `Wake failed (${res.status})`);
      } catch {
        toast('Wake request failed');
      }
    }

    function fmtBitrate(kbps) {
      if (!kbps || kbps <= 0) return '';
      if (kbps >= 1000) return ` · ${(kbps / 1000).toFixed(2)} Mbps`;
      return ` · ${Math.round(kbps)} kbps`;
    }

    function fmtBytes(n) {
      if (!n) return '';
      if (n > 1048576) return ` · ${(n / 1048576).toFixed(1)} MB`;
      if (n > 1024) return ` · ${(n / 1024).toFixed(0)} KB`;
      return ` · ${n} B`;
    }

    function endpointAddress(c) {
      return c.enabled && !c.can_request_lease && c.host && c.rtsp ? `${c.host}:${Number(c.port)}` : '';
    }

    function endpointButtons(c) {
      if (c.enabled && c.can_request_lease) {
        return `<button type="button" class="btn" data-toggle-cam="${esc(c.name)}" data-next-enabled="1">Make discoverable</button>`;
      }
      const address = endpointAddress(c);
      if (!address) return '';
      return `<button class="copy-btn" type="button" data-copy="${esc(address)}" data-label="ONVIF address">
          <span class="lbl">ONVIF</span><span>${esc(address)}</span>
        </button>
        <button class="copy-btn" type="button" data-copy="${esc(c.rtsp)}" data-label="RTSP URL">
          <span class="lbl">RTSP</span><span>${esc(c.rtsp.replace('rtsp://', ''))}</span>
        </button>`;
    }

    function protectStatus(c) {
      const adoption = c.adoption_verified ? 'Adopted (verified ' + c.adoption_verified + ')' : 'Adoption unverified';
      return (c.discovery || 'Discovery unknown') + ' · ' + adoption;
    }

    function render() {
      const grid = document.getElementById('grid');
      if (!state.data) return;
      const cams = state.data.cameras.filter(c => {
        if (state.filter === 'ptz' && !c.ptz) return false;
        if (state.filter === 'enabled' && !c.enabled) return false;
        if (state.filter === 'off' && c.enabled) return false;
        if (state.query && !`${c.nickname} ${c.name} ${c.model}`.toLowerCase().includes(state.query)) return false;
        return true;
      });

      if (!cams.length) {
        grid.innerHTML = '<div class="empty">No cameras match your current filter.</div>';
        return;
      }

      const host = state.data.host_ip;
      const go2rtcPort = state.data.go2rtc_port || 1984;
      const ts = Date.now();

      grid.innerHTML = cams.map(c => {
        const safeName = esc(c.name);
        const safeNick = esc(c.nickname);
        const safeModel = esc(c.model);
        const safeFw = esc(c.fw);
        const safeMac = esc(c.mac);
        const mediaHtml = !c.enabled
          ? `<div class="media-off"><div class="media-off-inner"><span class="media-off-icon">⏻</span><span>Camera disabled</span></div></div>`
          : state.mode === 'live'
          ? `<iframe src="http://${esc(host)}:${Number(go2rtcPort)}/stream.html?src=${encodeURIComponent(c.name)}&mode=webrtc,mse" allow="autoplay; fullscreen" loading="lazy" title="${safeNick} live stream"></iframe>`
          : `<img src="/api/snapshot/${encodeURIComponent(c.name)}?t=${ts}" alt="${safeNick} snapshot" loading="lazy" />`;

        const h = c.health || {};
        const rateTxt = fmtBitrate(h.bitrate_kbps) || fmtBytes(h.bytes_recv);
        const statusChip = h.stalled
          ? `<span class="chip warn" data-health-chip="${safeName}">▲ Stalled</span>`
          : h.protect_connected
            ? `<span class="chip protect" data-health-chip="${safeName}">● Protect${rateTxt}</span>`
            : h.state !== 'streaming'
              ? `<span class="chip warn" data-health-chip="${safeName}">${esc(h.state || 'unknown')}</span>`
              : `<span class="chip live" data-health-chip="${safeName}">● ${Number(c.width)}×${Number(c.height)}${rateTxt}</span>`;

        const ptzHtml = c.ptz ? `
          <div class="ptz-bar">
            <span class="ptz-label">PTZ</span>
            <div class="ptz-pad" data-direct-ptz="${c.directPtz ? safeName : ''}">
              <button class="ptz-btn" type="button" aria-label="Pan left" data-ptz-cam="${safeName}" data-pan="-0.5" data-tilt="0">◀</button>
              <button class="ptz-btn" type="button" aria-label="Tilt up" data-ptz-cam="${safeName}" data-pan="0" data-tilt="0.5">▲</button>
              <button class="ptz-btn" type="button" aria-label="Home position" data-ptz-cam="${safeName}" data-home="1">⌂</button>
              <button class="ptz-btn" type="button" aria-label="Tilt down" data-ptz-cam="${safeName}" data-pan="0" data-tilt="-0.5">▼</button>
              <button class="ptz-btn" type="button" aria-label="Pan right" data-ptz-cam="${safeName}" data-pan="0.5" data-tilt="0">▶</button>
              <button class="ptz-btn" type="button" aria-label="Stop movement" data-ptz-cam="${safeName}" data-pan="0" data-tilt="0">■</button>
              <button class="ptz-btn" type="button" title="Preset 1" data-ptz-cam="${safeName}" data-preset="1">1</button>
              <button class="ptz-btn" type="button" title="Preset 2" data-ptz-cam="${safeName}" data-preset="2">2</button>
            </div>
          </div>` : '';

        return `
          <article class="card">
            <div class="media">
              ${mediaHtml}
              <div class="media-badges">
                ${!c.enabled ? `<span class="chip warn">⏻ Disabled</span>` : statusChip}
                <span class="chip protect" data-relay-chip="${safeName}" style="${c.keystone?.ready ? '' : 'display:none'}">Relay active</span>
                ${c.ptz ? '<span class="chip ptz">PTZ</span>' : `<span class="chip">${safeModel}</span>`}
              </div>
            </div>
            <div class="card-body">
              <div class="card-head">
                <div>
                  <h2 class="cam-title">${safeNick}</h2>
                  <div class="cam-meta">${safeModel} · FW ${safeFw} · ${safeMac}</div>
                </div>
                <div style="display:flex; gap:6px; align-items:center;">
                  <button class="btn" style="height:30px; padding:0 9px; font-size:0.72rem; ${c.enabled ? 'border-color:var(--ok); color:var(--ok); background:var(--ok-soft);' : 'border-color:var(--warn); color:var(--warn); background:var(--warn-soft);'}" type="button" data-toggle-cam="${safeName}" data-next-enabled="${c.enabled ? '0' : '1'}" title="${c.enabled ? 'Disable this camera' : 'Re-enable this camera'}">${c.enabled ? 'ONVIF on' : '⏻ Enable'}</button>
                  ${c.enabled && c.wakeable ? `<button class="ptz-btn" type="button" title="Wake battery/doorbell camera" aria-label="Wake camera" data-wake-cam="${safeName}">☀</button>` : ''}
                  ${c.enabled ? `<button class="ptz-btn" type="button" title="Send test ONVIF motion event" aria-label="Send test motion event" data-motion-cam="${safeName}">⚡</button>` : ''}
                  ${c.enabled ? `<button class="ptz-btn" type="button" title="Reset stream" aria-label="Reset stream" data-reset-cam="${safeName}">↻</button>` : ''}
                </div>
              </div>
              <div class="cam-meta" data-discovery="${safeName}">${esc(protectStatus(c))}</div>
              <div class="endpoints" data-endpoints="${safeName}">${endpointButtons(c)}</div>
              ${ptzHtml}
            </div>
          </article>`;
      }).join('');
    }

    document.getElementById('grid').addEventListener('click', e => {
      const copyBtn = e.target.closest('[data-copy]');
      if (copyBtn) {
        copyText(copyBtn.dataset.copy, copyBtn.dataset.label || 'value');
        return;
      }
      const ptzBtn = e.target.closest('[data-ptz-cam]');
      if (ptzBtn) {
        sendPtz(
          ptzBtn.dataset.ptzCam,
          Number(ptzBtn.dataset.pan || 0),
          Number(ptzBtn.dataset.tilt || 0),
          ptzBtn.dataset.home === '1',
          ptzBtn.dataset.preset || ''
        );
        return;
      }
      const resetBtn = e.target.closest('[data-reset-cam]');
      if (resetBtn) {
        restartStream(resetBtn.dataset.resetCam);
        return;
      }
      const toggleBtn = e.target.closest('[data-toggle-cam]');
      if (toggleBtn) {
        toggleProtect(toggleBtn.dataset.toggleCam, toggleBtn.dataset.nextEnabled === '1');
        return;
      }
      const motionBtn = e.target.closest('[data-motion-cam]');
      if (motionBtn) {
        testMotion(motionBtn.dataset.motionCam);
        return;
      }
      const wakeBtn = e.target.closest('[data-wake-cam]');
      if (wakeBtn) {
        wakeCamera(wakeBtn.dataset.wakeCam);
      }
    });

    function updateAdoptionRows(enabledCams) {
      document.getElementById('adopt-rows').innerHTML = enabledCams.map(c => {
        const kr = c.keystone || {};
        const aiLabel = kr.ready ? `Ready (${kr.score}/${kr.max_score})` : `Check (${kr.score || 0}/${kr.max_score || 4})`;
        return `<tr><td>${esc(c.nickname)}<br>${esc(protectStatus(c))}</td><td class="mono">${esc(endpointAddress(c) || "—")}</td><td class="mono">${esc(endpointAddress(c) ? c.rtsp : "—")}</td><td>${esc(aiLabel)}</td><td>${c.ptz ? 'Yes' : '—'}</td></tr>`;
      }).join('');
    }

    function updateTelemetryInPlace(data) {
      const prior = new Map((state.data?.cameras || []).map(c => [c.name, c]));
      state.data = data;
      const cams = data.cameras || [];
      const enabledCams = cams.filter(c => c.enabled);
      document.getElementById('m-count').textContent = `${enabledCams.length} / ${cams.length} Active`;
      document.getElementById('m-slots').textContent = `${enabledCams.filter(c => c.discovery === 'Discoverable').length} discoverable`;
      updateAdoptionRows(enabledCams);
      for (const c of cams) {
        const prev = prior.get(c.name);
        if (!prev || c.host !== prev.host || c.rtsp !== prev.rtsp || c.enabled !== prev.enabled || c.can_request_lease !== prev.can_request_lease) {
          const box = document.querySelector(`[data-endpoints="${CSS.escape(c.name)}"]`);
          if (box) box.innerHTML = endpointButtons(c);
        }
        const discovery = document.querySelector(`[data-discovery="${CSS.escape(c.name)}"]`);
        if (discovery) discovery.textContent = protectStatus(c);
        const el = document.querySelector(`[data-health-chip="${CSS.escape(c.name)}"]`);
        if (!el) continue;
        const h = c.health || {};
        const rateTxt = fmtBitrate(h.bitrate_kbps) || fmtBytes(h.bytes_recv);
        const relay = document.querySelector(`[data-relay-chip="${CSS.escape(c.name)}"]`);
        if (relay) relay.style.display = c.keystone?.ready ? '' : 'none';
        if (h.stalled) {
          el.className = 'chip warn';
          el.textContent = '▲ Stalled';
        } else if (h.protect_connected) {
          el.className = 'chip protect';
          el.textContent = `● Protect${rateTxt}`;
        } else if (h.state !== 'streaming') {
          el.className = 'chip warn';
          el.textContent = h.state || 'unknown';
        } else {
          el.className = 'chip live';
          el.textContent = `● ${Number(c.width)}×${Number(c.height)}${rateTxt}`;
        }
      }
    }

    function connectSSE() {
      if (typeof EventSource === 'undefined') return;
      try {
        const es = new EventSource('/api/events/stream');
        es.onmessage = ev => {
          try { updateTelemetryInPlace(JSON.parse(ev.data)); } catch {}
        };
        es.onerror = () => {
          es.close();
          setTimeout(connectSSE, 10000);
        };
      } catch {}
    }

    async function load() {
      const res = await fetch('/api/status');
      state.data = await res.json();
      const cams = state.data.cameras || [];
      const enabledCams = cams.filter(c => c.enabled);
      const ks = state.data.keystone || {};
      document.getElementById('m-count').textContent = `${enabledCams.length} / ${cams.length} Active`;
      document.getElementById('m-slots').textContent = `${enabledCams.filter(c => c.discovery === 'Discoverable').length} discoverable`;
      document.getElementById('m-audio').textContent = state.data.audio_aac ? 'AAC Audio ON' : 'Video Only';
      document.getElementById('m-rtsp').textContent = `RTSP :${state.data.rtsp_port}`;
      document.getElementById('m-wsd').textContent = state.data.ws_discovery ? 'WS-Discovery ON' : 'WS-Discovery OFF';
      document.getElementById('keystone-summary').textContent = ks.configured
        ? `Keystone (${ks.url}): ${ks.reachable ? '● Reachable' : '▲ Unreachable'} · ONVIF enabled: ${enabledCams.length}`
        : `Keystone ONVIF enabled: ${enabledCams.length} · AAC Smart Audio: ${state.data.audio_aac ? 'Ready' : 'Off'} · ONVIF Events: ${state.data.onvif_events ? 'Enabled' : 'Off'}`;
      document.getElementById('adopt-creds').textContent = `ONVIF Username: ${state.data.onvif_user}  |  Password: ${state.data.onvif_pass_hint}`;
      updateAdoptionRows(enabledCams);
      applyCols(state.cols);
      applyMode(state.mode);
    }

    document.getElementById('btn-refresh').addEventListener('click', load);
    load().then(connectSSE);
  </script>
</body>
</html>
"""
