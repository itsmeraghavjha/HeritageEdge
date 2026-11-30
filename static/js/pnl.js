(function () {
  'use strict';
  const HE = window.HE;
  const $ = (id) => document.getElementById(id);
  const state = HE.loadState();
  const expanded = new Set();
  let mode = 'base';
  let data = null;
  let meta = null;
  let requestId = 0;

  // [header, key, kind, good when up]
  const COLS_ALL = [
    ['Volume (’000 packs)', 'units', 'k', true],
    ['Volume per day (LPD)', 'qty', 'q', true],
    ['Gross sales', 'gross', 'l', true],
    ['Promo', 'promo', 'l', false],
    ['Other deductions', 'rebates', 'l', false],
    ['Net revenue', 'net', 'l', true],
    ['COGS', 'cogs', 'l', false],
    ['Gross margin', 'gm', 'l', true],
    ['GM %', 'gm_pct', 'p', true],
    ['Over/under', 'ou', 'l', false],
    ['S&D / freight', 'logistics', 'l', false],
    ['Contribution (MC)', 'cm', 'l', true],
    ['MC %', 'cm_pct', 'p', true],
    ['P&A', 'pa', 'l', false],
    ['Interest', 'interest', 'l', false],
    ['Marketing', 'mktg', 'l', false],
    ['Net margin', 'nm', 'l', true],
    ['NM %', 'nm_pct', 'p', true],
  ];
  const OFFERED = COLS_ALL.filter((c) => HE.allowedKey(c[1]));
  const KEY_LINES = ['qty', 'gross', 'net', 'gm', 'cm', 'cm_pct', 'nm', 'nm_pct'];
  // Which columns to show is a per-person convenience kept in this browser; nothing is stored on the server.
  const COLS_KEY = 'heritageedge:pnlcols:v1';
  let hidden = new Set();
  try { hidden = new Set(JSON.parse(localStorage.getItem(COLS_KEY) || '[]')); } catch (e) { hidden = new Set(); }
  let COLS = OFFERED;
  function applyCols() {
    COLS = OFFERED.filter((c) => !hidden.has(c[1]));
    if (!COLS.length) { hidden.clear(); COLS = OFFERED; }          // never leave an empty table
    try { localStorage.setItem(COLS_KEY, JSON.stringify([...hidden])); } catch (e) { /* not kept, still works */ }
  }
  applyCols();
  const STRONG = new Set(['net', 'gm', 'cm', 'nm']);

  // Volume per day (LPD): litres plus kg added together (one kg counts as one litre), the monthly run-rate divided by
  // the days in the base months (meta.days).
  function qtyCell(node) {
    const days = (meta && meta.days) || 30;
    const lpd = (m) => (m.litres + m.kg) / days;
    const num = (v, signed) => {
      const t = Math.abs(v).toLocaleString('en-IN', { maximumFractionDigits: 0 });
      return signed ? (v > 0 ? '+' : HE.MINUS) + t : t;
    };
    const text = (v, signed) => (Math.abs(v) < 0.5 ? '–' : num(v, signed) + ' LPD');
    if (mode === 'delta') {
      const d = lpd(node.sim) - lpd(node.base);
      return `<td class="${HE.tone(d, true, 2)}">${text(d, true)}</td>`;
    }
    return `<td>${text(lpd(mode === 'base' ? node.base : node.sim), false)}</td>`;
  }

  const daysText = () => { const d = (meta && meta.days) || 30; return Number.isInteger(d) ? d : d.toFixed(1); };

  function cell(node, col) {
    const [, key, kind, goodUp] = col;
    if (kind === 'q') return qtyCell(node);
    const b = node.base[key], s = node.sim[key];
    let text, cls = '';
    if (mode === 'delta') {
      const d = s - b;
      if (kind === 'k') text = HE.thousands(d, true);
      else if (kind === 'l') text = HE.lakhSigned(d);
      else text = HE.pp(d);
      cls = HE.tone(d, goodUp, kind === 'p' ? 0.0005 : kind === 'k' ? 50 : 500);
    } else {
      const v = mode === 'base' ? b : s;
      text = kind === 'k' ? HE.thousands(v) : kind === 'l' ? HE.lakh(v) : HE.pct(v);
      if (kind !== 'p' && v < 0) cls = 'down';
    }
    return `<td class="${cls} ${STRONG.has(key) ? 'strong' : ''}">${text}</td>`;
  }

  function rowHtml(node, depth) {
    const hasKids = !!(node.children && node.children.length);
    const open = expanded.has(node.id);
    const toggle = hasKids
      ? `<button type="button" class="caret" data-id="${HE.esc(node.id)}" aria-expanded="${open}"
           aria-label="${open ? 'Collapse' : 'Expand'} ${HE.esc(node.label)}"></button>`
      : '<span class="caret-space"></span>';
    let html = `<tr class="depth-${Math.min(depth, 3)}${hasKids ? ' has-kids' : ''}">
      <th scope="row"><span class="name" style="padding-left:${depth * 20}px">${toggle}<span>${HE.esc(node.label)}</span></span></th>
      ${COLS.map((c) => cell(node, c)).join('')}</tr>`;
    if (hasKids && open) html += node.children.map((c) => rowHtml(c, depth + 1)).join('');
    return html;
  }

  function dimName(id) {
    const d = meta.dims.find((x) => x.id === id);
    return d ? d.name : id;
  }

  // Sorting: click a heading to sort by it (biggest first; names A to Z), click again to reverse, a third time to go back to
  // the original order. It orders the rows within each level (chains among themselves, the states inside each chain, and so
  // on) and uses the figure on screen, so in Change mode it sorts by the change. The Total row stays on top.
  let sortKey = null, sortDir = 1;                     // sortKey: a column key, 'name', or null; sortDir: 1 down, -1 up
  const sortValue = (node, key) => {
    if (key === 'name') return node.label;
    if (key === 'qty') {
      const days = (meta && meta.days) || 30, lpd = (m) => (m.litres + m.kg) / days;
      return mode === 'delta' ? lpd(node.sim) - lpd(node.base) : lpd(mode === 'base' ? node.base : node.sim);
    }
    return mode === 'delta' ? node.sim[key] - node.base[key] : (mode === 'base' ? node.base : node.sim)[key];
  };
  function sorted(nodes) {
    if (!sortKey) return nodes;
    const dir = sortKey === 'name' ? -sortDir : sortDir;          // names run A to Z on the first click
    return nodes.map((n) => (n.children && n.children.length ? Object.assign({}, n, { children: sorted(n.children) }) : n))
      .sort((a, b) => {
        const x = sortValue(a, sortKey), y = sortValue(b, sortKey);
        return (sortKey === 'name' ? String(x).localeCompare(String(y), 'en', { numeric: true }) * -dir : (y - x) * dir)
          || String(a.label).localeCompare(String(b.label));
      });
  }
  function headCell(label, key, cls) {
    const on = sortKey === key;
    const aria = on ? (sortDir === 1 ? (key === 'name' ? 'ascending' : 'descending') : (key === 'name' ? 'descending' : 'ascending')) : 'none';
    const mark = on ? ((sortDir === 1) === (key !== 'name') ? '▼' : '▲') : '';
    return `<th scope="col" class="${cls || ''}" aria-sort="${aria}"><button type="button" class="sortbtn" data-sort="${key}"
      title="Sort by ${HE.esc(label)}">${label}<span class="sortmark" aria-hidden="true">${mark}</span></button></th>`;
  }

  function render() {
    const head = `<thead><tr>${headCell(data.dims.map(dimName).join(', then '), 'name', 'first')}
      ${COLS.map((c) => headCell(c[0], c[1])).join('')}</tr></thead>`;
    const totalRow = `<tr class="total"><th scope="row"><span class="name">Total</span></th>
      ${COLS.map((c) => cell(data.total, c)).join('')}</tr>`;
    $('pnlTable').innerHTML = head + '<tbody>' + totalRow +
      sorted(data.tree).map((n) => rowHtml(n, 0)).join('') + '</tbody>';
    $('tableFoot').textContent = mode === 'delta'
      ? `Scenario minus baseline. ${HE.lakhUnit(meta)}, volume in thousand packs, volume per day (LPD), percentages in points.`
      : `${HE.lakhUnit(meta)} (1 lakh = 1,00,000). Volume in thousand packs. LPD is litres per day with kg counted as litres (one kg = one litre): litres plus kg ${HE.isMtd(meta) ? 'billed so far' : HE.isForecast(meta) ? 'forecast for the month' : 'for the month'}, divided by ${daysText()} days.`;
  }

  function drawColPicker() {
    $('colCount').textContent = COLS.length === OFFERED.length ? 'all' : `${COLS.length} of ${OFFERED.length}`;
    $('colList').innerHTML = OFFERED.map((c) => `<label class="colpick-item"><input type="checkbox" value="${c[1]}"
      ${hidden.has(c[1]) ? '' : 'checked'}> <span>${c[0]}</span></label>`).join('');
  }
  function setCols(hide) {
    hidden = new Set(hide);
    applyCols();
    drawColPicker();
    if (data) render();
  }
  $('colList').addEventListener('change', () => {
    const shown = new Set([...$('colList').querySelectorAll('input:checked')].map((i) => i.value));
    if (!shown.size) { drawColPicker(); return; }                  // keep at least one column
    setCols(OFFERED.filter((c) => !shown.has(c[1])).map((c) => c[1]));
  });
  $('colAll').addEventListener('click', () => setCols([]));
  $('colKey').addEventListener('click', () => setCols(OFFERED.filter((c) => !KEY_LINES.includes(c[1])).map((c) => c[1])));
  document.addEventListener('click', (e) => { if (!e.target.closest('#colPick')) $('colPick').open = false; });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('colPick').open = false; });
  drawColPicker();

  function allIds(nodes, out) {
    nodes.forEach((n) => { if (n.children) { out.push(n.id); allIds(n.children, out); } });
    return out;
  }

  function banner() {
    const list = HE.changedLevers(state.levers);
    const scope = HE.describeSelection(state.scope, meta.dims);
    const rowChanges = HE.adjustCount(state.adjust);
    if (!list.length && !rowChanges) {
      $('banner').className = 'banner';
      $('banner').innerHTML = 'No levers are set, so the scenario matches the baseline. <a href="/">Set levers in the simulator.</a>';
      return;
    }
    $('banner').className = 'banner is-live';
    $('banner').innerHTML = '<strong>Scenario applied:</strong> ' +
      list.map((l) => `${HE.esc(l.label)} ${HE.esc(l.text)}`).join(', ') +
      (rowChanges ? `${list.length ? '; ' : ''}${rowChanges} row${rowChanges > 1 ? 's' : ''} adjusted on their own` : '') +
      (scope ? `. Price, promo and chain-term levers apply only to: ${HE.esc(scope)}` : '') + '.';
  }

  function dims() {
    return DIM_IDS.map((id) => $(id).value).filter(Boolean);
  }

  async function load() {
    const id = ++requestId;
    try {
      const res = await (await HE.postJson('/api/pnl', { levers: HE.leversPayload(state), scope: state.scope, dims: dims() })).json();
      if (id !== requestId) return;
      data = res;
      if (!expanded.size) data.tree.forEach((n) => { if (n.children) expanded.add(n.id); });
      render();
    } catch (e) {
      $('pnlTable').innerHTML = '<tbody><tr><td class="error">Couldn’t load the P&amp;L. Check that the server is running, then reload the page.</td></tr></tbody>';
    }
  }

  const DIM_IDS = ['dim0', 'dim1', 'dim2', 'dim3', 'dim4', 'dim5'];
  const DEFAULT_DIMS = ['chain', 'state', 'city', 'sku', '', ''];

  // A level can't repeat one chosen above it, so grey those options out.
  function syncDims() {
    const chosen = new Set();
    DIM_IDS.forEach((id) => {
      const sel = $(id);
      [...sel.options].forEach((o) => { o.disabled = !!o.value && chosen.has(o.value); });
      if (sel.value && chosen.has(sel.value)) sel.value = '';
      if (sel.value) chosen.add(sel.value);
    });
  }

  function initSelects() {
    const opts = (withNone) => (withNone ? '<option value="">None</option>' : '') +
      meta.dims.map((d) => `<option value="${d.id}">${d.name}</option>`).join('');
    $('dimRow').innerHTML = DIM_IDS.map((id, i) => `
      <div class="field"><label for="${id}">${i === 0 ? 'Group by' : 'Then by'}</label>
      <select id="${id}" class="select">${opts(i > 0)}</select></div>`).join('');
    DIM_IDS.forEach((id, i) => { $(id).value = DEFAULT_DIMS[i]; });
    syncDims();
    DIM_IDS.forEach((id) => $(id).addEventListener('change', () => {
      syncDims();
      expanded.clear();
      load();
    }));
  }

  $('pnlTable').addEventListener('click', (e) => {
    const sb = e.target.closest('.sortbtn');
    if (sb) {
      const key = sb.dataset.sort;
      if (sortKey !== key) { sortKey = key; sortDir = 1; }
      else if (sortDir === 1) sortDir = -1;
      else sortKey = null;
      render();
      const again = document.querySelector(`.sortbtn[data-sort="${CSS.escape(key)}"]`);
      if (again) again.focus();
      return;
    }
    const btn = e.target.closest('.caret');
    if (!btn) return;
    const id = btn.dataset.id;
    if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
    render();
    const again = document.querySelector(`.caret[data-id="${CSS.escape(id)}"]`);
    if (again) again.focus();
  });

  document.querySelectorAll('.seg [role=radio]').forEach((b) => b.addEventListener('click', () => {
    mode = b.dataset.mode;
    document.querySelectorAll('.seg [role=radio]').forEach((x) =>
      x.setAttribute('aria-checked', String(x === b)));
    if (data) render();
  }));

  $('expandAll').addEventListener('click', () => {
    if (!data) return;
    allIds(data.tree, []).forEach((id) => expanded.add(id));
    render();
  });
  $('collapseAll').addEventListener('click', () => { expanded.clear(); if (data) render(); });

  $('exportBtn').addEventListener('click', async () => {
    const btn = $('exportBtn');
    btn.disabled = true;
    try {
      await HE.download('/api/export', { levers: HE.leversPayload(state), scope: state.scope, dims: dims() },
        'heritageedge-pnl.xlsx', 'Excel export');
    } catch (e) { /* the progress box already says it failed */ } finally { btn.disabled = false; }
  });

  // Scenario sheet: download the levers and row changes as Excel, edit them there, upload it back.
  function sheetNote(text, bad) {
    const el = $('sheetNote');
    $('sheetNoteText').textContent = text;
    el.className = bad ? 'banner is-error' : 'banner';
    el.hidden = !text;
    if (!text || bad) $('sheetActions').hidden = true;
  }

  // The sheet just applied can be saved as a scenario, which also gives it a summary page for management.
  let sheetName = '';
  function offerSave() {
    $('sheetActions').hidden = false;
    $('sheetSaveBtn').hidden = false;
    $('sheetSummaryLink').hidden = true;
    const d = $('saveDialog');
    $('saveName').value = sheetName;
    $('saveNote').value = '';
    $('saveError').textContent = '';
    if (d.showModal) { d.showModal(); $('saveName').select(); }
  }

  async function saveSheetScenario(thenView) {
    const name = $('saveName').value.trim();
    if (!name) { $('saveError').textContent = 'Give the scenario a name.'; return; }
    $('saveSubmit').disabled = $('saveOnly').disabled = true;
    try {
      const r = await fetch('/api/scenarios', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, note: $('saveNote').value, copy: true, levers: HE.leversPayload(state), scope: state.scope }) });
      const out = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(out.error || 'The scenario could not be saved.');
      $('saveDialog').close();
      HE.markSaved(state);                                  // the simulator must not ask to save this again
      if (thenView) { window.location.href = `/scenarios/${out.id}`; return; }
      $('sheetNoteText').textContent += ' Saved as a scenario.';
      $('sheetSaveBtn').hidden = true;
      $('sheetSummaryLink').href = `/scenarios/${out.id}`;
      $('sheetSummaryLink').hidden = false;
    } catch (err) { $('saveError').textContent = err.message; }
    finally { $('saveSubmit').disabled = $('saveOnly').disabled = false; }
  }
  $('saveForm').addEventListener('submit', (e) => { e.preventDefault(); saveSheetScenario(true); });
  $('saveOnly').addEventListener('click', () => saveSheetScenario(false));
  $('saveCancel').addEventListener('click', () => $('saveDialog').close());
  $('sheetSaveBtn').addEventListener('click', () => offerSave());

  $('sheetDownloadBtn').addEventListener('click', async () => {
    const btn = $('sheetDownloadBtn');
    btn.disabled = true;
    try {
      await HE.download('/api/scenario-sheet/download', { levers: HE.leversPayload(state), scope: state.scope },
        'heritageedge-scenario-sheet.xlsx', 'scenario sheet');
      sheetNote('');
    } catch (e) { /* the progress box already says it failed */ } finally { btn.disabled = false; }
  });

  $('sheetFile').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    e.target.value = '';
    if (!file) return;
    sheetName = file.name.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ').trim().slice(0, 80);
    const form = new FormData();
    form.append('file', file);
    sheetNote('');
    $('sheetUploadBtn').classList.add('is-disabled');
    try {
      const res = await HE.uploadFile('/api/scenario-sheet/upload', form, 'scenario sheet');
      if (!res.ok) { sheetNote(res.body.error || 'The sheet could not be read.', true); return; }
      const out = res.body;
      state.levers = Object.assign({}, state.levers, out.levers);
      state.adjust = HE.normalizeAdjust(out.adjust);
      const hadScope = HE.hasSelection(state.scope);
      state.scope = HE.normalizeSelection({});               // the sheet holds a scenario for every row
      HE.saveState(state);
      const rep = out.report;
      const parts = [`Scenario sheet applied: ${rep.levers_set} lever${rep.levers_set === 1 ? '' : 's'} and ${rep.changed_rows} row change${rep.changed_rows === 1 ? '' : 's'}.`];
      if (rep.clamped.length) parts.push(`Brought into the allowed range: ${rep.clamped.slice(0, 5).join('; ')}${rep.clamped.length > 5 ? ` and ${rep.clamped.length - 5} more` : ''}.`);
      if (rep.ignored.length) parts.push(`Ignored: ${rep.ignored.join('; ')}.`);
      if (hadScope) parts.push('The scope you had chosen was cleared, because the sheet sets each row itself.');
      sheetNote(parts.join(' '));
      mode = 'sim';
      document.querySelectorAll('.seg [role=radio]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.mode === 'sim')));
      banner();
      load();
      offerSave();
    } catch (err) {
      sheetNote('The sheet could not be read. Try again in a moment.', true);
    } finally { $('sheetUploadBtn').classList.remove('is-disabled'); }
  });

  fetch('/api/meta').then((r) => r.json()).then((m) => {
    meta = m;
    HE.showPeriod(meta);
    state.scope = HE.pruneSelection(state.scope, meta.dims);
    banner();
    initSelects();
    load();
  });
})();
