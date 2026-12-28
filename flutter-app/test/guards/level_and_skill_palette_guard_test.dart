import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('CEFR and skill colors come from the shared palettes', () {
    const badgeConsumers = [
      'admin/features/content_lab/presentation/content_lab_screen.dart',
      'admin/features/curriculum/presentation/curriculum_screen.dart',
      'admin/features/grammar/presentation/grammar_tests_screen.dart',
      'admin/features/topics/presentation/topics_screen.dart',
      'admin/features/vocabulary/presentation/vocabulary_screen.dart',
      'course/presentation/screens/category_detail_screen.dart',
      'course/presentation/screens/course_list_screen.dart',
      'games/presentation/screens/games_hub_screen.dart',
      'games/presentation/screens/word_scramble_screen.dart',
      'level/presentation/widgets/level_history_timeline.dart',
      'level/presentation/widgets/level_widgets.dart',
      'news/presentation/screens/news_detail_screen.dart',
      'news/presentation/screens/news_list_screen.dart',
      'news/presentation/screens/news_quiz_screen.dart',
      'vocabulary/presentation/widgets/all_words_view.dart',
      'youtube/presentation/screens/youtube_player_screen.dart',
    ];
    const colorValue =
        r'(?:(?:AppColors|AppColorRoles|Colors|context\.status|'
        r'(?:theme\.)?colorScheme|scheme)\.\w+|Color\()';
    final inlineLevelMap = RegExp(
      r"""['"][abc][12]['"]\s*(?:(?:=>|[:,])\s*(?:return\s+)?)""" + colorValue,
      caseSensitive: false,
    );

    for (final path in badgeConsumers) {
      final source = _withParts(File('lib/features/$path'));
      expect(source, contains(RegExp(r'CefrBadge[.(]')), reason: path);
      expect(source, isNot(contains(inlineLevelMap)), reason: path);
      expect(
        source,
        isNot(contains(RegExp(r'AppColors\.cefr[ABC]\b'))),
        reason: path,
      );
    }

    final labels = File(
      'lib/features/course/presentation/utils/course_labels.dart',
    ).readAsStringSync();
    expect(labels, contains('CefrBadge.foregroundForLevel('));
    expect(labels, isNot(contains(inlineLevelMap)));
    expect(labels, contains('AppColors.skillColors['));

    final courseDetail = File(
      'lib/features/course/presentation/screens/course_detail_screen.dart',
    ).readAsStringSync();
    final inlineSkillMap = RegExp(
      r"""['"](?:grammar|listening|reading|speaking|writing)['"]\s*"""
              r'(?:=>|[:,])\s*(?:\(\s*Icons\.\w+,\s*)?' +
          colorValue,
    );
    expect(courseDetail, contains('courseCategoryColor('));
    expect(courseDetail, isNot(contains(inlineSkillMap)));
    expect(labels, isNot(contains(inlineSkillMap)));

    final practice = File(
      'lib/features/practice/presentation/widgets/practice_lab_models.dart',
    ).readAsStringSync();
    expect(practice, contains('AppColors.skillColors[skill.name]'));
    expect(
      RegExp(r'color: AppColors\.\w+,').allMatches(practice),
      hasLength(1),
    );
  });
}

/// A screen's source together with its `part` files.
String _withParts(File file) {
  final source = file.readAsStringSync();
  final parts = RegExp(r"^part '(.+)';$", multiLine: true)
      .allMatches(source)
      .map((m) => File('${file.parent.path}/${m[1]}').readAsStringSync());
  return [source, ...parts].join('\n');
}
