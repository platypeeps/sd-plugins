// 3D-Printing (sd:15772): the printer's state and job from /api/print/printer (print.py asks the printer's own PrusaLink
// interface), and the model library's catalogue from /api/print/models. Each view reads when it first shows. The Models
// view has a Category pick and takes the page's filter text. Every value is escaped through markup.js's html`…`; the one
// link is the printer's own address. While a job prints, the printer is read again every 30 seconds. A ring holds the
// printer's state and its job's percent (visuals design, slice 6a): it draws that same read and does not move. A model's Open in
// PrusaSlicer posts the Run action print.slice with the row's path; the server opens only a catalogued model's files, on the
// machine that runs the dashboard. Nothing here writes.
window.PAGE_VIEWS = [{ id: 'printer', label: 'Overview' }, { id: 'models', label: 'Models' }];
window.PAGE_FILTER = { models: 'models' };
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const GLYPH = { ok: '●', caution: '▲', warning: '■', queued: '◌', unknown: '▨' };
  const LOOK = { IDLE: 'ok', READY: 'ok', FINISHED: 'ok', PRINTING: 'queued', BUSY: 'queued', PAUSED: 'caution', ATTENTION: 'caution', STOPPED: 'caution', ERROR: 'warning' };
  const SAID = { unset: 'No printer set', nokey: 'No key', refused: 'Key refused', down: 'Not reachable' };
  const span = s => { const n = Math.max(0, Math.round(Number(s) || 0)), h = Math.floor(n / 3600), m = Math.round((n % 3600) / 60); return h ? `${h} h ${m} min` : `${m} min`; };
  const deg = (now, target) => now == null ? '—' : `${Math.round(now)} °C${target ? ` of ${Math.round(target)} °C` : ''}`;
  const http = u => /^https?:\/\/[A-Za-z0-9.-]+(:\d{2,5})?$/.test(u || '');
  // Each state keeps its word and glyph and gains a ring shape. A state with no shape here, and a printer that was
  // not read, is the hatched disc: an empty ring would say idle.
  const SHAPE = { IDLE: 'empty', READY: 'empty', PRINTING: 'arc', BUSY: 'arc', PAUSED: 'paused', STOPPED: 'paused', ATTENTION: 'attn', ERROR: 'broken', FINISHED: 'closed' };
  // A dashed arc as long as the percent: 2.2 on and 1.6 off of a turn of 100, then off for the rest of the turn.
  const dashed = pct => { const out = []; let x = 0; for (; x + 2.2 <= pct; x += 3.8) out.push(2.2, 1.6); return [...out, 0, Math.round((100 - x) * 10) / 10].join(' '); };
  // pct is the job's percent, null when the job was not read (a ticked track, no number), undefined with no job.
  function ring(shape, said, pct) {
    const arc = pct == null ? '' : shape === 'paused' ? html`<circle class="arc paused" cx="64" cy="64" r="56" pathLength="100" stroke-dasharray="${dashed(pct)}" transform="rotate(-90 64 64)"/>`
      : shape === 'arc' || shape === 'attn' ? html`<circle class="arc${shape === 'attn' ? ' attn' : ''}" cx="64" cy="64" r="56" pathLength="100" stroke-dasharray="${pct} 100" transform="rotate(-90 64 64)"/>` : '';
    return html`<svg class="pring" width="128" height="128" viewBox="0 0 128 128" role="img" aria-label="${said}">${
      shape === 'disc' ? html`<defs><pattern id="pring-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6"/></pattern></defs><circle class="disc" cx="64" cy="64" r="60"/>`
      : shape === 'broken' ? html`<circle class="seg" cx="64" cy="64" r="56"/><rect class="gly-w" x="53" y="53" width="22" height="22"/>`
      : html`<circle class="trk${pct === null ? ' unread' : ''}" cx="64" cy="64" r="56"/>${arc}${
        shape === 'closed' ? html`<circle class="arc" cx="64" cy="64" r="56"/><circle class="gly-ok" cx="64" cy="64" r="9"/>` : ''}${
        shape === 'attn' ? html`<path class="gly-c" d="M64 28L74 45L54 45Z"/>` : ''}${
        arc ? html`<text class="pct" x="64" y="${shape === 'attn' ? 80 : 72}" text-anchor="middle">${pct}%</text>` : ''}`}</svg>`;
  }
  let P = null, M = null, CAT = '', Q = '', timer = 0;
  const LOADS = /\b(3mf|stl|obj|step|stp|amf)\b/i; // the formats PrusaSlicer loads: a row of archives alone has no button
  const readers = {};
  function drawPrinter() {
    clearTimeout(timer);
    if (!P) return put($('printer'), html`${ring('disc', 'Not read')}<div class="about"><p class="line"><span class="g-unknown" aria-hidden="true">${GLYPH.unknown}</span><b>Not read</b></p></div>`);
    const p = P.printer || {}, j = P.job || {}, up = P.state === 'read', state = String(p.state || ''), look = up ? LOOK[state] || 'unknown' : P.state === 'refused' ? 'warning' : 'unknown';
    // P.reason on a printer that answered names a job or info read that failed, and P.unread lists those parts. A job that was
    // not read is not "No job", and a printer that is not idle is read again; an info that was not read draws no size or MMU.
    const pct = Math.max(0, Math.min(100, Math.round(Number(j.progress) || 0))), jobRead = !P.unread?.includes('job'), printing = up && (j.id != null || !jobRead) && state !== 'IDLE' && state !== 'FINISHED';
    const has = up && j.id != null, word = up ? state.charAt(0) + state.slice(1).toLowerCase() || 'State not given' : SAID[P.state] || 'Not read';
    // The list under the word holds every fact the ring holds: the percent is its Progress row, also when a broken ring draws none.
    put($('printer'), html`${ring(up ? SHAPE[state] || 'disc' : 'disc', `${word}${has ? `, ${pct}% printed` : up && !jobRead ? ', progress not read' : ''}`, has ? pct : up && !jobRead ? null : undefined)}
      <div class="about"><p class="line"><span class="g-${look}" aria-hidden="true">${GLYPH[look]}</span><b>${word}</b>
        ${http(P.base) ? html`<a class="ext" href="${P.base}" target="_blank" rel="noopener noreferrer">Open PrusaLink</a>` : ''}</p>
      ${P.reason ? html`<p class="why">${P.reason}</p>` : ''}
      ${has ? html`<p class="line">${P.file || `Job ${j.id}`}</p>
        <dl><dt>Progress</dt><dd>${pct}%</dd>${j.time_remaining != null ? html`<dt>Remaining</dt><dd>${span(j.time_remaining)}</dd>` : ''}${j.time_printing != null ? html`<dt>Printing for</dt><dd>${span(j.time_printing)}</dd>` : ''}</dl>`
        : up && jobRead ? html`<p class="why">No job on the printer.</p>` : up ? html`<dl><dt>Progress</dt><dd>Not read</dd></dl>` : ''}
      ${up ? html`<dl><dt>Nozzle</dt><dd>${deg(p.temp_nozzle, p.target_nozzle)}</dd><dt>Bed</dt><dd>${deg(p.temp_bed, p.target_bed)}</dd>
        ${P.info?.nozzle_diameter != null ? html`<dt>Nozzle size</dt><dd>${P.info.nozzle_diameter} mm</dd>` : ''}${P.info?.mmu != null ? html`<dt>MMU</dt><dd>${P.info.mmu ? 'fitted' : 'none'}</dd>` : ''}</dl>` : ''}</div>`);
    put($('printer-tally'), html`${up ? html`read <time class="rel" datetime="${P.read}"></time>` : ''}`);
    if (printing) timer = setTimeout(() => readers.printer?.load(true), 30000);
  }
  function drawModels() {
    const rows = (M?.rows || []).filter(r => (!CAT || r.category === CAT) && (!Q || `${r.name} ${r.category} ${r.formats} ${r.notes} ${r.path}`.toLowerCase().includes(Q)));
    const all = M?.rows || [], L = window.shell.list;
    put($('models-filters'), M?.state === 'read' ? L.fbar(L.pick('category', 'Category', (M.categories || []).map(c => [c, c, all.filter(r => r.category === c).length]), CAT), { clear: !!CAT }) : html``);
    $('models-why').hidden = !M || M.state === 'read'; $('models-why').textContent = M && M.state !== 'read' ? M.reason : '';
    put($('models'), rows.length ? html`${rows.map(r => html`<tr data-id="${r.id}"><td class="what">${r.name}${r.notes ? html`<small>${r.notes}</small>` : ''}</td><td class="repo">${r.category}</td><td class="why">${r.formats}</td><td class="path">${r.path}</td><td class="act">${r.path && LOADS.test(r.formats) ? html`<button class="btn sm quiet" type="button" data-slice="${r.path}" data-name="${r.name}" title="Opens this model's files in PrusaSlicer on the Mac that runs the dashboard">Open in PrusaSlicer</button>` : ''}</td></tr>`)}`
      : html`<tr class="empty"><td colspan="5">${!M ? 'Not read.' : M.state !== 'read' ? 'The catalogue was not read.' : all.length ? 'No model matches these filters.' : 'The catalogue lists no model.'}</td></tr>`);
    put($('models-tally'), html`${M?.state === 'read' ? html`${L.count(rows.length, all.length, 'model')}${M.updated ? ` · catalogue of ${M.updated}` : ''}` : ''}`);
    window.shell.view.count('models', M?.state === 'read' ? all.length : null);
  }
  const reader = (id, source, what, set, draw) => window.shell.read({ source, what, active: () => window.shell.view.current() === id,
    adopt: doc => { set(doc); document.body.dataset.observed = doc.read; return { objects: [], state: null }; }, clear: () => { set(null); draw(); }, draw,
    current: () => null, first: () => null, select() {}, unselect() {} });
  document.addEventListener('shell:view', e => {
    const id = e.detail.id;
    if (!M) window.shell.view.count('models', null); // no count before the catalogue is read: 0 would say an empty library
    if (!readers[id]) { readers[id] = id === 'printer' ? reader('printer', '/api/print/printer', 'the printer', d => { P = d; }, drawPrinter) : reader('models', '/api/print/models', 'the catalogue', d => { M = d; }, drawModels); readers[id].load(); }
  });
  document.addEventListener('shell:filter', e => { if (e.detail.view && e.detail.view !== 'models') return; Q = (e.detail.q || '').toLowerCase(); if (M) drawModels(); });
  document.addEventListener('DOMContentLoaded', () => {
    $('models-filters').addEventListener('change', e => { if (e.target.dataset.pick !== 'category') return; CAT = e.target.value; drawModels(); $('models-filters').querySelector('select')?.focus(); });
    $('models-filters').addEventListener('click', e => { if (e.target.closest('[data-fclear]')) { CAT = ''; drawModels(); } });
    $('models').addEventListener('click', async e => {
      const b = e.target.closest('button[data-slice]'); if (!b) return;
      b.disabled = true;
      try {
        const r = await window.shell.post('/api/actions/run', { action: 'print.slice', model: b.dataset.slice });
        window.shell.toast(r.exit === 0 ? `${b.dataset.name} opens in PrusaSlicer on the Mac that runs the dashboard.` : `PrusaSlicer did not open ${b.dataset.name}: ${r.output || `exit ${r.exit}`}`);
      } catch (err) { window.shell.toast(`${b.dataset.name} was not opened: ${err.message}`); }
      b.disabled = false;
    });
    window.PAGE_AGAIN = { title: 'Read the shown view again', run: () => readers[window.shell.view.current()]?.load() };
  });
})();
