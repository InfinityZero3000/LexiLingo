@TestOn('browser')
library;

import 'dart:js_interop';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/web_notification_taps.dart';
import 'package:web/web.dart' as web;

void _post(Object message) => web.window.navigator.serviceWorker.dispatchEvent(
  web.MessageEvent('message', web.MessageEventInit(data: message.jsify())),
);

void main() {
  test('only the taps the push worker reports come through', () async {
    final taps = <Map<String, dynamic>>[];
    final sub = webNotificationTaps().listen(taps.add);
    _post({
      'messageType': 'push-received',
      'data': {'route': '/courses'},
    });
    _post({
      'type': 'lexilingo-notification-tap',
      'data': {'type': 'word_of_day', 'route': '/vocabulary/word-of-day'},
    });
    await Future<void>.delayed(Duration.zero);
    await sub.cancel();
    expect(taps, [
      {'type': 'word_of_day', 'route': '/vocabulary/word-of-day'},
    ]);
  });
}
