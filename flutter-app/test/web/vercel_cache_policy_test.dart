import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  // Only names that change with the bytes may be cached as immutable.
  test('only content-hashed files skip revalidation', () async {
    final config =
        jsonDecode(await File('vercel.json').readAsString())
            as Map<String, dynamic>;
    final headers = config['headers'] as List<dynamic>;
    final cacheRules = <Map<String, dynamic>>[];

    for (final rule in headers.cast<Map<String, dynamic>>()) {
      for (final header
          in (rule['headers'] as List<dynamic>).cast<Map<String, dynamic>>()) {
        if (header['key'] == 'Cache-Control') {
          cacheRules.add({'source': rule['source'], ...header});
        }
      }
    }

    expect(cacheRules, [
      {'source': '/(.*)', 'key': 'Cache-Control', 'value': 'no-cache'},
      // Pages opened from an emailed link carry a one-time token: never stored.
      {
        'source': '/(verify-email|reset-password)?',
        'key': 'Cache-Control',
        'value': 'no-store',
      },
      {
        'source': r'/main\.dart\.js_([0-9]+)\.([0-9a-f]{32})\.part\.js',
        'key': 'Cache-Control',
        'value': 'public, max-age=31536000, immutable',
      },
      {
        'source': r'/splash/(.*)\.([0-9a-f]{12})\.(mp4|webp)',
        'key': 'Cache-Control',
        'value': 'public, max-age=31536000, immutable',
      },
      {
        'source': r'/assets/(.*)\.([0-9a-f]{12})\.(ttf|otf)',
        'key': 'Cache-Control',
        'value': 'public, max-age=31536000, immutable',
      },
    ]);
    final pinned = RegExp(cacheRules[2]['source'] as String);
    expect(
      pinned.hasMatch(
        '/main.dart.js_15.0123456789abcdef0123456789abcdef.part.js',
      ),
      isTrue,
    );
    for (final path in [
      '/main.dart.js',
      '/main.dart.js_15.part.js',
      '/main.dart.js_15.abc.part.js',
      '/flutter_bootstrap.js',
      '/flutter_service_worker.js',
    ]) {
      expect(pinned.hasMatch(path), isFalse, reason: path);
    }
  });

  test('every page carries the anti-framing and no-sniff headers', () async {
    final config =
        jsonDecode(await File('vercel.json').readAsString())
            as Map<String, dynamic>;
    final rule = (config['headers'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((r) => r['source'] == '/(.*)');
    final byKey = {
      for (final h
          in (rule['headers'] as List<dynamic>).cast<Map<String, dynamic>>())
        h['key']: h['value'],
    };

    // Tokens live in localStorage on the web, so the page must not be framed.
    expect(byKey['X-Frame-Options'], 'DENY');
    expect(byKey['X-Content-Type-Options'], 'nosniff');
    // Speaking practice needs the microphone.
    expect(byKey['Permissions-Policy'], contains('microphone=(self)'));
    // Nearby learners asks the browser for a position.
    expect(byKey['Permissions-Policy'], contains('geolocation=(self)'));
    expect(
      byKey['Content-Security-Policy-Report-Only'],
      contains("frame-ancestors 'none'"),
    );
    // Vercel's toolbar frames vercel.live on deployments a team member opens.
    expect(
      byKey['Content-Security-Policy-Report-Only'],
      matches(RegExp(r'frame-src [^;]*https://vercel\.live')),
    );
  });
}
