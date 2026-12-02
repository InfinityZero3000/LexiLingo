import 'dart:js_interop';

import 'package:web/web.dart' as web;

/// A plain reload is served by the old service worker, which still holds the
/// previous build and its chunk names; drop both first so the page is fetched
/// fresh.
void reloadApp() {
  _clearCaches().whenComplete(() => web.window.location.reload());
}

Future<void> _clearCaches() async {
  try {
    final registrations = await web.window.navigator.serviceWorker
        .getRegistrations()
        .toDart;
    for (final registration in registrations.toDart) {
      await registration.unregister().toDart;
    }
    final names = await web.window.caches.keys().toDart;
    for (final name in names.toDart) {
      await web.window.caches.delete(name.toDart).toDart;
    }
  } catch (_) {}
}
