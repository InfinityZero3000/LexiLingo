import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('popup observer loads before Flutter starts authentication', () {
    final html = File('web/index.html').readAsStringSync();
    final observer = html.indexOf(
      '<script src="auth_popup_loading.js"></script>',
    );
    final bootstrap = html.indexOf('<script src="flutter_bootstrap.js"');
    expect(observer, greaterThanOrEqualTo(0));
    expect(observer, lessThan(bootstrap));
  });

  test('web shell turns off the browser tap highlight', () {
    final html = File('web/index.html').readAsStringSync();

    expect(
      html,
      matches(
        RegExp(r'html\s*\{\s*-webkit-tap-highlight-color:\s*transparent;'),
      ),
      reason:
          'Without it Chrome paints a blue veil over the full-page flutter-view',
    );
  });

  test(
    'the splash leaves with the first frame, whatever bootstrap is cached',
    () {
      final html = File('web/index.html').readAsStringSync();
      final splash = html.indexOf('<div id="splash"');
      final remover = html.indexOf('<script src="splash.js"></script>');
      final bootstrap = html.indexOf('<script src="flutter_bootstrap.js"');

      expect(splash, greaterThanOrEqualTo(0));
      expect(remover, greaterThan(splash));
      expect(bootstrap, greaterThan(remover));
      expect(html, contains('prefers-reduced-motion: reduce'));

      final script = File('web/splash.js').readAsStringSync();
      expect(script, contains("'flutter-first-frame'"));
      expect(script, contains("getElementById('splash')?.remove()"));
    },
  );

  test('the app never waits for the service worker', () {
    final boot = File('web/flutter_bootstrap.js').readAsStringSync();
    final code = boot.replaceAll(RegExp(r'^\s*//.*$', multiLine: true), '');

    expect(
      code,
      isNot(contains('serviceWorkerSettings')),
      reason: 'Flutter holds the first frame back up to 4 s for the worker',
    );
    expect(code, contains('_flutter.loader.load();'));
    expect(
      code.indexOf('workers.register('),
      greaterThan(code.indexOf("'flutter-first-frame'")),
    );
  });
}
