// Kept out of flutter_bootstrap.js: a returning visitor gets the new index.html
// with the previous build's bootstrap, which knows nothing about the splash.
window.addEventListener('flutter-first-frame', () => {
  document.getElementById('splash')?.remove();
}, {once: true});
