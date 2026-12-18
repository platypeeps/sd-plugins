// Work (sd:14727): draws /api/work/report (lib/work_report.py), three tables from the shadow table, every value escaped
// through markup.js's html`…`. A link goes out only for an http(s) url; a config key unset is named with its command.
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const link = (url, text) => /^https?:\/\//i.test(url || '') ? html`<a href="${url}" rel="noopener noreferrer">${text}</a>` : html`${text}`;
  const day = s => (s || '').slice(0, 10);
  const empty = (n, text) => html`<tr class="empty"><td colspan="${n}">${text}</td></tr>`;
  const ref = p => `${p.repo}#${p.number ?? ''}`;
  // A one-cell colspan row is a band to shell.js's table grammar, whose fold hides the tickets below it; a note
  // (class empty) sorts below every ticket. Two cells keep the no-PR note a row under its ticket (sd:14764).
  const pr = p => html`<tr class="pr"><td>${link(p.url, ref(p))}</td><td>${p.title}</td><td>${p.state}</td><td>${day(p.merged_at)}</td></tr>`;

  function draw(doc) {
    const unset = doc.missing || [];
    $('missing').hidden = !unset.length;
    put($('missing'), html`${unset.length ? html`<p class="why">Work needs its config: ${unset.map(m =>
      html`<code>sd config set ${m.key} &lt;value&gt;</code> (${m.text}) `)}</p>` : ''}`);
    $('subhead').textContent = unset.length ? 'A config key is unset.' : 'From the last shadow sync; no tracker is called.';
    $('tickets-n').textContent = `(${doc.tickets.length})`;
    $('untracked-n').textContent = `(${doc.untracked.length})`;
    $('issues-n').textContent = `(${doc.issues.length})`;
    put($('tickets'), doc.tickets.length ? html`${doc.tickets.map(t => html`<tr><td>${link(t.url, t.key || t.url)}</td><td>${t.title}</td><td>${t.status}</td><td>${day(t.updated)}</td></tr>${
      t.pulls.length ? t.pulls.map(pr) : html`<tr class="pr"><td></td><td colspan="3">No pull request names it.</td></tr>`}`)}` : empty(4, 'No open tickets.'));
    put($('untracked'), doc.untracked.length ? html`${doc.untracked.map(pr)}` : empty(4, 'Every pull request has a ticket.'));
    put($('issues'), doc.issues.length ? html`${doc.issues.map(i => html`<tr><td>${link(i.url, ref(i))}</td><td>${i.title}</td><td>${i.reason}</td><td>${day(i.updated)}</td></tr>`)}` : empty(4, 'No open issues.'));
  }

  async function load() {
    try {
      const r = await fetch('/api/work/report', { headers: { Accept: 'application/json' } });
      const doc = await r.json().catch(() => null);
      if (!r.ok || !doc) throw new Error((doc && doc.error) || `HTTP ${r.status}`);
      draw(doc);
    } catch (err) {
      $('subhead').textContent = `The report did not read: ${err.message}`;
      ['tickets', 'untracked', 'issues'].forEach(id => put($(id), empty(4, 'Not read.')));
    }
  }
  document.addEventListener('DOMContentLoaded', load);
})();
