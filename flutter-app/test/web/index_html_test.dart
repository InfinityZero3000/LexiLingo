import 'dart:io';

import 'package:crypto/crypto.dart';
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

  test('the splash is up before the app and leaves without its help', () {
    final html = File('web/index.html').readAsStringSync();
    final splash = html.indexOf('<div id="splash"');
    final player = html.indexOf('<script src="splash.js"></script>');
    final bootstrap = html.indexOf('<script src="flutter_bootstrap.js"');

    expect(splash, greaterThanOrEqualTo(0));
    expect(player, greaterThan(splash));
    expect(bootstrap, greaterThan(player));
    expect(html, contains('prefers-reduced-motion: reduce'));

    final script = File('web/splash.js').readAsStringSync();
    expect(script, contains('else release();'), reason: 'an older cached app');
    expect(script, contains('setTimeout(release, MAX_HOLD_MS)'));
    expect(script, contains('prefers-reduced-motion: reduce'));
    expect(script, contains('video.play().catch(showStill)'));
  });

  test('splash files are cached forever, so each is named by its content', () {
    final script = File('web/splash.js').readAsStringSync();
    final used = RegExp(
      r"'(splash/[a-z]+\.([0-9a-f]{12})\.(?:mp4|webp))'",
    ).allMatches(script).toList();
    expect(used, hasLength(6));
    for (final file in used) {
      final bytes = File('web/${file[1]}').readAsBytesSync();
      expect('${sha256.convert(bytes)}', startsWith(file[2]!));
      expect(bytes.length, lessThan(300 * 1024), reason: file[1]);
    }
    expect(Directory('web/splash').listSync(), hasLength(used.length));
    expect(
      File('vercel.json').readAsStringSync(),
      contains(r'/splash/(.*)\\.([0-9a-f]{12})\\.(mp4|webp)'),
    );
  });

  test('only a signed-in learner preloads the main screen', () {
    final splash = File('web/splash.js').readAsStringSync();
    expect(splash, contains("localStorage.getItem('flutter.access_token')"));
    expect(splash, contains("'learner' in link.dataset && !learner"));
    expect(
      File(
        'lib/features/auth/data/datasources/token_storage.dart',
      ).readAsStringSync(),
      contains("_accessTokenKey = 'access_token'"),
    );
  });

  test('preloads point at files the build has', () {
    final html = File('web/index.html').readAsStringSync();
    final assets = RegExp(
      r'data-rel="preload" as="fetch" crossorigin href="assets/(assets/[^"]+)"',
    ).allMatches(html).map((m) => m[1]!).toList();
    expect(assets, contains('assets/i18n/vi.json'));
    // Started together with main.dart.js they delayed it by a second.
    expect(
      RegExp(r'<link rel="(?:module)?preload"').allMatches(html).length,
      1,
    );
    for (final asset in assets) {
      // prod_config is written by the deploy.
      if (asset != 'assets/env/prod_config') {
        expect(File(asset).existsSync(), isTrue, reason: asset);
      }
    }
  });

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
