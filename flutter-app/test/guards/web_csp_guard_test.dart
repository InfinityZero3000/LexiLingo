import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/youtube/data/web/inline_script.dart';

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

  test('Cloudflare Web Analytics can load its beacon', () {
    expect(
      enforcedPolicy(),
      matches(
        RegExp(r'script-src [^;]*https://static\.cloudflareinsights\.com[ ;]'),
      ),
    );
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

  String packageRoot(String name) {
    final packages =
        (jsonDecode(File('.dart_tool/package_config.json').readAsStringSync())
                as Map<String, dynamic>)['packages']
            as List;
    return packages.firstWhere((package) => package['name'] == name)['rootUri']
        as String;
  }

  test('the Firebase loader matches the installed FlutterFire plugin', () {
    final root = packageRoot('firebase_core_web');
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
    // The page fetches the same modules ahead of the plugin.
    final page = File('web/index.html').readAsStringSync();
    expect(RegExp(r'firebasejs/([0-9.]+)/').allMatches(page).map((m) => m[1]), [
      version,
      version,
      version,
    ]);
    // The push worker shares the page's token store, so it runs the same SDK.
    final worker = File('web/firebase-messaging-sw.js').readAsStringSync();
    expect(
      RegExp(r'firebasejs/([0-9.]+)/').allMatches(worker).map((m) => m[1]),
      [version, version],
    );
    expect(sources, contains(r'ff_trigger_$windowVar'));
  });

  test('the YouTube player page keeps no inline script', () {
    // Its frame is a srcdoc, which inherits the policy above.
    final page = File.fromUri(
      Uri.parse('${packageRoot('youtube_player_iframe')}/assets/player.html'),
    ).readAsStringSync();
    var code = '';
    final safe = externalizeInlineScript(page, (script) {
      code = script;
      return 'blob:player';
    });
    expect(code, contains('new YT.Player('));
    expect(
      RegExp(r'<script[^>]*>').allMatches(safe).map((tag) => tag[0]).toList(),
      ['<script src="blob:player">'],
    );
    expect(enforcedPolicy(), contains(' blob: '));
  });

  test('no other web plugin brings its own inline script', () {
    // A srcdoc page or an injected <script> body is blocked by the policy, in production only.
    final inline = RegExp(r'srcdoc|script\w*\.(text|innerHTML)\s*=');
    final plugins =
        (jsonDecode(File('.flutter-plugins-dependencies').readAsStringSync())
                as Map<String, dynamic>)['plugins']['web']
            as List;
    expect(plugins, isNotEmpty);
    final builders = plugins
        .where(
          (plugin) => Directory('${plugin['path']}/lib')
              .listSync(recursive: true)
              .whereType<File>()
              .where((file) => file.path.endsWith('.dart'))
              .any((file) => inline.hasMatch(file.readAsStringSync())),
        )
        .map((plugin) => plugin['name'])
        .toList();
    expect(builders, ['firebase_core_web', 'youtube_player_iframe_web']);
  });
}
