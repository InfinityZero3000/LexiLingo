// Firebase waits for a possible auth event after its popup closes. Release the
// UI promptly, but leave that event and the SDK's cancellation logic intact.
(() => {
  let stopPrevious = () => {};
  window.lexilingoWatchAuthPopupClosure = (onClosed) => {
    stopPrevious();
    const originalOpen = window.open;
    let timer;
    let stopped = false;
    const stop = () => {
      if (stopped) return;
      stopped = true;
      clearInterval(timer);
      if (window.open === trackedOpen) window.open = originalOpen;
    };
    function trackedOpen(...args) {
      const popup = originalOpen.apply(this, args);
      const [url, name] = args;
      if (popup && (/\/__\/auth\/handler(?:[?#]|$)/.test(String(url)) ||
          /^firebaseAuth/.test(String(name)))) {
        clearInterval(timer);
        timer = setInterval(() => {
          try {
            if (!popup.closed) return;
          } catch (_) {
            // COOP can hide the window state: fall back to Firebase's result.
            stop();
            return;
          }
          stop();
          onClosed();
        }, 100);
      }
      return popup;
    }
    window.open = trackedOpen;
    stopPrevious = stop;
    return stop;
  };
})();
