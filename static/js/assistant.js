// The assistant chat. The conversation lives in this tab's memory only (nothing is stored in the browser or on the server).
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const log = $('chatLog'), form = $('chatForm'), input = $('chatInput'), send = $('chatSend');
  const history = [];                      // [{role, text}] sent back with each question so it has context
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

  const rupees = (lakh) => {
    const v = Math.abs(lakh), sign = lakh < 0 ? '−' : '+';
    return v >= 100 ? `${sign}Rs ${(v / 100).toFixed(2)} crore` : `${sign}Rs ${v.toFixed(1)} lakh`;
  };

  function proposalButtons(proposals) {
    return proposals.map((p, i) => `<button type="button" class="btn btn-small chat-open" data-i="${i}">Open “${esc(p.label)}” in the simulator</button>
      <span class="chat-delta">${esc(rupees(p.cm_change))} contribution${p.cm_change_pct == null ? '' : ` (${p.cm_change_pct > 0 ? '+' : ''}${p.cm_change_pct}%)`}</span>`).join('<br>');
  }

  async function ask(text) {
    if (busy || !text.trim()) return;
    if (left <= 0) { add('error', 'You have reached today’s limit for the assistant.'); return; }
    stopSpeaking();
    busy = true; send.disabled = true;
    add('me', esc(text).replace(/\n/g, '<br>'));
    const wait = add('bot', '<span class="chat-wait">Working it out</span>');
    wait.setAttribute('aria-busy', 'true');
    input.value = '';
    try {
      const res = await fetch('/api/assistant', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }) });
      const out = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(out.error || 'The assistant could not answer just now.');
      history.push({ role: 'user', text }, { role: 'assistant', text: out.reply });
      wait.removeAttribute('aria-busy');
      wait.innerHTML = esc(out.reply).replace(/\n/g, '<br>') +
        (out.proposals && out.proposals.length ? `<div class="chat-open-row">${proposalButtons(out.proposals)}</div>` : '');
      wait._proposals = out.proposals || [];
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
    HE.saveState({ levers: p.levers, scope: p.scope, adjust: p.adjust });
    window.location.href = '/';
  });

  form.addEventListener('submit', (e) => { e.preventDefault(); ask(input.value); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); }
  });
  document.querySelectorAll('.chat-chips [data-q]').forEach((b) => b.addEventListener('click', () => ask(b.dataset.q)));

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
