// Mezmo's Untracked PRs view (sd:14727, sd:15772): draws /api/mezmo/report's `untracked` (lib/work_report.py), each value escaped
// through markup.js's html`…`. A link goes out only for an http(s) url; a config key unset is named with its command.
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const link = (url, text) => /^https?:\/\//i.test(url || '') ? html`<a href="${url}" rel="noopener noreferrer">${text}</a>` : html`${text}`;
  const day = s => (s || '').slice(0, 10);
  const empty = (n, text) => html`<tr class="empty"><td colspan="${n}">${text}</td></tr>`;
  const ref = p => `${p.repo}#${p.number ?? ''}`;
  const pr = p => html`<tr><td>${link(p.url, ref(p))}</td><td>${p.title}</td><td>${p.state}</td><td>${day(p.merged_at)}</td></tr>`;

  // sd:14757: Pull requests with no ticket lists the open ones; Show merged adds the merged ones, a choice kept across reloads.
  const KEEP = 'work.untracked.merged';
  let merged = (() => { try { return localStorage.getItem(KEEP) === '1'; } catch (_) { return false; } })();
  // `unchecked` says why no pull request was read: with a config key unset the report holds none, and an empty list
  // then is not "every pull request has a ticket".
  let untracked = null, unchecked = '';
  function drawUntracked() {
    $('untracked-merged').setAttribute('aria-pressed', String(merged));
    if (unchecked) { $('untracked-n').textContent = ''; put($('untracked'), empty(4, unchecked)); return; }
    if (!untracked) return;
    const open = untracked.filter(p => p.state !== 'merged'), rows = merged ? untracked : open;
    $('untracked-n').textContent = `(${open.length} open · ${untracked.length - open.length} merged)`;
    put($('untracked'), rows.length ? html`${rows.map(pr)}`
      : empty(4, merged ? 'Every pull request has a ticket.' : 'Every open pull request has a ticket.'));
  }

  function draw(doc) {
    const unset = doc.missing || [];
    $('missing').hidden = !unset.length;
    put($('missing'), html`${unset.length ? html`<p class="why">Untracked PRs needs its config: ${unset.map(m =>
      html`<code>sd config set ${m.key} &lt;value&gt;</code> (${m.text}) `)}</p>` : ''}`);
    untracked = doc.untracked;
    unchecked = unset.length ? 'Not checked: no pull request is read until the config above is set.' : '';
    drawUntracked();
  }

  async function load() {
    try {
      const r = await fetch('/api/mezmo/report', { headers: { Accept: 'application/json' } });
      const doc = await r.json().catch(() => null);
      if (!r.ok || !doc) throw new Error((doc && doc.error) || `HTTP ${r.status}`);
      draw(doc);
    } catch (err) {
      $('missing').hidden = false;
      put($('missing'), html`<p class="why">The pull requests did not read: ${err.message}</p>`);
      // A failed reload is not the last good read: drop it, so the count goes and Show merged draws this row too.
      untracked = null; unchecked = 'Not read.';
      drawUntracked();
    }
  }
  window.PAGE_AGAIN = { title: 'Read the shown view again', run: () => Promise.all([window.places.again(), load(), window.mezmoExperiments.again()]) };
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
