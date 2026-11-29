// Firebase waits for a possible auth event after its popup closes. Release the
// UI promptly, but leave that event and the SDK's cancellation logic intact.
//
// The popup's own state cannot be read: once it reaches accounts.google.com,
// that page's COOP severs it from this window and `popup.closed` reads true
// while it is still open (Chrome, 2026-11-29). So we watch this window instead:
// it gets focus back when the popup closes. A successful popup closes itself
// too, which is why the release waits RELEASE_DELAY_MS: Firebase resolves well
// inside it and stops this watch first, so a success never flickers.
(() => {
  const RELEASE_DELAY_MS = 1500;
  let stopPrevious = () => {};
  window.lexilingoWatchAuthPopupClosure = (onClosed) => {
    stopPrevious();
    const originalOpen = window.open;
    let armed = false;
    let left = false;
    let timer;
    let stopped = false;
    const onLeave = () => {
      if (armed) left = true;
    };
    const onReturn = () => {
      if (!armed || !left || stopped) return;
      if (document.visibilityState === 'hidden') return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        stop();
        onClosed();
      }, RELEASE_DELAY_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === 'hidden') onLeave();
      else onReturn();
    };
    const stop = () => {
      if (stopped) return;
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener('blur', onLeave);
      window.removeEventListener('focus', onReturn);
      document.removeEventListener('visibilitychange', onVisibility);
      if (window.open === trackedOpen) window.open = originalOpen;
    };
    function trackedOpen(...args) {
      const popup = originalOpen.apply(this, args);
      const [url, name] = args;
      if (popup && (/\/__\/auth\/handler(?:[?#]|$)/.test(String(url)) ||
          /^firebaseAuth/.test(String(name)))) {
        armed = true;
        // The popup may already hold focus by the time open() returns, in
        // which case no blur event will follow.
        if (!document.hasFocus()) left = true;
      }
      return popup;
    }
    window.addEventListener('blur', onLeave);
    window.addEventListener('focus', onReturn);
    document.addEventListener('visibilitychange', onVisibility);
    window.open = trackedOpen;
    stopPrevious = stop;
    return stop;
  };
})();
