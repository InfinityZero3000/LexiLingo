import 'dart:convert';

import 'package:dartz/dartz.dart' show Either, Right;
import 'package:easy_localization/easy_localization.dart' show EasyLocalization;
import 'package:flutter/foundation.dart' show debugPrintSynchronously;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/domain/repositories/achievement_repository.dart';
import 'package:lexilingo_app/features/achievements/presentation/providers/achievement_provider.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/pages/vocab_library_page.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:provider/provider.dart';

void _measure(Map<String, int> values) =>
    debugPrintSynchronously('runtime-metric ${jsonEncode(values)}');

class _Word extends VocabWord {
  _Word(int i)
    : super(word: 'word$i', definition: 'note', tags: ['tag${i % 5}']);
  int reads = 0;
  @override
  String get word {
    reads++;
    return super.word;
  }
}

class _Local extends Fake implements VocabRepository {
  _Local(this.words);
  final List<VocabWord> words;
  @override
  Future<Either<Failure, List<VocabWord>>> getWords() async => Right(words);
}

class _Api extends Fake implements ApiClient {
  @override
  Future<Map<String, dynamic>> get(
    String path, {
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    final uri = Uri.parse(path);
    if (uri.path == '/vocabulary/decks') {
      return {
        'data': [
          for (var i = 0; i < 120; i++) {'id': '$i', 'name': 'Deck $i'},
        ],
      };
    }
    if (uri.path != '/vocabulary/collection') return {};
    final start = int.parse(uri.queryParameters['offset'] ?? '0');
    final limit = int.parse(uri.queryParameters['limit']!);
    return {
      'total': 1000,
      'offset': start,
      'items': [
        for (var i = start; i < start + limit && i < 1000; i++)
          {
            'id': '$i',
            'vocabulary': {'word': 'WORD${i + 500}'},
          },
      ],
    };
  }
}

VocabProvider _library(List<VocabWord> words) {
  final local = _Local(words);
  final provider = VocabProvider(
    getWordsUseCase: GetWordsUseCase(local),
    addWordUseCase: AddWordUseCase(local),
    apiClient: _Api(),
  );
  addTearDown(provider.dispose);
  return provider;
}

class _Badge extends AchievementEntity {
  _Badge(int i)
    : super(
        id: 'b$i',
        name: 'Badge',
        description: '',
        conditionType: 'quiz',
        conditionValue: i,
        category: 'quiz',
        xpReward: 0,
        gemsReward: 0,
        rarity: 'common',
      );
  int reads = 0;
  @override
  String get id {
    reads++;
    return super.id;
  }
}

class _Badges extends Fake implements AchievementRepository {
  final badges = List.generate(200, _Badge.new);
  @override
  Future<List<UserAchievementEntity>> getMyAchievements() async => [
    for (final badge in badges)
      UserAchievementEntity(
        id: badge.id,
        achievement: badge,
        unlockedAt: DateTime(2026),
        progress: 1,
      ),
  ];
}

class _Entry extends MistakeNotebookEntry {
  _Entry(int i)
    : super(
        id: 'm$i',
        sourceType: 'book_quiz',
        sourceId: 'b',
        sourceTitle: 'Book',
        question: 'Question $i',
        selectedAnswer: 'a',
        correctAnswer: 'b',
        explanation: '',
        skill: 'reading',
        createdAt: DateTime(2026),
      );
  int reads = 0;
  @override
  bool get isReviewed {
    reads++;
    return super.isReviewed;
  }
}

class _Notebook extends MistakeNotebookRepository {
  final entries = List.generate(500, _Entry.new);
  @override
  Future<List<MistakeNotebookEntry>> getEntries({
    bool localOnly = false,
  }) async => entries;
}

void main() {
  EasyLocalization.logger.enableLevels = [];

  test('merge probes a bounded number of keys per local note', () async {
    final words = List.generate(1000, _Word.new);
    final provider = _library(words);
    final watch = Stopwatch()..start();
    await provider.loadWords();
    watch.stop();
    final reads = words.fold(0, (sum, w) => sum + w.reads);
    _measure({'mergeKeyReads': reads, 'mergeUs': watch.elapsedMicroseconds});
    expect(provider.words, hasLength(1500));
    expect(provider.words[500].userVocabularyId, '0');
    expect(provider.words.last.userVocabularyId, '999');
    expect(reads, lessThanOrEqualTo(3 * words.length));
  });

  test('unchanged search and tags reuse one snapshot', () async {
    final provider = _library(List.generate(2000, _Word.new));
    await provider.loadWords();
    provider.setSearch('word1');
    final first = provider.filteredWords;
    final tags = provider.availableTags;
    expect(first, hasLength(1111));
    expect(tags, hasLength(5));
    var replacements = 0;
    final watch = Stopwatch()..start();
    for (var i = 0; i < 50; i++) {
      if (!identical(first, provider.filteredWords)) replacements++;
      if (!identical(tags, provider.availableTags)) replacements++;
    }
    watch.stop();
    _measure({
      'filterReplacements': replacements,
      'filterUs': watch.elapsedMicroseconds,
    });
    expect(replacements, 0);
  });

  testWidgets('opening Topics does not mount all 120 custom decks', (
    tester,
  ) async {
    final provider = _library([]);
    await provider.loadDecks();
    expect(provider.decks, hasLength(120));
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: provider,
        child: const MaterialApp(home: VocabLibraryPage()),
      ),
    );
    await tester.pumpAndSettle();
    final watch = Stopwatch()..start();
    await tester.tap(find.byType(Tab).last);
    await tester.pumpAndSettle();
    watch.stop();
    expect(find.text('vocabulary.systemTopicsHeader'), findsOneWidget);
    final count = find
        .textContaining(RegExp(r'^Deck \d+$'), skipOffstage: false)
        .evaluate()
        .length;
    _measure({
      'mountedDecks': count,
      'openTopicsUs': watch.elapsedMicroseconds,
    });
    expect(count, lessThan(20));
  });

  testWidgets(
    'filtered notebook does not revisit offscreen rows on theme changes',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(1280, 800);
      addTearDown(tester.view.reset);
      final repo = _Notebook();
      Widget host(bool dark) => MaterialApp(
        themeAnimationDuration: Duration.zero,
        theme: dark ? ThemeData.dark() : ThemeData.light(),
        home: MistakeNotebookPage(repository: repo),
      );
      await tester.pumpWidget(host(false));
      await tester.pumpAndSettle();
      await tester.tap(
        find.widgetWithText(ListTile, 'mistakeNotebook.filterToReview'),
      );
      await tester.pumpAndSettle();
      final offscreen = repo.entries.skip(50);
      int reads() => offscreen.fold(0, (sum, e) => sum + e.reads);
      final before = reads();
      final watch = Stopwatch()..start();
      for (var i = 0; i < 4; i++) {
        await tester.pumpWidget(host(i.isEven));
        await tester.pumpAndSettle();
      }
      watch.stop();
      expect(find.byType(SliverAnimatedList), findsOneWidget);
      _measure({
        'offscreenMistakeReads': reads() - before,
        'notebookThemeUs': watch.elapsedMicroseconds,
      });
      expect(reads(), before);
    },
  );

  test('badge membership does not enumerate all unlocks per cell', () async {
    final repo = _Badges();
    final provider = AchievementProvider(repository: repo);
    addTearDown(provider.dispose);
    await provider.loadMyAchievements();
    int reads() => repo.badges.fold(0, (sum, b) => sum + b.reads);
    final before = reads();
    var found = 0;
    final watch = Stopwatch()..start();
    for (var i = 0; i < 2000; i++) {
      if (provider.isUnlocked('b${i % 400}')) found++;
    }
    watch.stop();
    _measure({
      'badgeIdReads': reads() - before,
      'badgeLookupUs': watch.elapsedMicroseconds,
    });
    expect(found, 1000);
    expect(reads() - before, lessThanOrEqualTo(repo.badges.length));
  });
}
