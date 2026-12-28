// World Simulator (sd:15772): the studio's lists from /api/mws/studio (mws.py reads the studio's own API on the loopback
// address), and the studio's Start, Stop and Status from its Overview tile (/api/place/<area>/overview; a press posts the
// tile's names to /api/place/tiles, and the server runs only the command its file names). Every value is escaped through
// markup.js's html`…`. A command that runs is read again every few seconds until it ends. A list the document names in
// `unread` says "not read" and shows no count: "No job yet." is said only of a list that was read (sd:15830). A list it
// names in `short` left an entry out: its rows are drawn, with no count of them. Where the settings name studios on other
// machines, the Studio pick reads one; the address holds it as ?studio= (sd:16078). Such a studio's buttons are those of
// its own tile, only when that tile's line names another machine (sd:16129): a press is then a request, which that machine
// runs within five minutes, and the last run shows it as pending, starting, running, done or refused. From a press until a
// read of the tile that began after its answer, every button is off: a read that fails says nothing of what was started.
window.PAGE_VIEWS = [{ id: 'studio', label: 'Overview' }, { id: 'runs', label: 'Runs' }, { id: 'jobs', label: 'Jobs' }, { id: 'experiments', label: 'Experiments', key: 'x' }];
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const GLYPH = { ok: '●', caution: '▲', warning: '■', queued: '◌', unknown: '▨' };
  const g = s => html`<td class="g g-${s}"><span aria-hidden="true">${GLYPH[s]}</span><span class="sr">${s}</span></td>`;
  const JOB = { passed: 'ok', running: 'queued', pending: 'queued', paused: 'queued', failed: 'warning', stopped: 'caution', lost: 'caution' };
  const SHOWN = ['Start', 'Stop', 'Status'], RUNS = new Set(['pending', 'running', 'queued', 'starting']);
  let DOC = null, TILE = null, tileWhy = '', timer = 0, reader = null, pick = '', STUDIOS = [];
  let sent = null; // the last press, { said, answered }, until a later read of the tile shows what holds
  const opens = u => /^(http:\/\/(127\.0\.0\.1|localhost):\d{2,5}|https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(:\d{2,5})?)\/studio$/.test(u);
  const drawPick = () => put($('studios'), STUDIOS.length || pick ? window.shell.list.fseg('studio', 'Studio', ['', ...STUDIOS].map(v => ({ v, label: v || 'This machine', pressed: v === pick }))) : html``);
  // A far studio that does not answer may run behind a dropped link: only this machine's is called stopped.
  const silent = doc => !doc.base ? 'No such studio' : doc.studio ? `The studio on ${doc.studio} does not answer` : 'The studio is not running';
  const rel = at => html`<time class="rel" datetime="${at}"></time>`;
  const lastWords = l => l.state === 'pending' ? html`asked of ${l.host} ${l.requested ? rel(l.requested) : 'at a time not known'}; it starts within five minutes of that`
    : html`${l.state}${l.host ? ` on ${l.host}` : ''}${l.exit != null ? `, exit ${l.exit}` : ''}${l.reason ? `: ${l.reason}` : ''}${l.started || l.written ? html` · ${rel(l.started || l.written)}` : ''}`;
  const ranAt = a => Date.parse(a.last.written || a.last.started) || 0; // a refused run has no start
  function drawStudio() {
    const far = pick;
    const up = !!DOC && DOC.state !== 'down', acts = (TILE?.actions || []).filter(a => SHOWN.includes(a.label));
    const busy = acts.find(a => RUNS.has(a.last?.state)), shown = busy || acts.filter(a => a.last && a.last.state !== 'none').sort((a, b) => ranAt(b) - ranAt(a))[0];
    const tail = shown?.last?.output ? String(shown.last.output).trim().split('\n').slice(-8).join('\n') : '';
    put($('studio'), html`<p class="line"><span class="g-${!DOC ? 'unknown' : up ? 'ok' : 'queued'}" aria-hidden="true">${GLYPH[!DOC ? 'unknown' : up ? 'ok' : 'queued']}</span>
        <b>${!DOC ? 'Not read' : up ? 'The studio is running' : silent(DOC)}</b>${DOC ? html` <span class="why">${DOC.base}</span>` : ''}
        ${up && opens(`${DOC.base}/studio`) ? html` <a class="ext" href="${`${DOC.base}/studio`}" target="_blank" rel="noopener noreferrer">Open the studio</a>` : ''}</p>
      ${DOC && !up ? html`<p class="why">${DOC.reason}</p>` : ''}
      ${acts.length ? html`<div class="acts" role="group" aria-label="Studio commands">${acts.map(a => html`<button class="btn${a.label === (up ? 'Stop' : 'Start') ? '' : ' quiet'}" type="button" data-act="${a.label}" title="${a.help || ''}"${
          busy || sent || tileWhy ? html` disabled` : ''}${RUNS.has(a.last?.state) ? html` aria-busy="true"` : ''}>${a.label}</button>`)}</div>`
        : far || tileWhy ? '' : html`<p class="why">No tile ${DOC?.tile || ''} holds the studio's commands: add it to place-tiles.conf, or name it in this plugin's settings.</p>`}
      ${tileWhy ? html`<p class="why">${tileWhy}</p>` : ''}
      ${acts.length && TILE.host ? html`<p class="why">Runs on ${TILE.host}; a press takes up to five minutes to start.</p>` : ''}
      ${shown ? html`<p class="last">${shown.label}: ${lastWords(shown.last)}</p>` : ''}
      ${tail ? html`<pre>${tail}</pre>` : ''}
      <p class="status" id="studio-out" role="status"></p>`);
    $('studio-out').textContent = sent?.said || '';
    $('studio-note').textContent = far ? 'Open the studio works on any device of your tailnet.'
      : 'The studio listens on this machine alone. Open the studio works on the machine that runs the dashboard; this page shows its lists on any device.';
    put($('studio-tally'), html`${up && ![...(DOC.unread || []), ...(DOC.short || [])].includes('runs') ? `${DOC.runs.filter(r => r.live).length} live of ${DOC.runs.length} runs` : ''}`);
    clearTimeout(timer);
    if (busy || sent) timer = setTimeout(again, TILE?.host ? 15000 : 4000); // a build can take minutes: follow it, and the studio's lists with it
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
    const asked = DOC, far = pick, press = sent?.answered ? sent : null;
    if (!asked?.tile && (far || TILE)) return; // never this machine's tile for another studio, nor the default one for the tile in hand
    const [area, id] = (asked?.tile || 'mezmo/simulator').split('/');
    let tile = null, why = '', read = true;
    try {
      const doc = await window.shell.getJSON(`/api/place/${encodeURIComponent(area)}/overview`);
      if (doc.state === 'unknown') throw new Error(doc.reason);
      tile = (doc.rows || []).find(r => r.id === id) || null;
      if (far && !(tile?.host && tile.actions.some(a => SHOWN.includes(a.label)))) {
        tile = null; // a tile that names no other machine runs its commands on this one
        why = [`The studio on ${far} has no Start, Stop or Status: place-tiles.conf needs the line tile|${area}|${id}|<label>|<folder>|-|<host> and its act lines, here and on that machine.`, ...(doc.problems || [])].join(' ');
      } else if (!tile) why = doc.reason || '';
      // The host's rows were not read: each action says so, and none holds the time a row was written.
      if (tile?.host && tile.actions.length && tile.actions.every(a => a.last?.state === 'unknown' && !a.last.written)) throw new Error(tile.actions[0].last.reason);
      if (tile) tile.area = area;
    } catch (err) { read = false; why = `The studio's commands were not read: ${err.message}.`; }
    if (DOC !== asked || pick !== far) return; // a newer read or another studio has the card now
    if (read) { TILE = tile; if (sent === press) sent = null; } // a read that failed keeps the run last seen, and its buttons off
    tileWhy = why;
    drawStudio();
  }
  const again = () => reader.load(true);
  document.addEventListener('DOMContentLoaded', () => {
    pick = new URLSearchParams(location.search).get('studio') || '';
    $('studios').addEventListener('click', e => {
      const v = e.target.closest('[data-f="studio"]')?.dataset.v; if (v === undefined || v === pick) return;
      pick = v; DOC = TILE = sent = null; tileWhy = ''; drawPick(); drawStudio(); drawLists(); // nothing of the old studio stays under the new name
      $('studios').querySelector('[aria-pressed="true"]')?.focus();
      const p = new URLSearchParams(location.search);
      if (pick) p.set('studio', pick); else p.delete('studio');
      window.shell.url(p); reader.load();
    });
    reader = window.shell.read({ source: () => `/api/mws/studio${pick ? `?studio=${encodeURIComponent(pick)}` : ''}`, what: 'the studio',
      adopt: doc => { DOC = doc; if (!doc.tile) { TILE = sent = null; tileWhy = ''; } STUDIOS = doc.studios || []; drawPick(); document.body.dataset.observed = doc.read;
        $('sub').textContent = doc.state === 'down' ? (doc.studio ? `${silent(doc)}.` : 'The simulator studio is not running.') : 'The simulator studio\'s runs, jobs and experiments.';
        // A studio that is down is this page's own card, with its Start; any other state is the reader's to draw.
        return doc.state === 'down' ? { objects: [], state: null } : { objects: [] }; },
      clear: () => { DOC = null; drawStudio(); drawLists(); }, draw: () => { drawStudio(); drawLists(); readTile(); },
      current: () => null, first: () => null, select() {}, unselect() {} });
    reader.load();
    window.PAGE_AGAIN = { title: 'Read the studio again', run: () => reader.load() };
    $('studio').addEventListener('click', async e => {
      const b = e.target.closest('button[data-act]'); if (!b || !TILE || sent) return;
      const press = sent = { said: `${b.dataset.act}: starting…`, answered: false };
      drawStudio();
      try {
        const ran = await window.shell.post('/api/place/tiles', { realm: TILE.area, tile: TILE.id, action: b.dataset.act });
        press.said = ran.requested ? `${b.dataset.act} asked of ${ran.host}; it starts within about five minutes.` : `${b.dataset.act} started in the background.`;
      } catch (err) { press.said = err.status ? `${b.dataset.act} did not start: ${err.message}` : `${b.dataset.act} got no answer, so whether it started is not known: ${err.message}`; }
      press.answered = true;
      if (sent === press) drawStudio();
      setTimeout(again, 1200);
    });
  });
})();
