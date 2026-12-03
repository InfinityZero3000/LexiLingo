const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');
const source = readFileSync(process.env.POPUP_SCRIPT ?? 'flutter-app/web/auth_popup_loading.js', 'utf8');

const HANDLER = 'https://app.test/__/auth/handler?providerId=google.com';

// Under COOP the opener learns nothing from the popup: `closed` reads true
// while it is open. The fake mirrors that, so no test can lean on it.
const severedPopup = () => ({ get closed() { return true; } });

function target() {
  const listeners = new Map();
  return {
    addEventListener: (type, fn) => listeners.set(type, [...(listeners.get(type) ?? []), fn]),
    removeEventListener: (type, fn) => listeners.set(type, (listeners.get(type) ?? []).filter((f) => f !== fn)),
    emit: (type) => (listeners.get(type) ?? []).forEach((fn) => fn()),
    count: () => [...listeners.values()].reduce((n, fns) => n + fns.length, 0),
  };
}

function setup({ popup = severedPopup(), focusedAfterOpen = true } = {}) {
  const timers = new Map();
  let id = 0;
  const win = target();
  const doc = target();
  let focused = true;
  doc.visibilityState = 'visible';
  doc.hasFocus = () => focused;
  win.open = () => {
    focused = !focusedAfterOpen;
    return popup;
  };
  const originalOpen = win.open;
  const schedule = (fn) => { timers.set(++id, fn); return id; };
  runInNewContext(source, {
    window: win,
    document: doc,
    setTimeout: schedule,
    clearTimeout: (key) => timers.delete(key),
    setInterval: schedule,
    clearInterval: (key) => timers.delete(key),
  });
  return {
    win, doc, timers, originalOpen,
    flush: () => { const fns = [...timers.values()]; timers.clear(); fns.forEach((fn) => fn()); },
    focusBack: () => { focused = true; win.emit('focus'); },
  };
}

test('a severed popup does not release loading while it is still open', () => {
  const env = setup();
  let released = 0;
  env.win.lexilingoWatchAuthPopupClosure(() => released++);
  env.win.open(HANDLER);
  env.flush();
  assert.equal(released, 0);
});

test('returning to the app releases loading once, after the grace delay', () => {
  const env = setup();
  let released = 0;
  env.win.lexilingoWatchAuthPopupClosure(() => released++);
  env.win.open(HANDLER);
  env.focusBack();
  assert.equal(released, 0);
  env.flush();
  assert.equal(released, 1);
  env.focusBack();
  env.flush();
  assert.equal(released, 1);
  assert.equal(env.win.open, env.originalOpen);
  assert.equal(env.win.count() + env.doc.count(), 0);
});

test('Firebase settling inside the grace delay stops the release', () => {
  const env = setup();
  let released = 0;
  const stop = env.win.lexilingoWatchAuthPopupClosure(() => released++);
  env.win.open(HANDLER);
  env.focusBack();
  stop();
  env.flush();
  assert.equal(released, 0);
});

test('focus that was never lost does not count as a return', () => {
  const env = setup({ focusedAfterOpen: false });
  let released = 0;
  env.win.lexilingoWatchAuthPopupClosure(() => released++);
  env.win.open(HANDLER);
  env.win.emit('focus');
  env.flush();
  assert.equal(released, 0);
  env.win.emit('blur');
  env.focusBack();
  env.flush();
  assert.equal(released, 1);
});

test('a popup opened as a tab releases when the app tab is visible again', () => {
  const env = setup({ focusedAfterOpen: false });
  let released = 0;
  env.win.lexilingoWatchAuthPopupClosure(() => released++);
  env.win.open(HANDLER);
  env.doc.visibilityState = 'hidden';
  env.doc.emit('visibilitychange');
  env.doc.visibilityState = 'visible';
  env.doc.emit('visibilitychange');
  env.flush();
  assert.equal(released, 1);
});

test('blocked or unrelated popups never release auth loading', () => {
  for (const [popup, url] of [[null, HANDLER], [severedPopup(), 'https://other.test']]) {
    const env = setup({ popup });
    let released = 0;
    const stop = env.win.lexilingoWatchAuthPopupClosure(() => released++);
    env.win.open(url);
    env.focusBack();
    env.flush();
    assert.equal(released, 0);
    stop();
    assert.equal(env.win.open, env.originalOpen);
  }
});

test('a new watch stops the previous observer', () => {
  const env = setup();
  let oldReleased = 0;
  env.win.lexilingoWatchAuthPopupClosure(() => oldReleased++);
  env.win.open('', 'firebaseAuth123');
  const stop = env.win.lexilingoWatchAuthPopupClosure(() => {});
  env.focusBack();
  env.flush();
  assert.equal(oldReleased, 0);
  stop();
  assert.equal(env.win.open, env.originalOpen);
  assert.equal(env.win.count() + env.doc.count(), 0);
});
