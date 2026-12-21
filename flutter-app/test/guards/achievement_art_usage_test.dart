import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('only the achievement mapper addresses bundled badge artwork', () {
    final paths = <String>[];
    final badgePath = RegExp(r'''['"]assets/badges(?:/|['"])''');
    for (final file in Directory(
      'lib',
    ).listSync(recursive: true).whereType<File>()) {
      final path = file.path.replaceAll('\\', '/');
      if (!path.endsWith('.dart') ||
          path == 'lib/features/achievements/data/badge_asset_mapper.dart') {
        continue;
      }
      if (badgePath.hasMatch(file.readAsStringSync())) paths.add(path);
    }
    expect(
      paths,
      isEmpty,
      reason:
          'Use feature icons for actions and resolve earned badges through the achievement mapper.',
    );
  });
}
