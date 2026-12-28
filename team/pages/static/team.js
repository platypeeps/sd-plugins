// Team (sd:15871): one surface, a view per feature, each /api/team/<view>'s document drawn the same way: the operator's own rows, then
// one message per person, channel or ticket with a box that skips it. Draft and Send post the ids that stay ticked with the
// document's key, so the server refuses a batch that is not the one shown. A message whose outcome is not known starts
// unticked: the operator looks first. The decision log and the wall go to Notion pages instead, by one Publish (sd:15872). Every value is escaped through markup.js's html`…`.
window.PAGE_VIEWS = [{ id: 'digest', label: 'Waiting', key: 'w' }, { id: 'wall', label: 'Wall' }, { id: 'load', label: 'Reviews' },
  { id: 'decisions', label: 'Decisions' },
  { id: 'wins', label: 'Wins' }, { id: 'badges', label: 'Badges' }, { id: 'quest', label: 'Quest' }, { id: 'recap', label: 'Recap' }, { id: 'kudos', label: 'Kudos' }, { id: 'handoff', label: 'Handoff' }, { id: 'catalogue', label: 'Catalogue' }];
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const SUB = { digest: 'What waits on you, and on each teammate who said yes.', wall: 'What is worked on now, and what it waits on.',
    load: 'Pull requests that wait for a review, with who could review yours.', recap: 'What merged last week, for the team\'s channel.',
    decisions: 'What was ruled, with the question it answered.',
    wins: 'What landed in the last 7 days, by whom.', badges: 'What was done well last week. No count, and no order but the login\'s.',
    quest: 'One goal of items and tickets, and how far it is.',
    kudos: 'What a teammate did for you in the last week that has no thanks yet.', handoff: 'A note for whoever takes a work item next.',
    catalogue: 'The plugins and skills your registered repositories hold, with each skill\'s measured score.' };
  const MINE = { digest: 'Waiting on you', wall: 'Open work', load: 'Waiting for a review', decisions: 'Rulings', wins: 'Landed', badges: 'Badges', quest: 'The quest', recap: 'Merged last week',
    kudos: 'Reviews by a person with no roster line', catalogue: 'Plugins and skills' };
  const COLS = { catalogue: ['Name', 'Score', 'Installs'] };
  const NONE = { digest: 'Nothing waits on you.', wall: 'No open work.', load: 'No review waits.', decisions: 'No ruling yet.', wins: 'Nothing landed in the last 7 days.',
    badges: 'No badge last week.', quest: 'No quest is set.', recap: 'Nothing merged.', catalogue: 'No registered repository holds a plugin.' };
  const SAID = { drafted: 'Draft saved in Slack', sent: 'Sent', posted: 'Posted on the ticket', published: 'Published' };
  const PAGES = ['decisions', 'wall'];
  let DOC = null, VIEW = 'digest', TICKED = new Map(), TYPED = {}, busy = false, reader = null, SENTENCES = {}, STALE = false;
  const whole = doc => doc.state === 'read' || doc.state === 'unset';
  const item = () => new URLSearchParams(location.search).get('item') || '';
  // A decision page that holds its text already is still pressed, for the comments on it.
  const open = e => e.state === 'open' || e.state === 'unknown' || (VIEW === 'decisions' && e.state === 'published');
  // A tick belongs to the message as it was shown: another text, state or attempt (the mark's `at`) starts from its default.
  const tick = e => `${VIEW}|${item()}|${e.id}|${e.state}|${e.was && e.was.at}|${e.to}|${e.tag ? `${e.tag}|${e.points}` : e.text}`;
  // A handoff goes to its ticket and one person at most, whom the operator picks.
  const one = e => VIEW === 'handoff' && e.id !== 'ticket';
  const ticked = e => open(e) && (TICKED.has(tick(e)) ? TICKED.get(tick(e)) : e.state === 'open' && !one(e));
  const who = e => (VIEW === 'wall' ? 'The page Team wall' : VIEW === 'decisions' ? `The page Decisions: ${e.id}` : e.id === 'channel' ? 'The team\'s channel' : e.id === 'ticket' ? `The ticket ${e.to.replace('github:', '')}` : `${e.id.split(':')[0]}${e.tag ? `: ${e.value} (#${e.tag})${e.give ? `, ${e.points} points` : ''}` : ''}`);
  // The id a press goes to, as the settings hold it: a wrong one is seen before the press.
  const goes = e => (e.give ? `, to ${e.give.name} in ${e.give.service}` : e.id === 'ticket' || PAGES.includes(VIEW) ? '' : `, to the Slack ${/^[CG]/.test(e.to) ? 'channel' : 'member'} ${e.to}`);
  const chosen = mode => (DOC ? DOC.entries : []).filter(e => ticked(e) && !(mode === 'draft' && e.id === 'ticket')).map(e => e.id);

  function draw() {
    const d = DOC, rows = d ? d.rows : [], entries = d ? d.entries : [], handoff = VIEW === 'handoff';
    const text = handoff && d && d.item ? (TYPED[d.item] ?? d.text) : '';
    $('sub').textContent = SUB[VIEW] + (d && d.refreshing ? ` As of ${d.read.slice(0, 16).replace('T', ' ')} UTC, refreshing.` : '');
    $('pick').hidden = !handoff || !d || d.state === 'off';
    $('mine').hidden = !d || !MINE[VIEW] || d.state === 'off' || d.state === 'down' || (VIEW === 'kudos' && !rows.length);
    $('mine-h').textContent = MINE[VIEW] || '';
    put($('mine-tally'), html`${d ? (d.bar || VIEW === 'badges' ? d.period : `${rows.length}${d.period ? `, ${d.period}` : ''}`) : ''}`);
    $('bar').hidden = !(d && d.bar);
    if (d && d.bar) { $('bar').max = d.bar.total || 1; $('bar').value = d.bar.done; }
    put($('cols'), html`${(COLS[VIEW] || ['Title', 'Why', 'Since']).map(c => html`<th scope="col">${c}</th>`)}`);
    put($('rows'), rows.length ? html`${rows.map(r => html`<tr data-id="${r.url || r.what}"><td class="what">${r.url ? html`<a href="${r.url}"${r.url.startsWith('https://') ? html` target="_blank" rel="noopener noreferrer"` : ''}>${r.what}</a>` : r.what}</td><td class="why">${r.why}</td><td class="when">${r.since}</td></tr>`)}`
      : html`<tr class="empty"><td colspan="3">${NONE[VIEW] || ''}</td></tr>`);
    $('out').hidden = !entries.length && !(handoff && text) && !(d && (d.ticket || d.giving));
    put($('ticket'), d && d.ticket ? html`<p>Ticket: ${d.ticket.url ? html`<a class="ext" href="${d.ticket.url}" target="_blank" rel="noopener noreferrer">${d.ticket.name}</a>` : d.ticket.name}${d.ticket.why ? `: ${d.ticket.why}.` : ''}</p>` : html``);
    $('edit').hidden = !(handoff && d && d.item);
    if ($('text').value !== text) $('text').value = text;
    put($('msgs'), html`${entries.map((e, n) => html`<li>${open(e)
      ? html`<label><input type="checkbox" data-n="${String(n)}"${ticked(e) ? html` checked` : ''}${busy ? html` disabled` : ''}> ${who(e)}${goes(e)}</label>` : html`<p><b>${who(e)}</b></p>`}
      ${e.state === 'held' ? html`<p class="why">It may have been given already${e.why ? `: ${e.why}` : ''}. Look in the recognition service: this page does not give it again.</p>` : e.state === 'unknown' ? html`<p class="why">It may have gone already${e.why ? `: ${e.why}` : ''}. Look ${e.id === 'ticket' ? 'on the ticket' : PAGES.includes(VIEW) ? 'in Notion' : 'in Slack'} before you tick it again.</p>`
        : e.state === 'none' ? html`<p class="why">Not offered: ${e.why}.</p>` : SAID[e.state] ? html`<p class="why">${SAID[e.state]}${((e.was && e.was.url) || '').startsWith('https://') ? html`: <a class="ext" href="${e.was.url}" target="_blank" rel="noopener noreferrer">open the page</a>` : ''}.${VIEW === 'decisions' ? ' Tick it to read its comments again.' : ''}</p>` : ''}
      ${e.tag && open(e) ? html`<label for="own-${String(n)}">Your sentence, one line. Empty it to get the built one back.</label><textarea class="cap-in" id="own-${String(n)}" data-own="${String(n)}" rows="3" maxlength="500"${busy || d.refreshing ? html` disabled` : ''}>${(STALE && SENTENCES[e.id]) || e.text}</textarea>` : e.text ? html`<pre tabindex="0">${e.text}</pre>` : ''}</li>`)}`);
    const g = d && d.giving;
    put($('giving'), g ? html`<p>Given from this page in ${g.month}: ${g.by.length ? g.by.map(b => `${b.value}, ${b.points} points in ${b.gives}`).join('; ') : 'nothing'}. ${g.left === null ? 'What you have left was not read' : `${g.left} points left`}, ${g.days} days to the month's end.</p>` : html``);
    const some = entries.some(open), pages = PAGES.includes(VIEW);
    $('out-h').textContent = pages ? 'Notion pages' : 'Messages';
    put($('acts'), some && pages ? html`<button class="btn" type="button" data-mode="publish"${busy || STALE || !chosen('publish').length ? html` disabled` : ''}>Publish to Notion</button>`
      : some && d.gives ? html`<button class="btn" type="button" data-mode="send"${busy || STALE || !chosen('send').length ? html` disabled` : ''}>Give</button>`
      : some ? html`<button class="btn quiet" type="button" data-mode="draft"${busy || STALE || !chosen('draft').length ? html` disabled` : ''}>Save Slack drafts</button>
      ${d.send ? html`<button class="btn" type="button" data-mode="send"${busy || STALE || !chosen('send').length ? html` disabled` : ''}>Send now</button>` : ''}` : html``);
    put($('out-tally'), html`${some ? `${chosen('send').length} of ${entries.filter(open).length} ticked` : ''}`);
  }

  // One reader for a run at a time; a read that fails is said, and asked again.
  async function follow(note = '') {
    busy = true; draw();
    for (;;) {
      let run;
      try { run = await window.shell.getJSON('/api/team/run'); }
      catch (err) { $('said').textContent = `The run was not read: ${err.message}. It goes on; reload the page to see its end.`; break; }
      if (run.state !== 'running') { $('said').textContent = note + (run.lines.join('\n') || 'No run is known here.'); break; }
      $('said').textContent = [PAGES.includes(VIEW) ? 'Writing the pages. One takes some minutes…' : 'Working through the messages…', ...run.lines].join('\n');
      await new Promise(done => setTimeout(done, 3000));
    }
    busy = false;
    await reader.load(true);
  }

  // The operator's own sentences go into the document first: a press takes the texts of the last preview alone.
  // The box then shows the document's text, which is what goes; it keeps an edit as typed only while STALE.
  // A document that was not read whole replaces nothing: the box and its reason stay. `done` is said on success.
  async function preview(done = '') {
    busy = STALE = true; draw();
    try {
      const doc = await window.shell.post('/api/team/preview', { texts: SENTENCES });
      if (VIEW === 'kudos' && !whole(doc)) $('said').textContent = doc.reason;
      else if (VIEW === 'kudos') { DOC = doc; STALE = false; if (done) $('said').textContent = done; }
    }
    catch (err) { $('said').textContent = err.message; }
    busy = false; draw();
  }

  async function press(mode) {
    const ids = chosen(mode);
    if (busy || STALE || !ids.length) return;
    const body = { feature: VIEW, mode, key: DOC.key, ids };
    if (VIEW === 'handoff') Object.assign(body, { item: DOC.item, text: $('text').value });
    if (VIEW === 'kudos' && DOC.entries.some(e => e.tag)) body.texts = { ...SENTENCES };
    busy = true; draw(); $('said').textContent = 'Starting…';
    try { await window.shell.post('/api/team/press', body); }
    catch (err) {
      // No status is no answer: the run may go on, so its own record is read before another press.
      if (!err.status) return follow('The press got no answer. This is the newest run, which may be an earlier one:\n');
      busy = false; $('said').textContent = err.message; draw();
      return err.stale ? reader.load(true) : undefined;
    }
    return follow();
  }

  document.addEventListener('DOMContentLoaded', () => {
    reader = window.shell.read({ source: () => `/api/team/${VIEW}${VIEW === 'handoff' && item() ? `?item=${encodeURIComponent(item())}` : ''}`, what: 'the messages',
      adopt: doc => { DOC = doc;
        if (VIEW === 'kudos' && whole(doc)) for (const id of Object.keys(SENTENCES)) if (!doc.entries.some(e => e.id === id && open(e))) delete SENTENCES[id];
        STALE = VIEW === 'kudos' && Object.keys(SENTENCES).length > 0;
        if (STALE && whole(doc) && !busy) preview();
        document.body.dataset.observed = doc.read;
        if (doc.running && !busy) follow();
        return doc.state === 'off' ? { state: { kind: 'empty', title: 'Off', text: doc.reason } } : { again: !!doc.refreshing }; },
      clear: () => { DOC = null; }, draw, current: () => null, first: () => null, select() {}, unselect() {} });
    $('item').value = item();
    window.PAGE_AGAIN = { title: 'Read the messages again', run: () => reader.load() };
    $('msgs').addEventListener('input', e => { const n = e.target.dataset.own; if (n !== undefined) SENTENCES[DOC.entries[n].id] = e.target.value; });
    $('msgs').addEventListener('change', e => { if (e.target.dataset.own !== undefined) return preview('This is what goes out.');
      const n = e.target.dataset.n; if (n === undefined) return;
      if (e.target.checked && one(DOC.entries[n])) DOC.entries.filter(one).forEach(x => TICKED.set(tick(x), false));
      TICKED.set(tick(DOC.entries[n]), e.target.checked); draw(); });
    $('text').addEventListener('input', e => { if (DOC && DOC.item) TYPED[DOC.item] = e.target.value; });
    $('acts').addEventListener('click', e => { const b = e.target.closest('button[data-mode]'); if (b) press(b.dataset.mode); });
    $('pick').addEventListener('submit', e => { e.preventDefault(); location.assign(`/team?item=${encodeURIComponent($('item').value.trim())}#view=handoff`); });
  });
  document.addEventListener('shell:view', e => { VIEW = e.detail.id; DOC = null; $('said').textContent = ''; draw(); reader.load(); });
})();
