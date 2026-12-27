// Flags (sd:15926): one table, five views, each /api/ld/<view>'s document drawn the same way. "On" is the targeting switch,
// so the page says "targeting", never "feature": a flag that is on may still serve one value to everybody.
// Turn on and Turn off open one dialog, from /api/ld/flip/preview: where the server gives a key, Confirm sends that one
// change, and production asks for the flag's key, typed; anywhere else it is a text to copy and a link. Nothing is sent
// twice: a press with no answer says "not known" and never presses again. Every value is escaped through markup.js's html`…`.
window.PAGE_VIEWS = [{ id: 'flags', label: 'Flags' }, { id: 'changes', label: 'Changes' }, { id: 'health', label: 'Health' }, { id: 'incident', label: 'Incident' }, { id: 'trains', label: 'Trains' }];
window.PAGE_FILTER = { '': 'flags' };
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const VIEWS = {
    flags: { title: 'Flags', sub: 'Targeting per environment, as last read. On means targeting is on.', none: 'No flag.' },
    changes: { title: 'Changes', sub: 'Who changed which flag, for the last 30 days.', none: 'No change.' },
    health: { title: 'To look at', sub: 'Flags to remove, flags nothing asks for, and flags that differ between environments.', none: 'Nothing to look at.' },
    incident: { title: 'Changes before the incident', sub: 'Which flag changed just before. A change of on or off is marked.', none: 'No change in this window.' },
    trains: { title: 'Trains', sub: 'Each train that lands dark, and the flag that is its switch.', none: 'No train is named.' },
  };
  let DOC = null, VIEW = 'flags', Q = '', busy = false, reader = null;
  const F = { env: '' };
  const query = new URLSearchParams(location.search);
  let at = query.get('at') || '', minutes = query.get('minutes') || '120';
  const STAMP = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' });
  const when = iso => { const d = new Date(iso || ''); return Number.isNaN(d.getTime()) ? 'not known' : STAMP.format(d); };
  const envs = () => (DOC && DOC.environments) || [];
  const source = () => VIEW === 'incident' ? `/api/ld/window?minutes=${encodeURIComponent(minutes)}${at ? `&at=${encodeURIComponent(at)}` : ''}` : `/api/ld/${VIEW}`;

  const link = (url, text) => url && url.startsWith('https://') ? html`<a class="ext" href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>` : '';
  const name = r => html`<span class="title">${r.name}</span>${r.name === r.flag ? '' : html` <span class="key">${r.flag}</span>`}${r.ticket ? html` <span class="why">${r.ticket}</span>` : ''}${r.item && VIEW !== 'trains' ? html` <a href="/items/${String(r.item)}">sd:${String(r.item)}</a>` : ''}`;
  const flipTo = (r, env, on) => html`<button class="btn quiet sm" type="button" data-flip="${r.flag}" data-project="${r.project}" data-env="${env}" data-to="${on ? 'off' : 'on'}" aria-label="Turn ${on ? 'off' : 'on'} ${r.flag} in ${env}"${busy ? html` disabled` : ''}>Turn ${on ? 'off' : 'on'}</button>`;
  const cell = (r, env) => { const e = (r.env || {})[env];
    return e ? html`<td class="env"><span class="${e.on ? 'is-on' : 'is-off'}">${e.on ? 'On' : 'Off'}</span>${e.status ? html` <span class="why">${e.status}</span>` : ''} ${flipTo(r, env, e.on)}</td>` : html`<td class="env why">not read</td>`; };
  const perEnv = r => envs().map(env => cell(r, env));
  const change = r => html`<td class="what">${r.turned ? html`<b class="turned">Turned ${r.turned}</b> ` : ''}${name(r)}<br><span class="why">${r.what}${r.comment ? ` · ${r.comment}` : ''}</span></td><td class="env">${r.environment === '*' ? 'every environment' : r.environment}${r.production ? html` <span class="why">production</span>` : ''}</td><td class="who">${r.who}${r.here ? html` <span class="why">from this page</span>` : ''}</td>`;
  const HEAD = { flags: () => ['Flag', ...envs(), 'Changed', 'Links'], changes: () => ['When', 'Change', 'Environment', 'Who', 'Links'],
    health: () => ['Finding', 'Flag', 'Why', 'Since', 'Links'], incident: () => ['Before', 'Change', 'Environment', 'Who', 'Do'], trains: () => ['Train', 'Flag', ...envs(), 'Changed'] };
  const first = r => Object.values(r.env || {}).map(e => e && e.url).find(Boolean) || '';
  const ROW = {
    flags: r => html`<td class="what">${name(r)}${r.temporary ? html` <span class="why">temporary</span>` : ''}</td>${perEnv(r)}<td class="when">${when(r.changed)}</td><td class="links">${link(first(r), 'Open')}</td>`,
    changes: r => html`<td class="when">${when(r.at)}</td>${change(r)}<td class="links">${link(r.url, 'Open')}</td>`,
    health: r => html`<td>${r.label}</td><td class="what">${name(r)}</td><td class="why">${r.reason}</td><td class="when">${r.since ? when(r.since) : ''}</td><td class="links">${link(r.url, 'Open')}</td>`,
    incident: r => html`<td class="when">${String(r.before)} min</td>${change(r)}<td class="links">${r.environment !== '*' && r.on !== false ? flipTo(r, r.environment, true) : ''} ${link(r.url, 'Open')}</td>`,
    trains: r => html`<td><a href="/items/${String(r.item)}">sd:${String(r.item)}</a> <span class="why">${r.repo}</span></td><td class="what">${name(r)}${r.read ? '' : html` <span class="why">This flag was not read.</span>`}</td>${perEnv(r)}<td class="when">${r.read ? when(r.changed) : ''}</td>`,
  };
  const shown = () => ((DOC && DOC.rows) || []).filter(r => (!F.env || !r.environment || r.environment === F.env || r.environment === '*')
    && (!Q || [r.name, r.flag, r.what, r.who, r.environment, r.ticket, r.repo].some(v => v && v.toLowerCase().includes(Q))));

  function draw() {
    const v = VIEWS[VIEW], rows = shown(), head = HEAD[VIEW](), whole = DOC && DOC.state === 'read', some = whole || (DOC && DOC.state === 'partial');
    $('sub').textContent = v.sub; $('list-h').textContent = v.title;
    $('window').hidden = VIEW !== 'incident';
    const picks = (VIEW === 'changes' || VIEW === 'incident') && envs().length;
    $('filters').hidden = !picks;
    put($('filters'), picks ? window.shell.list.pick('env', 'Environment', envs().map(e => [e, e]), F.env) : html``);
    put($('cols'), html`<tr>${head.map(h => html`<th scope="col">${h}</th>`)}</tr>`);
    // An empty list of a read that was not whole says so: it is never "no change".
    put($('rows'), rows.length ? html`${rows.map(r => html`<tr${r.turned && VIEW === 'incident' ? html` class="cause"` : ''}>${ROW[VIEW](r)}</tr>`)}`
      : html`<tr class="empty"><td colspan="${String(head.length)}">${whole ? v.none : some ? 'Nothing in what was read, and not all was read.' : 'Not read.'}</td></tr>`);
    put($('tally'), html`${some ? `${rows.length}${VIEW === 'incident' ? `, ${DOC.minutes} minutes to ${when(DOC.at)}${DOC.live ? '' : ', stored'}` : DOC.at ? `, read ${when(DOC.at)}` : ''}` : ''}`);
    put($('unknown'), html`${((DOC && DOC.unknown) || []).map(u => html`<p class="notice"><b>A flip with no known outcome.</b> ${u.said} ${when(u.at)}</p>`)}`);
  }

  async function press(b) {
    const { flip: flag, project, env, to } = b.dataset;
    if (busy) return;
    busy = true; $('said').textContent = 'Reading the flag…'; draw();
    const done = said => { busy = false; $('said').textContent = said; draw(); };
    let p;
    try { p = await window.shell.getJSON(`/api/ld/flip/preview?project=${encodeURIComponent(project)}&flag=${encodeURIComponent(flag)}&env=${encodeURIComponent(env)}&to=${to}`); }
    catch (err) { return done(`The flag was not read: ${err.message}. Nothing was sent.`); }
    if (p.state !== 'read') return done(`${p.reason} Nothing was sent.`);
    $('said').textContent = '';
    const facts = `${p.name} (${p.flag}), in ${p.env}${p.production ? ', production' : ''}: from ${p.from} to ${p.to}. Last changed ${when(p.changed)}${p.who ? ` by ${p.who}` : ''}. Read ${when(p.read)}.`;
    if (!p.can) {
      const copy = await window.shell.ask({ title: `Turn ${p.to} ${p.flag}: not from here`, danger: false, ok: 'Copy the text', keep: 'Close', cli: p.chat,
        body: html`${facts} ${p.why} Change it in the service: ${link(p.url, 'open the flag')}.` });
      if (!copy.yes) return done('');
      try { await navigator.clipboard.writeText(p.chat); return done('Copied. Nothing was sent.'); }
      catch (err) { return done(`Not copied: ${err.message}. The text: ${p.chat}`); }
    }
    const answer = await window.shell.ask({ title: `Turn ${p.to} ${p.flag} in ${p.env}?`, body: facts, ok: `Turn ${p.to}`, keep: 'Cancel', danger: true,
      fields: p.production ? [{ name: 'typed', label: `Production: type ${p.flag}`, required: true, check: v => !v || v === p.flag ? '' : 'That is not the flag\'s key.' }] : [] });
    if (!answer.yes) return done('Nothing was sent.');
    $('said').textContent = 'Sending…';
    let said;
    try { said = (await window.shell.post('/api/ld/flip', { project, flag, env, to, key: p.key, nonce: p.nonce, ...(p.production ? { typed: answer.values.typed } : {}) })).said; }
    catch (err) { said = err.status ? err.message : 'The press got no answer: whether the flag changed is not known. Read it again before you press.'; }
    done(said);
    return reader.load(true);
  }

  // The field takes this machine's time; the address keeps the moment with its zone.
  const local = iso => { const d = new Date(iso || Date.now()); return Number.isNaN(d.getTime()) ? '' : new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19); };
  document.addEventListener('shell:filter', e => { Q = (e.detail.q || '').toLowerCase(); if (DOC) draw(); });
  document.addEventListener('DOMContentLoaded', () => {
    reader = window.shell.read({ source, what: 'the flags', adopt: doc => { DOC = doc; document.body.dataset.observed = doc.read; return {}; },
      clear: () => { DOC = null; }, draw, current: () => null, first: () => null, select() {}, unselect() {} });
    window.PAGE_AGAIN = { title: 'Read the rows again', run: () => reader.load() };
    $('at').value = local(at); $('minutes').value = minutes;
    $('filters').addEventListener('change', e => window.shell.list.pickChange(e, F, draw));
    $('rows').addEventListener('click', e => { const b = e.target.closest('button[data-flip]'); if (b) press(b); });
    $('window').addEventListener('submit', e => { e.preventDefault();
      at = new Date($('at').value).toISOString(); minutes = $('minutes').value;
      const p = new URLSearchParams(location.search); p.set('at', at); p.set('minutes', minutes); window.shell.url(p); reader.load(); });
  });
  document.addEventListener('shell:view', e => { VIEW = e.detail.id; DOC = null; $('said').textContent = ''; draw(); reader.load(); });
})();
