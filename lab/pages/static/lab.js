// Gen-AI lab (sd:15772): the trace projects of the local Phoenix, from /api/lab/projects (lab.py reads Phoenix's REST API on
// the loopback address). One row per project, newest span first. Every value is escaped through markup.js's html`…`; the one
// link is built here from the loopback base and a node id, and checked before it is drawn. A read that failed says
// "not read" and shows no count: an empty list or a zero is said only for what was read (sd:15830). Nothing here writes.
window.PAGE_VIEWS = [{ id: 'projects', label: 'Projects', first: true }, { id: 'collected', label: 'Collected' }];
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const local = u => /^http:\/\/127\.0\.0\.1:\d{2,5}\/projects\/[A-Za-z0-9=_-]{1,80}$/.test(u);
  let DOC = null;
  function draw() {
    const rows = DOC?.rows || [], read = DOC?.state === 'read';
    put($('rows'), rows.length ? html`${rows.map(r => { const href = `${DOC.base}/projects/${r.id}`;
      return html`<tr data-id="${r.id}"><td class="what">${r.name}</td><td class="repo">${r.why ? html`<span class="ph">not read: ${r.why}</span>` : r.span || html`<span class="ph">no span yet</span>`}</td>
        <td class="why">${r.status || '—'}</td><td class="when">${r.at ? html`<time class="rel" datetime="${r.at}"></time>` : '—'}</td>
        <td class="act">${local(href) ? html`<a class="ext" href="${href}" target="_blank" rel="noopener noreferrer">Open in Phoenix</a>` : ''}</td></tr>`; })}`
      : html`<tr class="empty"><td colspan="5">${read ? 'Phoenix holds no project yet.' : DOC ? 'Phoenix was not read.' : 'Not read.'}</td></tr>`);
    put($('tally'), html`${read ? `${rows.length} ${rows.length === 1 ? 'project' : 'projects'}` : ''}`);
  }
  // Collected (operator 2026-12-24): what the collector has written, from /api/lab/collected: the live folder and the archive,
  // then the archive's last days as stacked bars by signal, with the same numbers in the table under it.
  const size = n => n >= 2 ** 30 ? `${(n / 2 ** 30).toFixed(1)} GB` : n >= 2 ** 20 ? `${(n / 2 ** 20).toFixed(1)} MB` : n >= 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`;
  const SERIES = [['traces', 'Traces'], ['metrics', 'Metrics'], ['logs', 'Logs']];
  const noChart = said => html`<figcaption class="ph">${said}</figcaption>`, noDays = said => html`<tr class="empty"><td colspan="5">${said}</td></tr>`;
  function collected(doc) {
    const card = (name, f) => html`<article class="lab-folder" data-state="${f.state}"><h3>${name}</h3>${f.state === 'read'
      ? html`<p class="big">${size(f.bytes)}</p><p>${String(f.files)} ${f.files === 1 ? 'file' : 'files'}${f.newest ? html`, newest <time class="rel" datetime="${f.newest}"></time>` : ''}</p>`
      : html`<p class="ph">${f.reason}</p>`}${f.path ? html`<p class="path"><code>${f.path}</code></p>` : ''}</article>`;
    put($('folders'), html`${card('Live, not archived yet', doc.live)}${card('Archive', doc.archive)}`);
    const from = doc.archive.state === 'read' && doc.archive.days.length ? doc.archive : doc.live, days = from.days || [];
    // An unset archive is no failed read; a folder in any other state but read was not read, and is named, never counted.
    const got = [doc.live, doc.archive].filter(f => f.state === 'read'), sum = k => got.reduce((n, f) => n + f[k], 0);
    const lost = [['the live folder', doc.live], ['the archive', doc.archive]].filter(([, f]) => f.state !== 'read' && f.state !== 'unset').map(([name]) => name);
    const missed = lost.length ? `Not read: ${lost.join(' and ')}.` : '';  // "No file yet" is said only when every set folder was read
    const total = d => SERIES.reduce((n, [k]) => n + (d[k] || 0), 0) + (d.other || 0), max = Math.max(1, ...days.map(total)), W = 14, H = 120, slots = Math.max(days.length, 14), left = (slots - days.length) * W;  // a lone day stays one bar wide
    put($('chart'), days.length ? html`<figcaption>${from === doc.archive ? 'Archive' : 'Live folder'}: bytes written per day, last ${String(days.length)} ${days.length === 1 ? 'day' : 'days'} with files, top of scale ${size(max)}
        <span class="lab-key">${SERIES.map(([k, label]) => html`<span data-series="${k}">${label}</span>`)}</span></figcaption>
      <svg viewBox="0 0 ${slots * W} ${H}" preserveAspectRatio="none" role="img" aria-label="${`Bytes collected per day, ${days[0].day} to ${days[days.length - 1].day}; the table below holds the numbers`}">
        ${days.map((d, i) => { let y = H; return SERIES.map(([k]) => { const h = (d[k] || 0) / max * H; y -= h; return html`<rect data-series="${k}" x="${left + i * W + 2}" y="${y}" width="${W - 4}" height="${h}"><title>${`${d.day} ${k}: ${size(d[k] || 0)}`}</title></rect>`; }); })}
      </svg><p class="lab-axis"><span>${days[0].day}</span><span>${days[days.length - 1].day}</span></p>` : noChart(!got.length ? 'The collected files were not read.' : missed || 'No file to chart yet.'));
    put($('days'), days.length ? html`${[...days].reverse().map(d => html`<tr><td class="when">${d.day}</td>${SERIES.map(([k]) => html`<td class="num">${size(d[k] || 0)}</td>`)}<td class="num">${String(d.files)}</td></tr>`)}`
      : noDays(!got.length ? 'Not read.' : missed || 'No file yet.'));
    put($('collected-n'), html`${got.length ? `${size(sum('bytes'))} in ${sum('files')} ${sum('files') === 1 ? 'file' : 'files'}${lost.length ? `; ${lost.join(' and ')} was not read` : ''}` : ''}`);
  }
  async function loadCollected() {
    try {
      const r = await fetch('/api/lab/collected', { headers: { Accept: 'application/json' } }), doc = await r.json().catch(() => null);
      if (!r.ok || !doc) throw new Error((doc && doc.error) || `HTTP ${r.status}`);
      collected(doc);
    } catch (err) {  // the read before this one goes too: its chart and total are not this read's
      put($('folders'), html`<p class="why">The collected files did not read: ${err.message}</p>`);
      put($('chart'), noChart('The collected files were not read.')); put($('days'), noDays('Not read.')); put($('collected-n'), html``);
    }
  }
  document.addEventListener('DOMContentLoaded', () => {
    loadCollected();
    const reader = window.shell.read({ source: '/api/lab/projects', what: 'the trace projects',
      adopt: doc => { DOC = doc; document.body.dataset.observed = doc.read;
        $('sub').textContent = doc.state === 'read' || doc.state === 'partial' ? `Experiment traces in the local Phoenix at ${doc.base}.` : 'Phoenix was not read.';
        return { objects: [] }; },  // no state of its own: the reader draws the document's `down` and its reason
      clear: () => { DOC = null; draw(); }, draw, current: () => null, first: () => null, select() {}, unselect() {} });
    reader.load();
    window.PAGE_AGAIN = { title: 'Read Phoenix and the collected files again', run: () => Promise.all([reader.load(), loadCollected()]) };
  });
})();
