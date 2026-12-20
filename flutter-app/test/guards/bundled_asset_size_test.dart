import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

/// A bundled image is a download on the web and decoded memory everywhere.
/// 1024px badges shown at 64dp once made the profile fetch 18MB.
const _limits = {'assets/badges/': 120 * 1024, 'assets/shop/': 60 * 1024};
const _defaultLimit = 400 * 1024;

/// Over the limit, with why that is acceptable today.
const _allowed = <String, String>{};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'runtime motion assets fit in 1 MiB and exclude design sources',
    () async {
      final manifest = await AssetManifest.loadFromAssetBundle(rootBundle);
      final assets = manifest.listAssets();
      expect(
        assets.where((path) => path.startsWith('design-sources/')),
        isEmpty,
      );
      for (final name in ['Fire', 'Flame', 'Live Love Learn', 'Welcome']) {
        expect(
          File('design-sources/animation/$name.json').existsSync(),
          isTrue,
        );
        expect(assets, isNot(contains('animation/$name.json')));
      }

      final motion = assets.where((path) => path.startsWith('animation/'));
      expect(
        motion,
        containsAll([
          'animation/word-saved.json',
          'animation/word-mastered.json',
          'animation/deck-complete.json',
          'animation/daily-goal-complete.json',
          'animation/mistakes-cleared.json',
          'animation/lesson-complete.json',
          'animation/rank-rise.json',
          'animation/badge-unlock.json',
          'animation/use-reveal_hint.json',
        ]),
      );
      var bytes = 0;
      for (final path in motion) {
        final size = (await rootBundle.load(path)).lengthInBytes;
        expect(size, greaterThan(0), reason: path);
        bytes += size;
      }
      expect(bytes, lessThanOrEqualTo(1024 * 1024));
    },
  );

  final dirs = RegExp(
    r'^\s+- ((?:assets|animation)/\S*/)$',
    multiLine: true,
  ).allMatches(File('pubspec.yaml').readAsStringSync()).map((m) => m.group(1)!);

  test('bundled assets stay small enough to download on the web', () {
    expect(dirs, contains('assets/badges/'));
    final heavy = <String>[];
    for (final dir in dirs) {
      for (final file in Directory(dir).listSync().whereType<File>()) {
        final limit = _limits[dir] ?? _defaultLimit;
        if (file.lengthSync() > limit && !_allowed.containsKey(file.path)) {
          heavy.add('${file.path}: ${file.lengthSync() ~/ 1024}KB');
        }
      }
    }

    expect(heavy, isEmpty, reason: 'resize to the shown size, or use WebP');
  });
}
