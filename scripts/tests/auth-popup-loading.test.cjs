const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');
const source = readFileSync('flutter-app/web/auth_popup_loading.js', 'utf8');

function setup(popup = { closed: false }) {
  const timers = new Map();
  let id = 0;
  const window = { open: () => popup };
  const originalOpen = window.open;
  runInNewContext(source, { window,
    setInterval: (callback, ms) => { assert.equal(ms, 100); timers.set(++id, callback); return id; },
    clearInterval: (key) => timers.delete(key),
  });
  return { window, originalOpen, timers, popup,
    tick: () => [...timers.values()].forEach((fn) => fn()) };
}

test('closed auth popup releases loading once and restores window.open', () => {
  const env = setup();
  let closed = 0;
  env.window.lexilingoWatchAuthPopupClosure(() => closed++);
  assert.equal(env.window.open('https://app.test/__/auth/handler?providerId=google.com'), env.popup);
  env.tick();
  assert.equal(closed, 0);
  env.popup.closed = true;
  env.tick(); env.tick();
  assert.equal(closed, 1);
  assert.equal(env.timers.size, 0);
  assert.equal(env.window.open, env.originalOpen);
});

test('blocked or unrelated popups never release auth loading', () => {
  for (const popup of [null, { closed: true }]) {
    const env = setup(popup);
    let closed = 0;
    const stop = env.window.lexilingoWatchAuthPopupClosure(() => closed++);
    env.window.open(popup ? 'https://other.test' : 'https://app.test/__/auth/handler');
    env.tick();
    assert.equal(closed, 0);
    stop();
    assert.equal(env.window.open, env.originalOpen);
  }
});

test('completion or a new watch stops the previous observer', () => {
  const env = setup();
  let oldClosed = 0;
  const oldStop = env.window.lexilingoWatchAuthPopupClosure(() => oldClosed++);
  env.window.open('', 'firebaseAuth123');
  const stop = env.window.lexilingoWatchAuthPopupClosure(() => {});
  oldStop();
  assert.equal(env.timers.size, 0);
  assert.notEqual(env.window.open, env.originalOpen);
  env.popup.closed = true;
  env.tick();
  assert.equal(oldClosed, 0);
  stop();
  assert.equal(env.window.open, env.originalOpen);
});

test('inaccessible window state falls back to Firebase', () => {
  const env = setup({ get closed() { throw new Error('COOP'); } });
  let closed = 0;
  env.window.lexilingoWatchAuthPopupClosure(() => closed++);
  env.window.open('', 'firebaseAuth123');
  env.tick();
  assert.equal(closed, 0);
  assert.equal(env.timers.size, 0);
  assert.equal(env.window.open, env.originalOpen);
});
