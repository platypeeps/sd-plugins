// Mezmo's Experiments view (sd:5296, pack sd:5525), moved from the Research page (sd:15772): the team's experiments, one row
// per research checkout with a status brief, a waiting draft or a link. Three reads: the checkouts and their briefs from the Research plugin's
// /api/research/page, the last deck build from its /api/research/deck/status, and the Notion list, link and runs from this
// plugin's /api/mezmo/experiments. Without the Research plugin the view says so and draws no row.
(() => {
const { html, put, plural } = window.markup;
const I = n => html`<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const shq = s => `'${String(s ?? '').replace(/'/g, "'\\''")}'`; // shell-safe: single quotes, so $(), backticks and \ stay literal
const shPath = p => (p.startsWith('~/') ? `~/${shq(p.slice(2))}` : shq(p));
const GLYPH = { caution: '▲', unknown: '▨', ok: '●', queued: '◌', warning: '■' };
let PROJECTS = [], LOADED = false, UNREAD = '', CUT = 0, selected = null;
const details = document.getElementById('details');
// ---------- Experiment (sd:5296) ----------
// The project's row in the team's experiments database (research_experiments.py), read for the selected project. Every Notion
// write is two runs: a draft that reads only, then Apply, which asks first and shows that draft; the POST carries the
// draft's SHA-256, so the server refuses an apply of anything but what was shown. Refresh and the drafts write nothing outward.
let EXP = null, expPolling = 0;
const EXP_POLL = 5000;
const expPath = key => `/api/mezmo/experiments?project=${encodeURIComponent(key)}`;
function loadExperiment(key) {
  return window.shell.getJSON(expPath(key)).catch(err => ({ error: err.message })).then(d => {
    if ((selected || '') !== key) return; // a newer selection owns the section
    EXP = { ...d, key };
    renderExperiments(); // a draft may add its row; the selected one's Details redraw with it
    if (EXP.running && !expPolling) expPolling = setTimeout(() => { expPolling = 0; loadExperiment(selected || ''); }, EXP_POLL);
  });
}
const mine = key => (EXP?.runs || []).filter(r => r.project === key);
// The newest finished draft of this project with no apply running or done; `unknown` when its last apply found no trace.
function pending(key) {
  const runs = EXP?.runs || [];
  for (const r of mine(key)) {
    if (r.verb !== 'draft' || r.state !== 'done' || !r.draft || !ACTION_WORD[r.action]) continue; // an older deck draft has no Apply
    const applies = runs.filter(a => a.verb === 'apply' && a.draft === r.run);
    if (applies.some(a => a.state === 'running' || a.state === 'done')) continue;
    return { ...r, unknown: applies[0]?.state === 'unknown' };
  }
  return null;
}
const ACTION_WORD = { create: 'new experiment', status: 'status update' };
const stampTime = s => `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)} ${s.slice(9, 11)}:${s.slice(11, 13)} UTC`;
const listed = page => (EXP?.cache?.rows || []).find(r => r.page === page);
function experimentSection(p) {
  if (!EXP || EXP.key !== p.key) return html`<h3>Experiment</h3><p class="why">Reading the experiment link…</p>`;
  if (EXP.error) return html`<h3>Experiment</h3><p class="unknown"><span class="g-unknown">▨</span>Not read: ${EXP.error.replace(/\.$/, '')}.${/^Reload the page/.test(EXP.error) ? '' : ' Select the experiment again to retry.'}</p>`;
  const link = EXP.link, row = link && listed(link.page), c = EXP.cache, last = (EXP.runs || []).find(r => r.project === p.key || r.verb === 'list');
  const draft = pending(p.key);
  const problems = Object.entries(EXP.problems || {}).filter(([, why]) => why);
  return html`<h3>Experiment</h3>${EXP.link_error ? html`<p class="unknown"><span class="g-unknown">▨</span>The link was not read: ${EXP.link_error.replace(/\.$/, '')}.</p>`
    : link ? html`<dl><dt>Linked</dt><dd>${link.url ? html`<a class="ext" href="${link.url}" target="_blank" rel="noopener">${link.title || link.page} ${I('arrow-up-right')}</a>` : link.title || link.page}</dd>${
      row ? html`<dt>Stage</dt><dd>${row.stage || 'none'} · Status ${row.status || 'none'}</dd>` : ''}</dl>`
    : html`<p class="why">Not linked. Attach one, or use Draft experiment in the head.</p>`}
    <p class="why">${c ? html`List: ${plural(c.rows.length, 'experiment')}, read <time class="rel" datetime="${c.read}"></time>${c.current ? '' : ' from another data source: refresh it before you attach'}.` : 'List: never read. Refresh experiments, in the toolbar, reads it.'}${EXP.cache_error ? ` The list did not read: ${EXP.cache_error}.` : ''}</p>
    ${problems.map(([, why]) => html`<p class="unknown"><span class="g-unknown">▨</span>${why.replace(/\.$/, '')}.</p>`)}
    ${draft ? html`<p class="why">Waiting for Apply: the ${ACTION_WORD[draft.action]} drafted ${stampTime(draft.run)}${draft.unknown ? ', whose last apply found no trace of its write' : ''}. Apply shows it first.</p>` : ''}
    ${EXP.running ? html`<p class="why">A run is going, started ${EXP.running}. This reads again until it ends.</p>`
      : last ? html`<p class="why">Last run: ${last.verb} ${last.action || 'experiments'} · ${last.state}${last.reason ? ` · ${last.reason}` : ''} · log ${last.log}</p>` : ''}`;
}
// What Apply writes, from the draft the server holds: the confirm shows all of it before anything leaves the machine,
// and Apply posts the draft the confirm showed (`shownDraft`), never one a later read found.
let shownDraft = null;
function applyText(o) {
  const d = pending(o.key); shownDraft = d && { key: o.key, run: d.run, fingerprint: d.fingerprint, unknown: d.unknown };
  if (!d) return '';
  const dup = d.unknown ? 'An earlier apply found no trace of its write, so this one may make a duplicate. ' : '';
  const x = d.draft, title = EXP.link?.title || 'the linked experiment';
  if (d.action === 'create') return `${dup}Creates one row in the experiments database, “${x.title}”, Stage Idea, Problem “${x.problem}”, its body “${x.body}”, and links ${o.label} to it. Nothing else is written.`;
  return `${dup}Writes the status section of ${title}. Now: “${x.before.section}”. After: “${x.after.section}”. Status ${x.before.status || 'none'} becomes ${x.after.status}. If either changed since the draft, nothing is written.`;
}
// The answer to a start, as a toast: a refusal names its reason; no answer means the outcome is not known.
const started = (what, key) => out => loadExperiment(selected || '').then(() => (out.linked ? `Linked to ${out.linked.title || out.linked.page}` : `${what} started · this reads again until it ends`));
const refused = err => { if ([400, 409].includes(err.status)) return err.message; throw err.status ? err : new Error(`no answer (${err.message}), so whether it started is not known`); };
const expPost = (body, what, key) => window.shell.post('/api/mezmo/experiments/act', body).then(started(what, key), refused);
const expOff = o => (EXP?.key !== o.key ? 'the experiment link is not read yet' : EXP.error ? `not read: ${EXP.error}` : EXP.running ? 'a run is going now' : EXP.problems?.source || true);
function experimentCommands() {
  const on = 'experiment', post = (o, body, what) => expPost({ ...body, project: o.key }, what, o.key);
  const linkedOff = o => { const w = expOff(o); return w !== true ? w : EXP.link_error ? `the link was not read: ${EXP.link_error}` : true; };
  return [
    { id: 'experiment.attach', on, label: 'Attach experiment', does: 'Links this project to a listed experiment, in the workflow database only.', risk: 'safe', executes: true,
      when: o => { const w = linkedOff(o); return w !== true ? w : !EXP.cache?.current ? 'refresh the experiments list first' : !EXP.cache.rows.length ? 'the list holds no experiments' : true; },
      fields: () => [{ name: 'page', label: 'Experiment', options: (EXP?.cache?.rows || []).map(r => ({ value: r.page, label: `${r.title} · ${r.stage || 'no stage'}` })) }],
      consequence: o => `Links ${o.label} to the chosen experiment in the workflow database${EXP?.link ? `, in place of ${EXP.link.title || EXP.link.page}` : ''}. Notion is not written.`,
      sends: () => 'POST /api/mezmo/experiments/act {"verb":"attach"}',
      run: (o, v) => post(o, { verb: 'attach', page: v.page, replaces: EXP?.link?.page ?? null }, 'Attach') },
    { id: 'experiment.status', on, label: 'Draft status update', does: 'Drafts a dated status entry; Apply writes it after you read it.', risk: 'safe', executes: true,
      when: o => { const w = linkedOff(o); return w !== true ? w : !EXP.link ? 'not linked: attach or create an experiment first' : true; },
      sends: () => 'POST /api/mezmo/experiments/act {"verb":"draft","action":"status"}',
      run: o => post(o, { verb: 'draft', action: 'status' }, 'Draft') },
    { id: 'experiment.apply', on, label: 'Apply draft', does: o => { const d = EXP?.key === o.key && pending(o.key); return d ? `Writes the ${ACTION_WORD[d.action]} drafted ${stampTime(d.run)}, after you read it.` : 'Writes a finished draft, after you read it.'; },
      risk: 'safe', askFirst: true, executes: true,
      when: o => { const w = expOff(o); return w !== true ? w : pending(o.key) ? true : 'no finished draft waits for Apply'; },
      consequence: applyText, sends: () => 'POST /api/mezmo/experiments/act {"verb":"apply"}',
      run: o => { const d = shownDraft?.key === o.key ? shownDraft : null; shownDraft = null;
        if (!d) return 'Apply writes only a draft its confirm showed: choose Apply draft again';
        return expPost({ verb: 'apply', run: d.run, fingerprint: d.fingerprint, recreate: d.unknown }, 'Apply', o.key); } },
  ];
}
const xpBody = document.getElementById('xp-rows');
const XP_WORDS = { ok: 'running, decided or done', caution: 'waiting', warning: 'blocked', unknown: 'state not in the standard' };
const DECK_POLL = 5000;
let BUILD = null, BUILD_UNREAD = '', buildTimer = 0;
let SLIDES = null, IMPORTING = '';
// A checkout with a status brief, with a draft waiting for Apply (a new experiment has no brief yet), or linked to an
// experiment (EXP.links, every linked checkout): the row carries Draft status update and Attach, which relinks, as each
// project's row did on the Research page.
const linkOf = key => EXP?.links?.[key];
// Only this area's checkouts (the page's data-place): Import to Slides sends a deck to this area's Google account.
const ofArea = p => p.area === document.body.dataset.place;
const briefs = () => PROJECTS.filter(p => p.experiment || pending(p.key) || linkOf(p.key));
// A brief's row acts on its experiment, as Details do (sd:5747): one object, so the row's icons and Details match.
const deckHref = key => `/research/deck/${key.split('/').map(encodeURIComponent).join('/')}`;
function updatedCell(x) {
  if (!x.updated) return html`<span class="d"><span class="g-unknown">▨</span> no Updated day</span>`;
  return html`<span class="d">${x.updated}${x.stale ? html`<span class="stale"><span class="g-caution" aria-hidden="true">▲</span> stale: over 7 days</span>` : ''}</span>`;
}
function asksCell(x) {
  if (!x.asks.length) return html`<span class="d">none</span>`;
  return html`<ul class="asks">${x.asks.slice(0, 2).map(a => html`<li><b>${a.who}</b>: ${a.what}</li>`)}${x.asks_total > 2 ? html`<li>${x.asks_total - 2} more in the brief</li>` : ''}</ul>`;
}
// The deck: the one built (a download), else whether a deck.json waits, and this row's run while it builds or once it failed.
function deckLine(p) {
  const x = p.experiment, r = BUILD?.repo === p.key ? BUILD : null;
  if (r && !settled(r)) return html`<span class="d"><span class="g-queued" aria-hidden="true">◌</span> Building: run ${r.id} is ${r.state}${r.unread ? `; its state was not read: ${r.unread}` : ''}</span>`;
  const failed = r?.state === 'failed' ? html`<span class="d"><span class="g-warning" aria-hidden="true">■</span> Last build failed: ${r.reason || 'no reason recorded'}</span>` : '';
  if (x.built) return html`${failed}<a href="${deckHref(p.key)}" download>deck.pptx</a><span class="d">built <time class="rel" datetime="${x.built}"></time></span>`;
  return html`${failed}<span class="d">${x.deck ? 'deck.json ●, no deck built yet' : 'no deck.json: Build deck is off'}</span>`;
}
const ext = (url, text) => html`<a class="ext" href="${url}" target="_blank" rel="noopener">${text} ${I('arrow-up-right')}</a>`;
// The Slides file the deck was imported as, and whether the deck changed since.
function slidesLine(p) {
  if (IMPORTING === p.key) return html`<span class="d"><span class="g-queued" aria-hidden="true">◌</span> Importing to Slides</span>`;
  const s = SLIDES?.imports?.[p.key];
  if (!s) return '';
  return html`${ext(s.link, 'Slides')}<span class="d">${s.built === p.experiment.built ? 'current deck' : 'an older deck: import again'}</span>`;
}
function linksCell(p) {
  const x = p.experiment;
  return html`<span class="links">${x.links.map(l => ext(l.url, l.text))}${x.deck_url ? ext(x.deck_url, 'Deck') : ''}${deckLine(p)}${slidesLine(p)}</span>`;
}
// The selected experiment's Details carry its deck line and Act bar (sd:5747), so they redraw with the row.
function renderExperiments() {
  if (selected) showProject(selected, false);
  // A failed read of this plugin's document (EXP.error) hides each linked or drafted project that keeps no brief, and one of
  // its runs alone (EXP.runs_error) each drafted one: the links were read (sd:15923). The list is then a part. It says so,
  // and carries no count and no "none" line.
  const list = briefs(), lost = EXP?.error || EXP?.runs_error || '', drafts = !EXP?.error;
  put(xpBody, html`${list.map(p => { const x = p.experiment;
    if (!x) return html`<tr data-id="${p.key}" aria-selected="${String(p.key === selected)}"><td class="g g-queued"><span aria-hidden="true">◌</span><span class="sr">${pending(p.key) ? 'draft' : 'linked'}</span></td>
      <td class="what" colspan="4"><button type="button">${p.label}</button><span class="line">${pending(p.key) ? 'A draft waits for Apply' : `Linked to ${linkOf(p.key).title || linkOf(p.key).page}`}; this checkout keeps no status brief yet.</span></td><td class="acts">${shell.commands.rowActions(p.key, { icons: true })}</td></tr>`;
    if (x.error) return html`<tr data-id="${p.key}" aria-selected="${String(p.key === selected)}"><td class="g g-unknown"><span aria-hidden="true">▨</span><span class="sr">unknown</span></td>
      <td class="what" colspan="3"><button type="button">${p.label}</button><span class="line">The status brief was not read: ${x.error.replace(/\.$/, '')}.</span></td>
      <td class="lnk" data-l="Links"><span class="links">${deckLine(p)}</span></td><td class="acts">${shell.commands.rowActions(p.key, { icons: true })}</td></tr>`;
    return html`<tr data-id="${p.key}" aria-selected="${String(p.key === selected)}">
      <td class="g g-${x.tone}" title="${XP_WORDS[x.tone]}"><span aria-hidden="true">${GLYPH[x.tone]}</span><span class="sr">${XP_WORDS[x.tone]}</span></td>
      <td class="what"><button type="button">${p.label}</button><span class="path">${x.state || 'no State row'}</span><span class="line">${x.line}</span></td>
      <td class="upd" data-l="Updated">${updatedCell(x)}</td>
      <td class="ask" data-l="Asks">${asksCell(x)}</td>
      <td class="lnk" data-l="Links">${linksCell(p)}</td>
      <td class="acts">${shell.commands.rowActions(p.key, { icons: true })}</td></tr>`; })}`);
  // The tally counts what it names: a brief is a row with one, and a draft's or a link's row is counted apart.
  const held = list.filter(p => p.experiment).length, stale = list.filter(p => p.experiment?.stale).length, asks = list.reduce((n, p) => n + (p.experiment?.asks_total || 0), 0);
  put(document.getElementById('xp-tally'), list.length ? html`<span>${plural(held, 'brief')}</span><span>${stale} stale</span><span>${plural(asks, 'ask')}</span>${list.length > held ? html`<span>${list.length - held} with no brief</span>` : ''}${lost ? html`<span>${drafts ? 'drafts' : 'links and drafts'} not read: ${lost}</span>` : ''}${CUT ? html`<span>${plural(CUT, 'project')} not read: the Research board cut ${CUT === 1 ? 'it' : 'them'} from its list</span>` : ''}${BUILD_UNREAD ? html`<span>last deck build not read: ${BUILD_UNREAD}</span>` : ''}` : html``);
  const empty = document.getElementById('xp-empty');
  empty.hidden = !!list.length;
  put(empty, html`${UNREAD ? `The status briefs were not read: ${UNREAD}. The Research plugin reads them.` : !LOADED ? 'Reading the status briefs…'
    // The board drops whole projects past its size budget (`cut`): a row missing for that reason is not read, and said so.
    : lost ? `The ${drafts ? '' : 'links and the '}drafts were not read: ${lost}. A ${drafts ? '' : 'linked or '}drafted project that keeps no status brief is not listed.`
    : CUT ? `No listed checkout keeps a status brief, and ${plural(CUT, 'project')} ${CUT === 1 ? 'was' : 'were'} not read: the Research board cut ${CUT === 1 ? 'it' : 'them'} from its list.`
    : 'No checkout keeps a status brief: 30-brief/BRIEF-status.md, in the research standard\'s six sections.'}`);
  // A board that answered an error, or cut projects from its list, was not read whole, and neither is a list whose links
  // and drafts were not read: the count is unknown, never 0 or a part.
  shell.view.count('experiments', LOADED && !UNREAD && !CUT && !lost ? list.length : null);
}
const settled = r => !r || r.state === 'done' || r.state === 'failed';
function followBuild(run, told) {
  BUILD = run; BUILD_UNREAD = ''; clearTimeout(buildTimer);
  if (settled(run)) {
    if (told && run) shell.toast(run.state === 'done' ? `Deck built · ${run.repo}` : `Build deck failed: ${run.reason || 'no reason recorded'}`);
    // A finished build changed the checkout's deck.pptx: the board reads it again, and the row links the new file.
    if (told && run?.state === 'done') load(); else renderExperiments();
    return;
  }
  renderExperiments();
  // A failed read is not known, not settled: the row says so and the next poll tries again.
  buildTimer = setTimeout(() => window.shell.getJSON(`/api/research/deck/${encodeURIComponent(run.id)}`).then(next => followBuild(next, told),
    e => followBuild({ ...run, unread: e.message }, told)), DECK_POLL);
}
const NO_BRIEF = 'this project keeps no status brief (30-brief/BRIEF-status.md)';
function deckCommand() {
  return { id: 'research.deck', on: 'experiment', label: 'Build deck', icon: 'file-text', risk: 'safe', executes: true,
    does: 'Builds this experiment\'s status slides. Uploads nothing.',
    when: o => (!o.experiment ? NO_BRIEF : !o.experiment.deck ? 'this checkout keeps no 30-brief/deck.json' : !settled(BUILD) ? `run ${BUILD.id} is building ${BUILD.repo}'s deck` : true),
    cli: o => `cd ${shPath(o.path)} && sd-research-kit deck`,
    sends: o => `POST /api/research/deck {"repo": "${o.key}"}`,
    run: o => window.shell.post('/api/research/deck', { repo: o.key }).then(run => { followBuild(run, true); return `Building ${o.label}'s deck · run ${run.id}`; }, refused) };
}
function readSlides() {
  return window.shell.getJSON('/api/mezmo/slides/status').then(d => { SLIDES = d; },
    e => { SLIDES = { ready: false, why: `the Slides state was not read: ${e.message}`, imports: SLIDES?.imports || {} }; }).then(renderExperiments);
}
function slidesCommand() {
  return { id: 'research.slides', on: 'experiment', label: 'Import to Slides', icon: 'send', risk: 'safe', askFirst: true, executes: true,
    does: 'Imports the built deck into Google Slides on the work account; shares nothing.',
    when: o => (!o.experiment ? NO_BRIEF : !o.experiment.built ? 'no deck is built: press Build deck first' : IMPORTING ? `${IMPORTING}'s deck is importing now`
      : !SLIDES ? 'whether workspace-mcp answers is not read yet' : SLIDES.why || true),
    cli: () => 'no sd verb: the dashboard imports the deck through workspace-mcp',
    sends: o => `POST /api/mezmo/slides {"repo": "${o.key}"}`,
    consequence: o => `${o.label}'s deck.pptx goes to Google Slides on the work account. An unchanged deck reuses its Slides file; a changed one replaces that file's content, keeping its link and sharing. Nothing new is shared.`,
    run: o => { IMPORTING = o.key; renderExperiments();
      return window.shell.post('/api/mezmo/slides', { repo: o.key }).then(d => {
        IMPORTING = ''; SLIDES = { ...SLIDES, imports: { ...SLIDES?.imports, [o.key]: d.slides } }; renderExperiments();
        return d.reused ? `Slides unchanged · ${o.label}: this deck is already imported` : d.updated ? `Updated in Slides · ${o.label}: same file and link` : `Imported to Slides · ${o.label}${d.replaces ? '; the earlier Slides file stays in Drive' : ''}`;
      }, err => { IMPORTING = ''; renderExperiments(); return refused(err); }); } };
}
xpBody.addEventListener('click', e => { if (e.target.closest('a, .acts')) return; const tr = e.target.closest('tr[data-id]'); if (tr) select(tr.dataset.id, true); });

// Draft experiment is a page action (sd:5631): it names its project, the one shown first. The server refuses a linked one (409).
const PAGE = { id: 'experiments:page', type: 'experiments page', label: 'Experiments' };
const CREATE = { id: 'experiment.create', on: 'experiments page', label: 'Draft experiment', does: 'Drafts a new experiment from a description; Apply writes it after you read it.', risk: 'safe', executes: true,
  when: () => PROJECTS.length ? true : 'no research project to draft for',
  fields: () => [{ name: 'project', label: 'Project', options: [...PROJECTS].sort((a, b) => (b.key === selected) - (a.key === selected)).map(p => ({ value: p.key, label: p.label })) },
    { name: 'description', label: 'What the experiment tests', required: true, placeholder: 'One or two sentences' }],
  sends: () => 'POST /api/mezmo/experiments/act {"verb":"draft","action":"create"}',
  run: (o, v) => { select(v.project, true); return expPost({ verb: 'draft', action: 'create', description: v.description, project: v.project }, 'Draft', v.project); } };
document.getElementById('draft-exp').addEventListener('click', () => shell.commands.run(CREATE, PAGE));
// Refresh experiments reads the one team list every project shares (sd:5656): a page action, so it needs no selection.
const REFRESH = { id: 'experiment.refresh', on: 'experiments page', label: 'Refresh experiments', does: 'Reads the team\'s experiments list from Notion; writes nothing there.', risk: 'safe', executes: true,
  when: () => (EXP?.running ? 'a run is going now' : EXP?.problems?.source || true), sends: () => 'POST /api/mezmo/experiments/act {"verb":"list"}',
  run: () => expPost({ verb: 'list' }, 'Refresh', selected) };
document.getElementById('refresh-exp').addEventListener('click', () => shell.commands.run(REFRESH, PAGE));
// Link a project that keeps no status brief, so no row of its own. A linked one has a row, whose Attach relinks it: it is
// not offered here, and the server refuses one that was linked since (409).
const LINK = { id: 'experiment.link', on: 'experiments page', label: 'Link a project', does: 'Links a research project to a listed experiment, in the workflow database only.', risk: 'safe', executes: true,
  when: () => (!PROJECTS.length ? 'no research project to link' : EXP?.cache?.current ? true : 'refresh the experiments list first'),
  fields: () => [{ name: 'project', label: 'Project', options: PROJECTS.filter(p => !linkOf(p.key)).map(p => ({ value: p.key, label: p.label })) },
    { name: 'page', label: 'Experiment', options: (EXP?.cache?.rows || []).map(r => ({ value: r.page, label: `${r.title} · ${r.stage || 'no stage'}` })) }],
  sends: () => 'POST /api/mezmo/experiments/act {"verb":"attach"}',
  run: (o, v) => expPost({ verb: 'attach', project: v.project, page: v.page, replaces: null }, 'Attach', v.project) };
document.getElementById('link-exp').addEventListener('click', () => shell.commands.run(LINK, PAGE));

function showProject(key, read = true) {
  const p = PROJECTS.find(x => x.key === key); if (!p) return;
  const x = p.experiment;
  put(details, html`<p class="kind"><span class="g-${x?.tone || 'queued'}" aria-hidden="true">${GLYPH[x?.tone || 'queued']}</span> Experiment${x?.state ? ` · ${x.state}` : ''}</p>
    <h2>${p.label}</h2>
    <dl><dt>Checkout</dt><dd>${p.path}</dd>${p.git?.error ? html`<dt>Git</dt><dd>not read: ${p.git.error}</dd>` : ''}${x && !x.error ? html`<dt>Updated</dt><dd>${updatedCell(x)}</dd><dt>Asks</dt><dd>${asksCell(x)}</dd>` : ''}
      <dt>Research</dt><dd><a href="/research?row=${encodeURIComponent(p.key)}">Open the project</a></dd></dl>
    <h3>Act</h3>${shell.commands.bar(p.key)}
    ${x ? html`<h3>Deck</h3><p class="links">${deckLine(p)}${slidesLine(p)}</p>` : ''}
    <section aria-live="polite">${experimentSection(p)}</section>`);
  shell.commands.select(p.key);
  if (read) loadExperiment(p.key);
}
function select(key, open) {
  if (!PROJECTS.some(p => p.key === key)) return;
  selected = key;
  xpBody.querySelectorAll('tr').forEach(tr => tr.setAttribute('aria-selected', String(tr.dataset.id === key)));
  showProject(key);
  if (open) shell.openPane('tab-details');
}
// The board, then the first row while this view shows. A failed read clears the rows: they are unknown, not none.
function load() {
  return shell.getJSON('/api/research/page').then(d => { UNREAD = d.error || ''; CUT = d.cut || 0; PROJECTS = (d.projects || []).filter(ofArea).map(p => ({ ...p, id: p.key, type: 'experiment' })); LOADED = true; },
    e => { UNREAD = e.message; PROJECTS = []; CUT = 0; LOADED = false; })
    .then(() => { PROJECTS.forEach(p => shell.commands.put(p)); if (!PROJECTS.some(p => p.key === selected)) selected = null; renderExperiments(); first(); });
}
function first() {
  if (shell.view.current() !== 'experiments') return;
  const want = selected || briefs().find(p => p.key === shell.row?.())?.key || briefs()[0]?.key;
  if (want) select(want, false); else { selected = null; put(details, html`<p class="why">Select an experiment to see its brief, deck and Notion link.</p>`); loadExperiment(''); }
}
// Another view's row owns the Details pane, so leaving this one drops the selection. places.js wraps this list.
document.addEventListener('shell:view', e => { if (e.detail.id === 'experiments') { if (LOADED || UNREAD) first(); } else selected = null; });
document.addEventListener('shell:open', e => { if (shell.view.current() === 'experiments') select(e.detail, true); });
window.PAGE_LIST = { rows: () => xpBody.querySelectorAll('tr[data-id]'), current: () => selected, select: id => select(id, false) };
window.PAGE_AGAIN = { title: 'Read the shown view again', run: () => Promise.all([window.places.again(), load()]) };
document.addEventListener('DOMContentLoaded', () => {
  shell.commands.put(PAGE);
  shell.commands.register(CREATE, REFRESH, LINK, ...experimentCommands(), deckCommand(), slidesCommand());
  load();
  shell.getJSON('/api/research/deck/status').then(d => followBuild(/^(render|review)-/.test(d.run?.id || '') ? null : d.run, false), e => { BUILD_UNREAD = e.message; renderExperiments(); });
  readSlides();
});
})();
