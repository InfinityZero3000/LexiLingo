{{flutter_js}}
{{flutter_build_config}}

(() => {
  const version = {{flutter_service_worker_version}};
  const workers = navigator.serviceWorker;

  // Never pass serviceWorkerSettings to the loader: Flutter then holds the whole app back
  // until the worker has installed, for up to 4 seconds. The cache already holds one complete
  // build, so start from it and install after the first frame. A build that never paints is
  // still replaced: the browser checks the worker for updates on every page load by itself.
  if (workers) {
    window.addEventListener('flutter-first-frame', () => {
      workers.register(`flutter_service_worker.js?v=${version}`).catch((error) => {
        console.warn('Service worker not installed:', error);
      });
    }, {once: true});
  }

  _flutter.loader.load();
})();
