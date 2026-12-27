// World Simulator (sd:15772): the studio's lists from /api/mws/studio (mws.py reads the studio's own API on the loopback
// address), and the studio's Start, Stop and Status from its Overview tile (/api/place/<area>/overview; a press posts the
// tile's names to /api/place/tiles, and the server runs only the command its file names). Every value is escaped through
// markup.js's html`…`. A command that runs is read again every few seconds until it ends. A list the document names in
// `unread` says "not read" and shows no count: "No job yet." is said only of a list that was read (sd:15830). A list it
// names in `short` left an entry out: its rows are drawn, with no count of them. Where the settings name studios on other
// machines, the Studio pick reads one; the address holds it as ?studio= (sd:16078). Such a studio shows no Start or Stop:
// the tile's commands run on the dashboard's machine.
window.PAGE_VIEWS = [{ id: 'studio', label: 'Overview' }, { id: 'runs', label: 'Runs' }, { id: 'jobs', label: 'Jobs' }, { id: 'experiments', label: 'Experiments', key: 'x' }];
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const GLYPH = { ok: '●', caution: '▲', warning: '■', queued: '◌', unknown: '▨' };
  const g = s => html`<td class="g g-${s}"><span aria-hidden="true">${GLYPH[s]}</span><span class="sr">${s}</span></td>`;
  const JOB = { passed: 'ok', running: 'queued', pending: 'queued', paused: 'queued', failed: 'warning', stopped: 'caution', lost: 'caution' };
  const SHOWN = ['Start', 'Stop', 'Status'], RUNS = new Set(['running', 'queued', 'starting']);
  let DOC = null, TILE = null, tileWhy = '', timer = 0, reader = null, pick = '', STUDIOS = [];
  const opens = u => /^(http:\/\/(127\.0\.0\.1|localhost):\d{2,5}|https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(:\d{2,5})?)\/studio$/.test(u);
  const drawPick = () => put($('studios'), STUDIOS.length || pick ? window.shell.list.fseg('studio', 'Studio', ['', ...STUDIOS].map(v => ({ v, label: v || 'This machine', pressed: v === pick }))) : html``);
  // A far studio that does not answer may run behind a dropped link: only this machine's is called stopped.
  const silent = doc => !doc.base ? 'No such studio' : doc.studio ? `The studio on ${doc.studio} does not answer` : 'The studio is not running';
  function drawStudio() {
    const far = pick, named = !DOC || !!DOC.base;
    const up = !!DOC && DOC.state !== 'down', acts = far ? [] : (TILE?.actions || []).filter(a => SHOWN.includes(a.label));
    const busy = acts.find(a => RUNS.has(a.last?.state)), shown = busy || acts.filter(a => a.last?.started).sort((a, b) => (a.last.started < b.last.started ? 1 : -1))[0];
    const tail = shown?.last?.output ? shown.last.output.trim().split('\n').slice(-8).join('\n') : '';
    put($('studio'), html`<p class="line"><span class="g-${!DOC ? 'unknown' : up ? 'ok' : 'queued'}" aria-hidden="true">${GLYPH[!DOC ? 'unknown' : up ? 'ok' : 'queued']}</span>
        <b>${!DOC ? 'Not read' : up ? 'The studio is running' : silent(DOC)}</b>${DOC ? html` <span class="why">${DOC.base}</span>` : ''}
        ${up && opens(`${DOC.base}/studio`) ? html` <a class="ext" href="${`${DOC.base}/studio`}" target="_blank" rel="noopener noreferrer">Open the studio</a>` : ''}</p>
      ${DOC && !up ? html`<p class="why">${DOC.reason}</p>` : ''}
      ${acts.length ? html`<div class="acts" role="group" aria-label="Studio commands">${acts.map(a => html`<button class="btn${a.label === (up ? 'Stop' : 'Start') ? '' : ' quiet'}" type="button" data-act="${a.label}" title="${a.help || ''}"${
          busy ? html` disabled` : ''}${RUNS.has(a.last?.state) ? html` aria-busy="true"` : ''}>${a.label}</button>`)}</div>`
        : far ? html`<p class="why"${named ? '' : html` hidden`}>Start and Stop act on this machine alone. The studio on ${far} is started there.</p>`
        : html`<p class="why">${tileWhy || `No tile ${DOC?.tile || ''} holds the studio's commands: add it to place-tiles.conf, or name it in this plugin's settings.`}</p>`}
      ${shown ? html`<p class="last">${shown.label}: ${shown.last.state}${shown.last.exit != null ? `, exit ${shown.last.exit}` : ''}${shown.last.started ? html` · <time class="rel" datetime="${shown.last.started}"></time>` : ''}</p>` : ''}
      ${tail ? html`<pre>${tail}</pre>` : ''}
      <p class="status" id="studio-out" role="status"></p>`);
    $('studio-note').textContent = far ? 'Open the studio works on any device of your tailnet.'
      : 'The studio listens on this machine alone. Open the studio works on the machine that runs the dashboard; this page shows its lists on any device.';
    put($('studio-tally'), html`${up && ![...(DOC.unread || []), ...(DOC.short || [])].includes('runs') ? `${DOC.runs.filter(r => r.live).length} live of ${DOC.runs.length} runs` : ''}`);
    clearTimeout(timer);
    if (busy) timer = setTimeout(again, 4000); // a build can take minutes: follow it, and the studio's lists with it
  }
  function drawLists() {
    const up = !!DOC && DOC.state !== 'down', lost = id => !up || (DOC.unread || []).includes(id), part = id => lost(id) || (DOC.short || []).includes(id);
    const d = up ? DOC : { runs: [], jobs: [], experiments: [] }, none = (n, what) => html`<tr class="empty"><td colspan="${String(n)}">${!DOC ? 'Not read.' : !up ? `${silent(DOC)}, so its lists are not read.` : lost(`${what}s`) ? `The ${what}s were not read.` : `No ${what} yet.`}</td></tr>`;
    put($('runs'), d.runs.length ? html`${d.runs.map(r => html`<tr data-id="run:${r.id}">${g(r.problem ? 'caution' : r.live ? 'ok' : 'queued')}<td class="what">${r.id}</td><td class="repo">${r.endpoint || '—'}</td><td class="why">${r.problem || (r.live ? 'live' : 'not running')}</td></tr>`)}` : none(4, 'run'));
    put($('jobs'), d.jobs.length ? html`${d.jobs.map(j => html`<tr data-id="job:${j.id}">${g(JOB[j.state] || 'unknown')}<td class="what">${j.id}</td><td class="repo">${j.kind}</td><td class="repo">${j.run}</td><td class="why">${j.state}${j.exit != null ? ` · exit ${j.exit}` : ''}${j.problem ? ` · ${j.problem}` : ''}</td><td class="when">${j.created ? html`<time class="rel" datetime="${j.created}"></time>` : '—'}</td></tr>`)}` : none(6, 'job'));
    put($('experiments'), d.experiments.length ? html`${d.experiments.map(x => html`<tr data-id="exp:${x.id}"><td class="what">${x.id}</td><td class="repo">${x.title}</td><td class="why">${x.kind}</td><td class="num">${String(x.steps)}</td></tr>`)}` : none(4, 'experiment'));
    for (const [id, n] of [['runs', d.runs.length], ['jobs', d.jobs.length], ['experiments', d.experiments.length]]) {
      put($(`${id}-tally`), html`${part(id) ? '' : String(n)}`);
      window.shell.view.count(id, part(id) ? null : n);
    }
  }
  async function readTile() {
    if (pick) return; // the tile's commands are this machine's
    const [area, id] = (DOC?.tile || 'work/simulator').split('/');
    try {
      const doc = await window.shell.getJSON(`/api/place/${encodeURIComponent(area)}/overview`);
      TILE = (doc.rows || []).find(r => r.id === id) || null; tileWhy = TILE ? '' : doc.reason || '';
      if (TILE) TILE.area = area;
    } catch (err) { TILE = null; tileWhy = `The studio's commands were not read: ${err.message}.`; }
    drawStudio();
  }
  const again = () => reader.load(true);
  document.addEventListener('DOMContentLoaded', () => {
    pick = new URLSearchParams(location.search).get('studio') || '';
    $('studios').addEventListener('click', e => {
      const v = e.target.closest('[data-f="studio"]')?.dataset.v; if (v === undefined || v === pick) return;
      pick = v; DOC = TILE = null; drawPick(); drawStudio(); drawLists(); // nothing of the old studio stays under the new name
      $('studios').querySelector('[aria-pressed="true"]')?.focus();
      const p = new URLSearchParams(location.search);
      if (pick) p.set('studio', pick); else p.delete('studio');
      window.shell.url(p); reader.load();
    });
    reader = window.shell.read({ source: () => `/api/mws/studio${pick ? `?studio=${encodeURIComponent(pick)}` : ''}`, what: 'the studio',
      adopt: doc => { DOC = doc; STUDIOS = doc.studios || []; drawPick(); document.body.dataset.observed = doc.read;
        $('sub').textContent = doc.state === 'down' ? (doc.studio ? `${silent(doc)}.` : 'The simulator studio is not running.') : 'The simulator studio\'s runs, jobs and experiments.';
        // A studio that is down is this page's own card, with its Start; any other state is the reader's to draw.
        return doc.state === 'down' ? { objects: [], state: null } : { objects: [] }; },
      clear: () => { DOC = null; drawStudio(); drawLists(); }, draw: () => { drawStudio(); drawLists(); readTile(); },
      current: () => null, first: () => null, select() {}, unselect() {} });
    reader.load();
    window.PAGE_AGAIN = { title: 'Read the studio again', run: () => reader.load() };
    $('studio').addEventListener('click', async e => {
      const b = e.target.closest('button[data-act]'); if (!b || !TILE) return;
      const out = $('studio-out'); b.disabled = true; out.textContent = `${b.dataset.act}: starting…`;
      try { await window.shell.post('/api/place/tiles', { realm: TILE.area, tile: TILE.id, action: b.dataset.act }); out.textContent = `${b.dataset.act} started in the background.`; }
      catch (err) { out.textContent = `${b.dataset.act} did not start: ${err.message}`; }
      setTimeout(again, 1200);
    });
  });
})();
