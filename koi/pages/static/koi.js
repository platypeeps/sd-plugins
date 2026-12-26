// The Koi page (pack sd:8054; a plugin of its own, sd:15772): the fish, the pond's care and water tests, and its water changes from Home Assistant.
// Data: GET /api/koi/pond (koi_pond.document). A fish is a koi asset and the pond a pond asset (the property map's table):
// Add fish and a fish's form post /api/home/asset (a measurement appends to its log); a water test posts
// /api/koi/test. Care tasks
// post /api/home/care on the pond. When Home Assistant holds a change the pond's log lacks, the page posts
// /api/koi/water once, which logs it, and reads again; it also posts when the pond's last synced window is
// stale (water.sync_due). A total whose window a gap reaches reads "incomplete since <date>" (water.incomplete_since).
// A saved fish's form shows its Drive folder (pack sd:8147) through home-attach.js, the Map's: a koi asset's folder.
// The pond's band (visuals design, slice 5) draws that same read: one plain basin, a still mark per fish that picks its
// row in the Fish table, and the water by the age of the last test against the weekly one. It adds no read and no timer.
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const S = { doc: null, sel: null, synced: false }; // doc: the last read, null after one that failed
  const num = v => v === '' || v == null ? null : Number(v);
  const last = f => (f.fields.log || []).slice(-1)[0] || {};
  const pct = n => `${Math.round(n * 10) / 10} %`;
  const gap = d => d ? html` <small class="st warning">incomplete since ${d}</small>` : '';

  // The water is plain while the last test is 14 days old or newer, half hatched after, and fully hatched past 35 days
  // or with no test: twice and five times the weekly test, the foundation's rule for a stale and an unknown reading.
  const BASIN = 'M36 96C30 44 96 14 176 22C232 28 262 10 330 22C396 34 424 84 404 136C388 180 320 196 250 186C196 178 168 198 110 188C60 180 40 142 36 96Z';
  const SLOTS = 12, STALE = 14, UNKNOWN = 35, DAY = 864e5;
  const r1 = n => Math.round(n * 10) / 10;
  // The machine's own day, as the server records a test and a due date: UTC's day is tomorrow's in the evening west of it.
  const today = () => { const n = new Date(); return new Date(n - n.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
  const when = day => html`<time datetime="${day}">${day}</time>`;
  const said = f => `${f.name}${f.fields.variety ? `, ${f.fields.variety}` : ''}, ${last(f).size_in ? `${last(f).size_in} in` : 'no size recorded'}`;
  const glyph = (look, g) => html`<span class="g-${look}" aria-hidden="true">${g}</span>`;

  // A fish's place comes from its id, so it stays put: slot id * 7 mod 12, or the next free one when an older fish holds it.
  function places(fish) {
    const taken = new Set(), held = new Map();
    [...fish].sort((a, b) => a.id - b.id).forEach(f => {
      for (let n = 0; n < SLOTS; n++) { const s = (f.id * 7 + n) % SLOTS; if (!taken.has(s)) { taken.add(s); held.set(f.id, s); break; } }
    });
    return held;
  }

  // One fish: 2.4 units an inch of its last measured size (6 to 30 in), an outline at 15 in with no size. The target
  // is 40 units high and wide at least, upright under the turned fish, so a narrow page still gives a pointer 28 px.
  function mark(f, slot) {
    const size = Number(last(f).size_in) || 0, len = r1(2.4 * Math.max(6, Math.min(30, size || 15))), wide = Math.max(len, 40);
    const b = len / 2.72, at = n => r1(n * b + 0.36 * b), w = r1(0.415 * b), t = r1(0.46 * b);
    const turn = (f.id * 37) % 17 - 8 + (f.id % 2 ? 180 : 0), text = said(f);
    return html`<a href="#koi-fish-h" data-fish="${f.id}"${S.sel === f.id ? html` class="picked" aria-current="true"` : ''} aria-label="${text}"><title>${text}</title>
      <g transform="translate(${112 + 72 * (slot % 4)} ${64 + 41 * Math.floor(slot / 4)})"><rect class="hit" x="${r1(-wide / 2)}" y="-20" width="${wide}" height="40" rx="20"/>
      <path class="fish${size ? '' : ' nosize'}" transform="rotate(${turn})" d="M${at(-1)} 0C${at(-1)} ${-w} ${at(0.5)} ${-w} ${at(1)} 0C${at(0.5)} ${w} ${at(-1)} ${w} ${at(-1)} 0ZM${at(-0.92)} 0L${at(-1.72)} ${-t}L${at(-1.55)} 0L${at(-1.72)} ${t}Z"/></g></a>`;
  }

  function drawPond() {
    const d = S.doc, pond = d.pond, w = d.water;
    if (!pond) { put($('koi-pond-sum'), html``); put($('koi-pond'), html`<p class="pond-empty"><b>No pond yet.</b> Add a pond on the Map, then its fish here.</p>`); return; }
    // A row with no date that reads has no age: it is not the last test, and it never draws plain water.
    const test = (pond.fields.tests || []).filter(r => r && Number.isFinite(Date.parse(r.date))).slice(-1)[0], days = test ? Math.round((Date.parse(today()) - Date.parse(test.date)) / DAY) : null;
    const water = !test || days > UNKNOWN ? 'unknown' : days > STALE ? 'stale' : '';
    const held = places(d.fish), more = d.fish.length - held.size, pick = d.fish.find(f => f.id === S.sel);
    const next = pond.care.items.filter(i => i.due).sort((a, b) => a.due < b.due ? -1 : 1)[0], unread = d.reason; // the changes were not read: a stored figure may lack the newest one
    put($('koi-pond-sum'), html`${test ? `Tested ${days} d ago` : 'No water test yet'}, ${d.fish.length} fish`);
    put($('koi-pond'), html`<div class="pond-wrap"><div>
      <svg class="pond" width="440" height="210" viewBox="0 0 440 210" role="group" aria-label="The pond, one mark per recorded fish. The Fish table under it holds the same fish.">
        <defs><pattern id="pond-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6"/></pattern>
          <clipPath id="pond-half"><rect width="220" height="210"/></clipPath></defs>
        <path class="basin${water ? ` ${water}` : ''}" d="${BASIN}"/>${water === 'stale' ? html`<path class="veil" clip-path="url(#pond-half)" d="${BASIN}"/>` : ''}
        ${d.fish.filter(f => held.has(f.id)).map(f => mark(f, held.get(f.id)))}</svg>
      ${water === 'stale' ? html`<p class="note">${glyph('caution', '▲')} Last test ${days} d ago. Stale since ${when(new Date(Date.parse(test.date) + STALE * DAY).toISOString().slice(0, 10))}.</p>`
        : !test ? html`<p class="note">${glyph('unknown', '▨')} No water test yet. Log one under Pond care.</p>`
        : water ? html`<p class="note">${glyph('unknown', '▨')} Last test ${days} d ago: older than ${UNKNOWN} days, so the water is unknown. Log one under Pond care.</p>` : ''}
      ${d.fish.length ? '' : html`<p class="note">No fish yet. Add one under Fish.</p>`}
      ${more ? html`<p class="note">The basin draws ${SLOTS} fish: ${more} more are in the Fish table.</p>` : ''}
      ${pick ? html`<p class="note pond-pick">Picked: ${said(pick)}</p>` : ''}</div>
      <dl class="pond-facts"><dt>Last test</dt><dd>${test ? html`${when(test.date)}: ${d.tests.filter(t => test[t] != null).map(t => `${t} ${test[t]}`).join(', ')}` : 'None yet'}</dd>
        <dt>Last change</dt><dd>${unread ? 'Not read' : w.days_since == null ? 'None logged' : `${w.days_since} d ago${w.log[0] ? `, ${pct(w.log[0].percent)}` : ''}`}</dd>
        <dt>Replaced, 7 days</dt><dd>${unread ? 'Not read' : html`${pct(w.week_percent)}${gap(w.incomplete_since?.week)}`}</dd>
        <dt>Next care</dt><dd>${next ? html`<a href="${window.shell.itemHref(next.id)}">${next.title}</a>, due ${when(next.due)}` : 'No care task with a due date'}</dd>
        <dt>Water</dt><dd>${water === 'stale' ? `Half hatched: the last test is older than ${STALE} days.` : !test ? 'Hatched: no water test yet.'
          : water ? `Hatched: the last test is older than ${UNKNOWN} days.` : `Plain: tested in the last ${STALE} days.`}</dd></dl></div>`);
  }

  // Not read is the pond band's to say, with no basin: an empty basin would read as a pond with no fish. The earlier
  // read goes with it, its tables and its selection too: yesterday's rows under "Not read" would read as today's.
  function notRead(why) {
    S.doc = null; S.sel = null;
    for (const id of ['koi-note', 'koi-pond-sum', 'koi-water', 'koi-fish', 'koi-form', 'koi-care']) put($(id), html``);
    put($('koi-pond'), html`<p class="pond-unknown"><span class="said">${glyph('unknown', '▨')} <b>Not read.</b> ${why}</span></p>`);
  }

  function draw() {
    const d = S.doc;
    if (!d) return;
    const w = d.water, pond = d.pond;
    put($('koi-note'), html`${d.reason ? html`<p class="note">${d.reason}</p>` : ''}`); // "No pond yet" is the pond band's to say
    drawPond();
    put($('koi-water'), html`<dl class="figures">
      <div><dt>Since the last change</dt><dd>${d.reason ? 'Not read' : w.days_since == null ? '—' : `${w.days_since} d`}</dd></div>
      <div><dt>Replaced, last 7 days</dt><dd>${d.reason ? 'Not read' : html`${pct(w.week_percent)}${w.week_gallons ? ` · ${Math.round(w.week_gallons)} gal` : ''}${gap(w.incomplete_since?.week)}`}</dd></div>
      <div><dt>Weekly average, 28 days</dt><dd>${d.reason ? 'Not read' : html`${pct(w.average_week_percent)}${gap(w.incomplete_since?.month)}`}</dd></div></dl>
      <table class="ledger"><thead><tr><th scope="col">Changed</th><th scope="col">Percent</th><th scope="col">Script</th></tr></thead><tbody>
      ${w.log.length ? w.log.slice(0, 12).map(r => html`<tr><td><time datetime="${r.at}">${r.at.slice(0, 16).replace('T', ' ')}</time></td><td>${pct(r.percent)}</td><td>${r.entity}</td></tr>`)
        : html`<tr class="empty"><td colspan="3">${d.reason ? 'The water changes were not read.' : 'No water change logged yet.'}</td></tr>`}</tbody></table>`);
    put($('koi-fish'), html`<div class="tools"><button class="btn sm" type="button" id="koi-add"${pond ? '' : html` disabled`}>Add fish</button></div>
      <table class="ledger place-rows"><thead><tr><th scope="col">Name</th><th scope="col">Variety</th><th scope="col">Size</th><th scope="col">Weight</th><th scope="col">Acquired</th><th scope="col">Health</th></tr></thead><tbody>
      ${d.fish.length ? d.fish.map(f => html`<tr data-fish="${String(f.id)}" tabindex="0" aria-selected="${String(S.sel === f.id)}"><td>${f.name}</td><td>${f.fields.variety || '—'}</td>
        <td>${last(f).size_in ? `${last(f).size_in} in` : '—'}</td><td>${last(f).weight_lb ? `${last(f).weight_lb} lb` : '—'}</td><td>${f.fields.acquired || '—'}</td><td>${f.fields.health || '—'}</td></tr>`)
        : html`<tr class="empty"><td colspan="6">No fish yet.</td></tr>`}</tbody></table>`);
    fishForm();
    put($('koi-care'), pond ? html`
      ${pond.care.items.map(i => html`<p${pond.care.overdue && i.due && i.due < today() ? html` class="st warning"` : ''}><a href="${window.shell.itemHref(i.id)}">${i.title}</a> · due ${i.due || '—'}</p>`)}
      <form class="asset-form" id="koi-care-form" aria-label="Add pond care task"><label>Task <select name="preset">${d.care.map((c, n) => html`<option value="${String(n)}">${c.title}</option>`)}</select></label>
        <label>First due <input name="due" type="date" required></label><div class="ed-act"><button class="btn" type="submit">Add care task</button></div></form>
      <form class="asset-form" id="koi-test-form" aria-label="Log a water test"><h3>Water test</h3>${d.tests.map(t => html`<label>${t} <input name="${t}" inputmode="decimal"></label>`)}
        <div class="ed-act"><button class="btn" type="submit">Log test</button></div></form>
      <table class="ledger"><thead><tr><th scope="col">Tested</th>${d.tests.map(t => html`<th scope="col">${t}</th>`)}</tr></thead><tbody>
      ${(pond.fields.tests || []).filter(Boolean).slice(-8).reverse().map(r => html`<tr><td>${r.date}</td>${d.tests.map(t => html`<td>${r[t] == null ? '—' : String(r[t])}</td>`)}</tr>`)}</tbody></table>` : html``);
  }

  function fishForm() {
    const f = S.doc.fish.find(x => x.id === S.sel);
    if (!f && S.sel !== 'new') { put($('koi-form'), html``); return; }
    const v = f ? f.fields : {};
    put($('koi-form'), html`<form class="asset-form" id="koi-fish-form" aria-label="${f ? `Edit ${f.name}` : 'New fish'}"><h3>${f ? f.name : 'New fish'}</h3>
      <label>Name <input name="name" required maxlength="200" value="${f ? f.name : ''}"></label>
      <label>Variety <input name="variety" value="${v.variety || ''}"></label>
      <label>Acquired <input name="acquired" type="date" value="${v.acquired || ''}"></label>
      <label>Health notes <textarea name="health" rows="2">\n${v.health || ''}</textarea></label>
      <label>Photo address <input name="photo" type="url" value="${f?.photo || ''}"></label>
      <fieldset><legend>Measurement</legend><label>Date <input name="m-date" type="date"></label><label>Size (in) <input name="m-size" inputmode="decimal"></label><label>Weight (lb) <input name="m-weight" inputmode="decimal"></label></fieldset>
      <div class="ed-act"><button class="btn" type="submit">Save</button>${f ? html`<button class="btn quiet" type="button" id="koi-delete">Delete</button>` : ''}</div></form>
      ${f ? html`<section class="asset-form" aria-label="Attachments"><h3>Attachments</h3><div id="koi-attach" class="attach"></div></section>` : ''}`);
    if (f) window.homeAttach.show('koi-attach', f.id, () => S.sel === f.id);
  }

  const toast = m => window.shell?.toast ? window.shell.toast(m) : null;
  async function load() {
    try {
      S.doc = await window.shell.getJSON('/api/koi/pond'); draw();
      // Home Assistant keeps ten days: log what it holds that the pond's log lacks, and the window it covered, once per view.
      if ((S.doc.water.unlogged || S.doc.water.sync_due) && S.doc.pond && !S.synced) { S.synced = true; await window.shell.post('/api/koi/water', {}).then(load, e => toast(`Water changes not logged: ${e.message}`)); }
    } catch (e) { notRead(e.message || 'The pond did not answer.'); }
  }
  const send = (path, body, done) => window.shell.post(path, body).then(out => { toast(done); return load().then(() => out); }, e => toast(`Not saved: ${e.message}`));
  const pond = () => S.doc.pond;

  document.addEventListener('click', e => {
    const t = e.target;
    if (t.closest?.('#koi-add')) { S.sel = 'new'; fishForm(); return; }
    if (t.closest?.('#koi-delete')) {
      const f = S.doc.fish.find(x => x.id === S.sel);
      window.shell.confirm({ title: `Delete ${f.name}?`, body: 'Its measurements go with it.', ok: 'Delete' })
        .then(yes => { if (yes) { S.sel = null; send('/api/home/asset/delete', { id: f.id }, `${f.name} deleted`); } });
      return;
    }
    const row = t.closest?.('[data-fish]');
    if (row && S.doc) { S.sel = Number(row.dataset.fish); draw(); }
  });
  document.addEventListener('submit', e => {
    if (e.target.closest?.('#koi-attach') && e.target.dataset.attach) {
      e.preventDefault(); const fish = S.sel; window.homeAttach.send(e.target, 'koi-attach', fish, () => S.sel === fish); return;
    }
    const id = e.target.id;
    if (!['koi-fish-form', 'koi-care-form', 'koi-test-form'].includes(id)) return;
    e.preventDefault();
    const fd = new FormData(e.target);
    if (id === 'koi-fish-form') {
      const f = S.doc.fish.find(x => x.id === S.sel), fields = { ...(f ? f.fields : {}) };
      for (const k of ['variety', 'acquired', 'health']) { if (fd.get(k)) fields[k] = fd.get(k); else delete fields[k]; }
      if (fd.get('m-date') && (fd.get('m-size') || fd.get('m-weight'))) {
        fields.log = [...(fields.log || []), { date: fd.get('m-date'), size_in: num(fd.get('m-size')), weight_lb: num(fd.get('m-weight')) }];
      }
      const body = { kind: 'koi', name: fd.get('name'), geometry: null, fields, photo: fd.get('photo') || null, ...(f ? { id: f.id } : {}) };
      send('/api/home/asset', body, `${body.name} saved`).then(out => { if (out?.id && S.doc) { S.sel = out.id; draw(); } });
    } else if (id === 'koi-care-form') {
      const c = S.doc.care[Number(fd.get('preset'))];
      send('/api/home/care', { asset: pond().id, title: c.title, due: fd.get('due'), recurrence: c.recurrence }, 'Care task filed');
    } else {
      // Only the reading: the server appends it to the pond's current row, so a water change logged meanwhile stays.
      const reading = {};
      S.doc.tests.forEach(t => { if (fd.get(t) !== '' && fd.get(t) != null) reading[t] = Number(fd.get(t)); });
      send('/api/koi/test', reading, 'Water test logged');
    }
  });
  document.addEventListener('DOMContentLoaded', () => { window.PAGE_AGAIN = { title: 'Read the pond again', run: load }; load(); });
  window.koi = { load, state: S };
})();
