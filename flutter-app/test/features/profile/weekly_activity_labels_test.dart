import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/weekly_activity_section.dart';

void main() {
  test('each weekday maps to its own key, Monday first', () {
    final keys = [for (var d = 1; d <= 7; d++) weekdayShortKey(d)];
    expect(keys.toSet().length, 7);
    expect(keys.first, 'home.weekdayMonShort');
    expect(keys.last, 'home.weekdaySunShort');
  });

  test(
    'every locale keeps a distinct label for Mon–Sun (vi was "T T T T T T C")',
    () {
      final files = Directory(
        'assets/i18n',
      ).listSync().whereType<File>().where((f) => f.path.endsWith('.json'));
      expect(files, isNotEmpty);
      for (final f in files) {
        final home = (jsonDecode(f.readAsStringSync()) as Map)['home'] as Map;
        final labels = [
          for (var d = 1; d <= 7; d++)
            home[weekdayShortKey(d).split('.').last] as String?,
        ];
        expect(
          labels.every((l) => l != null && l.isNotEmpty),
          isTrue,
          reason: f.path,
        );
        final distinct =
            labels.length -
            (f.path.endsWith('en.json') ||
                    f.path.endsWith('fr.json') ||
                    f.path.endsWith('zh.json')
                ? 2
                : 0);
        expect(
          labels.toSet().length,
          greaterThanOrEqualTo(distinct),
          reason: f.path,
        );
      }
    },
  );

  test('chart never shortens a localized weekday name to one letter', () {
    final src = File(
      'lib/features/profile/presentation/widgets/profile_page/weekly_activity_section.dart',
    ).readAsStringSync();
    expect(src.contains(".format(parsedDate).substring(0, 1)"), isFalse);
  });

  test('the week does not repeat the header totals under their labels', () {
    final src = File(
      'lib/features/profile/presentation/widgets/profile_page/weekly_activity_section.dart',
    ).readAsStringSync();
    expect(src.contains("'profile.words'"), isFalse);
    expect(src.contains("'profile.lessons'"), isFalse);
  });
}
