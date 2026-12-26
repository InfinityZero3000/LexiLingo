{{flutter_js}}
{{flutter_build_config}}

(() => {
  const version = {{flutter_service_worker_version}};
  const workers = navigator.serviceWorker;

  // Flutter waits for the service worker to install, which downloads the whole
  // app, before it starts anything. On a first visit there is no cache to gain
  // from, so start at once and install the worker after the first frame. A page
  // a worker already controls keeps Flutter's order: that is how it updates.
  const firstVisit = Boolean(workers) && !workers.controller;

  if (firstVisit) {
    window.addEventListener('flutter-first-frame', () => {
      workers.register(`flutter_service_worker.js?v=${version}`).catch((error) => {
        console.warn('Service worker not installed:', error);
      });
    }, {once: true});
  }

  _flutter.loader.load(
    firstVisit ? {} : {serviceWorkerSettings: {serviceWorkerVersion: version}},
  );
})();
