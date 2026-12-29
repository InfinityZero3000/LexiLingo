import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/user_vocabulary_model.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/vocabulary_item_model.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/vocabulary_di.dart'
    as vocab_di;
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/pages/vocab_library_page.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/all_words_view.dart';

class _DueRepository extends Fake implements VocabularyRepository {
  @override
  Future<Either<Failure, Map<String, dynamic>>> getVocabularyStats() async =>
      const Right({'due_for_review': 2});
}

class _Repo implements VocabRepository {
  _Repo(this.words);
  final List<VocabWord> words;

  @override
  Future<Either<Failure, void>> removeWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, void>> addWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, List<VocabWord>>> getWords() async => Right(words);
}

class _DeckLibrary extends VocabProvider {
  _DeckLibrary(_Repo repo)
    : super(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
      );

  @override
  final decks = [
    for (var i = 0; i < 48; i++)
      VocabularyDeck(id: '$i', name: 'Deck $i', color: '#2196F3'),
  ];
}

VocabularyItemModel _item(int i) => VocabularyItemModel(
  id: 'id-$i',
  word: 'word$i',
  definition: 'meaning $i',
  partOfSpeech: 'noun',
  difficultyLevel: 'A1',
  createdAt: DateTime(2026),
);

class _Source implements VocabularyRemoteDataSource {
  _Source(this.total);
  final int total;
  final requests = <({int offset, String? level})>[];
  final saved = <String>[];
  String? countedLevel;

  @override
  Future<List<VocabularyItemModel>> getVocabularyItems({
    String? courseId,
    String? lessonId,
    String? revision,
    String? difficultyLevel,
    String? tag,
    String? search,
    bool excludeBasic = false,
    int limit = 50,
    int offset = 0,
  }) async {
    requests.add((offset: offset, level: difficultyLevel));
    final end = (offset + limit).clamp(0, total);
    return [for (var i = offset; i < end; i++) _item(i)];
  }

  @override
  Future<int> countVocabularyItems({
    String? difficultyLevel,
    String? search,
    bool excludeBasic = false,
  }) async {
    countedLevel = difficultyLevel;
    return total;
  }

  @override
  Future<UserVocabularyModel> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    saved.add(vocabularyId);
    throw StateError('not needed: the view only waits for success');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<VocabProvider> _pump(
  WidgetTester tester,
  _Source source, {
  List<VocabWord> mine = const [],
}) async {
  final repo = _Repo(mine);
  final vocab = VocabProvider(
    getWordsUseCase: GetWordsUseCase(repo),
    addWordUseCase: AddWordUseCase(repo),
  );
  await vocab.loadWords();
  addTearDown(vocab.dispose);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: vocab,
      child: MaterialApp(
        home: Scaffold(body: AllWordsView(dataSource: source, pageSize: 10)),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return vocab;
}

Future<VocabProvider> _openLibrary(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1366, 850);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repo = _Repo([
    VocabWord(
      word: 'kitten',
      definition: 'a young cat',
      tags: ['pets'],
      level: 'A2',
      isDue: true,
    ),
    VocabWord(
      word: 'puppy',
      definition: 'a young dog',
      tags: ['pets'],
      level: 'A2',
    ),
    VocabWord(
      word: 'kit',
      definition: 'a set of tools',
      tags: ['tools'],
      level: 'B1',
    ),
  ]);
  final vocab = VocabProvider(
    getWordsUseCase: GetWordsUseCase(repo),
    addWordUseCase: AddWordUseCase(repo),
  );
  await vocab.loadWords();
  addTearDown(vocab.dispose);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: vocab,
      child: const MaterialApp(home: VocabLibraryPage()),
    ),
  );
  await tester.pumpAndSettle();
  return vocab;
}

void main() {
  testWidgets(
    'due words launch the review picker on small screens and stay unique on desktop',
    (tester) async {
      vocab_di.getIt.registerSingleton<VocabularyRepository>(_DueRepository());
      addTearDown(() => vocab_di.getIt.unregister<VocabularyRepository>());
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await _openLibrary(tester);
      final launcher = find.text('home.startReview');
      for (final size in [
        const Size(320, 568),
        const Size(844, 390),
        const Size(1366, 850),
      ]) {
        tester.view.physicalSize = size;
        tester.platformDispatcher.textScaleFactorTestValue = size.width == 320
            ? 2
            : 1;
        await tester.pumpAndSettle();
        expect(launcher, findsOneWidget);
        await tester.ensureVisible(launcher);
        await tester.pumpAndSettle();
        await tester.tap(launcher);
        await tester.pumpAndSettle();
        for (final mode in [
          'vocabQuiz.modeQuizTitle',
          'vocabQuiz.modeFlashcardTitle',
        ]) {
          final tile = find.text(mode);
          await tester.ensureVisible(tile);
          await tester.pumpAndSettle();
          expect(tile.hitTestable(), findsOneWidget);
        }
        await tester.binding.handlePopRoute();
        await tester.pumpAndSettle();
        expect(launcher, findsOneWidget);
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'search and topic filters remain combined when the library switches layouts',
    (tester) async {
      final vocab = await _openLibrary(tester);
      final rail = find.widgetWithText(ListTile, 'vocabulary.myWords');
      final segments = find.bySubtype<SegmentedTabs>();
      expect(rail, findsOneWidget);
      expect(segments, findsNothing);
      final pets = find.text('Pets');
      await tester.ensureVisible(pets);
      await tester.pumpAndSettle();
      await tester.tap(pets);
      await tester.pumpAndSettle();
      final search = find.byType(TextField);
      await tester.enterText(search, 'kit');
      await tester.pumpAndSettle();
      for (final size in [
        const Size(390, 844),
        const Size(844, 390),
        const Size(1366, 850),
      ]) {
        tester.view.physicalSize = size;
        tester.view.viewInsets = FakeViewPadding(
          bottom: size.width < 1000 ? 180 : 0,
        );
        await tester.pumpAndSettle();
        expect(tester.widget<TextField>(search).controller!.text, 'kit');
        expect(
          tester
              .widget<EditableText>(find.byType(EditableText))
              .focusNode
              .hasFocus,
          isTrue,
        );
        expect(rail, size.width >= 1000 ? findsOneWidget : findsNothing);
        expect(segments, size.width >= 1000 ? findsNothing : findsOneWidget);
        expect(vocab.selectedTag, 'pets');
        expect(vocab.filteredWords.single.word, 'kitten');
        expect(tester.takeException(), isNull);
      }
      await tester.tap(find.byIcon(Icons.clear_rounded));
      await tester.pumpAndSettle();
      expect(
        vocab.filteredWords.map((word) => word.word),
        unorderedEquals(['kitten', 'puppy']),
      );
      expect(tester.widget<TextField>(search).controller!.text, isEmpty);
      await tester.enterText(search, 'not in the library');
      await tester.pumpAndSettle();
      expect(vocab.filteredWords, isEmpty);
      expect(find.text('vocabulary.browseAllWords'), findsNothing);
      expect(find.text('emptyState.noResults'), findsOneWidget);
      tester.view.physicalSize = const Size(844, 390);
      tester.view.viewInsets = const FakeViewPadding(bottom: 180);
      await tester.pumpAndSettle();
      final reset = find.text('storySelection.clearFilters');
      await tester.ensureVisible(reset);
      await tester.pumpAndSettle();
      expect(reset.hitTestable(), findsOneWidget);
      await tester.tap(reset);
      await tester.pumpAndSettle();
      expect(vocab.selectedTag, isNull);
      expect(tester.widget<TextField>(search).controller!.text, isEmpty);
      expect(vocab.filteredWords, hasLength(3));
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('the topics tab stays selected across phone and desktop widths', (
    tester,
  ) async {
    await _openLibrary(tester);
    await tester.tap(find.text('vocabulary.tabTopics'));
    await tester.pumpAndSettle();
    for (final size in [const Size(320, 640), const Size(1366, 850)]) {
      tester.view.physicalSize = size;
      await tester.pumpAndSettle();
      expect(find.text('vocabulary.systemTopicsHeader'), findsOneWidget);
      final grid = tester.widget<SliverGrid>(find.byType(SliverGrid).first);
      final layout =
          grid.gridDelegate as SliverGridDelegateWithFixedCrossAxisCount;
      expect(
        layout.crossAxisCount,
        size.width == 320 ? equals(1) : greaterThan(1),
      );
      expect(find.text('vocabulary.myWords'), findsNothing);
      expect(tester.takeException(), isNull);
    }
    await tester.tap(find.text('vocabulary.tabWords'));
    await tester.pumpAndSettle();
    expect(find.text('kitten'), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('last deck and create action stay reachable after resizing', (
    tester,
  ) async {
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    final vocab = _DeckLibrary(_Repo(const []));
    addTearDown(vocab.dispose);
    await tester.pumpWidget(
      ChangeNotifierProvider<VocabProvider>.value(
        value: vocab,
        child: MaterialApp(
          theme: ThemeData.dark(),
          home: const VocabLibraryPage(),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byType(Tab).last);
    await tester.pumpAndSettle();
    final last = find.text(vocab.decks.last.name);
    final create = find.text('vocabulary.createCustomDeck');
    expect(last, findsNothing);
    final grids = tester.widgetList<SliverGrid>(find.byType(SliverGrid));
    final topics = grids.first.delegate.estimatedChildCount!;
    final decks = grids.last.delegate as SliverChildBuilderDelegate;
    expect(decks.semanticIndexOffset, topics);
    expect(
      tester
          .widget<CustomScrollView>(find.byType(CustomScrollView))
          .semanticChildCount,
      topics + vocab.decks.length + 1,
    );
    for (final size in [const Size(320, 640), const Size(1366, 850)]) {
      tester.view.physicalSize = size;
      tester.platformDispatcher.textScaleFactorTestValue = size.width == 320
          ? 1.5
          : 1;
      await tester.pumpAndSettle();
      final scroll = Scrollable.of(
        tester.element(find.byType(SliverGrid).first),
      ).position;
      scroll.jumpTo(scroll.maxScrollExtent);
      await tester.pumpAndSettle();
      await tester.ensureVisible(last);
      await tester.pumpAndSettle();
      expect(last.hitTestable(), findsOneWidget);
      await tester.ensureVisible(create);
      await tester.pumpAndSettle();
      expect(create.hitTestable(), findsOneWidget);
      await tester.tap(create);
      await tester.pumpAndSettle();
      expect(find.byType(CreateDeckDialog), findsOneWidget);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.byType(CreateDeckDialog), findsNothing);
      expect(create.hitTestable(), findsOneWidget);
      expect(tester.takeException(), isNull);
    }
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('a saved word card fits a narrow screen with large text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(360, 1400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final repo = _Repo([
      VocabWord(
        word: 'internationalisation',
        definition: 'making something work across many countries and cultures',
        pronunciation: '/ˌɪntəˌnæʃənəlaɪˈzeɪʃən/',
        level: 'C2',
        savedAt: DateTime(2026, 1, 1),
        source: 'course_lesson',
        isBasic: true,
      ),
    ]);
    final vocab = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
    );
    await vocab.loadWords();
    addTearDown(vocab.dispose);
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: vocab,
        child: MaterialApp(
          home: const VocabLibraryPage(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
              // Untranslated keys are far longer than the real strings.
            ).copyWith(textScaler: const TextScaler.linear(1.3)),
            child: child!,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('internationalisation'), findsOneWidget);
    expect(find.textContaining('vocabulary.savedOn'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('starts at the working level', (tester) async {
    final source = _Source(3);
    final repo = _Repo(const []);
    final vocab = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
    );
    addTearDown(vocab.dispose);
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: vocab,
        child: MaterialApp(
          home: Scaffold(
            body: AllWordsView(dataSource: source, initialLevel: 'B1'),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(source.requests.first.level, 'B1');
    expect(source.countedLevel, 'B1');

    await tester.tap(find.text('vocabulary.filterAll').first);
    await tester.pumpAndSettle();
    expect(source.requests.last.level, isNull);
  });

  testWidgets('topic chips stay centred and All clears the active tag', (
    tester,
  ) async {
    final repo = _Repo([
      VocabWord(word: 'cat', definition: 'animal', tags: ['pets', 'seed']),
      VocabWord(word: 'car', definition: 'vehicle'),
    ]);
    final vocab = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
    );
    await vocab.loadWords();
    addTearDown(vocab.dispose);
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: vocab,
        child: const MaterialApp(home: VocabLibraryPage()),
      ),
    );
    await tester.pumpAndSettle();
    final all = find.text('vocabulary.filterAll');
    final chip = find.ancestor(of: all, matching: find.byType(ChoiceChip));
    expect(tester.getSize(chip).height, greaterThanOrEqualTo(44));
    expect(tester.getCenter(all).dy, closeTo(tester.getCenter(chip).dy, 1));
    expect(find.text('Seed'), findsNothing);
    await tester.ensureVisible(find.text('Pets'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pets'));
    await tester.pumpAndSettle();
    expect(vocab.selectedTag, 'pets');
    expect(vocab.filteredWords.single.word, 'cat');
    await tester.ensureVisible(all);
    await tester.pumpAndSettle();
    await tester.tap(all);
    await tester.pumpAndSettle();
    expect(vocab.selectedTag, isNull);
    expect(vocab.filteredWords, hasLength(2));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('shows the library total and loads the next page on scroll', (
    tester,
  ) async {
    final source = _Source(25);
    await _pump(tester, source);

    expect(find.textContaining('vocabulary.allWordsTotal'), findsOneWidget);
    expect(find.text('word0'), findsOneWidget);
    expect(source.requests.map((r) => r.offset), [0]);

    await tester.dragUntilVisible(
      find.text('word12'),
      find.byType(ListView),
      const Offset(0, -300),
    );
    await tester.pumpAndSettle();
    expect(source.requests.map((r) => r.offset), containsAllInOrder([0, 10]));
  });

  testWidgets('a level chip reloads the list and the total for that level', (
    tester,
  ) async {
    final source = _Source(5);
    await _pump(tester, source);

    await tester.tap(find.text('B1'));
    await tester.pumpAndSettle();

    expect(source.requests.last, (offset: 0, level: 'B1'));
    expect(source.countedLevel, 'B1');
  });

  testWidgets('a word already in my library cannot be saved again', (
    tester,
  ) async {
    final source = _Source(2);
    await _pump(
      tester,
      source,
      mine: [VocabWord(word: 'Word0', definition: 'x')],
    );

    final buttons = tester
        .widgetList<IconButton>(find.byType(IconButton))
        .toList();
    expect(buttons.first.onPressed, isNull);
    expect(buttons.last.onPressed, isNotNull);
  });
}
