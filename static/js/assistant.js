// The assistant chat, on its own page and in the side panel. The conversation is kept in this tab's sessionStorage only, so it
// survives moving between screens and is gone when the tab closes or the person logs out. Nothing is stored on the server.
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const log = $('chatLog'), form = $('chatForm'), input = $('chatInput'), send = $('chatSend');
  const CHAT_KEY = 'heritageedge:chat:v1', OPEN_KEY = 'heritageedge:chat:open';
  const KEEP = 20;                         // messages kept: the last ten exchanges
  const emptyHtml = $('chatEmpty').outerHTML;
  let history = [];                        // [{role, text}] sent back with each question so it has context
  let shown = [];                          // [{kind, html, proposals}] what is on screen, to put back after a page change
  let busy = false, left = Number($('chat').dataset.left);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function leftText() {
    $('chatLeft').textContent = left > 0 ? `${left} questions left today` : 'No questions left today';
  }
  leftText();

  function add(kind, html) {
    const empty = $('chatEmpty');
    if (empty) empty.remove();
    const el = document.createElement('div');
    el.className = `chat-msg chat-${kind}`;
    el.innerHTML = html;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  function keep() {
    shown = shown.slice(-KEEP); history = history.slice(-KEEP);
    try { sessionStorage.setItem(CHAT_KEY, JSON.stringify({ history, shown })); } catch (e) { /* too big or no storage: it just will not carry over */ }
  }
  function restore() {
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(CHAT_KEY) || 'null'); } catch (e) { saved = null; }
    if (!saved || !Array.isArray(saved.shown) || !saved.shown.length) return;
    history = Array.isArray(saved.history) ? saved.history : [];
    shown = saved.shown;
    shown.forEach((m) => {
      const el = add(m.kind, m.html);
      if (m.wide) el.classList.add('chat-wide');
      el._proposals = m.proposals || [];
    });
  }
  function reset() {
    stopSpeaking();
    history = []; shown = [];
    try { sessionStorage.removeItem(CHAT_KEY); } catch (e) { /* nothing to clear */ }
    log.innerHTML = emptyHtml;
  }

  const rupees = (lakh) => {
    const v = Math.abs(lakh), sign = lakh < 0 ? '−' : '+';
    return v >= 100 ? `${sign}Rs ${(v / 100).toFixed(2)} crore` : `${sign}Rs ${v.toFixed(1)} lakh`;
  };

  function proposalButtons(proposals) {
    return proposals.map((p, i) => `<button type="button" class="btn btn-small chat-open" data-i="${i}">Open “${esc(p.label)}” in the simulator</button>
      <span class="chat-delta">${esc(rupees(p.cm_change))} contribution${p.cm_change_pct == null ? '' : ` (${p.cm_change_pct > 0 ? '+' : ''}${p.cm_change_pct}%)`}</span>`).join('<br>');
  }

  // Charts. The server sends the plotted figures from the engine; this only draws them (no chart library, no build step).
  const num = (v, unit) => {
    if (unit.startsWith('%')) return `${(+v.toFixed(1)).toLocaleString('en-IN')}%`;
    if (unit.startsWith('litres')) return Math.round(v).toLocaleString('en-IN');
    return (+v.toFixed(1)).toLocaleString('en-IN');
  };
  const short = (s, n = 26) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

  function barsSvg(rows, names, unit, label, tone) {
    const W = 640, L = 178, R = 58, many = names.length > 1;
    const vals = rows.flatMap((r) => r.vals);
    const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals), span = (hi - lo) || 1;
    const padL = lo < 0 ? 50 : 0, x0 = L + padL, plotW = W - R - x0;
    const x = (v) => x0 + ((v - lo) / span) * plotW, zero = x(0);
    const bh = 15, rowH = names.length * bh + 12, top = many ? 22 : 6;
    let y = top, out = '';
    if (many) out += names.map((n, i) => `<rect x="${L + i * 96}" y="2" width="11" height="11" class="${i ? 'bar-scn' : 'bar-base'}"/><text x="${L + i * 96 + 16}" y="12" class="chat-lbl">${esc(n)}</text>`).join('');
    rows.forEach((r) => {
      out += `<text x="${L - 8}" y="${y + (names.length * bh) / 2 + 4}" text-anchor="end" class="chat-lbl"><title>${esc(r.label)}</title>${esc(short(r.label))}</text>`;
      r.vals.forEach((v, i) => {
        const a = Math.min(zero, x(v)), w = Math.max(1, Math.abs(x(v) - zero));
        const cls = tone ? (v > 0 ? 'bar-up' : v < 0 ? 'bar-down' : 'bar-zero') : (i ? 'bar-scn' : 'bar-base');
        const ty = y + i * bh + 11, neg = v < 0;
        out += `<rect x="${a}" y="${y + i * bh}" width="${w}" height="${bh - 3}" class="${cls}"><title>${esc(r.label)}${many ? ` (${esc(names[i])})` : ''}: ${esc(num(v, unit))}</title></rect>
          <text x="${neg ? a - 4 : a + w + 4}" y="${ty}" text-anchor="${neg ? 'end' : 'start'}" class="bar-value">${esc(num(v, unit))}</text>`;
      });
      y += rowH;
    });
    out += `<line x1="${zero}" x2="${zero}" y1="${top - 4}" y2="${y - 6}" class="axis"/>`;
    return `<svg viewBox="0 0 ${W} ${y + 2}" role="img" aria-label="${esc(label)}" xmlns="http://www.w3.org/2000/svg">${out}</svg>`;
  }

  function chartHtml(c) {
    const bridge = c.kind === 'bridge';
    let svg, table, extra = '';
    if (bridge) {
      const deltas = c.steps.filter((s) => s.type === 'delta'), tot = c.steps.filter((s) => s.type === 'total');
      svg = barsSvg(deltas.map((s) => ({ label: s.label, vals: [s.value] })), ['Change'], c.unit, `${c.title}. ${c.basis}`, true);
      if (tot.length === 2) extra = `<p class="chat-chart-sum">Baseline ${num(tot[0].value, c.unit)} lakh, scenario ${num(tot[1].value, c.unit)} lakh.</p>`;
      table = `<thead><tr><th>Step</th><th>${esc(c.unit)}</th></tr></thead><tbody>${c.steps.map((s) => `<tr><th scope="row">${esc(s.label)}</th><td>${esc(num(s.value, c.unit))}</td></tr>`).join('')}</tbody>`;
    } else {
      const names = c.series.map((s) => s.name);
      const rows = c.series[0].points.map((p, i) => ({ label: p.label, vals: c.series.map((s) => s.points[i].value) }));
      svg = barsSvg(rows, names, c.unit, `${c.title}. ${c.basis}`, false);
      table = `<thead><tr><th>${esc(c.measure)}</th>${names.map((n) => `<th>${esc(n)}</th>`).join('')}</tr></thead><tbody>${rows.map((r) =>
        `<tr><th scope="row">${esc(r.label)}</th>${r.vals.map((v) => `<td>${esc(num(v, c.unit))}</td>`).join('')}</tr>`).join('')}</tbody>`;
    }
    return `<figure class="chat-chart"><figcaption><strong>${esc(c.title)}</strong><span>${esc(c.unit)}. ${esc(c.basis)}</span></figcaption>${svg}${extra}
      ${c.notes.length ? `<ul class="chat-chart-notes">${c.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
      <details><summary>Show the figures</summary><div class="table-scroll"><table class="data chat-chart-table">${table}</table></div></details></figure>`;
  }

  async function ask(text) {
    if (busy || !text.trim()) return;
    if (left <= 0) { add('error', 'You have reached today’s limit for the assistant.'); return; }
    stopSpeaking();
    busy = true; send.disabled = true;
    const mine = esc(text).replace(/\n/g, '<br>');
    add('me', mine);
    const wait = add('bot', '<span class="chat-wait">Working it out</span>');
    wait.setAttribute('aria-busy', 'true');
    input.value = '';
    try {
      const res = await fetch('/api/assistant', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }) });
      const out = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(out.error || 'The assistant could not answer just now.');
      history.push({ role: 'user', text }, { role: 'assistant', text: out.reply });
      shown.push({ kind: 'me', html: mine });
      wait.removeAttribute('aria-busy');
      const charts = out.charts || [];
      if (charts.length) wait.classList.add('chat-wide');
      wait.innerHTML = esc(out.reply).replace(/\n/g, '<br>') + charts.map(chartHtml).join('') +
        (out.proposals && out.proposals.length ? `<div class="chat-open-row">${proposalButtons(out.proposals)}</div>` : '');
      wait._proposals = out.proposals || [];
      shown.push({ kind: 'bot', html: wait.innerHTML, wide: charts.length > 0, proposals: wait._proposals });
      keep();
      if (out.usage) left = out.usage.left;
      speak(out.reply);
    } catch (e) {
      wait.className = 'chat-msg chat-error';
      wait.removeAttribute('aria-busy');
      wait.textContent = e.message;
    } finally {
      busy = false; send.disabled = false; leftText(); log.scrollTop = log.scrollHeight; input.focus();
    }
  }

  // A suggested scenario becomes the simulator's working state in this tab, to review and save there.
  log.addEventListener('click', (e) => {
    const btn = e.target.closest('.chat-open');
    if (!btn) return;
    const p = btn.closest('.chat-msg')._proposals[Number(btn.dataset.i)];
    // Opening a suggestion replaces the levers being worked on in this tab: ask first if those are not saved as a scenario.
    const current = HE.fingerprint(HE.loadState());
    const untouched = HE.fingerprint({ levers: HE.DEFAULTS, scope: HE.emptyScope(), adjust: {} });
    if (current !== untouched && current !== HE.readSavedMark() &&
        !window.confirm('This replaces the levers you are working on, which are not saved as a scenario. Open the suggestion anyway?')) return;
    HE.saveState({ levers: p.levers, scope: p.scope, adjust: p.adjust });
    HE.leaving = true;
    window.location.href = '/';
  });

  form.addEventListener('submit', (e) => { e.preventDefault(); ask(input.value); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); }
  });
  log.addEventListener('click', (e) => {
    const chip = e.target.closest('.chat-chips [data-q]');
    if (chip) ask(chip.dataset.q);
  });
  restore();

  // The side panel (every screen except the Assistant page): opened from the sidebar, remembered across screens in this tab.
  const panel = $('aiPanel'), opener = $('aiOpen');
  if (panel && opener) {
    const setOpen = (on, focus) => {
      panel.hidden = !on;
      document.body.classList.toggle('ai-open', on);
      opener.setAttribute('aria-expanded', on ? 'true' : 'false');
      opener.classList.toggle('is-active', on);
      try { sessionStorage.setItem(OPEN_KEY, on ? '1' : '0'); } catch (e) { /* not remembered */ }
      if (on && focus) { log.scrollTop = log.scrollHeight; input.focus(); }
      if (!on) stopSpeaking();
    };
    opener.addEventListener('click', (e) => {
      if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;     // a new tab still goes to the full page
      e.preventDefault();
      setOpen(panel.hidden, true);
    });
    $('aiClose').addEventListener('click', () => { setOpen(false); opener.focus(); });
    $('aiNew').addEventListener('click', () => { reset(); input.focus(); });
    panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { setOpen(false); opener.focus(); } });
    let wasOpen = false;
    try { wasOpen = sessionStorage.getItem(OPEN_KEY) === '1'; } catch (e) { wasOpen = false; }
    if (wasOpen) setOpen(true, false);
  }

  // Voice, using the browser's own speech tools (nothing extra to install; best in Chrome and Edge).
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  const canSpeak = 'speechSynthesis' in window;
  let rec = null;
  if (Rec) {
    const mic = $('chatMic');
    mic.hidden = false;
    mic.addEventListener('click', () => {
      if (rec) { rec.stop(); return; }
      stopSpeaking();
      rec = new Rec();
      rec.lang = 'en-IN';
      rec.interimResults = true;
      rec.onresult = (ev) => { input.value = Array.from(ev.results).map((r) => r[0].transcript).join(' '); };
      rec.onend = () => { rec = null; mic.textContent = 'Speak'; mic.setAttribute('aria-pressed', 'false'); if (input.value.trim()) input.focus(); };
      rec.onerror = () => { rec = null; mic.textContent = 'Speak'; mic.setAttribute('aria-pressed', 'false'); };
      mic.textContent = 'Stop listening';
      mic.setAttribute('aria-pressed', 'true');
      rec.start();
    });
  }
  let aloud = false;
  if (canSpeak) {
    $('chatAloudWrap').hidden = false;
    try { aloud = localStorage.getItem('heritageedge:aloud') === '1'; } catch (e) { aloud = false; }
    $('chatAloud').checked = aloud;
    $('chatAloud').addEventListener('change', (e) => {
      aloud = e.target.checked;
      if (!aloud) stopSpeaking();
      try { localStorage.setItem('heritageedge:aloud', aloud ? '1' : '0'); } catch (err) { /* not kept, still works */ }
    });
  }
  function speak(text) {
    if (!canSpeak || !aloud) return;
    const u = new SpeechSynthesisUtterance(text.replace(/Rs\s?/g, 'rupees '));
    u.lang = 'en-IN';
    window.speechSynthesis.speak(u);
  }
  function stopSpeaking() { if (canSpeak) window.speechSynthesis.cancel(); }
  window.addEventListener('pagehide', stopSpeaking);
})();
