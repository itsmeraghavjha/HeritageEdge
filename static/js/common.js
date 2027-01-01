(function () {
  'use strict';

  const DEFAULTS = {
    price_change_pct: 0,
    promo_add_pp: 0,
    trade_margin_add_pp: 0,
    rebate_add_pp: 0,
    volume_change_pct: 0,
    cogs_change_pct: 0,
    freight_change_pct: 0,
  };

  const GROUPS = [
    {
      title: 'Price and promotion',
      levers: [
        { key: 'price_change_pct', label: 'MRP change', min: -10, max: 10, step: 0.5, unit: '%', signed: true,
          hint: 'Moves shelf price and invoice price together.' },
        { key: 'promo_add_pp', label: 'Extra promo discount', min: -5, max: 15, step: 0.5, unit: ' pp', signed: true,
          hint: 'Added to each chain’s current promo, as a share of invoice value.' },
      ],
    },
    {
      title: 'Chain terms',
      levers: [
        { key: 'trade_margin_add_pp', label: 'Trade margin change', min: -3, max: 5, step: 0.25, unit: ' pp', signed: true,
          hint: 'Chain margin as a share of MRP. More margin pushes more volume.' },
        { key: 'rebate_add_pp', label: 'Other deductions and display fees', min: -2, max: 4, step: 0.25, unit: ' pp', signed: true,
          hint: 'The gap between list invoice and billed price (credit notes, fees, other schemes), as a share of invoice value. Some of it buys visibility.' },
      ],
    },
    {
      title: 'Volume you expect',
      note: 'Your own view of how much more or less these levers will sell. Applies to the chains, states and SKUs in scope.',
      levers: [
        { key: 'volume_change_pct', label: 'Volume change', min: -20, max: 50, step: 1, unit: '%', signed: true,
          hint: 'The change in packs sold that you expect from the levers above. This is your call: the model does not forecast it. Today’s volume is shown next to each row below.' },
      ],
    },
    {
      title: 'Costs',
      note: window.HE_LIMITED ? 'Costs apply to all your accounts.' : 'Costs apply to every chain, state and SKU.',
      levers: [
        { key: 'cogs_change_pct', label: 'COGS change', min: -10, max: 15, step: 0.5, unit: '%', signed: true,
          hint: 'Moves the whole COGS line from the MIS, for example a milk, packing or other input cost change.' },
        { key: 'freight_change_pct', label: 'S&D / freight cost', min: -10, max: 20, step: 0.5, unit: '%', signed: true,
          hint: 'Scales the whole sales, distribution and freight line from the MIS.' },
      ],
    },
  ];
  const FLAT = GROUPS.flatMap((g) => g.levers);

  const PRESETS = [
    { id: 'festive', name: 'Festive display push',
      levers: { promo_add_pp: 4, rebate_add_pp: 1, volume_change_pct: 6 } },
    { id: 'price3', name: 'Price increase of 3%', levers: { price_change_pct: 3 } },
    { id: 'cogs5', name: 'COGS up 5%', levers: { cogs_change_pct: 5 } },
    { id: 'cogs5price2', name: 'COGS up 5%, price up 2%',
      levers: { cogs_change_pct: 5, price_change_pct: 2 } },
    { id: 'margin1', name: 'Give chains 1 pp more margin', levers: { trade_margin_add_pp: 1 } },
  ];

  const STATE_KEY = 'heritageedge:scenario:v2';
  const SAVED_KEY = 'heritageedge:saved:v2';
  // A selection (scope or filter) is {dimension id: [option ids]}. A missing dimension means "all".
  const emptyScope = () => ({});
  const OLD_KEYS = { chains: 'chain', states: 'state', cities: 'city', sos: 'so', families: 'family', skus: 'sku' };

  function read(key, fallback, store) {
    try {
      const raw = (store || localStorage).getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (e) { return fallback; }
  }
  function write(key, value, store) {
    try { (store || localStorage).setItem(key, JSON.stringify(value)); } catch (e) { /* storage unavailable */ }
  }

  // Older saves used plural keys (chains, states, skus). Convert them and drop empty lists.
  function normalizeSelection(sel) {
    const out = {};
    Object.keys(sel || {}).forEach((k) => {
      const list = Array.isArray(sel[k]) ? sel[k].map(String) : [];
      if (list.length) out[OLD_KEYS[k] || k] = list;
    });
    return out;
  }
  // Drop ids that do not exist in the current data, so a stale choice cannot silently hide every row.
  function pruneSelection(sel, dims) {
    const out = {};
    dims.forEach((d) => {
      const known = new Set(d.options.map((o) => String(o.id)));
      const keep = ((sel || {})[d.id] || []).filter((id) => known.has(String(id)));
      if (keep.length) out[d.id] = keep;
    });
    return out;
  }
  function describeSelection(sel, dims) {
    const parts = [];
    dims.forEach((d) => {
      const ids = (sel || {})[d.id] || [];
      if (!ids.length) return;
      const names = ids.map((id) => (d.options.find((o) => String(o.id) === String(id)) || { name: id }).name);
      parts.push(`${d.name}: ${names.slice(0, 2).join(', ')}${names.length > 2 ? ` and ${names.length - 2} more` : ''}`);
    });
    return parts.join('; ');
  }
  const hasSelection = (sel) => Object.keys(sel || {}).some((k) => (sel[k] || []).length);

  /* ---------- row adjustments: a lever set on one chain, product category, SKU or state ---------- */
  const ADJUST_DIMS = ['chain', 'family', 'sku', 'state', 'row'];       // 'row' is set from the scenario sheet
  const ADJUST_KEYS = ['price_change_pct', 'promo_add_pp', 'trade_margin_add_pp', 'rebate_add_pp', 'volume_change_pct'];
  function normalizeAdjust(raw) {
    const out = {};
    ADJUST_DIMS.forEach((dim) => {
      Object.keys((raw || {})[dim] || {}).forEach((id) => {
        const clean = {};
        ADJUST_KEYS.forEach((k) => {
          const v = Number(raw[dim][id][k]);
          if (v && Number.isFinite(v)) clean[k] = v;
        });
        if (Object.keys(clean).length) (out[dim] = out[dim] || {})[String(id)] = clean;
      });
    });
    return out;
  }
  const adjustCount = (adjust) => ADJUST_DIMS.reduce((n, d) => n + Object.keys((adjust || {})[d] || {}).length, 0);
  // What goes to the server as "levers": the screen's levers plus the row adjustments.
  const leversPayload = (state) => (adjustCount(state.adjust)
    ? Object.assign({}, state.levers, { adjust: state.adjust }) : state.levers);

  // The levers being worked on live in this browser tab only (sessionStorage): opening the app afresh starts from the
  // baseline with no scenario applied, while moving between the simulator and the P&L in the same tab keeps them.
  function loadState() {
    const s = read(STATE_KEY, null, sessionStorage) || {};
    return {
      levers: Object.assign({}, DEFAULTS, s.levers || {}),
      scope: normalizeSelection(s.scope),
      adjust: normalizeAdjust(s.adjust),
    };
  }
  function saveState(state) { write(STATE_KEY, state, sessionStorage); }

  // "Is this work saved as a scenario?" A snapshot of the levers and scope that does not depend on the order things were
  // ticked or typed is kept per tab when a scenario is saved (from the simulator or after a sheet upload on the P&L); the
  // simulator compares it with the current work when someone leaves. Same work always gives the same text.
  const MARK_KEY = 'heritageedge:savedmark:v1';
  const canon = (v) => {
    if (Array.isArray(v)) return v.map(canon).map((x) => JSON.stringify(x)).sort().map((x) => JSON.parse(x));
    if (v && typeof v === 'object') return Object.keys(v).sort().reduce((o, k) => { o[k] = canon(v[k]); return o; }, {});
    return typeof v === 'number' || (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v))) ? Number(v) : v;
  };
  const fingerprint = (state) => JSON.stringify(canon([leversPayload({ levers: state.levers, adjust: normalizeAdjust(state.adjust) }),
    normalizeSelection(state.scope)]));
  function readSavedMark() { try { return sessionStorage.getItem(MARK_KEY); } catch (e) { return null; } }
  function markSaved(state) {
    const m = fingerprint(state);
    try { sessionStorage.setItem(MARK_KEY, m); } catch (e) { /* no storage: the leave prompt may show */ }
    return m;
  }
  function loadSaved() {
    const list = read(SAVED_KEY, null) || read('heritageedge:saved:v1', []);
    return list.map((x) => Object.assign({}, x, { scope: normalizeSelection(x.scope), adjust: normalizeAdjust(x.adjust) }));
  }
  function storeSaved(list) { write(SAVED_KEY, list); }

  /* ---------- searchable multi-select, one per dimension ----------
     cfg: { host, dims: [{id, name, options: [{id, name}]}], holder, key, onChange, mode }
     The selection lives at holder[key] and is replaced (not edited) on every change.
     mode 'popover' draws dropdown buttons; 'inline' draws collapsible rows for narrow panels. */
  const MAX_SHOWN = 400;
  /* Usage counting: which filter dimension was used on which screen, once per page load. Never the chosen values. */
  const tracked = new Set();
  function trackFilter(dim) {
    const screen = location.pathname.indexOf('/pnl') === 0 ? 'pnl' : 'simulator';
    if (tracked.has(screen + dim)) return;
    tracked.add(screen + dim);
    try {
      fetch('/api/usage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive: true,
                            body: JSON.stringify({ filter: dim, screen }) }).catch(() => {});
    } catch (e) { /* counting must never get in the way */ }
  }
  /* Same for levers: which lever was moved away from its default, once per page load. Never the value. */
  function trackLever(key) {
    if (tracked.has('lever' + key)) return;
    tracked.add('lever' + key);
    try {
      fetch('/api/usage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, keepalive: true,
                            body: JSON.stringify({ lever: key }) }).catch(() => {});
    } catch (e) { /* counting must never get in the way */ }
  }
  function buildSelectors(cfg) {
    const { host, dims, holder, key, onChange } = cfg;
    const combos = cfg.combos || null;      // when given, each list shows only values that exist with the other choices
    const dimIndex = Object.fromEntries(dims.map((d, i) => [d.id, i]));
    const inline = cfg.mode === 'inline';
    const byId = Object.fromEntries(dims.map((d) => [d.id, d]));
    const sel = () => holder[key] || {};

    const panel = (d) => `
      <input type="search" class="text msel-search" placeholder="Search ${esc(d.name.toLowerCase())}" aria-label="Search ${esc(d.name)}">
      <div class="msel-actions">
        <button type="button" class="link-btn" data-act="all">Select shown</button>
        <button type="button" class="link-btn" data-act="none">Clear</button>
      </div>
      <ul class="msel-list"></ul>`;

    host.innerHTML = dims.map((d) => inline
      ? `<details class="isel" data-dim="${d.id}">
           <summary><span class="isel-name">${esc(d.name)}</span><span class="isel-val"></span></summary>
           <div class="isel-body">${panel(d)}</div></details>`
      : `<div class="msel" data-dim="${d.id}">
           <button type="button" class="msel-btn" aria-haspopup="true" aria-expanded="false">${esc(d.name)}<span class="msel-badge" hidden></span></button>
           <div class="msel-pop" hidden>${panel(d)}</div></div>`).join('');

    const roots = [...host.querySelectorAll('[data-dim]')];
    const rootOf = (el) => el.closest('[data-dim]');

    // Values of this dimension that appear in at least one line matching every choice made in the other dimensions.
    function allowedIds(dimId) {
      if (!combos) return null;
      const others = dims.filter((e) => e.id !== dimId && (sel()[e.id] || []).length)
        .map((e) => [dimIndex[e.id], new Set(sel()[e.id].map(String))]);
      if (!others.length) return null;
      const i = dimIndex[dimId], ok = new Set();
      combos.forEach((c) => { if (others.every(([j, s]) => s.has(c[j]))) ok.add(c[i]); });
      return ok;
    }
    function shown(root) {
      const d = byId[root.dataset.dim];
      const q = root.querySelector('.msel-search').value.trim().toLowerCase();
      const ok = allowedIds(d.id);
      const chosen = new Set((sel()[d.id] || []).map(String));
      return d.options.filter((o) => (!ok || ok.has(String(o.id)) || chosen.has(String(o.id)))
        && (!q || o.name.toLowerCase().includes(q)));
    }
    function paint(root) {
      const d = byId[root.dataset.dim];
      const chosen = new Set((sel()[d.id] || []).map(String));
      const items = shown(root);
      root.querySelector('.msel-list').innerHTML = items.slice(0, MAX_SHOWN).map((o) =>
        `<li><label><input type="checkbox" value="${esc(o.id)}"${chosen.has(String(o.id)) ? ' checked' : ''}>
         <span>${esc(o.name)}</span></label></li>`).join('') +
        (items.length > MAX_SHOWN ? `<li class="msel-empty">Showing the first ${MAX_SHOWN}. Search to narrow the list.</li>` : '') +
        (items.length ? '' : '<li class="msel-empty">No matches</li>');
    }
    function summarize(root) {
      const d = byId[root.dataset.dim];
      const ids = sel()[d.id] || [];
      if (inline) {
        const val = root.querySelector('.isel-val');
        val.textContent = !ids.length ? 'All'
          : ids.length === 1 ? (d.options.find((o) => String(o.id) === String(ids[0])) || { name: ids[0] }).name
            : `${ids.length} selected`;
        val.classList.toggle('has-value', ids.length > 0);
      } else {
        const badge = root.querySelector('.msel-badge');
        badge.textContent = ids.length || '';
        badge.hidden = !ids.length;
        root.querySelector('.msel-btn').classList.toggle('has-value', ids.length > 0);
      }
    }
    function setDim(dim, ids) {
      const next = Object.assign({}, sel());
      if (ids.length) next[dim] = ids; else delete next[dim];
      holder[key] = next;
    }
    function refresh() { roots.forEach((r) => { paint(r); summarize(r); }); }
    const repaintAll = () => roots.forEach(paint);

    host.addEventListener('input', (e) => {
      if (e.target.classList.contains('msel-search')) paint(rootOf(e.target));
    });
    host.addEventListener('change', (e) => {
      const box = e.target.closest('input[type=checkbox]');
      if (!box) return;
      const root = rootOf(box);
      const dim = root.dataset.dim;
      const set = new Set(sel()[dim] || []);
      if (box.checked) { set.add(box.value); trackFilter(dim); } else set.delete(box.value);
      setDim(dim, [...set]);
      summarize(root);
      repaintAll();
      onChange();
    });
    host.addEventListener('click', (e) => {
      const root = rootOf(e.target);
      if (!root) return;
      const act = e.target.dataset && e.target.dataset.act;
      if (act) {
        const dim = root.dataset.dim;
        if (act === 'none') setDim(dim, []);
        else { setDim(dim, [...new Set([...(sel()[dim] || []), ...shown(root).map((o) => String(o.id))])]); trackFilter(dim); }
        summarize(root);
        repaintAll();
        onChange();
        return;
      }
      const btn = e.target.closest('.msel-btn');
      if (btn) {
        const pop = root.querySelector('.msel-pop');
        const open = pop.hidden;
        closeAll();
        pop.hidden = !open;
        btn.setAttribute('aria-expanded', String(open));
        if (open) root.querySelector('.msel-search').focus();
      }
    });
    function closeAll() {
      host.querySelectorAll('.msel-pop').forEach((p) => { p.hidden = true; });
      host.querySelectorAll('.msel-btn').forEach((b) => b.setAttribute('aria-expanded', 'false'));
    }
    if (!inline) {
      document.addEventListener('click', (e) => { if (!host.contains(e.target)) closeAll(); });
      document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeAll(); });
    }
    refresh();
    return { refresh };
  }

  async function postJson(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error('Request failed with status ' + r.status);
    return r;
  }

  /* ---------- transfers: a small progress box for slow downloads and uploads ---------- */
  const transfer = (() => {
    let box, text, bar, track, timer;
    function ensure() {
      if (box) return;
      box = document.createElement('div');
      box.className = 'xfer';
      box.setAttribute('role', 'status');
      box.setAttribute('aria-live', 'polite');
      box.hidden = true;
      box.innerHTML = '<div class="xfer-text"></div><div class="progress"><span></span></div>';
      document.body.appendChild(box);
      text = box.querySelector('.xfer-text');
      track = box.querySelector('.progress');
      bar = track.firstElementChild;
    }
    // fraction null = busy with no way to know how long (a bar that slides); 0..1 = a filled bar
    function show(message, fraction) {
      ensure();
      clearTimeout(timer);
      box.hidden = false;
      box.className = 'xfer';
      text.textContent = message;
      track.classList.toggle('is-busy', fraction == null);
      bar.style.width = fraction == null ? '' : `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`;
    }
    function finish(message, tone, ms) {
      ensure();
      clearTimeout(timer);
      if (!message) { box.hidden = true; return; }
      box.hidden = false;
      box.className = `xfer ${tone === 'error' ? 'is-error' : 'is-done'}`;
      text.textContent = message;
      track.classList.remove('is-busy');
      bar.style.width = '100%';
      timer = setTimeout(() => { box.hidden = true; }, ms || (tone === 'error' ? 8000 : 3500));
    }
    return { show, finish };
  })();

  // POSTs `body` as JSON and saves the reply as a file. The file is built on the server, so the first part has no
  // progress to report; once bytes arrive the bar follows them.
  async function download(url, body, filename, what) {
    transfer.show(`Preparing ${what}`, null);
    try {
      const r = await postJson(url, body);
      const total = Number(r.headers.get('Content-Length')) || 0;
      let blob;
      if (r.body && r.body.getReader && total) {
        const reader = r.body.getReader();
        const parts = [];
        let got = 0;
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          parts.push(value);
          got += value.length;
          transfer.show(`Downloading ${what}`, got / total);
        }
        blob = new Blob(parts);
      } else {
        transfer.show(`Downloading ${what}`, null);
        blob = await r.blob();
      }
      const link = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = link;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(link);
      transfer.finish(`${what[0].toUpperCase()}${what.slice(1)} downloaded. It is in your Downloads folder.`, 'done');
    } catch (e) {
      transfer.finish(`The ${what} could not be downloaded. Try again in a moment.`, 'error');
      throw e;
    }
  }

  // Uploads a FormData file and resolves {ok, status, body}. fetch cannot report upload progress, so this uses XHR.
  function uploadFile(url, form, what) {
    return new Promise((resolve) => {
      transfer.show(`Uploading ${what}`, 0);
      const xhr = new XMLHttpRequest();
      xhr.open('POST', url);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) transfer.show(`Uploading ${what}`, e.loaded / e.total); };
      xhr.upload.onload = () => transfer.show(`Reading ${what}`, null);
      xhr.onload = () => {
        let body = {};
        try { body = JSON.parse(xhr.responseText); } catch (e) { /* not JSON */ }
        const ok = xhr.status >= 200 && xhr.status < 300;
        transfer.finish(ok ? '' : (body.error || `The ${what} could not be read.`), ok ? 'done' : 'error');
        resolve({ ok, status: xhr.status, body });
      };
      xhr.onerror = () => {
        transfer.finish(`The ${what} could not be uploaded. Check that the app is still running.`, 'error');
        resolve({ ok: false, status: 0, body: { error: 'The upload failed.' } });
      };
      xhr.send(form);
    });
  }

  /* ---------- formatting ---------- */
  const MINUS = '−';
  const RUPEE = '₹';

  function inr(v) {
    const a = Math.abs(v);
    let t;
    if (a >= 1e7) t = (a / 1e7).toFixed(2) + ' Cr';
    else if (a >= 1e5) t = (a / 1e5).toFixed(1) + ' L';
    else t = Math.round(a).toLocaleString('en-IN');
    return (v < 0 && Math.round(a) !== 0 ? MINUS : '') + RUPEE + t;
  }
  function inrSigned(v) { return (v > 0 && Math.round(v) !== 0 ? '+' : '') + inr(v); }

  function lakh(v, d) {
    d = d === undefined ? 1 : d;
    const x = v / 1e5;
    const s = Math.abs(x).toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
    return (x < 0 && Number(s.replace(/,/g, '')) !== 0 ? MINUS : '') + s;
  }
  function lakhSigned(v, d) {
    const s = lakh(v, d);
    return v > 0 && Number(s.replace(/,/g, '')) !== 0 ? '+' + s : s;
  }
  function thousands(v, signed) {
    const x = v / 1e3;
    const s = Math.abs(x).toLocaleString('en-IN', { maximumFractionDigits: 0 });
    if (Number(s.replace(/,/g, '')) === 0) return '0';
    return (x < 0 ? MINUS : signed && x > 0 ? '+' : '') + s;
  }
  function pct(v, d) { return (v * 100).toFixed(d === undefined ? 1 : d) + '%'; }
  function pp(v) {
    const x = v * 100;
    if (Math.abs(x) < 0.05) return '0.0 pp';
    return (x > 0 ? '+' : MINUS) + Math.abs(x).toFixed(1) + ' pp';
  }
  function rel(base, now) { return base ? (now - base) / base : 0; }
  function relText(r) {
    const x = r * 100;
    if (Math.abs(x) < 0.05) return '0.0%';
    return (x > 0 ? '+' : MINUS) + Math.abs(x).toFixed(1) + '%';
  }
  /* Colour for a change: 'up' is good, 'down' is bad, 'flat' is nothing. */
  function tone(delta, goodWhenUp, eps) {
    if (Math.abs(delta) <= (eps || 0)) return 'flat';
    return (delta > 0) === (goodWhenUp !== false) ? 'up' : 'down';
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function leverText(l, v) {
    const n = Number(v);
    const body = String(+n.toFixed(2));
    return (l.signed && n > 0 ? '+' : n < 0 ? MINUS : '') + body.replace('-', '') + l.unit;
  }
  function changedLevers(levers) {
    return FLAT.filter((l) => Number(levers[l.key]) !== DEFAULTS[l.key])
      .map((l) => ({ key: l.key, label: l.label, text: leverText(l, levers[l.key]) }));
  }

  // A KAM never sees the lines below contribution. The server removes them from every answer; this only keeps the
  // screens from drawing empty rows and columns.
  const LIMITED = !!window.HE_LIMITED;
  const BELOW_CM = new Set(['pa', 'interest', 'mktg', 'nm', 'nm_pct', 'd_nm']);
  const allowedKey = (key) => !(LIMITED && BELOW_CM.has(key));

  /* Wording that follows what the data covers: a monthly run-rate, or the actual month to date. */
  const isMtd = (m) => !!(m && m.period && m.period.mtd);
  const isForecast = (m) => !!(m && m.period && m.period.forecast);
  const lakhUnit = (m) => (isMtd(m) || isForecast(m) ? `Rupees lakh, ${m.period.short}` : 'Rupees lakh a month');
  function periodText(m) {
    const parts = [];
    if (isMtd(m)) parts.push(`${m.period.label}. These are the actual figures so far, not a full month.`);
    if (isForecast(m)) parts.push(`${m.period.label}. This is a forecast, not actuals: packs so far x ${m.period.days} / ${m.period.billed_days}, with prices, offers and cost rates as billed.`);
    if (m && m.costs_from) parts.push(`Costs use the ${m.costs_from} MIS rates.`);
    return parts.join(' ');
  }
  function showPeriod(m) {
    const el = document.getElementById('periodNote');
    if (!el) return;
    el.textContent = periodText(m);
    el.hidden = !el.textContent;
  }

  window.HE = {
    LIMITED, allowedKey, isMtd, isForecast, lakhUnit, periodText, showPeriod,
    DEFAULTS, GROUPS, FLAT, PRESETS, trackLever,
    loadState, saveState, fingerprint, readSavedMark, markSaved, loadSaved, storeSaved, emptyScope,
    normalizeSelection, pruneSelection, describeSelection, hasSelection, buildSelectors,
    ADJUST_DIMS, ADJUST_KEYS, normalizeAdjust, adjustCount, leversPayload,
    postJson, download, uploadFile, transfer, inr, inrSigned, lakh, lakhSigned, thousands, pct, pp, rel, relText, tone, esc,
    leverText, changedLevers, MINUS,
  };

  // Logging out also clears the assistant conversation kept in this tab.
  document.querySelectorAll('form[action="/logout"]').forEach((f) => f.addEventListener('submit', () => {
    try { sessionStorage.removeItem('heritageedge:chat:v1'); sessionStorage.removeItem('heritageedge:chat:open'); } catch (e) { /* nothing to clear */ }
  }));

  /* ---------- collapsible sidebar ---------- */
  (function () {
    const btn = document.getElementById('sideToggle');
    if (!btn) return;
    const root = document.documentElement;
    const links = document.querySelectorAll('.nav a');

    function apply(collapsed, save) {
      root.classList.toggle('side-collapsed', collapsed);
      btn.setAttribute('aria-expanded', String(!collapsed));
      const label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
      btn.setAttribute('aria-label', label);
      btn.title = label;
      // Icon-only rail needs tooltips on the links.
      links.forEach((a) => {
        const text = a.querySelector('.nav-label').textContent.trim();
        if (collapsed) a.title = text; else a.removeAttribute('title');
      });
      if (save) {
        try { localStorage.setItem('heritageedge:sidebar', collapsed ? 'collapsed' : 'open'); } catch (e) { /* storage unavailable */ }
        // Let charts redraw at the new width once the layout has settled.
        setTimeout(() => window.dispatchEvent(new Event('resize')), 220);
      }
    }

    apply(root.classList.contains('side-collapsed'), false);
    btn.addEventListener('click', () => apply(!root.classList.contains('side-collapsed'), true));
  })();
})();

// Switching the period changes what every screen shows for this person only.
document.addEventListener('DOMContentLoaded', () => {
  const pick = document.getElementById('periodPick');
  if (!pick) return;
  pick.addEventListener('change', async () => {
    try {
      const r = await fetch('/api/period', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: pick.value }) });
      if (r.ok) { window.HE.leaving = true; location.reload(); }
    } catch (e) { /* stay on this period */ }
  });
});
