import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/news/data/repositories/news_repository.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';
import 'package:lexilingo_app/features/news/presentation/screens/news_quiz_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _article = NewsArticle(
  id: 'a1',
  title: 'How forests survive a changing climate',
);
const _quiz = NewsQuiz(
  questions: [
    QuizQuestion(
      id: 1,
      type: 'reading',
      question: 'Which colour was mentioned?',
      options: ['Red', 'Blue'],
    ),
    QuizQuestion(
      id: 2,
      type: 'vocabulary',
      question: 'Which animal was rescued?',
      options: ['Cat', 'Dog'],
    ),
  ],
  totalQuestions: 99, // Stale metadata must not prevent submitting two answers.
  xpReward: 30,
  quizKey: 'news:quiz:v4:a1',
);

Map<String, dynamic> _receipt({bool replay = false}) => {
  'score': 1,
  'total': 2,
  'xp_awarded': 17,
  'already_completed': replay,
  'results': [
    {
      'question_id': '2',
      'selected_index': 1,
      'correct_index': 1,
      'correct': true,
      'explanation': 'A dog was rescued.',
    },
    {
      'question_id': '1',
      'selected_index': 0,
      'correct_index': 1,
      'correct': false,
      'explanation': 'The writer mentioned blue.',
    },
  ],
};

class _Repository extends NewsRepository {
  final sent = <Map<int, int>>[];
  final pending = <Completer<Map<String, dynamic>>>[];

  @override
  Future<NewsQuiz?> getQuiz(String articleId, {NewsArticle? article}) async =>
      _quiz;

  @override
  Future<Map<String, dynamic>> completeQuiz({
    required String quizKey,
    required Map<int, int> answers,
    String? cefrLevel,
  }) {
    sent.add(Map.of(answers));
    final request = Completer<Map<String, dynamic>>();
    pending.add(request);
    return request.future;
  }
}

class _Mistakes extends Fake implements MistakeNotebookRepository {
  final entries = <MistakeNotebookEntry>[];

  Completer<void>? pause;
  @override
  Future<void> saveMistake(MistakeNotebookEntry entry) async {
    entries.add(entry);
    if (pause != null) await pause!.future;
  }
}

Future<void> _pump(WidgetTester tester, NewsProvider provider) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(1366, 900);
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: provider,
      child: const MaterialApp(home: NewsQuizScreen(article: _article)),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  late _Repository repository;
  late _Mistakes mistakes;
  late NewsProvider provider;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    repository = _Repository();
    mistakes = _Mistakes();
    provider = NewsProvider(
      repository: repository,
      mistakeRepository: mistakes,
    );
  });
  tearDown(() => provider.dispose());

  for (final fail in [false, true]) {
    test(
      'late ${fail ? "failure" : "grade"} after reset leaves a new attempt untouched',
      () async {
        Future<void> answer() async {
          await provider.loadQuiz(_article.id);
          provider.answerQuestion(1, 0);
          provider.answerQuestion(2, 1);
        }

        await answer();
        final oldRequest = provider.submitQuiz();
        provider.resetQuiz();
        await answer();
        provider.answerQuestion(1, 1);
        final currentRequest = provider.submitQuiz();
        if (fail) {
          repository.pending.first.completeError(Exception('offline'));
        } else {
          repository.pending.first.complete(_receipt());
        }
        await oldRequest;
        expect(provider.isSubmittingQuiz, isTrue);
        expect(provider.quizSubmitted, isFalse);
        expect(provider.quizError, isNull);
        expect(provider.quizXpAwarded, 0);
        expect(provider.answers, {1: 1, 2: 1});
        expect(mistakes.entries, isEmpty);
        repository.pending.last.complete(_receipt(replay: true));
        await currentRequest;
        expect(provider.quizSubmitted, isTrue);
        expect(provider.isSubmittingQuiz, isFalse);
        expect(provider.answers, {1: 0, 2: 1});
        expect(provider.quizXpAwarded, 0);
        expect(mistakes.entries, isEmpty);
      },
    );
  }

  test(
    'writes wrong answers in sequence even when leaving the review',
    () async {
      mistakes.pause = Completer<void>();
      await provider.loadQuiz(_article.id);
      provider.answerQuestion(1, 0);
      provider.answerQuestion(2, 0);
      final pending = provider.submitQuiz();
      final receipt = _receipt();
      (receipt['results'] as List).first.addAll({
        'selected_index': 0,
        'correct': false,
      });
      repository.pending.single.complete(receipt);
      await pending;
      expect(mistakes.entries.single.selectedAnswer, 'Red');
      provider.resetQuiz();
      mistakes.pause!.complete();
      await Future<void>.delayed(Duration.zero);
      expect(mistakes.entries.last.selectedAnswer, 'Cat');
    },
  );

  test('unknown or out-of-range answers cannot unlock submission', () async {
    await provider.loadQuiz(_article.id);
    provider.answerQuestion(1, 0);
    provider.answerQuestion(2, 2);
    provider.answerQuestion(3, 0);
    expect(provider.answers, {1: 0});
    await provider.submitQuiz();
    expect(repository.sent, isEmpty);
  });
  testWidgets('answers survive a phone resize and review shows only new XP', (
    tester,
  ) async {
    await _pump(tester, provider);
    final title = find.text(_article.title);
    final question = find.text(_quiz.questions.first.question);
    final submit = find.text('newsQuiz.submitAnswers');
    final explanation = find.text('The writer mentioned blue.');
    expect(provider.quizTotal, 2);
    expect(find.text('0/2'), findsOneWidget);
    expect(find.byType(ChoiceChip), findsNWidgets(2));
    expect(
      tester.getTopRight(title).dx,
      lessThan(tester.getTopLeft(question).dx),
    );
    await tester.tap(find.text('Red'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
      isNull,
    );

    for (final size in [const Size(844, 390), const Size(320, 568)]) {
      tester.view.physicalSize = size;
      tester.platformDispatcher.textScaleFactorTestValue = size.width == 320
          ? 2
          : 1;
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('1/2'), findsOneWidget);
      expect(find.byType(ChoiceChip), findsNothing);
      expect(
        tester.getBottomLeft(title).dy,
        lessThan(tester.getTopLeft(question).dy),
      );
    }
    await tester.ensureVisible(find.text('Dog'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dog'));
    await tester.pumpAndSettle();
    expect(find.text('2/2'), findsOneWidget);
    await tester.ensureVisible(submit);
    await tester.pumpAndSettle();
    await tester.tap(submit);
    await tester.pump();
    provider.answerQuestion(1, 1);
    await provider.submitQuiz();
    expect(repository.sent.single, {1: 0, 2: 1});
    expect(provider.answers, {1: 0, 2: 1});
    expect(explanation, findsNothing);
    repository.pending.single.complete(_receipt());
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(provider.quizScore, 1);
    expect(find.text('+17 XP'), findsOneWidget);
    expect(find.text('+30 XP'), findsNothing);
    expect(mistakes.entries.single.selectedAnswer, 'Red');
    expect(mistakes.entries.single.correctAnswer, 'Blue');
    expect(
      tester.getBottomLeft(title).dy,
      lessThan(tester.getTopLeft(explanation).dy),
    );

    tester.view.physicalSize = const Size(1366, 900);
    tester.platformDispatcher.textScaleFactorTestValue = 1;
    await tester.pumpAndSettle();
    expect(
      tester.getTopRight(title).dx,
      lessThan(tester.getTopLeft(explanation).dx),
    );
    // The API reuses the original answers for a cached quiz. Reopening
    // the article can replay them but cannot start a fresh graded attempt.
    expect(find.text('newsQuiz.retry'), findsNothing);
    expect(find.text('newsQuiz.done'), findsOneWidget);
    await provider.loadQuiz(_article.id);
    await tester.pumpAndSettle();
    expect(provider.quizXpAwarded, 0);
    expect(provider.answers, isEmpty);
    expect(explanation, findsNothing);
    await tester.tap(find.text('Blue'));
    await tester.tap(find.text('Cat'));
    await tester.pumpAndSettle();
    await tester.tap(submit);
    expect(repository.sent.last, {1: 1, 2: 0});
    repository.pending.last.complete(_receipt(replay: true));
    await tester.pumpAndSettle();
    expect(find.text('Red'), findsOneWidget);
    expect(find.text('Dog'), findsOneWidget);
    expect(find.text('Cat'), findsNothing);
    expect(find.textContaining('XP'), findsNothing);
    expect(mistakes.entries, hasLength(1));
  });
}
