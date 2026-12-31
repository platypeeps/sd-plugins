// Team (sd:15871, sd:16162): three views and four small pages under them, each /api/team/<view>'s document. This week is a quilt, one
// patch for each change that landed; Worth a word is three cards at most; Cheers is one thanks at a time and the badges as stickers.
// What a press sends is one message per person, channel or ticket (`entries`): the four pages show theirs with a box that skips each,
// a view shows one alone. Draft, Send, Publish and Give post its id with the document's key, so the server refuses a batch that is
// not the one shown. A message whose outcome is not known starts unticked: the operator looks first. Stars and "Not today" stay in
// this browser. Every value is escaped through markup.js's html`…`.
window.PAGE_VIEWS = [{ id: 'week', label: 'This week', key: 't', first: true }, { id: 'word', label: 'Worth a word', key: 'w' }, { id: 'cheers', label: 'Cheers', key: 'c' },
  { id: 'decisions', label: 'Decisions', key: 'd', under: 'week' }, { id: 'recap', label: 'Weekly recap', key: 'e', under: 'week' },
  { id: 'handoff', label: 'Write a handoff', key: 'h', under: 'week' }, { id: 'catalogue', label: 'Skills and plugins', key: 's', under: 'week' }];
(() => {
  // A link to a view that is gone opens the one that covers it. This runs before shell.js reads the address, now and at each change.
  const MOVED = { digest: 'word', load: 'word', wall: 'week', wins: 'week', quest: 'week', badges: 'cheers', kudos: 'cheers' };
  const moved = () => { const id = (/^#view=([a-z]+)$/.exec(location.hash || '') || /[?&]view=([a-z]+)(?:&|$)/.exec(location.hash ? '' : location.search) || [])[1];
    if (id && `#view=${MOVED[id] || id}` !== location.hash) history.replaceState(history.state, '', `#view=${MOVED[id] || id}`); };
  moved(); addEventListener('hashchange', moved); addEventListener('popstate', moved);  // shell.js follows both

  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const SUB = { recap: 'What merged last week, for the team\'s channel.', decisions: 'What was ruled, with the question it answered.',
    handoff: 'A note for whoever takes a work item next.', catalogue: 'The plugins and skills your registered repositories hold, with each skill\'s measured score.' };
  const MINE = { decisions: 'Rulings', recap: 'Merged last week', catalogue: 'Plugins and skills' };
  const COLS = { catalogue: ['Name', 'Score', 'Installs'] };
  const NONE = { decisions: 'No ruling yet.', recap: 'Nothing merged.', catalogue: 'No registered repository holds a plugin.' };
  const SAID = { drafted: 'Draft saved in Slack', sent: 'Sent', posted: 'Posted on the ticket', published: 'Published' };
  const PAGES = ['decisions', 'wall', 'quest'], VIEWS = ['week', 'word', 'cheers'];
  // SHEET is one message a view opened: { feature, id, doc }. NTH is the thanks shown.
  let DOC = null, VIEW = 'week', SHEET = null, NTH = 0, TICKED = new Map(), TYPED = {}, busy = false, reader = null, SENTENCES = {}, STALE = false, FAILED = false;
  let PICKED = -1, PICTURE = -1, PLAYING = false, SHOWN = '', MEETS = null, LATER = new Set();
  const whole = doc => doc.state === 'read' || doc.state === 'unset';
  // Why an empty view is not "all is done": a read that failed again is said by the document, not by its parts. The operator alone reads all there is.
  const unread = () => (DOC.state === 'partial' || (DOC.state === 'unset' && !DOC.alone) ? DOC.reason : '');
  const item = () => new URLSearchParams(location.search).get('item') || '';
  const you = who => (who === 'me' ? 'you' : who);

  // What this browser alone keeps. A store that is full or refused keeps nothing, and the page goes on.
  const kept = (key, none) => { try { return JSON.parse(localStorage.getItem(key)) || none; } catch (_) { return none; } };
  const keep = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) {} };
  const STARS = 'sd.team.stars', ASIDE = 'sd.team.aside', today = () => new Date().toDateString();
  let STARRED = new Set([].concat(kept(STARS, [])));  // a kept value of another shape is no star, and stops nothing
  const aside = () => Object.fromEntries(Object.entries(kept(ASIDE, {})).filter(([, on]) => on === today()));

  // ---------- The message a press takes ----------
  const outDoc = () => (SHEET ? SHEET.doc : VIEW === 'cheers' ? DOC && DOC.thanks : VIEWS.includes(VIEW) ? null : DOC);
  const feature = () => (SHEET ? SHEET.feature : VIEW === 'cheers' ? 'kudos' : VIEW);
  // Cheers goes through the named thanks, then the reviews with no name, one at a time.
  const turn = () => { const t = DOC && DOC.thanks, all = t ? t.entries.length + t.nameless.length : 0, at = all ? NTH % all : 0; return { all, at, nameless: t && t.nameless[at - t.entries.length] }; };
  // Open while STALE too: it is the way to the sentence that did not preview.
  const another = () => html`<button class="btn bare" type="button" data-next${busy ? html` disabled` : ''}>Show another</button>`;
  // A decision page that holds its text already is still pressed, for the comments on it.
  const open = e => e.state === 'open' || e.state === 'unknown' || (feature() === 'decisions' && e.state === 'published');
  function entries() {
    const all = (outDoc() || {}).entries || [];
    if (SHEET) return all.filter(e => e.id === SHEET.id);
    if (VIEW !== 'cheers' || !all.length) return all;
    return turn().nameless ? [] : [[...all.filter(open), ...all.filter(e => !open(e))][turn().at]];
  }
  // A tick belongs to the message as it was shown: another text, number of points, state or attempt (the mark's `at`) starts from its default.
  const tick = e => `${VIEW}|${item()}|${e.id}|${e.state}|${e.was && e.was.at}|${e.to}|${e.points}|${e.text}`;
  // A handoff goes to its ticket and one person at most, whom the operator picks.
  const one = e => VIEW === 'handoff' && e.id !== 'ticket';
  // One that may have gone already is never chosen by itself, in a view that shows one alone too.
  const ticked = e => open(e) && (TICKED.has(tick(e)) ? TICKED.get(tick(e)) : e.state === 'open' && !one(e));
  const person = e => e.id.split(':')[0];
  const who = e => (feature() === 'wall' ? 'The page Team wall' : feature() === 'quest' ? 'The page Team goals' : VIEW === 'decisions' ? `The page Decisions: ${e.id}` : e.id === 'channel' ? 'The team\'s channel' : e.id === 'ticket' ? `The ticket ${e.to.replace('github:', '')}` : `${person(e)}${e.tag ? `: ${e.value} (#${e.tag})${e.give ? `, ${e.points} points` : ''}` : ''}`);
  // The id a press goes to, as the settings hold it: a wrong one is seen before the press.
  const goes = e => (e.give ? `, to ${e.give.name} in ${e.give.service}` : e.id === 'ticket' || PAGES.includes(feature()) ? '' : `, to the Slack ${/^[CG]/.test(e.to) ? 'channel' : 'member'} ${e.to}`);
  const chosen = mode => entries().filter(e => ticked(e) && !(mode === 'draft' && e.id === 'ticket')).map(e => e.id);

  function drawOut() {
    const d = outDoc(), list = entries(), handoff = VIEW === 'handoff', pages = PAGES.includes(feature()), alone = !!SHEET || VIEW === 'cheers';
    const text = handoff && d && d.item ? (TYPED[d.item] ?? d.text) : '', off = html` disabled`, hold = busy || STALE;
    $('pick').hidden = !handoff || !(d ? d.state !== 'off' : FAILED);
    $('out').hidden = !list.length && !(handoff && d && d.item);
    $('out').className = alone ? 'one' : '';
    $('out-h').textContent = SHEET && SHEET.feature === 'digest' ? `A word to ${SHEET.id}` : pages ? 'Notion pages' : VIEW === 'cheers' && list.length
      ? `${person(list[0])} ${list[0].id.split(':')[1] === 'handoff' ? 'finished what you handed over' : 'reviewed your change'}` : 'Messages';
    put($('ticket'), handoff && d && d.ticket ? html`<p>Ticket: ${d.ticket.url ? html`<a class="ext" href="${d.ticket.url}" target="_blank" rel="noopener noreferrer">${d.ticket.name}</a>` : d.ticket.name}${d.ticket.why ? `: ${d.ticket.why}.` : ''}</p>` : html``);
    $('edit').hidden = !(handoff && d && d.item);
    if ($('text').value !== text) $('text').value = text;
    put($('msgs'), html`${list.map((e, n) => html`<li>${open(e)
      ? alone && e.state === 'open' ? html`<p>${who(e)}${goes(e)}</p>` : html`<label><input type="checkbox" data-n="${String(n)}"${ticked(e) ? html` checked` : ''}${busy ? off : ''}> ${who(e)}${goes(e)}</label>` : html`<p><b>${who(e)}</b></p>`}
      ${e.state === 'held' ? html`<p class="why">It may have been given already${e.why ? `: ${e.why}` : ''}. Look in the recognition service: this page does not give it again.</p>` : e.state === 'unknown' ? html`<p class="why">It may have gone already${e.why ? `: ${e.why}` : ''}. Look ${e.id === 'ticket' ? 'on the ticket' : pages ? 'in Notion' : 'in Slack'} before you tick it.</p>`
        : e.state === 'none' ? html`<p class="why">Not offered: ${e.why}.</p>` : SAID[e.state] ? html`<p class="why">${SAID[e.state]}${((e.was && e.was.url) || '').startsWith('https://') ? html`: <a class="ext" href="${e.was.url}" target="_blank" rel="noopener noreferrer">open the page</a>` : ''}.${VIEW === 'decisions' ? ' Tick it to read its comments again.' : ''}</p>` : ''}
      ${VIEW === 'cheers' && open(e) ? html`<label for="own">Your words, one line. You see them again before they go out. Empty the box to get the first text back.</label><textarea class="cap-in" id="own" data-own="${e.id}" rows="4" maxlength="500"${busy || DOC.refreshing ? off : ''}>${(STALE && SENTENCES[e.id]) || e.text}</textarea>` : e.text ? html`<pre tabindex="0">${e.text}</pre>` : ''}</li>`)}`);
    const some = list.some(open), button = (mode, label, quiet) => html`<button class="btn${quiet ? ' quiet' : ''}" type="button" data-mode="${mode}"${hold || !chosen(mode).length ? off : ''}>${label}</button>`;
    put($('acts'), html`${!some ? '' : pages ? button('publish', 'Publish to Notion')
      : VIEW === 'cheers' ? html`${button(d.gives ? 'send' : 'draft', `Thank ${person(list[0])}`)}<p class="why">${d.gives ? `Gives ${list[0].points} points${d.giving && d.giving.left !== null ? `. You have ${d.giving.left} left this month` : ''}.` : 'Saves a Slack draft. You send it there.'}</p>`
      : html`${button('draft', alone ? 'Save Slack draft' : 'Save Slack drafts', true)}${d.send ? button('send', 'Send now') : ''}`}${SHEET ? html`<button class="btn bare" type="button" data-close${busy ? off : ''}>Close</button>` : ''}${VIEW === 'cheers' && list.length && turn().all > 1 ? another() : ''}`);
    put($('out-tally'), html`${some && !alone ? `${chosen('send').length} of ${list.filter(open).length} ticked` : ''}`);
  }

  // ---------- This week ----------
  const COLUMNS = 12, ROWS = 6, ALL = COLUMNS * ROWS, UP = 'M0 100 100 0V100Z', DOWN = 'M0 0 100 100H0Z';
  const SUN = { '0,8': 'M100 100V10A90 90 0 0 0 10 100Z', '0,9': 'M0 100V10A90 90 0 0 1 90 100Z', '1,8': 'M100 0V90A90 90 0 0 1 10 0Z', '1,9': 'M0 0V90A90 90 0 0 0 90 0Z' };
  // The landscape, row by row from the top. Each cell: its base colour, then the shapes over it.
  function cell(r, c) {
    const sky = (r + c) % 2 ? 'sky' : 'sky-2';
    if (SUN[`${r},${c}`]) return [sky, [[SUN[`${r},${c}`], 'sun']]];
    if (r === ROWS - 1) return ['lake', [[c % 2 ? DOWN : UP, 'lake-2']]];
    const peak = (left, right, a, b, top) => { const half = c <= (left + right - 1) / 2 ? a : b;
      return c === left ? [sky, [[UP, top || half]]] : c === right ? [sky, [[DOWN, top || half]]] : c > left && c < right ? [half, []] : null; };
    const far = r >= 1 && peak(5 - r, r + 4, 'peak', 'peak-2', r === 1 ? 'snow' : ''), near = r >= 3 && peak(11 - r, r + 6, 'hill', 'hill-2');
    return far && near && near[1].length ? [far[0], [...far[1], ...near[1]]] : near || far || [sky, []];
  }
  // Sewn from the bottom row up, left to right: the sun comes last.
  const place = n => [ROWS - 1 - Math.floor(n / COLUMNS), n % COLUMNS], at = (r, c) => (ROWS - 1 - r) * COLUMNS + c;
  const cloth = ([base, shapes]) => html`<rect width="101" height="101" class="f-${base}"/>${shapes.map(([d, fill]) => html`<path d="${d}" class="f-${fill}"/>`)}`;
  const EDGE = html`<rect class="edge" x="7" y="7" width="86" height="86"/>`, STAR = html`<path class="star" d="M50 20 59 40 81 42 64 57 70 79 50 67 30 79 36 57 19 42 41 40Z"/>`;
  const GAP = html`<span class="patch gap"><svg viewBox="0 0 100 100" aria-hidden="true">${EDGE}</svg></span>`;
  const grid = draw => Array.from({ length: ALL }, (_, i) => draw(Math.floor(i / COLUMNS), i % COLUMNS));
  const small = count => html`<svg viewBox="0 0 1200 600" aria-hidden="true">${grid((r, c) => (at(r, c) < count ? html`<g transform="translate(${String(c * 100)} ${String(r * 100)})">${cloth(cell(r, c))}</g>` : ''))}</svg>`;
  const link = (url, text) => (url.startsWith('https://') ? html`<a class="ext" href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>` : url ? html`<a href="${url}">${text}</a>` : html`${text}`);

  // One goal: its band, one piece for each ticket, and its line. Past 40 tickets a piece stands for several, and no state goes missing.
  function goal(g) {
    const total = Object.values(g.totals).reduce((sum, n) => sum + n, 0), per = Math.max(1, Math.ceil(total / 40));
    const next = g.parts.find(p => p.state === 'open'), unknown = g.parts.filter(p => p.state === 'unknown').map(p => p.what);
    if (!total) return html`<p class="goal"><b>${g.name}</b>: ${g.reason || 'No part of it is in a team area.'}</p>`;
    return html`<div class="binding" role="img" aria-label="${g.name}, ${g.bar}">${['done', 'blocked', 'unknown', 'open'].map(state => Array.from({ length: Math.ceil(g.totals[state] / per) }, () => html`<span class="${state}"></span>`))}</div>
      <p class="goal"><b>${g.name}</b>: ${g.bar}.${next ? html` Next: ${link(next.url, next.what)}.` : ''}${unknown.length ? ` Not known: ${unknown.join(', ')}.` : ''}</p>`;
  }
  const quest = q => (!q ? '' : q.goals ? { band: html`${q.goals.map(goal)}`, said: '' } : { band: '', said: html`<p class="quiet-text">${q.reason}</p>` });

  const page = (name, words) => html`<button type="button" class="btn bare" data-sheet="${name}" data-of="${name}"${busy ? html` disabled` : ''}>Publish the team ${words} to Notion</button>`;
  const publish = () => html`${DOC.publish ? page('wall', 'wall') : ''}${DOC.quest && DOC.quest.publish ? page('quest', 'goals') : ''}`;
  function week() {
    if (!DOC) return html`<section aria-busy="true" aria-labelledby="page-h"><div class="view-head"><h2 id="page-h">Reading the week…</h2></div><div class="quilt">${grid(() => GAP)}</div></section>`;
    const q = quest(DOC.quest) || { band: '', said: '' }, patches = DOC.patches, last = patches ? Math.max(0, Math.ceil(patches.length / ALL) - 1) : 0;
    if (!patches) return html`<section aria-labelledby="page-h"><div class="view-head"><h2 id="page-h">${DOC.quest ? 'Our quest' : 'No quilt here yet'}</h2></div>${q.band}<div class="under">${DOC.quest ? html`${q.said}${DOC.quest.goals && unread() ? html`<p class="quiet-text">${unread()}</p>` : ''}` : html`<p class="quiet-text">To sew this week's changes into a quilt, add wins to team.features in the plugin's Settings.${DOC.state === 'unset' ? ` ${DOC.reason}` : ''}</p>`}${publish()}</div></section>`;
    const now = PICTURE < 0 || PICTURE > last ? last : PICTURE, from = now * ALL, here = patches.slice(from, from + ALL), full = here.length === ALL;
    const gone = aside(), x = here[PICKED], stop = x ? PICKED : here.length - 1;
    const patch = (r, c) => { const n = at(r, c), p = here[n]; if (!p) return GAP;
      const star = STARRED.has(p.url);
      return html`<button type="button" class="patch on" data-patch="${String(n)}" tabindex="${n === stop ? '0' : '-1'}" aria-pressed="${String(n === PICKED)}" aria-label="${p.title}, by ${you(p.who)}${star ? ', starred' : ''}"><svg viewBox="0 0 100 100" aria-hidden="true">${cloth(cell(r, c))}${EDGE}${star ? STAR : ''}</svg></button>`; };
    return html`<section aria-labelledby="page-h"><div class="view-head"><h2 id="page-h">${full ? 'The picture is whole' : here.length ? 'What we made, sewn together' : unread() ? 'Not read whole' : 'A new picture starts'}</h2>${here.length ? html`<button type="button" class="btn quiet" data-play>Play the week</button>` : ''}</div>
      <div class="quilt${PLAYING ? ' playing' : ''}" role="group" aria-label="One patch for each change that landed this week. Arrow keys move between patches.">${grid(patch)}</div>${q.band}
      <div class="told">${x ? html`<p><b>${x.title}</b><br><span class="quiet-text">Landed ${x.day}, by ${you(x.who)}. ${link(x.url, 'Open the change')}</span></p>${x.who === 'me' ? html`<p class="quiet-text">Yours. Nice one.</p>` : html`<button type="button" class="btn quiet" data-star>${STARRED.has(x.url) ? 'Take the star off' : 'Add a star'}</button><p class="quiet-text">A star stays in this browser.</p>`}`
        : html`<p class="quiet-text">${full && !unread() ? 'Every patch is in. The next change starts a new picture.' : here.length ? 'Each patch is one change that landed. Pick one to see it.' : unread() || 'The first change that lands sews the first patch.'}</p>`}</div>
      ${last ? html`<ul class="whole" aria-label="This week's other pictures">${Array.from({ length: last + 1 }, (_, n) => (n === now ? '' : html`<li><button type="button" data-picture="${String(n)}" aria-label="Open picture ${String(n + 1)}">${small(patches.length - n * ALL)}</button></li>`))}</ul>` : ''}
      <div class="under">${q.said}${DOC.alone && DOC.state !== 'partial' ? html`<p class="quiet-text">Only your own changes are here. Set a team area in the plugin's Settings to add the team's.</p>` : ''}${MEETS && MEETS.some(id => !gone[id]) ? html`<p><a href="#view=word">Your work meets a teammate's this week</a></p>` : ''}${publish()}</div></section>`;
  }

  // ---------- Worth a word ----------
  const DRAWN = { both: ['peak', 'hill', 'M4 80 38 24 72 80Z', 'M34 80 64 40 96 80Z'], look: ['lake', 'snow', 'M8 50Q50 8 92 50Q50 92 8 50Z', 'M50 34a16 16 0 1 0 .1 0Z'], know: ['lake', 'snow', 'M14 14H86V86H14Z', 'M30 32H70V38H30ZM30 47H70V53H30ZM30 62H56V68H30Z'] };
  // A login stays as it is written.
  const first = who => (who === 'a teammate' ? 'A teammate' : who);
  const MEET = { review: ['look', c => `${first(c.who)} could use your eyes`, 'This change waits for your review: '], answer: ['know', c => `${first(c.who)} asks for you`, 'You are named there, so a short answer helps: '],
    changes: ['know', () => 'A reviewer waits for your answer', 'The review of your change asks for something: '], ticket: ['both', c => `You and ${c.who} both work on ${c.about}`, 'Five minutes now saves a merge later. Their open change: '],
    waits: ['look', c => `${first(c.who)} has your change to review`, 'A short word may be all it takes: '],
    reviewer: ['look', () => 'Your change waits on a reviewer', 'It needs a review before it can land: '], repository: ['both', c => `You and ${c.who} both change ${c.about}`, 'A look now saves a merge later. Their open change: '] };
  // At most three. What was put aside in this look stays as a line with its Undo; the next look shows the next card in its place.
  const cards = () => { const gone = aside(); return DOC.cards.filter(c => MEET[c.kind] && (LATER.has(c.id) || !gone[c.id])).slice(0, 3); };
  function word() {
    if (!DOC) return html`<section class="narrow" aria-busy="true"><div class="view-head"><h2>Reading where your work meets…</h2></div></section>`;
    const list = cards(), put = DOC.cards.length > 0 && !list.length;
    return html`<section class="narrow" aria-labelledby="page-h"><div class="view-head"><h2 id="page-h">${list.length ? 'A short word now helps here' : DOC.state === 'partial' ? 'Not read whole' : DOC.state === 'unset' ? (DOC.alone ? 'Just you for now' : 'Not set up yet') : put ? 'Enough for today' : 'Clear road'}</h2></div>${list.length ? html`<ul class="heads">${list.map(c => { const [art, title, text] = MEET[c.kind], [a, b, d, e] = DRAWN[art];
      return html`<li>${LATER.has(c.id) ? html`<p class="aside"><span>${title(c)}: put aside until tomorrow, in this browser.</span><button type="button" class="btn bare" data-undo="${c.id}">Undo</button></p>`
        : html`<div class="meet"><svg viewBox="0 0 100 100" aria-hidden="true"><path d="${d}" class="f-${a}"/><path d="${e}" class="f-${b}"/></svg><div><h3>${title(c)}</h3><p class="quiet-text">${text}${c.draft ? link(c.url, c.title) : c.title}</p><div class="acts-line">${c.draft ? html`<button type="button" class="btn quiet" data-sheet="digest" data-of="${c.who}"${busy ? html` disabled` : ''}>Message ${c.who}</button>` : html`<a class="btn quiet" href="${c.url}" target="_blank" rel="noopener noreferrer">Open the change</a>`}<button type="button" class="btn bare" data-later="${c.id}">Not today</button></div></div></div>`}</li>`; })}</ul>`
      : html`<p class="calm">${DOC.alone && DOC.state === 'unset' ? 'No teammate is on this page yet. Set a team area in the plugin\'s Settings to see where your work meets theirs.' : DOC.state === 'partial' ? `A card may be missing here. ${DOC.reason}` : DOC.reason || (put ? 'What was here is put aside until tomorrow.' : 'Nobody is in anyone\'s way right now.')}</p>`}</section>`;
  }

  // ---------- Cheers ----------
  const STICKER = { 'first-pass green': ['Green on the first try', 'peak', 'M30 52 44 66 71 36'], 'net lines deleted': ['Made the code smaller', 'hill', 'M28 38H72M34 51H66M42 64H58'],
    'a fix with its failing test': ['Caught the bug in a test', 'lake', 'M44 30a15 15 0 1 0 .1 0M55 56 71 71'], 'a review answered within the hour': ['Answered within the hour', 'peak-2', 'M28 34H72V62H50L38 72V62H28Z'] };
  function thanks() {
    if (!DOC) return html`<section class="narrow" aria-busy="true"><div class="view-head"><h2>Reading what to cheer…</h2></div></section>`;
    const t = DOC.thanks, { all, nameless } = turn();
    return t && (t.reason || nameless || !all) ? html`<section class="narrow under">${t.reason ? html`<p class="quiet-text">${t.reason}</p>` : ''}${nameless ? html`<p>${link(nameless.url, nameless.what)}</p>${all > 1 ? another() : ''}` : !all && !t.reason ? html`<p class="quiet-text">${unread() || 'Every thanks is said.'}</p>` : ''}</section>` : html``;
  }
  function stickers() {
    const s = DOC && DOC.stickers, by = DOC && DOC.thanks && DOC.thanks.giving ? DOC.thanks.giving.by : [];
    const gave = by.length ? html`<p class="quiet-text">You gave this month: ${by.map(b => `${b.points} points for ${b.value}`).join(', ')}.</p>` : '';
    if (!s) return html`${gave}`;
    // What was not read, or not whole, is not "no sticker".
    const names = list => { const all = list.map(you); return all.length > 1 ? `${all.slice(0, -1).join(', ')} and ${all.at(-1)}` : all[0]; };
    return html`${gave}<section class="narrow" aria-labelledby="stickers-h"><h2 id="stickers-h">Last week's stickers</h2>${s.kinds.length ? html`<ul class="stickers">${s.kinds.filter(k => STICKER[k.kind]).map(k => { const [label, fill, d] = STICKER[k.kind], on = SHOWN === k.kind;
      return html`<li><button type="button" class="sticker" data-sticker="${k.kind}" aria-expanded="${String(on)}"><svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="47" class="f-thread"/><circle cx="50" cy="50" r="41" class="f-${fill}"/><path d="${d}"/></svg>${label}<span class="names">${on ? `Thanks to ${names(k.who)}` : ''}</span></button></li>`; })}</ul>`
      : html`<p class="calm">${s.state === 'down' ? `The stickers were not read. ${s.reason}` : s.reason || unread() || 'No sticker last week. The next changes bring the next ones.'}</p>`}${s.kinds.length && s.state === 'partial' ? html`<p class="quiet-text">${s.reason}</p>` : ''}</section>`;
  }

  // ---------- The page ----------
  const fault = title => html`<section class="fault"><div><h2>${title}</h2><p class="quiet-text">${DOC.reason}${VIEW === 'week' ? ' It is not an empty week.' : ''}</p><button type="button" class="btn quiet" data-again>Read again</button>${VIEW === 'week' ? publish() : ''}</div></section>`;
  // A redraw replaces what the focus is on, a refresh in the background too: it goes to the button with the same data.
  function held() {
    const el = document.activeElement;
    if (!el || !el.closest || !el.closest('#page, #stickers, #acts')) return () => {};
    const same = Object.entries(el.dataset).map(([key, value]) => `[data-${key}="${CSS.escape(value)}"]`).join('');
    return () => { const to = same && $('main').querySelector(same); if (to && to !== document.activeElement) to.focus({ preventScroll: true }); };
  }
  function draw() {
    const back = held(), d = DOC, view = VIEWS.includes(VIEW), shown = view && !FAILED && !(d && d.state === 'off');
    $('sub').textContent = [SUB[VIEW] || '', VIEW === 'recap' && !d && !FAILED ? 'The first read after a restart can take up to a minute.' : '', d && d.refreshing ? `As of ${d.read.slice(0, 16).replace('T', ' ')} UTC, refreshing.` : ''].filter(Boolean).join(' ');
    document.querySelectorAll('#tabs a, .more a').forEach(a => (a.getAttribute('href') === `#view=${VIEW}` ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    put($('page'), !shown ? html`` : d && d.state === 'down' ? fault({ week: 'The week was not read', word: 'Not read', cheers: 'The cheers were not read' }[VIEW]) : { week, word, cheers: thanks }[VIEW]());
    if (PLAYING) $('page').querySelectorAll('.patch.on').forEach(b => { b.style.animationDelay = `${b.dataset.patch * 45}ms`; });
    PLAYING = false;
    put($('stickers'), shown && VIEW === 'cheers' && d && d.state !== 'down' ? stickers() : html``);
    const rows = d && !view ? d.rows : [];
    $('mine').hidden = !d || !MINE[VIEW] || d.state === 'off' || d.state === 'down';
    $('mine-h').textContent = MINE[VIEW] || '';
    put($('mine-tally'), html`${d && !view ? `${rows.length}${d.period ? `, ${d.period}` : ''}` : ''}`);
    put($('cols'), html`${(COLS[VIEW] || ['Title', 'Why', 'Since']).map(c => html`<th scope="col">${c}</th>`)}`);
    put($('rows'), rows.length ? html`${rows.map(r => html`<tr data-id="${r.url || r.what}"><td class="what">${r.url ? html`<a href="${r.url}"${r.url.startsWith('https://') ? html` target="_blank" rel="noopener noreferrer"` : ''}>${r.what}</a>` : r.what}</td><td class="why">${r.why}</td><td class="when">${r.since}</td></tr>`)}`
      : html`<tr class="empty"><td colspan="3">${(d && !view && unread()) || NONE[VIEW] || ''}</td></tr>`);
    drawOut(); back();
  }
  function show(selector) { draw(); const el = $('page').querySelector(selector); if (el) el.focus(); }

  // One message of a feature, from its own document: `job` waits for a new answer of the forge, as the press does.
  async function sheet(name, id) {
    busy = true; draw(); $('said').textContent = 'Reading the message…';
    const view = VIEW;
    let doc = null, why = '';
    try { doc = await window.shell.getJSON(`/api/team/${name}?job=1`); } catch (err) { why = err.message; }
    busy = false;
    if (view !== VIEW) return draw();
    const there = doc && doc.entries.some(e => e.id === id && e.text);
    SHEET = there ? { feature: name, id, doc } : null;
    $('said').textContent = there ? '' : why || (doc && doc.reason) || 'Nothing waits there any more.';
    draw(); if (there) $('out-h').focus();
  }

  // One reader for a run at a time; a read that fails is said, and asked again.
  async function follow(note = '') {
    busy = true; draw();
    for (;;) {
      let run;
      try { run = await window.shell.getJSON('/api/team/run'); }
      catch (err) { $('said').textContent = `The run was not read: ${err.message}. It goes on; reload the page to see its end.`; break; }
      if (run.state !== 'running') { $('said').textContent = note + (run.lines.join('\n') || 'No run is known here.'); break; }
      $('said').textContent = [PAGES.includes(feature()) ? 'Writing the pages. One takes some minutes…' : 'Working through the messages…', ...run.lines].join('\n');
      await new Promise(done => setTimeout(done, 3000));
    }
    busy = false; SHEET = null;
    await reader.load(true);
  }

  // The operator's own sentences go into the document first: a press takes the texts of the last preview alone.
  // The box then shows the document's text, which is what goes; it keeps an edit as typed only while STALE.
  // A document that was not read whole replaces nothing: the box and its reason stay. `done` is said on success.
  async function preview(done = '') {
    busy = STALE = true; draw();
    try {
      const doc = await window.shell.post('/api/team/preview', { texts: SENTENCES });
      if (VIEW === 'cheers' && !whole(doc)) $('said').textContent = doc.reason;
      else if (VIEW === 'cheers' && DOC) { DOC.thanks = { ...DOC.thanks, ...doc }; STALE = false; if (done) $('said').textContent = done; }
    }
    catch (err) { $('said').textContent = err.message; }
    busy = false; draw();
  }

  async function press(mode) {
    const ids = chosen(mode), d = outDoc();
    if (busy || STALE || !ids.length) return;
    const body = { feature: feature(), mode, key: d.key, ids };
    if (VIEW === 'handoff') Object.assign(body, { item: d.item, text: $('text').value });
    if (VIEW === 'cheers') body.texts = { ...SENTENCES };
    busy = true; draw(); $('said').textContent = 'Starting…';
    try { await window.shell.post('/api/team/press', body); }
    catch (err) {
      // No status is no answer: the run may go on, so its own record is read before another press.
      if (!err.status) return follow('The press got no answer. This is the newest run, which may be an earlier one:\n');
      const said = err.message, was = SHEET;
      busy = false; SHEET = null; $('said').textContent = said; draw();
      if (!err.stale) return undefined;
      if (was) { await sheet(was.feature, was.id); if (SHEET) $('said').textContent = said; return undefined; }  // else the sheet said why it is gone
      return reader.load(true);
    }
    return follow();
  }

  // The line under the quilt that leads to Worth a word: asked for once a visit, after the quilt stands, and left out when it was not read.
  async function meets() {
    MEETS = [];
    try { MEETS = (await window.shell.getJSON('/api/team/word')).cards.map(c => c.id); } catch (_) { return; }
    if (MEETS.length && VIEW === 'week') draw();
  }

  function pressed(e) {
    const b = e.target.closest('button'); if (!b) return;
    const d = b.dataset;
    if ('patch' in d) { PICKED = +d.patch === PICKED ? -1 : +d.patch; show(`[data-patch="${d.patch}"]`); }
    else if ('play' in d) { PLAYING = true; draw(); }
    else if ('picture' in d) { PICTURE = +d.picture; PICKED = -1; show('.patch[tabindex="0"]'); }
    else if ('star' in d) star();
    else if (d.later) { LATER.add(d.later); keep(ASIDE, { ...aside(), [d.later]: today() }); show(`[data-undo="${CSS.escape(d.later)}"]`); }
    else if (d.undo) { LATER.delete(d.undo); const gone = aside(); delete gone[d.undo]; keep(ASIDE, gone); show(`[data-later="${CSS.escape(d.undo)}"]`); }
    else if (d.sheet) sheet(d.sheet, d.of);
    else if (d.sticker) { SHOWN = SHOWN === d.sticker ? '' : d.sticker; draw(); }
    else if ('next' in d) { NTH += 1; draw(); }
    else if ('again' in d) reader.load();
  }
  function star() {
    const last = Math.max(0, Math.ceil(DOC.patches.length / ALL) - 1), now = PICTURE < 0 || PICTURE > last ? last : PICTURE, { url } = DOC.patches[now * ALL + PICKED];
    if (!STARRED.delete(url)) STARRED.add(url);
    // Last week's stars go: no picture shows them any more.
    STARRED = new Set(DOC.patches.map(p => p.url).filter(each => STARRED.has(each)));
    keep(STARS, [...STARRED]); draw();
  }

  document.addEventListener('DOMContentLoaded', () => {
    reader = window.shell.read({ source: () => `/api/team/${VIEW}${VIEW === 'handoff' && item() ? `?item=${encodeURIComponent(item())}` : ''}`, what: 'the team views',
      adopt: doc => { DOC = doc; FAILED = false;
        const mine = VIEW === 'cheers' && doc.thanks;
        if (mine && whole(mine)) for (const id of Object.keys(SENTENCES)) if (!mine.entries.some(e => e.id === id && open(e))) delete SENTENCES[id];
        STALE = !!mine && Object.keys(SENTENCES).length > 0;
        if (STALE && whole(mine) && !busy) preview();
        document.body.dataset.observed = doc.read;
        if (doc.running && !busy) follow();
        if (VIEW === 'week' && doc.word && MEETS === null && !doc.refreshing) meets();
        const again = !!doc.refreshing;
        return doc.state === 'off' ? { state: { kind: 'empty', title: 'Off', text: doc.reason } } : VIEWS.includes(VIEW) && doc.state !== 'partial' ? { again, state: null } : { again }; },
      clear: () => { DOC = null; FAILED = true; }, draw, current: () => null, first: () => null, select() {}, unselect() {} });
    $('item').value = item();
    window.PAGE_AGAIN = { title: 'Read the page again', run: () => reader.load() };
    $('page').addEventListener('click', pressed); $('stickers').addEventListener('click', pressed);
    $('page').addEventListener('keydown', e => {
      const b = e.target.closest('button.patch'), step = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] }[e.key];
      if (!b || !step) return;
      e.preventDefault();
      const [r, c] = place(+b.dataset.patch), [y, x] = [r + step[0], c + step[1]], to = y >= 0 && y < ROWS && x >= 0 && x < COLUMNS && $('page').querySelector(`[data-patch="${at(y, x)}"]`);
      if (to) { $('page').querySelectorAll('.patch[tabindex="0"]').forEach(p => { p.tabIndex = -1; }); to.tabIndex = 0; to.focus(); }
    });
    $('msgs').addEventListener('input', e => { const id = e.target.dataset.own; if (id !== undefined) SENTENCES[id] = e.target.value; });
    $('msgs').addEventListener('change', e => { if (e.target.dataset.own !== undefined) return preview('This is what goes out.');
      const n = e.target.dataset.n, list = entries(); if (n === undefined) return;
      if (e.target.checked && one(list[n])) list.filter(one).forEach(x => TICKED.set(tick(x), false));
      TICKED.set(tick(list[n]), e.target.checked); draw(); });
    $('text').addEventListener('input', e => { if (DOC && DOC.item) TYPED[DOC.item] = e.target.value; });
    $('acts').addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.mode) press(b.dataset.mode);
      else if ('next' in b.dataset) { NTH += 1; draw(); }
      else if ('close' in b.dataset) { const was = SHEET; SHEET = null; show(`[data-of="${was.id}"]`); } });
    $('pick').addEventListener('submit', e => { e.preventDefault(); location.assign(`/team?item=${encodeURIComponent($('item').value.trim())}#view=handoff`); });
  });
  document.addEventListener('shell:view', e => { VIEW = e.detail.id; DOC = SHEET = null; FAILED = PLAYING = false; PICKED = PICTURE = -1; NTH = 0; LATER.clear(); SHOWN = ''; $('said').textContent = ''; draw(); reader.load(); });
})();
