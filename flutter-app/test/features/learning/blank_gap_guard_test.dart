import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/fill_blank_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/multiple_choice_widget.dart';

Exercise _ex(String answer, {List<String>? options}) => Exercise(
  id: 'e-$answer',
  type: ExerciseType.fillInBlank,
  uiType: 'fill_blank',
  phase: 'pre_task',
  question: "Complete the sentence: 'We {blank} in a big city.'",
  options: options,
  correctAnswer: answer,
  explanation: '',
);

Future<void> _pump(WidgetTester tester, Widget child) async {
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: child)));
  await tester.pump();
}

Iterable<String> _texts(WidgetTester tester) =>
    tester.widgetList<Text>(find.byType(Text)).map((t) => t.data ?? '');

void main() {
  setUpAll(() {
    EasyLocalization.logger.enableBuildModes = [];
  });

  group('a blank never shows how long the answer is', () {
    for (final answer in ['live', 'a', 'has gone', 'extraordinarily', '']) {
      testWidgets('typed fill blank, answer "$answer"', (tester) async {
        await _pump(
          tester,
          FillBlankWidget(
            exercise: _ex(answer),
            onAnswer: (_) {},
            isAnswered: false,
          ),
        );
        expect(find.byKey(const Key('exercise-blank-line')), findsOneWidget);
        expect(
          _texts(tester).where((t) => RegExp(r'_{2,}').hasMatch(t)),
          isEmpty,
        );
      });
    }

    testWidgets('multiple choice uses the same blank widget', (tester) async {
      await _pump(
        tester,
        MultipleChoiceWidget(
          exercise: _ex('live', options: ['live', 'lives', 'lived', 'living']),
          onAnswer: (_) {},
          isAnswered: false,
        ),
      );
      expect(find.byKey(const Key('exercise-blank-line')), findsOneWidget);
    });

    test('text gaps are one fixed token, whatever the question', () {
      expect(showGaps('A {blank} b'), 'A $kGapText b');
      expect(kGapText.contains('_'), isFalse);
    });
  });

  test('no exercise template builds a blank from the answer', () {
    final dir = Directory(
      'lib/features/learning/presentation/widgets/exercises',
    );
    final offenders = <String>[];
    for (final f in dir.listSync().whereType<File>()) {
      if (!f.path.endsWith('.dart')) continue;
      final lines = f.readAsLinesSync();
      for (var i = 0; i < lines.length; i++) {
        final l = lines[i];
        final derivesFromAnswer =
            RegExp(r"'_'\s*\*|List\.generate\([^)]*'_'|\bw\.length\b").hasMatch(l);
        final literalRun = RegExp(r"""['"]_{2,}['"]""").hasMatch(l);
        if (derivesFromAnswer || literalRun) {
          offenders.add('${f.path}:${i + 1}: ${l.trim()}');
        }
      }
    }
    expect(
      offenders,
      isEmpty,
      reason:
          'Use ExerciseBlankLine / kGapText (exercise_chrome.dart); a run of underscores implies an answer length.\n${offenders.join('\n')}',
    );
  });
}
