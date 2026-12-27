// Calendar (sd:15772): the next days of the operator's Google calendars as one agenda, from /api/calendar/agenda
// (calendar.py: one get_events read per account through workspace-mcp). A row is one event, under its day; the Area pick
// narrows it to Personal's or the work area's. An event you declined says Declined and is struck through (operator
// 2026-12-24); one you answered maybe says Maybe. Every value is escaped through markup.js's html`…`; a link is the server's
// own https one. The document names the calendars that were not read (`unread`, with the core's `state` and `reason`,
// which the reader draws): an empty agenda says "No event" only for a calendar that was read, a picked area whose
// calendar was not read says so and shows no tally, and All areas' tally names what is missing (sd:15830). A calendar read in part
// (`short`: a week cut at the limit) draws its rows and no count, and neither does All areas (sd:15920). The Range dropdown
// reads 1 day (today), 7 days or 30; the address holds it as ?range=, and 7 days is no key (sd:15969). Nothing here writes.
window.PAGE_AREAS = true;
window.PAGE_FILTER = { '': 'events' };
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  let DOC = null, ROWS = [], Q = '';
  const RANGES = { '24h': 1, '7d': 7, '30d': 30 }, DEFAULT = '7d'; // calendar.py's
  let range = DEFAULT;
  const inDays = n => n === 1 ? '1 day' : `${n} days`;
  // The core's one date range (sd:15980); a core older than it has no `range`, and draws the segment as before.
  const drawRange = () => { const L = window.shell.list, words = Object.keys(RANGES);
    put($('range'), L.range ? L.range('range', words, range) : L.fseg('range', 'Range', words.map(v => ({ v, label: inDays(RANGES[v]), pressed: v === range })))); };
  const areaName = id => window.shell.view.areas().find(a => a.id === id)?.label || id;
  const dayOf = r => new Date(r.all_day ? `${r.start}T00:00:00` : r.start);
  const ok = d => !Number.isNaN(d.getTime()); // a value that is no date throws in a formatter: such a row says so (sd:15830)
  const DAY = new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'short', day: 'numeric' });
  const TIME = new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' });
  const shown = () => ROWS.filter(r => window.shell.view.inArea(r) && (!Q || r.title.toLowerCase().includes(Q)));
  function draw() {
    const list = shown(), now = Date.now(), pick = window.shell.view.area(), unread = DOC?.unread || [], short = DOC?.short || [];
    const lost = !!pick && unread.includes(pick), read = !lost && (DOC?.state === 'read' || DOC?.state === 'partial');
    const missing = read && !pick ? unread.map(areaName) : [];
    let day = '';
    put($('rows'), list.length ? html`${list.map(r => {
      const d = dayOf(r), end = new Date(r.end), label = ok(d) ? DAY.format(d) : 'Day not read', first = label !== day; day = label;
      const past = !r.all_day && end.getTime() < now, no = r.response === 'declined';
      return html`${first ? html`<tr class="day"><td colspan="4">${label}</td></tr>` : ''}<tr data-id="${r.id}"${past || no ? html` class="${[past ? 'past' : '', no ? 'declined' : ''].filter(Boolean).join(' ')}"` : ''}>
        <td class="when">${!ok(d) || (!r.all_day && !ok(end)) ? 'time not read' : r.all_day ? 'all day' : `${TIME.format(d)} to ${TIME.format(end)}`}</td>
        <td class="what"><span class="title">${r.title}</span>${no ? html` <span class="answer">Declined</span>` : r.response === 'tentative' ? html` <span class="answer">Maybe</span>` : ''}</td><td class="repo">${areaName(r.area)}</td>
        <td class="links">${r.meet ? html`<a class="ext" href="${r.meet}" target="_blank" rel="noopener noreferrer">Join</a> ` : ''}${r.link ? html`<a class="ext" href="${r.link}" target="_blank" rel="noopener noreferrer">Open</a>` : ''}</td></tr>`; })}`
      : html`<tr class="empty"><td colspan="4">${read ? (missing.length ? 'No event in the calendars that were read.' : DOC.days === 1 ? 'No event today.' : 'No event in these days.') : lost ? `The ${areaName(pick)} calendar was not read.` : DOC ? 'The calendars were not read.' : 'Not read.'}</td></tr>`);
    const declined = list.filter(r => r.response === 'declined').length;
    const part = pick ? short.includes(pick) : short.length > 0;
    put($('tally'), html`${read && !part ? `${list.length} ${list.length === 1 ? 'event' : 'events'} in ${inDays(DOC.days)}${declined ? `, ${declined} declined` : ''}${missing.length ? `; ${missing.join(' and ')} not read` : ''}` : ''}`);
    // An area whose calendar was not read, or read in part, carries no count, and All areas none while any is so: the shell draws a
    // null as the name alone; 0 would say a free week. A document with no state was not read, as the agenda says.
    const none = DOC?.state !== 'read' && DOC?.state !== 'partial';
    const counts = ROWS.reduce((m, r) => { if (r.area) m[r.area] = (m[r.area] || 0) + 1; return m; }, { '': none || unread.length || short.length ? null : ROWS.length });
    for (const a of none ? window.shell.view.areas().map(x => x.id).filter(Boolean) : [...unread, ...short]) counts[a] = null;
    window.shell.view.areaCounts(counts);
  }
  let reader = null;
  document.addEventListener('shell:area', () => { if (DOC) draw(); });
  document.addEventListener('shell:filter', e => { Q = (e.detail.q || '').toLowerCase(); if (DOC) draw(); });
  document.addEventListener('DOMContentLoaded', () => {
    const asked = new URLSearchParams(location.search).get('range');
    range = Object.hasOwn(RANGES, asked) ? asked : DEFAULT;
    drawRange();
    const setRange = v => {
      range = v; drawRange();
      const p = new URLSearchParams(location.search);
      if (range === DEFAULT) p.delete('range'); else p.set('range', range);
      window.shell.url(p); reader.load();
    };
    $('range').addEventListener('change', e => { const P = { range }; window.shell.list.pickChange(e, P, () => setRange(P.range)); });
    $('range').addEventListener('click', e => { // the older core's segment
      const v = e.target.closest('[data-f="range"]')?.dataset.v; if (!v || v === range) return;
      setRange(v); $('range').querySelector('[aria-pressed="true"]')?.focus();
    });
    reader = window.shell.read({ source: () => `/api/calendar/agenda${range === DEFAULT ? '' : `?range=${range}`}`, what: 'the calendars',
      adopt: doc => { DOC = doc; ROWS = doc.rows || []; document.body.dataset.observed = doc.read;
        $('sub').textContent = doc.days === 1 ? 'Today in your Google calendars.' : `The next ${doc.days} days of your Google calendars.`;
        return { objects: [] }; },  // no state of its own: the reader draws the document's
      clear: () => { DOC = null; ROWS = []; draw(); }, draw, current: () => null, first: () => null, select() {}, unselect() {} });
    reader.load();
    window.PAGE_AGAIN = { title: 'Read the calendars again', run: () => reader.load() };
  });
})();
