import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/user_vocabulary_model.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_due_vocabulary_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/submit_review_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';

class _RecordingVocabularyRepository extends Fake
    implements VocabularyRepository {
  List<UserVocabularyEntity> due = const [];
  bool failDueLookup = false;
  Completer<void>? submitGate;
  int failSubmits = 0;
  final detailReads = <String>[];
  final missingItems = <String>{};
  Completer<void>? itemGate;
  final sent = <String>[];
  final attemptedReviewIds = <String?>[];
  final addedToCollection = <String>[];

  final vocabularyItem = VocabularyItemEntity(
    id: 'vocabulary-1',
    word: 'discover',
    definition: 'to find something for the first time',
    partOfSpeech: 'verb',
    difficultyLevel: 'A2',
    createdAt: DateTime.utc(2026, 6, 8),
  );

  final userVocabulary = UserVocabularyEntity(
    id: 'user-vocabulary-1',
    userId: 'user-1',
    vocabularyId: 'vocabulary-1',
    status: VocabularyStatus.learning,
    nextReviewDate: DateTime.utc(2026, 6, 9),
    addedAt: DateTime.utc(2026, 6, 8),
  );

  @override
  Future<Either<Failure, List<VocabularyItemEntity>>> getStudyWords({
    String? tag,
    int limit = 20,
  }) async => Right([vocabularyItem]);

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
    return Right([vocabularyItem]);
  }

  @override
  Future<Either<Failure, VocabularyItemEntity>> getVocabularyItem(
    String id,
  ) async {
    detailReads.add(id);
    await itemGate?.future;
    return missingItems.contains(id)
        ? const Left(ServerFailure('gone'))
        : Right(vocabularyItem);
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDeckItems(
    String deckId,
  ) async => Right(due);

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDueVocabulary({
    int limit = 20,
  }) async {
    if (failDueLookup) throw StateError('socket closed: 10.0.0.5:8000');
    return Right(due);
  }

  @override
  Future<Either<Failure, ReviewResultEntity>> submitReview(
    String userVocabularyId,
    ReviewQuality quality, {
    int? timeSpentMs,
    String? reviewId,
  }) async {
    attemptedReviewIds.add(reviewId);
    await submitGate?.future;
    if (failSubmits > 0) {
      failSubmits--;
      return const Left(ServerFailure('offline'));
    }
    sent.add(userVocabularyId);
    return Right(
      ReviewResultEntity(
        userVocabularyId: userVocabularyId,
        quality: quality,
        xpEarned: 5,
        newEaseFactor: 2.5,
        newInterval: 1,
        newRepetitions: 1,
        nextReviewDate: DateTime.utc(2026, 6, 10),
        reviewedAt: DateTime.utc(2026, 6, 9),
      ),
    );
  }

  @override
  Future<Either<Failure, UserVocabularyEntity>> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    addedToCollection.add(vocabularyId);
    return Right(userVocabulary);
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getUserCollection({
    VocabularyStatus? status,
    int limit = 50,
    int offset = 0,
  }) async {
    return Right([userVocabulary]);
  }
}

void main() {
  test('a topic word is saved only once the learner grades it', () async {
    final repository = _RecordingVocabularyRepository();
    final provider = FlashcardProvider(
      getDueVocabularyUseCase: GetDueVocabularyUseCase(repository),
      submitReviewUseCase: SubmitReviewUseCase(repository),
      vocabularyRepository: repository,
    );

    await provider.startTopicSession(tag: 'general');

    expect(provider.currentSession?.totalCards, 1);
    expect(repository.addedToCollection, isEmpty);

    await provider.submitReview(ReviewQuality.good);

    expect(repository.addedToCollection, ['vocabulary-1']);
    expect(repository.sent, ['user-vocabulary-1']);
    provider.dispose();
  });

  test('no words due is an empty state, not an error', () async {
    final repository = _RecordingVocabularyRepository();
    final provider = FlashcardProvider(
      getDueVocabularyUseCase: GetDueVocabularyUseCase(repository),
      submitReviewUseCase: SubmitReviewUseCase(repository),
      vocabularyRepository: repository,
    );

    await provider.startReviewSession();

    expect(provider.nothingDue, isTrue);
    expect(provider.errorMessage, isNull);
    expect(provider.hasSession, isFalse);
    expect(provider.isLoading, isFalse);

    repository.due = [repository.userVocabulary];
    await provider.startReviewSession();

    expect(provider.nothingDue, isFalse);
    expect(provider.currentSession?.totalCards, 1);

    provider.dispose();
  });

  test(
    'an unexpected failure never leaks its details to the learner',
    () async {
      final repository = _RecordingVocabularyRepository()..failDueLookup = true;
      final provider = FlashcardProvider(
        getDueVocabularyUseCase: GetDueVocabularyUseCase(repository),
        submitReviewUseCase: SubmitReviewUseCase(repository),
        vocabularyRepository: repository,
      );

      await provider.startReviewSession();

      expect(provider.errorMessage, 'flashcard.unexpectedError');
      expect(provider.errorMessage, isNot(contains('socket')));
      expect(provider.nothingDue, isFalse);

      provider.dispose();
    },
  );

  group('rating a card', () {
    UserVocabularyEntity due(String id, {String? word}) => UserVocabularyEntity(
      id: id,
      userId: 'user-1',
      vocabularyId: word ?? 'vocabulary-1',
      status: VocabularyStatus.learning,
      nextReviewDate: DateTime.utc(2026, 6, 9),
      addedAt: DateTime.utc(2026, 6, 8),
    );

    FlashcardProvider build(
      _RecordingVocabularyRepository repository, {
      Duration finishWait = const Duration(seconds: 8),
    }) => FlashcardProvider(
      getDueVocabularyUseCase: GetDueVocabularyUseCase(repository),
      submitReviewUseCase: SubmitReviewUseCase(repository),
      vocabularyRepository: repository,
      finishWait: finishWait,
    );

    UserVocabularyEntity embedded(String id, [Map<String, dynamic>? patch]) =>
        UserVocabularyModel.fromJson({
          'id': 'uv-$id',
          'user_id': 'user-1',
          'vocabulary_id': id,
          'status': 'reviewing',
          'next_review_date': '2026-06-09',
          'added_at': '2026-06-08',
          'vocabulary': {
            'id': id,
            'word': 'word-$id',
            'definition': 'meaning-$id',
            'part_of_speech': 'noun',
            'difficulty_level': 'B1',
            'created_at': '2026-06-01',
            ...?patch,
          },
        }).toEntity();

    test(
      'partial rows share a lookup but keep separate ratings in order',
      () async {
        final repo = _RecordingVocabularyRepository()
          ..due = [due('first'), embedded('other'), due('last')];
        final provider = build(repo);
        addTearDown(provider.dispose);

        await provider.startReviewSession();
        expect(repo.detailReads, ['vocabulary-1']);
        final cards = provider.currentSession!.cards;
        expect(cards.map((card) => card.userVocabulary.id), [
          'first',
          'uv-other',
          'last',
        ]);
        expect(cards.map((card) => card.vocabularyItem.word), [
          'discover',
          'word-other',
          'discover',
        ]);
        for (final _ in cards) {
          await provider.submitReview(ReviewQuality.good);
        }
        expect(repo.sent, ['first', 'uv-other', 'last']);
      },
    );

    test(
      'a later embedded deck item resolves earlier partial rows locally',
      () async {
        final repo = _RecordingVocabularyRepository()
          ..due = [due('first'), embedded('other'), embedded('vocabulary-1')];
        final provider = build(repo);
        addTearDown(provider.dispose);

        await provider.startDeckSession(deckId: 'deck');
        expect(repo.detailReads, isEmpty);
        final cards = provider.currentSession!.cards;
        expect(cards.map((card) => card.userVocabulary.id), [
          'first',
          'uv-other',
          'uv-vocabulary-1',
        ]);
        expect(cards.map((card) => card.vocabularyItem.word), [
          'word-vocabulary-1',
          'word-other',
          'word-vocabulary-1',
        ]);
      },
    );

    test(
      'a shared failure skips only its own rows and retries next session',
      () async {
        final repo = _RecordingVocabularyRepository()
          ..missingItems.add('vocabulary-1')
          ..due = [embedded('a'), due('first'), embedded('b'), due('last')];
        final provider = build(repo);
        addTearDown(provider.dispose);

        await provider.startReviewSession();
        expect(repo.detailReads, ['vocabulary-1']);
        expect(provider.currentSession!.totalCards, 2);
        expect(provider.currentSession!.cards.map((c) => c.userVocabulary.id), [
          'uv-a',
          'uv-b',
        ]);

        repo
          ..missingItems.clear()
          ..due = [due('fresh')];
        await provider.startReviewSession();
        expect(repo.detailReads, ['vocabulary-1', 'vocabulary-1']);
        final card = provider.currentSession!.cards.single;
        expect(card.userVocabulary.id, 'fresh');
        expect(card.vocabularyItem.word, 'discover');
      },
    );

    test(
      '50 embedded cards cross batches in order without detail reads',
      () async {
        final repo = _RecordingVocabularyRepository()
          ..due = [for (var i = 0; i < 50; i++) embedded('v$i')];
        final provider = build(repo);
        addTearDown(provider.dispose);
        await provider.startReviewSession();

        for (final row in repo.due) {
          final card = provider.currentSession!.currentCard!;
          expect(card.userVocabulary.id, row.id);
          expect(card.vocabularyItem.word, 'word-${row.vocabularyId}');
          await provider.submitReview(ReviewQuality.good);
          await Future<void>.delayed(Duration.zero);
        }
        expect(repo.detailReads, isEmpty);
        expect(repo.sent, repo.due.map((row) => row.id));
        expect(provider.currentSession!.totalXpEarned, 250);
        expect(provider.currentSession!.isCompleted, isTrue);
      },
    );

    test(
      'only invalid deck rows fall back to the learner’s vocabulary id',
      () async {
        for (final patch in [
          {'id': 'other'},
          {'definition': null},
          {'created_at': 'invalid'},
          {
            'tags': [42],
          },
        ]) {
          final repo = _RecordingVocabularyRepository()
            ..due = [
              embedded('v0'),
              embedded('vocabulary-1', patch),
              embedded('v2'),
            ];
          final provider = build(repo);
          addTearDown(provider.dispose);
          await provider.startDeckSession(deckId: 'deck');
          expect(repo.detailReads, ['vocabulary-1'], reason: '$patch');
          expect(
            provider.currentSession!.cards.map((c) => c.vocabularyItem.word),
            ['word-v0', 'discover', 'word-v2'],
          );
        }
      },
    );

    test(
      'deck completion waits for the last confirmed write and resets',
      () async {
        final repository = _RecordingVocabularyRepository()
          ..due = [due('a')]
          ..submitGate = Completer<void>();
        final provider = build(repository);
        addTearDown(provider.dispose);
        await provider.startDeckSession(deckId: 'test');
        final observed = <bool>[];
        provider.addListener(() => observed.add(provider.completedDeck));

        final saving = provider.submitReview(ReviewQuality.good);
        await Future<void>.delayed(Duration.zero);
        expect(provider.completedDeck, isFalse);
        repository.submitGate!.complete();
        await saving;
        expect(provider.completedDeck, isTrue);
        expect(provider.currentSession!.totalXpEarned, 5);
        await provider.startReviewSession();
        expect(provider.completedDeck, isFalse);
        expect(observed.first, isFalse);
      },
    );

    for (final scenario in ['limited', 'failed', 'missing']) {
      test('a $scenario deck finishes only the session', () async {
        final repository = _RecordingVocabularyRepository()
          ..due = [due('a'), due('b', word: 'other')];
        if (scenario == 'failed') repository.failSubmits = 10;
        if (scenario == 'missing') repository.missingItems.add('other');
        final provider = build(repository);
        addTearDown(provider.dispose);
        await provider.startDeckSession(
          deckId: 'test',
          limit: scenario == 'limited' ? 1 : 2,
        );
        while (provider.currentSession!.currentCard != null) {
          await provider.submitReview(ReviewQuality.good);
        }
        expect(provider.currentSession!.isCompleted, isTrue);
        expect(provider.completedDeck, isFalse);
      });
    }

    test('shows the next card before the server has answered', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a'), due('b'), due('c')]
        ..submitGate = Completer<void>();
      final provider = build(repository);
      await provider.startReviewSession();

      await provider.submitReview(ReviewQuality.good);

      expect(provider.currentSession!.reviewedCards, 1);
      expect(provider.currentSession!.currentCard!.userVocabulary.id, 'b');
      expect(provider.isCardFlipped, isFalse);
      expect(repository.sent, isEmpty);

      repository.submitGate!.complete();
      await provider.submitReview(ReviewQuality.good);
      await provider.submitReview(ReviewQuality.good);

      expect(repository.sent, ['a', 'b', 'c']);
      expect(provider.currentSession!.totalXpEarned, 15);
      expect(provider.currentSession!.completedAt, isNotNull);
      provider.dispose();
    });

    test(
      'the last card waits for delivery so the summary has its XP',
      () async {
        final repository = _RecordingVocabularyRepository()..due = [due('a')];
        final provider = build(repository);
        await provider.startReviewSession();

        await provider.submitReview(ReviewQuality.easy);

        expect(repository.sent, ['a']);
        expect(provider.currentSession!.totalXpEarned, 5);
        provider.dispose();
      },
    );

    test('the last card does not wait forever on a stuck server', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a')]
        ..submitGate = Completer<void>();
      final provider = build(
        repository,
        finishWait: const Duration(milliseconds: 20),
      );
      await provider.startReviewSession();

      await provider.submitReview(ReviewQuality.good);

      expect(provider.currentSession!.isCompleted, isTrue);
      expect(provider.currentSession!.completedAt, isNotNull);
      expect(provider.isSaving, isFalse);
      repository.submitGate!.complete();
      await pumpEventQueue();
      provider.dispose();
    });

    test('a rating that failed on the last card is retried', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a')]
        ..failSubmits = 1;
      final provider = build(repository);
      await provider.startReviewSession();

      await provider.submitReview(ReviewQuality.good);

      expect(repository.sent, ['a']);
      expect(provider.unsavedCount, 0);
      expect(repository.attemptedReviewIds, hasLength(2));
      expect(repository.attemptedReviewIds.first, isNotNull);
      expect(repository.attemptedReviewIds.first, isNotEmpty);
      expect(
        repository.attemptedReviewIds.last,
        repository.attemptedReviewIds.first,
      );
      provider.dispose();
    });

    test('a rating that failed is sent again with the next one', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a'), due('b')]
        ..failSubmits = 1;
      final provider = build(repository);
      await provider.startReviewSession();

      await provider.submitReview(ReviewQuality.good);
      await provider.submitReview(ReviewQuality.good);

      expect(repository.sent, ['a', 'b']);
      expect(repository.attemptedReviewIds.toSet(), hasLength(2));
      provider.dispose();
    });

    for (final failures in [0, 1]) {
      test(
        'late final rating stays in its original session ($failures retries)',
        () async {
          final repo = _RecordingVocabularyRepository()
            ..due = [due('old')]
            ..failSubmits = failures
            ..submitGate = Completer<void>();
          final provider = build(repo);
          addTearDown(provider.dispose);
          await provider.startReviewSession();
          final old = provider.submitReview(ReviewQuality.good);
          await Future<void>.delayed(Duration.zero);
          expect(provider.isSaving, isTrue);
          expect(repo.attemptedReviewIds, hasLength(1));

          repo.due = [due('new')];
          await provider.startDeckSession(deckId: 'new-deck');
          expect(provider.isSaving, isFalse);
          repo.submitGate!.complete();
          await old;
          expect(repo.sent, ['old']);
          expect(repo.attemptedReviewIds, hasLength(failures + 1));
          expect(repo.attemptedReviewIds.toSet(), hasLength(1));
          final next = provider.currentSession!;
          expect(next.currentCard!.userVocabulary.id, 'new');
          expect(next.totalXpEarned, 0);
          expect(next.completedAt, isNull);
          expect(provider.completedDeck, isFalse);

          await provider.submitReview(ReviewQuality.easy);
          expect(repo.sent, ['old', 'new']);
          expect(provider.currentSession!.totalXpEarned, 5);
          expect(provider.completedDeck, isTrue);
        },
      );
    }

    test(
      'ratings still queued at sign-out are never sent as the next account',
      () async {
        final repository = _RecordingVocabularyRepository()
          ..due = [due('a'), due('b'), due('c')]
          ..submitGate = Completer<void>();
        final provider = build(repository);
        await provider.startReviewSession();
        await provider.submitReview(ReviewQuality.good); // a: on its way
        await provider.submitReview(ReviewQuality.good); // b: waits behind a

        provider.reset();
        repository
          ..due = [due('x')]
          ..failSubmits = 0;
        repository.submitGate!.complete();
        await provider.startReviewSession();
        await provider.submitReview(ReviewQuality.good);

        expect(repository.sent, isNot(contains('b')));
        expect(repository.sent, isNot(contains('c')));
        expect(repository.sent.last, 'x');
        provider.dispose();
      },
    );

    test('a rating that fails after sign-out is not retried for the next '
        'account', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a'), due('b')]
        ..submitGate = Completer<void>()
        ..failSubmits = 1;
      final provider = build(repository);
      await provider.startReviewSession();
      await provider.submitReview(ReviewQuality.good); // a: will fail

      provider.reset();
      repository.submitGate!.complete();
      repository.due = [due('x')];
      await provider.startReviewSession();
      await provider.submitReview(ReviewQuality.good);

      expect(repository.sent, ['x'], reason: 'a must not be re-queued');
      provider.dispose();
    });

    test(
      'flushDelivery lets a rating on its way arrive, within a bound',
      () async {
        final repository = _RecordingVocabularyRepository()
          ..due = [due('a'), due('b')]
          ..submitGate = Completer<void>();
        final provider = build(repository);
        await provider.startReviewSession();
        await provider.submitReview(ReviewQuality.good);

        final slow = provider.flushDelivery(
          timeout: const Duration(milliseconds: 20),
        );
        await slow;
        expect(repository.sent, isEmpty, reason: 'bounded: it gave up waiting');

        final flushed = provider.flushDelivery();
        repository.submitGate!.complete();
        await flushed;
        expect(repository.sent, ['a']);
        provider.dispose();
      },
    );

    test('ratings still unsent when the wait runs out are cancelled', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a'), due('b'), due('c')]
        ..submitGate = Completer<void>();
      final provider = build(repository);
      await provider.startReviewSession();
      await provider.submitReview(ReviewQuality.good); // a: in flight
      await provider.submitReview(ReviewQuality.good); // b: queued behind

      await provider.flushDelivery(timeout: const Duration(milliseconds: 20));
      repository.submitGate!.complete();
      await pumpEventQueue();

      expect(repository.sent, ['a'], reason: 'b is never sent');
      provider.dispose();
    });

    test('a word that cannot be loaded does not strand the session', () async {
      final repository = _RecordingVocabularyRepository()
        ..missingItems.add('gone')
        ..due = [due('a'), due('b', word: 'gone'), due('c')];
      final provider = build(repository);
      await provider.startReviewSession();

      expect(provider.currentSession!.cards.length, 2);
      expect(provider.currentSession!.totalCards, 2);

      await provider.submitReview(ReviewQuality.good);
      await provider.submitReview(ReviewQuality.good);

      expect(provider.currentSession!.isCompleted, isTrue);
      expect(provider.currentSession!.completedAt, isNotNull);
      provider.dispose();
    });

    test('leaving mid-delivery does not notify a disposed provider', () async {
      final repository = _RecordingVocabularyRepository()
        ..due = [due('a'), due('b')]
        ..submitGate = Completer<void>();
      final provider = build(repository);
      await provider.startReviewSession();

      await provider.submitReview(ReviewQuality.good);
      provider.dispose();
      repository.submitGate!.complete();
      await Future<void>.delayed(Duration.zero);

      expect(repository.sent, ['a']);
    });
  });

  test('a batch that lands after the session ended is not appended to the '
      'next one', () async {
    final repository = _RecordingVocabularyRepository();
    repository.due = [
      for (var i = 0; i < 12; i++)
        UserVocabularyEntity(
          id: 'uv-$i',
          userId: 'user-1',
          vocabularyId: 'vocabulary-1',
          status: VocabularyStatus.learning,
          nextReviewDate: DateTime.utc(2026, 6, 9),
          addedAt: DateTime.utc(2026, 6, 8),
        ),
    ];
    final provider = FlashcardProvider(
      getDueVocabularyUseCase: GetDueVocabularyUseCase(repository),
      submitReviewUseCase: SubmitReviewUseCase(repository),
      vocabularyRepository: repository,
    );

    await provider.startReviewSession();
    expect(provider.currentSession!.cards.length, 10);

    final gate = Completer<void>();
    repository.itemGate = gate;
    for (var i = 0; i < 5; i++) {
      await provider.submitReview(ReviewQuality.good);
    }
    provider.endSession();
    repository.itemGate = null;
    await provider.startReviewSession();
    expect(provider.currentSession!.cards.length, 10);

    gate.complete();
    await Future<void>.delayed(Duration.zero);
    await Future<void>.delayed(Duration.zero);

    expect(provider.currentSession!.cards.length, 10);
    expect(provider.currentSession!.totalCards, 12);
    provider.dispose();
  });
}
