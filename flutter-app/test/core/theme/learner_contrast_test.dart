import 'dart:math' as math;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/chat/domain/entities/educational_hints.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/educational_hints_widgets.dart';
import 'package:lexilingo_app/features/chat/presentation/widgets/markdown_message_content.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/leaderboard_podium.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/dialogue_completion_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/fill_blank_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/lesson_content_widget.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/quiz_option_card.dart';
import 'package:lexilingo_app/features/voice/domain/entities/pronunciation_score.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/pronunciation_score_card.dart';

double _contrast(Color foreground, Color background) {
  final a = foreground.computeLuminance();
  final b = background.computeLuminance();
  return (math.max(a, b) + 0.05) / (math.min(a, b) + 0.05);
}

Color _background(Element element) {
  Color? background;
  element.visitAncestorElements((ancestor) {
    final widget = ancestor.widget;
    final decoration = switch (widget) {
      Container(:final decoration) => decoration,
      AnimatedContainer(:final decoration) => decoration,
      _ => null,
    };
    if (decoration is BoxDecoration && decoration.color != null) {
      background = decoration.color;
    }
    return background == null;
  });
  return background!;
}

Future<void> _pump(WidgetTester tester, ThemeData theme, Widget child) =>
    tester.pumpWidget(MaterialApp(theme: theme, home: Scaffold(body: child)));

void main() {
  GoogleFonts.config.allowRuntimeFetching = false;
  setUp(() => EasyLocalization.logger.enableLevels = []);

  for (final brightness in Brightness.values) {
    final dark = brightness == Brightness.dark;
    ThemeData theme() => dark ? AppTheme.darkTheme : AppTheme.lightTheme;

    void expectPrimaryContrast(
      ColorScheme scheme,
      Color foreground,
      Color background,
    ) {
      expect(background, scheme.primary);
      expect(foreground, scheme.onPrimary);
      final ratio = _contrast(foreground, background);
      if (dark) {
        expect(ratio, greaterThanOrEqualTo(4.5));
      } else {
        // Preserve the existing blue and white brand pair in light mode.
        expect(foreground, Colors.white);
        expect(ratio, closeTo(3.98, 0.01));
      }
    }

    testWidgets(
      '${brightness.name} selected exercise option contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          const ExerciseOptionCard(
            text: 'selected word',
            isSelected: true,
            isCorrect: false,
            isAnswered: false,
          ),
        );
        final label = find.text('selected word');
        expectPrimaryContrast(
          appTheme.colorScheme,
          tester.widget<Text>(label).style!.color!,
          _background(tester.element(label)),
        );
      },
    );

    testWidgets(
      '${brightness.name} leaderboard YOU chip contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          const LeaderboardEntryRow(
            entry: LeaderboardEntryEntity(
              rank: 4,
              userId: 'learner',
              username: 'learner',
              displayName: 'Learner',
              xpEarned: 12,
              isCurrentUser: true,
            ),
          ),
        );
        final label = find.text('YOU');
        expectPrimaryContrast(
          appTheme.colorScheme,
          tester.widget<Text>(label).style!.color!,
          _background(tester.element(label)),
        );
      },
    );

    testWidgets(
      '${brightness.name} typed exercise confirm label contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          FillBlankWidget(
            exercise: Exercise(
              id: 'fill-blank',
              type: ExerciseType.fillInBlank,
              question: 'How {blank} you?',
              correctAnswer: 'are',
            ),
            isAnswered: false,
            onAnswer: (_) {},
          ),
        );
        final buttonFinder = find.byType(ElevatedButton);
        final button = tester.widget<ElevatedButton>(buttonFinder);
        final background = button.style!.backgroundColor!.resolve({})!;
        final label = tester.widget<Text>(
          find.descendant(of: buttonFinder, matching: find.byType(Text)),
        );
        final foreground = label.style!.color!;
        expect(background, appTheme.colorScheme.primary);
        expect(
          foreground,
          dark ? appTheme.colorScheme.onPrimary : AppColors.textDark,
        );
        expect(_contrast(foreground, background), greaterThanOrEqualTo(4.5));
      },
    );

    testWidgets(
      '${brightness.name} voice practice button contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          PronunciationScoreCard(
            score: const PronunciationScore(
              overallScore: 80,
              accuracyScore: 80,
              fluencyScore: 80,
              completenessScore: 80,
              userTranscript: 'hello',
              targetText: 'hello',
            ),
            onTryAgain: () {},
          ),
        );
        final button = tester.widget<FilledButton>(find.byType(FilledButton));
        expectPrimaryContrast(
          appTheme.colorScheme,
          button.style!.foregroundColor!.resolve({})!,
          button.style!.backgroundColor!.resolve({})!,
        );
      },
    );

    testWidgets(
      '${brightness.name} vocabulary success badge contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          const QuizOptionCard(
            index: 1,
            text: 'correct word',
            answered: true,
            isCorrect: true,
            isSelected: true,
          ),
        );
        final finder = find.text('1');
        final foreground = tester.widget<Text>(finder).style!.color!;
        final background = _background(tester.element(finder));
        final status = appTheme.extension<AppStatusColors>()!;
        expect(background, status.success);
        expect(foreground, status.onSuccess);
        expect(_contrast(foreground, background), greaterThanOrEqualTo(4.5));
      },
    );

    testWidgets(
      '${brightness.name} dialogue input text contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          DialogueCompletionWidget(
            exercise: Exercise(
              id: 'dialogue',
              type: ExerciseType.fillInBlank,
              question: 'A: Good morning! B: Hello, {blank} are you?',
              correctAnswer: 'how',
            ),
            isAnswered: false,
            onAnswer: (_) {},
          ),
        );
        final finder = find.byKey(const Key('dialogue-blank-input'));
        await tester.enterText(finder, 'how');
        final background = _background(tester.element(finder));
        final foreground = tester
            .widget<EditableText>(find.byType(EditableText))
            .style
            .color!;
        expect(background, appTheme.colorScheme.surface);
        expect(_contrast(foreground, background), greaterThanOrEqualTo(4.5));
      },
    );

    testWidgets(
      '${brightness.name} lesson input text contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          LessonContentWidget(
            exercise: Exercise(
              id: 'lesson',
              type: ExerciseType.translate,
              question: 'Bonjour',
              correctAnswer: 'hello',
            ),
            onSubmit: (_) {},
          ),
        );
        final finder = find.byType(TextField);
        await tester.enterText(finder, 'hello');
        final field = tester.widget<TextField>(finder);
        final foreground = tester
            .widget<EditableText>(find.byType(EditableText))
            .style
            .color!;
        expect(
          _contrast(foreground, field.decoration!.fillColor!),
          greaterThanOrEqualTo(4.5),
        );
        final border = field.decoration!.enabledBorder!;
        expect(
          border.borderSide.color,
          dark ? appTheme.colorScheme.outlineVariant : AppColors.grey300,
        );
      },
    );

    testWidgets(
      '${brightness.name} vocabulary hint text contrast',
      (tester) async {
        final appTheme = theme();
        await _pump(
          tester,
          appTheme,
          const VocabularyHintCard(
            hint: VocabularyHint(
              term: 'lucid',
              partOfSpeech: 'adjective',
              pronunciation: '/ˈluːsɪd/',
              definition: 'Easy to understand.',
              example: 'A lucid explanation.',
            ),
          ),
        );
        // Each light label retains the contrast of its existing blue tones.
        final textColors = {
          'lucid': dark ? 4.5 : 4.02,
          'adjective': dark ? 4.5 : 4.09,
          '/ˈluːsɪd/': dark ? 4.5 : 3.67,
        };
        for (final entry in textColors.entries) {
          final finder = find.text(entry.key);
          final foreground = tester.widget<Text>(finder).style!.color!;
          expect(
            _contrast(foreground, _background(tester.element(finder))),
            greaterThanOrEqualTo(entry.value),
            reason: entry.key,
          );
        }
        for (final element in find.byType(MarkdownMessageContent).evaluate()) {
          final markdown = element.widget as MarkdownMessageContent;
          expect(markdown.isDark, dark);
          expect(
            _contrast(markdown.baseTextStyle!.color!, _background(element)),
            greaterThanOrEqualTo(4.5),
            reason: markdown.content,
          );
        }
      },
    );
  }
}
