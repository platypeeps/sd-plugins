// Ponytail (sd:15772): the pinned document of the root `ponytail` (TODAY_PINS, /ui/sections.js), framed sandboxed. Its time is
// the document's Last-Modified, read by HEAD: a frame's own page cannot be read here. Read again frames the file as it is now.
window.PAGE_VIEWS = [{ id: 'board', label: 'Board', key: 'b' }];
(() => {
  const { html, put } = window.markup;
  const $ = id => document.getElementById(id);
  const WRITTEN = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZoneName: 'short' });
  const pin = (window.TODAY_PINS || []).find(p => String(p.href).startsWith('/documents/ponytail/'));
  function load() {
    if (!pin) {
      $('at').textContent = 'No board is served here.';
      return put($('board'), html`<p class="why">Add these lines to the dashboard's documents.conf, with the folder Ponytail writes its board to:
        <code>root|ponytail|Ponytail|~/.config/ponytail/band</code> and <code>pin|ponytail|board.app.html|Ponytail</code>.</p>`);
    }
    $('own').href = pin.href; $('own').hidden = false;
    put($('board'), html`<iframe src="${pin.href}" sandbox="allow-scripts allow-downloads" title="Ponytail board" referrerpolicy="no-referrer"></iframe>`);
    return fetch(pin.href, { method: 'HEAD', cache: 'no-store', credentials: 'same-origin' }).then(r => {
      const d = new Date(r.ok && r.headers.get('Last-Modified') || NaN);
      $('at').textContent = !r.ok ? `The board did not answer: ${r.status}.` : isNaN(d) ? 'When it was written is not known.' : `Written ${WRITTEN.format(d)}.`;
    }, err => { $('at').textContent = `When it was written was not read: ${err.message}.`; });
  }
  window.PAGE_AGAIN = { title: 'Read the board again', run: load };
  document.addEventListener('DOMContentLoaded', load);
})();
