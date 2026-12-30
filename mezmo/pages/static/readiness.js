// Mezmo's Readiness view (sd:16524): what each registered team repository requires before a merge, from /api/mezmo/readiness,
// which reads the workflow database alone. Every `tone` is the server's (lib/readiness.py): not known never shows as a gap.
(() => {
const { html, put } = window.markup;
const MARK = { warning: ['■', 'gap'], unknown: ['▨', 'not known'], ok: ['●', 'ready'] };
const F = { repos: '' };
let ROWS = [], READ = false, BAR = '';
const mark = tone => html`<span class="g-${tone}" aria-hidden="true">${MARK[tone][0]}</span>`;
const cell = (label, c) => html`<td data-th="${label}">${c.tone === 'na' ? c.text
  : html`${mark(c.tone)} ${c.tone === 'unknown' ? `Not known${c.text ? `: ${c.text}` : ''}` : c.text}`}</td>`;
function draw() {
  const shown = ROWS.filter(r => !F.repos || r.managed), n = tone => shown.filter(r => r.tone === tone).length;
  // Drawn again only when it changed, or a read would close an open list and take the keyboard from it.
  const bar = ROWS.length ? window.shell.list.pick('repos', 'Repositories', [['managed', 'Managed', ROWS.filter(r => r.managed).length]], F.repos) : html``;
  if (String(bar) !== BAR) { BAR = String(bar); put(document.getElementById('readiness-filters'), bar); }
  put(document.getElementById('readiness-tally'), READ ? html`${shown.length} registered: ${n('ok')} ready, ${n('warning')} with a gap, ${n('unknown')} not known` : html``);
  put(document.getElementById('readiness-rows'), html`${shown.map(r => html`<tr>
      <td class="g">${mark(r.tone)}<span class="sr">${MARK[r.tone][1]}</span></td>
      <td class="what"><a class="ext" href="${r.url}" target="_blank" rel="noopener">${r.repo} <svg class="i" aria-hidden="true"><use href="#i-arrow-up-right"/></svg></a>
        ${r.problem ? html`<span class="line">${r.problem}</span>` : ''}${r.read ? html`<span class="line">Read <time class="rel" datetime="${r.read}"></time></span>` : ''}</td>
      ${cell('Approval', r.approval)}${cell('Checks', r.checks)}${cell('Ticket', r.ticket)}<td data-th="Who merges">${r.merges}</td></tr>`)}${
    !READ || shown.length ? '' : html`<tr><td colspan="6">No registered repository ${F.repos ? 'here is managed' : html`has an owner in <code>mezmo.owners</code>`}.</td></tr>`}`);
  window.shell.view.count('readiness', READ ? ROWS.length : null);
}
let reader = null;
function load() {
  // The view has no Details and no command, so it puts no object and never owns the selection.
  reader = reader || window.shell.read({ source: '/api/mezmo/readiness', what: 'the readiness rows', slot: 'state-readiness',
    adopt: d => { ROWS = d.rows; READ = d.state !== 'unset'; }, clear: () => { ROWS = []; READ = false; }, draw,
    active: () => false });
  return reader.load();
}
document.getElementById('readiness-filters').addEventListener('change', e => window.shell.list.pickChange(e, F, draw));
// The shell counts a table nobody counted: the one not read yet would show as 0.
document.addEventListener('DOMContentLoaded', () => window.shell.view.count('readiness', null));
document.addEventListener('shell:view', e => { if (e.detail.id === 'readiness') load(); });
const page = window.PAGE_AGAIN;
window.PAGE_AGAIN = { ...page, run: () => Promise.all([page.run(), window.shell.view.current() === 'readiness' && load()]) };
})();
