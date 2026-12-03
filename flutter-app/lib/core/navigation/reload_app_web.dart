import 'dart:async';
import 'dart:js_interop';

import 'package:web/web.dart' as web;

/// Reloads past the old service worker, which still serves the previous build's chunks.
void reloadApp() {
  // Offline, the cached shell is the only thing that can still open the app.
  if (!web.window.navigator.onLine) {
    web.window.location.reload();
    return;
  }
  // A stalled unregister/delete must not leave the button doing nothing.
  _clearCaches()
      .timeout(const Duration(seconds: 2), onTimeout: () {})
      .whenComplete(() => web.window.location.reload());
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
