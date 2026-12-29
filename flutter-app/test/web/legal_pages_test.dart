import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// The public legal pages are static files, because a crawler runs no JavaScript and the web app answers
/// every path with its own shell. They are generated from the strings the in-app pages show; these tests
/// fail when the two drift, and when the SPA rewrite would swallow them.
void main() {
  const langs = ['en', 'vi', 'es', 'fr', 'ja', 'ko', 'zh'];
  const fix = 'run: python3 scripts/build-legal-pages.py';

  Map<String, dynamic> legal(String lang) =>
      (jsonDecode(File('assets/i18n/$lang.json').readAsStringSync())
              as Map<String, dynamic>)['legal']
          as Map<String, dynamic>;

  String plain(String name) => File('web/$name')
      .readAsStringSync()
      .replaceAll(RegExp(r'<style>.*?</style>', dotAll: true), '')
      .replaceAll(RegExp(r'<[^>]+>'), '')
      .replaceAll('&amp;', '&')
      .replaceAll('&lt;', '<')
      .replaceAll('&gt;', '>');

  for (final (file, key, sections) in [
    ('privacy.html', 'privacy', 7),
    ('terms.html', 'terms', 8),
  ]) {
    for (final lang in langs) {
      test('$file carries every $lang section of the in-app page', () {
        final text = plain(file);
        final strings = legal(lang);
        for (var n = 1; n <= sections; n++) {
          expect(text, contains(strings['$key${n}Title']), reason: fix);
          expect(text, contains(strings['$key${n}Body']), reason: fix);
        }
      });
    }
  }

  test('every page names its share image, which link crawlers require', () {
    for (final page in ['privacy', 'terms', 'data-deletion']) {
      expect(
        File('web/$page.html').readAsStringSync(),
        contains('<meta property="og:image" content="https://'),
        reason: fix,
      );
    }
  });

  test('every mail link goes to an address that exists', () {
    for (final page in ['privacy', 'data-deletion']) {
      final links = RegExp(
        'mailto:([^"]*)',
      ).allMatches(File('web/$page.html').readAsStringSync());
      expect(links.map((m) => m[1]).toSet(), {
        'support@lexilingo.me',
      }, reason: fix);
    }
  });

  test('the privacy policy discloses Facebook sign-in', () {
    for (final lang in langs) {
      expect(legal(lang)['privacy4Body'], contains('Facebook'));
    }
    expect(plain('privacy.html'), contains('Facebook'));
  });

  test('the deletion page names the in-app path and a contact', () {
    final text = plain('data-deletion.html');
    for (final lang in langs) {
      final settings =
          (jsonDecode(File('assets/i18n/$lang.json').readAsStringSync())
                  as Map<String, dynamic>)['settings']
              as Map<String, dynamic>;
      expect(
        text,
        contains(
          '${settings['title']} → ${settings['account']} → ${settings['delete_account']}',
        ),
        reason: lang,
      );
    }
    final email = RegExp(
      r'[\w.+-]+@[\w-]+\.[\w.-]+\w',
    ).firstMatch(legal('en')['privacy7Body'] as String)!.group(0)!;
    expect(text, contains(email));
  });

  // flutter-app/vercel.json is the live config (its headers are what www answers with); the
  // root copy must agree.
  for (final path in ['vercel.json', '../vercel.json']) {
    test('the SPA rewrite in $path leaves the static files alone', () {
      final config =
          jsonDecode(File(path).readAsStringSync()) as Map<String, dynamic>;
      final source =
          ((config['rewrites'] as List).first as Map<String, dynamic>)['source']
              as String;
      final rewritten = RegExp('^$source\$');
      for (final file in [
        'privacy.html',
        'terms.html',
        'data-deletion.html',
        'sitemap.xml',
        'robots.txt',
        '.well-known/security.txt',
      ]) {
        expect(rewritten.hasMatch('/$file'), isFalse, reason: file);
      }
      expect(rewritten.hasMatch('/learn/lesson/3'), isTrue);
      expect(rewritten.hasMatch('/referral/ABCD1234'), isTrue);
    });
  }

  test('the sitemap lists only pages that exist, on www', () {
    final sitemap = File('web/sitemap.xml').readAsStringSync();
    final locs = RegExp(
      r'<loc>([^<]+)</loc>',
    ).allMatches(sitemap).map((m) => m.group(1)!).toList();
    expect(locs, isNotEmpty);
    for (final loc in locs) {
      final uri = Uri.parse(loc);
      expect(uri.host, 'www.lexilingo.me', reason: loc);
      final path = uri.path == '/' ? 'index.html' : uri.path.substring(1);
      expect(File('web/$path').existsSync(), isTrue, reason: loc);
    }
    expect(
      File('web/robots.txt').readAsStringSync(),
      contains('Sitemap: https://www.lexilingo.me/sitemap.xml'),
    );
  });
}
