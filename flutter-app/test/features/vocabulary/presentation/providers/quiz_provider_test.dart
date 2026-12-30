import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/quiz_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/quiz_option_card.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/quiz_question_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_due_vocabulary_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/submit_review_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/quiz_provider.dart';

VocabularyItemEntity _item(String id, String word, String definition) =>
    VocabularyItemEntity(
      id: id,
      word: word,
      definition: definition,
      translation: {
        'examples': ['We discussed the word $word today.'],
      },
      partOfSpeech: 'noun',
      difficultyLevel: 'B1',
      createdAt: DateTime.utc(2026, 6, 8),
    );

UserVocabularyEntity _userVocab(
  String id,
  String vocabId, {
  VocabularyItemEntity? item,
}) => UserVocabularyEntity(
  id: id,
  userId: 'user-1',
  vocabularyId: vocabId,
  item: item,
  status: VocabularyStatus.reviewing,
  nextReviewDate: DateTime.utc(2026, 6, 8),
  addedAt: DateTime.utc(2026, 6, 1),
);

class _FakeQuizRepository extends Fake implements VocabularyRepository {
  final List<UserVocabularyEntity> due;
  final Map<String, VocabularyItemEntity> items;
  final List<VocabularyItemEntity> pool;
  final detailReads = <String>[];
  int poolReads = 0;
  Completer<void>? poolGate;
  Completer<void>? submitGate;

  /// Records each submitted review as (userVocabularyId, quality).
  final List<(String, ReviewQuality)> submissions = [];

  _FakeQuizRepository({
    required this.due,
    required this.items,
    required this.pool,
  });

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDueVocabulary({
    int limit = 20,
  }) async => Right(due);

  @override
  Future<Either<Failure, VocabularyItemEntity>> getVocabularyItem(
    String vocabularyId,
  ) async {
    detailReads.add(vocabularyId);
    final item = items[vocabularyId];
    return item == null ? const Left(NotFoundFailure()) : Right(item);
  }

  bool failSubmit = false;
  List<UserVocabularyEntity> deckItems = [];
  List<VocabularyItemEntity> study = [];
  List<UserVocabularyEntity> collection = [];
  final List<String> addedToCollection = [];

  @override
  Future<Either<Failure, List<VocabularyItemEntity>>> getStudyWords({
    String? tag,
    int limit = 20,
  }) async => Right(study);

  @override
  Future<Either<Failure, List<VocabularyItemEntity>>> getVocabularyItems({
    String? courseId,
    String? lessonId,
    String? difficultyLevel,
    String? tag,
    String? search,
    bool excludeBasic = false,
    int limit = 50,
    int offset = 0,
  }) async {
    poolReads++;
    await poolGate?.future;
    return Right(pool);
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDeckItems(
    String deckId,
  ) async => Right(deckItems);

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getUserCollection({
    VocabularyStatus? status,
    int limit = 50,
    int offset = 0,
  }) async => Right(collection);

  @override
  Future<Either<Failure, UserVocabularyEntity>> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    addedToCollection.add(vocabularyId);
    return Right(_userVocab('uv-$vocabularyId', vocabularyId));
  }

  @override
  Future<Either<Failure, ReviewResultEntity>> submitReview(
    String userVocabularyId,
    ReviewQuality quality, {
    int? timeSpentMs,
    String? reviewId,
  }) async {
    submissions.add((userVocabularyId, quality));
    await submitGate?.future;
    if (failSubmit) return const Left(ServerFailure('offline'));
    return Right(
      ReviewResultEntity(
        userVocabularyId: userVocabularyId,
        quality: quality,
        xpEarned: 10,
        newEaseFactor: 2.5,
        newInterval: 3,
        newRepetitions: 2,
        nextReviewDate: DateTime.utc(2026, 6, 11),
        reviewedAt: DateTime.utc(2026, 6, 8),
      ),
    );
  }
}

QuizProvider _build(_FakeQuizRepository repo) => QuizProvider(
  getDueVocabularyUseCase: GetDueVocabularyUseCase(repo),
  submitReviewUseCase: SubmitReviewUseCase(repo),
  vocabularyRepository: repo,
);

void main() {
  group('QuizProvider', () {
    late _FakeQuizRepository repo;

    setUp(() {
      final w1 = _item('v1', 'serene', 'calm, peaceful, and untroubled');
      final w2 = _item('v2', 'candid', 'truthful and straightforward');
      final fillers = [
        _item('v3', 'lucid', 'expressed clearly; easy to understand'),
        _item('v4', 'frugal', 'sparing or economical with money'),
        _item('v5', 'vivid', 'producing powerful, clear images'),
      ];
      repo = _FakeQuizRepository(
        due: [_userVocab('uv1', 'v1'), _userVocab('uv2', 'v2')],
        items: {'v1': w1, 'v2': w2},
        pool: [w1, w2, ...fillers],
      );
    });

    testWidgets(
      'both quiz directions hide examples until answered and preserve the choice on resize',
      (tester) async {
        repo.due.removeLast();
        final provider = _build(repo);
        addTearDown(provider.dispose);
        tester.view.physicalSize = const Size(1366, 850);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        await tester.pumpWidget(
          ChangeNotifierProvider.value(
            value: provider,
            child: const MaterialApp(home: QuizReviewScreen()),
          ),
        );
        await tester.pumpAndSettle();
        final options = find.byType(QuizOptionCard);
        final progress = find.byType(LinearProgressIndicator);
        final first = provider.currentQuestion!;
        final example = find.text(first.card.vocabularyItem.examples.single);
        final prompt = find.text(first.prompt);
        expect(
          tester.getTopLeft(options.first).dx,
          greaterThan(tester.getTopRight(prompt).dx),
        );
        expect(example, findsNothing);
        expect(tester.widget<LinearProgressIndicator>(progress).value, 0);
        final wrong = first.options.indexWhere((option) => !option.isCorrect);
        await tester.tap(options.at(wrong));
        await tester.tap(options.at(first.correctIndex!));
        await tester.pumpAndSettle();
        expect(provider.selectedIndex, wrong);
        expect(example, findsOneWidget);
        expect(tester.widget<LinearProgressIndicator>(progress).value, .5);
        expect(repo.submissions, isEmpty);

        for (final size in [const Size(844, 390), const Size(320, 568)]) {
          tester.view.physicalSize = size;
          if (size.width == 320) {
            tester.platformDispatcher.textScaleFactorTestValue = 2;
          }
          await tester.pumpAndSettle();
          expect(
            tester.getTopLeft(options.first).dy,
            greaterThan(tester.getBottomLeft(prompt).dy),
          );
          expect(provider.selectedIndex, wrong);
          expect(tester.takeException(), isNull);
        }
        final advance = find.text('vocabQuiz.continueLabel');
        await tester.ensureVisible(advance);
        await tester.pumpAndSettle();
        await tester.tap(advance);
        await tester.pumpAndSettle();
        final second = provider.currentQuestion!;
        expect(second.direction, isNot(first.direction));
        expect(provider.selectedIndex, isNull);
        expect(example, findsNothing);
        expect(tester.getTopLeft(find.text(second.prompt)).dy, greaterThan(0));
        expect(tester.widget<LinearProgressIndicator>(progress).value, .5);
        final correct = options.at(second.correctIndex!);
        await tester.ensureVisible(correct);
        await tester.pumpAndSettle();
        await tester.tap(correct);
        await tester.pumpAndSettle();
        expect(example, findsOneWidget);
        expect(tester.widget<LinearProgressIndicator>(progress).value, 1);
        expect(repo.submissions, hasLength(1));
        expect(tester.takeException(), isNull);
      },
    );

    test(
      'embedded quiz words still fetch distractors and submit once per word',
      () async {
        repo.due
          ..clear()
          ..addAll([
            for (final item in repo.items.values)
              _userVocab('uv-${item.id}', item.id, item: item),
          ]);
        final provider = _build(repo);
        addTearDown(provider.dispose);
        await provider.startQuizSession();

        expect(repo.detailReads, isEmpty);
        expect(repo.poolReads, 1);
        expect(provider.totalQuestions, 4);
        while (provider.currentQuestion != null) {
          final q = provider.currentQuestion!;
          expect(q.options.map((o) => o.text).toSet(), hasLength(4));
          provider.answer(q.correctIndex!);
          provider.next();
        }
        await provider.finishPending();
        expect(
          repo.submissions,
          unorderedEquals([
            ('uv-v1', ReviewQuality.easy),
            ('uv-v2', ReviewQuality.easy),
          ]),
        );
        expect(provider.totalXpEarned, 20);
      },
    );

    test('generates two-directional questions for each due word', () async {
      final provider = _build(repo);
      await provider.startQuizSession();

      expect(provider.errorMessage, isNull);
      // 2 words × 2 directions
      expect(provider.totalQuestions, 4);

      final directions = <QuizDirection>{};
      final wordIds = <String>{};
      while (provider.currentQuestion != null) {
        final q = provider.currentQuestion!;
        directions.add(q.direction);
        wordIds.add(q.card.userVocabulary.id);
        expect(q.options.length, greaterThanOrEqualTo(2));
        expect(q.options.where((o) => o.isCorrect).length, 1);
        provider.answer(q.correctIndex!);
        provider.next();
      }
      await provider.finishPending();

      expect(directions, {
        QuizDirection.termToMeaning,
        QuizDirection.meaningToTerm,
      });
      expect(wordIds, {'uv1', 'uv2'});
      provider.dispose();
    });

    test('correct answers map a word to easy quality and award XP', () async {
      final provider = _build(repo);
      await provider.startQuizSession();

      while (provider.currentQuestion != null) {
        final correct = provider.currentQuestion!.correctIndex!;
        provider.answer(correct);
        provider.next();
      }
      await provider.finishPending();

      // One review submitted per word, both fully correct → easy(4)
      expect(repo.submissions.length, 2);
      expect(
        repo.submissions.map((s) => s.$2).toList(),
        everyElement(ReviewQuality.easy),
      );
      expect(provider.totalXpEarned, 20);
      expect(provider.wordsMastered, 2);
      provider.dispose();
    });

    test('a partially-correct word maps to good quality', () async {
      final provider = _build(repo);
      await provider.startQuizSession();

      var wrongedUv2 = false;
      while (provider.currentQuestion != null) {
        final q = provider.currentQuestion!;
        final correct = q.correctIndex!;
        final isUv2 = q.card.userVocabulary.id == 'uv2';
        if (isUv2 && !wrongedUv2) {
          wrongedUv2 = true;
          provider.answer((correct + 1) % q.options.length); // wrong
        } else {
          provider.answer(correct);
        }
        provider.next();
      }
      await provider.finishPending();

      final byWord = {for (final s in repo.submissions) s.$1: s.$2};
      expect(byWord['uv1'], ReviewQuality.easy);
      expect(byWord['uv2'], ReviewQuality.good);
      expect(provider.wordsMastered, 1);
      provider.dispose();
    });

    for (final (count, lastGap) in [(8, 5), (4, 4), (2, 2)]) {
      test('a word is finished soon after it starts ($count words)', () async {
        final words = [
          for (var i = 0; i < count; i++) _item('w$i', 'word$i', 'meaning $i'),
        ];
        repo.due
          ..clear()
          ..addAll([
            for (final w in words) _userVocab('u${w.id}', w.id, item: w),
          ]);
        final provider = _build(repo);
        addTearDown(provider.dispose);
        await provider.startQuizSession();

        final seen = <String, int>{};
        final gaps = <int>[];
        var position = 0;
        while (provider.currentQuestion != null) {
          final id = provider.currentQuestion!.card.userVocabulary.id;
          final first = seen[id];
          if (first == null) {
            seen[id] = position;
          } else {
            gaps.add(position - first);
          }
          provider.answer(provider.currentQuestion!.correctIndex!);
          provider.next();
          position++;
        }
        expect(gaps, hasLength(count));
        expect(gaps, everyElement(inInclusiveRange(2, lastGap)));
      });
    }

    testWidgets('leaving says which answers the server did not take', (
      tester,
    ) async {
      repo.failSubmit = true;
      final provider = _build(repo);
      addTearDown(provider.dispose);
      await tester.pumpWidget(
        ChangeNotifierProvider.value(
          value: provider,
          child: MaterialApp(
            scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
            home: Builder(
              builder: (context) => Scaffold(
                body: TextButton(
                  onPressed: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => const QuizReviewScreen(),
                    ),
                  ),
                  child: const Text('open'),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      for (var i = 0; i < 3; i++) {
        provider.answer(provider.currentQuestion!.correctIndex!);
        provider.next();
      }
      await tester.pumpAndSettle();
      expect(provider.unsavedCount, 1);

      await tester.tap(find.byIcon(Icons.close));
      await tester.pumpAndSettle();
      await tester.tap(find.text('lesson.exit'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('flashcard.unsavedResults'), findsOneWidget);
      await tester.pumpAndSettle(const Duration(seconds: 1));
    });

    test('a late distractor read cannot replace a newer quiz', () async {
      final provider = _build(repo);
      addTearDown(provider.dispose);
      final gate = repo.poolGate = Completer<void>();
      final old = provider.startQuizSession();
      await Future<void>.delayed(Duration.zero);
      expect(repo.poolReads, 1);

      repo.poolGate = null;
      repo.deckItems = [repo.due.last];
      await provider.startDeckSession(deckId: 'new');
      gate.complete();
      await old;
      expect(provider.totalQuestions, 2);
      expect(provider.currentQuestion!.card.userVocabulary.id, 'uv2');
      expect(provider.isLoading, isFalse);
    });

    test(
      'a previous quiz can finish delivery without crediting the new deck',
      () async {
        final provider = _build(repo);
        addTearDown(provider.dispose);
        void answerAll() {
          while (provider.currentQuestion != null) {
            provider.answer(provider.currentQuestion!.correctIndex!);
            provider.next();
          }
        }

        repo.submitGate = Completer<void>();
        repo.deckItems = [repo.due.first];
        await provider.startDeckSession(deckId: 'old');
        answerAll();
        final old = provider.finishPending();
        repo.deckItems = [repo.due.last];
        await provider.startDeckSession(deckId: 'new');
        repo.submitGate!.complete();
        await old;
        expect(repo.submissions, [('uv1', ReviewQuality.easy)]);
        expect(provider.totalXpEarned, 0);
        expect(provider.completedDeck, isFalse);
        expect(provider.currentQuestion!.card.userVocabulary.id, 'uv2');

        answerAll();
        await provider.finishPending();
        expect(repo.submissions.map((row) => row.$1), ['uv1', 'uv2']);
        expect(provider.totalXpEarned, 10);
        expect(provider.completedDeck, isTrue);
      },
    );

    test('deck session builds a quiz from deck items', () async {
      repo.deckItems = [_userVocab('uv1', 'v1'), _userVocab('uv2', 'v2')];
      final provider = _build(repo);
      await provider.startDeckSession(deckId: 'deck-1');

      expect(provider.errorMessage, isNull);
      expect(provider.totalQuestions, 4);
      provider.dispose();
    });

    for (final scenario in ['full', 'limited', 'failed', 'missing']) {
      test(
        'deck completion matches confirmed words for $scenario quiz',
        () async {
          repo.deckItems = repo.due;
          repo.failSubmit = scenario == 'failed';
          if (scenario == 'missing') repo.items.remove('v2');
          final provider = _build(repo);
          addTearDown(provider.dispose);
          await provider.startDeckSession(
            deckId: 'deck-1',
            limit: scenario == 'limited' ? 1 : 2,
          );
          expect(provider.completedDeck, isFalse);
          while (provider.currentQuestion != null) {
            provider.answer(provider.currentQuestion!.correctIndex!);
            provider.next();
          }
          await provider.finishPending();
          expect(provider.isComplete, isTrue);
          expect(provider.completedDeck, scenario == 'full');
        },
      );
    }

    test('topic quiz saves a word only when its result is sent', () async {
      repo.study = [repo.items['v2']!];
      final provider = _build(repo);
      await provider.startTopicSession(tag: 'general');

      expect(provider.hasSession, isTrue);
      expect(repo.addedToCollection, isEmpty);

      while (provider.currentQuestion != null) {
        provider.answer(provider.currentQuestion!.correctIndex!);
        provider.next();
      }
      await provider.finishPending();

      expect(repo.addedToCollection, ['v2']);
      expect(repo.submissions.map((s) => s.$1), ['uv-v2']);
      provider.dispose();
    });

    test('surfaces an error when no words are due', () async {
      final emptyRepo = _FakeQuizRepository(due: [], items: {}, pool: []);
      final provider = _build(emptyRepo);
      await provider.startQuizSession();

      expect(provider.hasSession, isFalse);
      expect(provider.errorMessage, isNotNull);
      provider.dispose();
    });
  });
}
