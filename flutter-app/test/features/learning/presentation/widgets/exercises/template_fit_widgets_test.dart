// What the production audit of 2026-12-02 found on screen: content written for one
// widget and shown by another. Each widget now shows what it was given.
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/dialogue_completion_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/grammar_correction_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/reading_comprehension_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/vocabulary_flashcard_widget.dart';

Exercise _ex(
  String uiType,
  String question,
  List<String>? options,
  String answer,
) => Exercise(
  id: 'e1',
  type: ExerciseType.multipleChoice,
  uiType: uiType,
  question: question,
  options: options,
  correctAnswer: answer,
);

Future<void> _pump(WidgetTester tester, Widget child) =>
    tester.pumpWidget(MaterialApp(home: Scaffold(body: child)));

String _allText(WidgetTester tester) => [
  ...tester
      .widgetList<Text>(find.byType(Text))
      .map((t) => t.data ?? t.textSpan?.toPlainText() ?? ''),
  ...tester
      .widgetList<RichText>(find.byType(RichText))
      .map((r) => r.text.toPlainText()),
].join(' | ');

void main() {
  setUp(() => EasyLocalization.logger.enableLevels = []);

  group('quoted text', () {
    test("an apostrophe inside a word is not a quote", () {
      expect(
        extractQuotedWord(
          "Review this model essay's introduction: 'The essay will discuss remote work.'",
        ),
        'The essay will discuss remote work.',
      );
      expect(
        extractQuotedWord("Original: 'You didn't send the report.'"),
        "You didn't send the report.",
      );
      expect(extractQuotedWord("Look at the word 'kitchen'."), 'kitchen');
    });
  });

  testWidgets(
    'a dialogue with no "B:" line shows one line and no empty second gap',
    (tester) async {
      await _pump(
        tester,
        DialogueCompletionWidget(
          exercise: _ex(
            'dialogue_completion',
            'Complete the message: "Hi Sarah, can I {blank} you?"',
            ['invite', 'see'],
            'invite',
          ),
          onAnswer: (_) {},
          isAnswered: false,
        ),
      );
      expect(_allText(tester), isNot(contains('[_____]')));
    },
  );

  testWidgets(
    'a flashcard holding a sentence shows the question, not "what does it mean"',
    (tester) async {
      await _pump(
        tester,
        VocabularyFlashcardWidget(
          exercise: _ex(
            'vocabulary_flashcard',
            'Complete: "Please don\'t {blank} too many bags; they are heavy."',
            ['carry', 'wait'],
            'carry',
          ),
          onAnswer: (_) {},
          isAnswered: false,
        ),
      );
      final text = _allText(tester);
      expect(text, contains('$kGapText too many bags'));
      expect(text, isNot(contains('lesson.exercise.meaningQuestion')));
      expect(text, isNot(contains('{blank}')));
    },
  );

  testWidgets(
    'a correction or reading item with a gap shows a line, not {blank}',
    (tester) async {
      await _pump(
        tester,
        GrammarCorrectionWidget(
          exercise: _ex(
            'grammar_correction',
            "Correct this: 'I go to work at 8, but I {blank} up at 7.'",
            null,
            'get',
          ),
          onAnswer: (_) {},
          isAnswered: false,
        ),
      );
      expect(
        _allText(tester),
        allOf(contains('I $kGapText up at 7'), isNot(contains('{blank}'))),
      );

      await _pump(
        tester,
        ReadingComprehensionWidget(
          exercise: _ex(
            'reading_comprehension',
            'Read the message. The {blank} is bad today.',
            ['weather', 'bus'],
            'weather',
          ),
          onAnswer: (_) {},
          isAnswered: false,
        ),
      );
      expect(_allText(tester), isNot(contains('{blank}')));
    },
  );
}
