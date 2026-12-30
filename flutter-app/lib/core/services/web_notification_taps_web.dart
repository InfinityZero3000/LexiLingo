import 'dart:js_interop';

import 'package:web/web.dart' as web;

const _tapped = 'lexilingo-notification-tap';

/// The payload of each push notification tapped while this tab is open, posted
/// by `web/firebase-messaging-sw.js`. Without a tab the worker opens one.
Stream<Map<String, dynamic>> webNotificationTaps() =>
    const web.EventStreamProvider<web.MessageEvent>('message')
        .forTarget(web.window.navigator.serviceWorker)
        .map((event) => event.data.dartify())
        .where((message) => message is Map && message['type'] == _tapped)
        .map((message) {
          final data = (message as Map)['data'];
          return data is Map
              ? {for (final e in data.entries) '${e.key}': e.value as dynamic}
              : <String, dynamic>{};
        });
