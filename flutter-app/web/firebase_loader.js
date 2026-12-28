// FlutterFire adds one inline script per Firebase service, which our Content-Security-Policy
// blocks. It then calls window.ff_trigger_<service>, so the same functions are defined here, in a
// file the policy allows. Keep VERSION equal to the one firebase_core_web is built for
// (test/guards/web_csp_guard_test.dart).
(() => {
  const VERSION = '11.9.1';
  window.flutterfire_web_sdk_version = VERSION;
  const services = {core: 'app', auth: 'auth', messaging: 'messaging', firestore: 'firestore'};
  for (const [name, file] of Object.entries(services)) {
    window[`ff_trigger_firebase_${name}`] = async (callback) =>
      callback(await import(`https://www.gstatic.com/firebasejs/${VERSION}/firebase-${file}.js`));
  }
})();
