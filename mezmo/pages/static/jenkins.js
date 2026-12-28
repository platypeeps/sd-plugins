// Mezmo's Jenkins view (sd:16130): the newest build of each open pull request, from /api/mezmo/jenkins, which reads the
// workflow database alone. A row's `tone` is the server's (lib/jenkins.py), so a build whose read failed never shows as passed.
(() => {
const { html, put, plural } = window.markup;
const I = n => html`<svg class="i" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const MARK = { warning: ['■', 'failed'], queued: ['◌', 'not finished'], unknown: ['▨', 'not known now'], ok: ['●', 'passed'] };
let ROWS = [], WHOLE = false;
const said = r => r.state === 'done' ? `build ${r.build}: ${r.result}` : r.state === 'running' ? `build ${r.build} is running` : 'no build yet';
function result(r) {
  const failed = r.state === 'done' && r.result !== 'SUCCESS';
  return html`${!r.state ? 'not read yet' : r.tone === 'unknown' ? `Last read: ${said(r)}` : said(r)}
    ${r.problem ? html`<span class="line">${r.problem}</span>` : ''}
    ${r.lines.length ? html`<details><summary>${plural(r.lines.length, 'failing line')}</summary><pre>${r.lines.join('\n')}</pre></details>`
      : failed ? html`<span class="line">The console holds no failing line.</span>` : ''}`;
}
function draw() {
  put(document.getElementById('jenkins-rows'), html`${ROWS.map(r => html`<tr>
      <td class="g g-${r.tone}"><span aria-hidden="true">${MARK[r.tone][0]}</span><span class="sr">${MARK[r.tone][1]}</span></td>
      <td class="what"><a class="ext" href="${r.url}" target="_blank" rel="noopener">${r.repo}#${r.number} ${I('arrow-up-right')}</a></td>
      <td class="res">${result(r)}</td>
      <td class="lnk">${r.jenkins ? html`<a class="ext" href="${r.jenkins}" target="_blank" rel="noopener" title="Opens only where StrongDM is connected">Jenkins ${I('arrow-up-right')}</a>` : ''}</td>
      <td class="upd">${r.read ? html`<time class="rel" datetime="${r.read}"></time>` : ''}</td></tr>`)}${
    WHOLE && !ROWS.length ? html`<tr><td colspan="5">No open pull request of yours under <code>mezmo.owners</code>.</td></tr>` : ''}`);
  window.shell.view.count('jenkins', WHOLE ? ROWS.length : null);
}
let reader = null;
function load() {
  // The view has no Details and no command, so it puts no object and never owns the selection.
  reader = reader || window.shell.read({ source: '/api/mezmo/jenkins', what: 'the Jenkins results', slot: 'state-jenkins',
    adopt: d => { ROWS = d.rows; WHOLE = d.state === 'read'; }, clear: () => { ROWS = []; WHOLE = false; }, draw,
    active: () => false, current: () => null, first: () => null, select() {}, unselect() {} });
  return reader.load();
}
// The shell counts a table nobody counted: the one not read yet would show as 0.
document.addEventListener('DOMContentLoaded', () => window.shell.view.count('jenkins', null));
document.addEventListener('shell:view', e => { if (e.detail.id === 'jenkins') load(); });
const page = window.PAGE_AGAIN;
window.PAGE_AGAIN = { ...page, run: () => Promise.all([page.run(), window.shell.view.current() === 'jenkins' && load()]) };
})();
