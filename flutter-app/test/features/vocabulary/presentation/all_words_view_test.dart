import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/user_vocabulary_model.dart';
import 'package:lexilingo_app/features/vocabulary/data/models/vocabulary_item_model.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/pages/vocab_library_page.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/all_words_view.dart';

class _Repo implements VocabRepository {
  _Repo(this.words);
  final List<VocabWord> words;

  @override
  Future<Either<Failure, void>> addWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, List<VocabWord>>> getWords() async => Right(words);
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
  Future<UserVocabularyModel> addToCollection(String vocabularyId) async {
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

void main() {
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
    await tester.tap(find.text('Pets'));
    await tester.pumpAndSettle();
    expect(vocab.selectedTag, 'pets');
    expect(vocab.filteredWords.single.word, 'cat');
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
