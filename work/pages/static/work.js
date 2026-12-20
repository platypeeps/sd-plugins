// Work report (sd:14727): draws /api/work/report (lib/work_report.py), three shadow-table tables, each value escaped
// through markup.js's html`…`. A link goes out only for an http(s) url; a config key unset is named with its command.
(() => {
  // sd:14991: the shell's rail lists these views and shows one panel, #view-<id>; shell.js reads them when it loads.
  window.PAGE_VIEWS = [{ id: 'tickets', label: 'Tickets' }, { id: 'untracked', label: 'Untracked PRs' }];
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const link = (url, text) => /^https?:\/\//i.test(url || '') ? html`<a href="${url}" rel="noopener noreferrer">${text}</a>` : html`${text}`;
  const day = s => (s || '').slice(0, 10);
  const empty = (n, text) => html`<tr class="empty"><td colspan="${n}">${text}</td></tr>`;
  const ref = p => `${p.repo}#${p.number ?? ''}`;
  const pr = p => html`<tr><td>${link(p.url, ref(p))}</td><td>${p.title}</td><td>${p.state}</td><td>${day(p.merged_at)}</td></tr>`;
  // A ticket's pull requests, or its no-PR note, sit in its own Title cell: shell.js's table grammar sorts and filters
  // each row alone, so a row of their own parted from the ticket, and a one-cell row was a band that folded (sd:14764).
  const pulls = t => t.pulls.length ? html`<ul class="prs">${t.pulls.map(p => html`<li>${link(p.url, ref(p))} ${p.title} · ${p.state}${
    p.merged_at ? html` · merged ${day(p.merged_at)}` : ''}</li>`)}</ul>` : html`<p class="prs">No pull request names it.</p>`;

  // sd:14757: Pull requests with no ticket lists the open ones; Show merged adds the merged ones, a choice kept across reloads.
  const KEEP = 'work.untracked.merged';
  let merged = (() => { try { return localStorage.getItem(KEEP) === '1'; } catch (_) { return false; } })();
  let untracked = null;
  function drawUntracked() {
    $('untracked-merged').setAttribute('aria-pressed', String(merged));
    if (!untracked) return;
    const open = untracked.filter(p => p.state !== 'merged'), rows = merged ? untracked : open;
    $('untracked-n').textContent = `(${open.length} open · ${untracked.length - open.length} merged)`;
    put($('untracked'), rows.length ? html`${rows.map(pr)}`
      : empty(4, merged ? 'Every pull request has a ticket.' : 'Every open pull request has a ticket.'));
  }

  function draw(doc) {
    const unset = doc.missing || [];
    $('missing').hidden = !unset.length;
    put($('missing'), html`${unset.length ? html`<p class="why">Work report needs its config: ${unset.map(m =>
      html`<code>sd config set ${m.key} &lt;value&gt;</code> (${m.text}) `)}</p>` : ''}`);
    $('subhead').textContent = unset.length ? 'A config key is unset.' : 'From the last shadow sync; no tracker is called.';
    $('tickets-n').textContent = `(${doc.tickets.length})`;
    $('issues-n').textContent = `(${doc.issues.length})`;
    put($('tickets'), doc.tickets.length ? html`${doc.tickets.map(t => html`<tr><td>${link(t.url, t.key || t.url)}</td><td>${t.title}${pulls(t)}</td><td>${t.status}</td><td>${day(t.updated)}</td></tr>`)}` : empty(4, 'No open tickets.'));
    untracked = doc.untracked;
    drawUntracked();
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
  document.addEventListener('DOMContentLoaded', () => {
    $('untracked-merged').addEventListener('click', () => {
      merged = !merged;
      try { localStorage.setItem(KEEP, merged ? '1' : '0'); } catch (_) { /* blocked: the choice lasts this page */ }
      drawUntracked();
    });
    drawUntracked();
    load();
  });
})();
