// Demo (sd:15419): draws /api/demo/page, the greeting and the code's change number, each set as text, never markup.
(() => {
  const $ = id => document.getElementById(id);
  async function load() {
    try {
      const r = await fetch('/api/demo/page', { headers: { Accept: 'application/json' } });
      const doc = await r.json().catch(() => null);
      if (!r.ok || !doc) throw new Error((doc && doc.error) || `HTTP ${r.status}`);
      $('subhead').textContent = 'The demo plugin is installed.';
      $('greeting').textContent = doc.greeting ? `Greeting: ${doc.greeting}`
        : 'No greeting yet: set one with sd config set demo.greeting <line>.';
      $('change').textContent = `Code change ${doc.change}.`;
    } catch (err) {
      $('subhead').textContent = `The demo did not read: ${err.message}`;
    }
  }
  document.addEventListener('DOMContentLoaded', load);
})();
