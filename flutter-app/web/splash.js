// The start animation of the web app. It is a video because main.dart.js blocks the page for
// seconds on a phone: anything drawn by script would freeze, a video is decoded elsewhere.
// Kept out of flutter_bootstrap.js: a returning visitor gets the new index.html with the
// previous build, which never calls hold(), so there the splash leaves with the first frame.
(() => {
  // The version script lists the main screen's code: only a signed-in learner goes there first.
  const signedIn = () => {
    try {
      return localStorage.getItem('flutter.access_token') !== null;
    } catch (_) {
      return false;
    }
  };

  // Already loaded means already cached: then there is nothing to get ahead of.
  document.getElementById('app-code')?.addEventListener('load', () => {
    const learner = signedIn();
    for (const link of document.querySelectorAll('link[data-rel]')) {
      if ('learner' in link.dataset && !learner) continue;
      link.rel = link.dataset.rel;
    }
  }, {once: true});

  const FILES = {
    portrait: {
      av1: 'splash/portrait.86a6a4f8e355.mp4',
      h264: 'splash/portrait.c712426213eb.mp4',
      still: 'splash/portrait.3b79cc0c5fe5.webp',
    },
    landscape: {
      av1: 'splash/landscape.5ca4ef153c11.mp4',
      h264: 'splash/landscape.52e0ff0cd3a4.mp4',
      still: 'splash/landscape.1faf6c0d1604.webp',
    },
  };
  // Where the intro ends and the idle part, which loops, begins.
  const IDLE_FROM_S = 2.8;
  const MAX_HOLD_MS = 10000;
  const FADE_MS = 250;

  const splash = document.getElementById('splash');
  if (!splash) return;
  const files = FILES[innerHeight >= innerWidth ? 'portrait' : 'landscape'];
  let held = false;
  let released = false;

  const release = () => {
    if (released) return;
    released = true;
    splash.classList.add('leaving');
    setTimeout(() => splash.remove(), FADE_MS);
  };
  window.lexilingoSplash = {hold: () => { held = true; }, release};
  window.addEventListener('flutter-first-frame', () => {
    if (held) setTimeout(release, MAX_HOLD_MS);
    else release();
  }, {once: true});

  const show = (media) => {
    media.setAttribute('aria-hidden', 'true');
    splash.append(media);
  };
  const showStill = () => {
    if (released || splash.querySelector('img')) return;
    splash.querySelector('video')?.remove();
    const still = new Image();
    still.alt = '';
    still.src = files.still;
    show(still);
  };

  if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
    showStill();
    return;
  }
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.disableRemotePlayback = true;
  video.src = video.canPlayType('video/mp4; codecs="av01.0.05M.08"') === 'probably'
    ? files.av1 : files.h264;
  video.addEventListener('ended', () => {
    video.currentTime = IDLE_FROM_S;
    video.play().catch(() => {});
  });
  video.addEventListener('error', showStill);
  show(video);
  // Refused in the low power mode of iOS.
  video.play().catch(showStill);
})();
