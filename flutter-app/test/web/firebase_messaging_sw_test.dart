import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Runs the worker in node with the browser and Firebase replaced, and reports
/// what a tap on a notification Firebase displayed did.
const _harness = r'''
const fs = require("fs");
const { tabs, data } = JSON.parse(process.argv[1]);
const seen = { firebaseHandled: false, background: false, shown: 0, opened: [], posted: [] };
const handlers = [];
globalThis.self = {
  addEventListener: (type, handler) => type === "notificationclick" && handlers.push(handler),
  registration: { showNotification: () => { seen.shown++; } },
  clients: {
    matchAll: async () => tabs.map((url) => ({
      url,
      async focus() { return this; },
      postMessage: (message) => seen.posted.push(message),
    })),
    openWindow: async (url) => { seen.opened.push(url); },
  },
};
globalThis.importScripts = () => {};
globalThis.firebase = {
  initializeApp() {},
  messaging() {
    self.addEventListener("notificationclick", () => { seen.firebaseHandled = true; });
    return { onBackgroundMessage: () => { seen.background = true; } };
  },
};
(0, eval)(fs.readFileSync("web/firebase-messaging-sw.js", "utf8"));
let stopped = false;
let work;
const event = {
  notification: { data: { FCM_MSG: { data } }, close() {} },
  stopImmediatePropagation: () => { stopped = true; },
  waitUntil: (promise) => { work = promise; },
};
for (const handler of handlers) if (!stopped) handler(event);
Promise.resolve(work).then(() => console.log(JSON.stringify(seen)));
''';

Future<Map<String, dynamic>> _tap(
  Map<String, dynamic> data, {
  List<String> tabs = const [],
}) async {
  final run = await Process.run('node', [
    '-e',
    _harness,
    jsonEncode({'tabs': tabs, 'data': data}),
  ]);
  expect(run.exitCode, 0, reason: '${run.stderr}');
  return jsonDecode(run.stdout as String) as Map<String, dynamic>;
}

void main() {
  test('the worker leaves displaying to Firebase', () async {
    final script = File('web/firebase-messaging-sw.js').readAsStringSync();
    expect(script, isNot(contains('showNotification')));
    expect((await _tap({'route': '/'}))['background'], isFalse);
  });

  test('a tap with no tab open opens the page of the push', () async {
    final review = await _tap({'route': '/vocabulary/review'});
    expect(review['opened'], ['/#/vocabulary/review']);
    expect(review['firebaseHandled'], isFalse);

    final word = await _tap({
      'route': '/vocabulary/word-of-day',
      'vocabulary_id': 'a-1',
    });
    expect(word['opened'], ['/#/vocabulary/word-of-day?vocabulary_id=a-1']);

    expect((await _tap({'route': 'https://example.org'}))['opened'], ['/#/']);
    expect((await _tap({}))['opened'], ['/#/']);
  });

  test('a tap with the app open hands the push to that tab', () async {
    final data = {
      'type': 'vocabulary_review_reminder',
      'route': '/vocabulary/review',
    };
    final seen = await _tap(
      data,
      tabs: ['https://app.test/privacy.html', 'https://app.test/#/'],
    );
    expect(seen['opened'], isEmpty);
    expect(seen['posted'], [
      {'type': 'lexilingo-notification-tap', 'data': data},
    ]);
  });
}
