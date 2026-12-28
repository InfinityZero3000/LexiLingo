import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Web session tokens are readable by any script that runs on the page, so the
/// enforced policy decides which scripts can run at all.
void main() {
  String enforcedPolicy() {
    final config =
        jsonDecode(File('vercel.json').readAsStringSync())
            as Map<String, dynamic>;
    final page = (config['headers'] as List).firstWhere(
      (block) => block['source'] == '/(.*)',
    );
    return (page['headers'] as List).firstWhere(
          (header) => header['key'] == 'Content-Security-Policy',
        )['value']
        as String;
  }

  test('scripts are limited to an allowlist without inline or eval', () {
    final scripts = enforcedPolicy()
        .split(';')
        .map((directive) => directive.trim())
        .firstWhere((directive) => directive.startsWith('script-src '));
    expect(scripts, isNot(contains("'unsafe-inline'")));
    expect(scripts, isNot(contains("'unsafe-eval'")));
    expect(scripts.split(' '), isNot(contains('https:')));
    expect(scripts.split(' '), isNot(contains('*')));
  });

  test('index.html has no inline script the policy would block', () {
    final html = File('web/index.html').readAsStringSync();
    for (final tag in RegExp(r'<script[^>]*>').allMatches(html)) {
      expect(tag[0], contains('src='));
    }
    expect(
      html.indexOf('firebase_loader.js'),
      lessThan(html.indexOf('flutter_bootstrap.js')),
    );
  });

  test('the Firebase loader matches the installed FlutterFire plugin', () {
    final packages =
        (jsonDecode(File('.dart_tool/package_config.json').readAsStringSync())
                as Map<String, dynamic>)['packages']
            as List;
    final root = Uri.parse(
      packages.firstWhere(
            (package) => package['name'] == 'firebase_core_web',
          )['rootUri']
          as String,
    );
    final sources = Directory.fromUri(Uri.parse('$root/lib/'))
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'))
        .map((file) => file.readAsStringSync())
        .join('\n');
    final version = RegExp(
      "supportedFirebaseJsSdkVersion = '([0-9.]+)'",
    ).firstMatch(sources)![1];
    final loader = File('web/firebase_loader.js').readAsStringSync();
    expect(loader, contains("VERSION = '$version'"));
    expect(sources, contains(r'ff_trigger_$windowVar'));
  });
}
