/* Theme: follow the system by default; the toggle remembers an explicit choice.
   The setup wizard opts into session-only storage with data-theme-store="session". */
(function () {
  var root = document.documentElement, key = 'agent-computer-theme', memory = null, touched = false, store = null;
  try { store = root.getAttribute('data-theme-store') === 'session' ? window.sessionStorage : window.localStorage; } catch (e) { store = null; }
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  var zh = /^zh/i.test(root.lang || '');
  function saved() {
    var value = memory;
    // Once this page has chosen something, that choice is authoritative even if storage rejected it.
    if (!touched) { try { if (store) value = store.getItem(key); } catch (e) { /* storage blocked */ } }
    return value === 'light' || value === 'dark' ? value : null;
  }
  function system() { return mq && mq.matches ? 'dark' : 'light'; }
  function effective() { return saved() || system(); }
  function label() {
    var next = effective() === 'dark' ? 'light' : 'dark';
    var text = zh ? (next === 'dark' ? '切换到深色模式' : '切换到浅色模式') : (next === 'dark' ? 'Switch to dark theme' : 'Switch to light theme');
    var buttons = document.querySelectorAll('[data-theme-toggle]');
    for (var i = 0; i < buttons.length; i++) { buttons[i].setAttribute('aria-label', text); buttons[i].title = text; }
  }
  function apply() {
    var choice = saved();
    if (choice) root.setAttribute('data-theme', choice); else root.removeAttribute('data-theme');
    root.setAttribute('data-effective-theme', effective());
    var meta = document.querySelector('meta[name="theme-color"]:not([media])');
    if (meta) meta.setAttribute('content', effective() === 'dark' ? '#09090b' : '#f5f5f6');
    label();
  }
  function toggle() {
    var next = effective() === 'dark' ? 'light' : 'dark';
    var value = next === system() ? null : next;
    memory = value; touched = true;
    try { if (store) { if (value) store.setItem(key, value); else store.removeItem(key); } } catch (e) { /* keep memory */ }
    apply();
  }
  apply();
  if (mq) { if (mq.addEventListener) mq.addEventListener('change', apply); else if (mq.addListener) mq.addListener(apply); }
  document.addEventListener('click', function (event) {
    var target = event.target && event.target.closest ? event.target.closest('[data-theme-toggle]') : null;
    if (target) toggle();
  });
  document.addEventListener('DOMContentLoaded', label);
})();
