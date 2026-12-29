import 'dart:convert';
import 'package:flutter/material.dart' show MaterialApp, Icons, Scaffold;
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/mastery_mark.dart';
import 'package:provider/provider.dart';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';

class _AlwaysConnectedNetworkInfo implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _EmptyVocabRepository implements VocabRepository {
  _EmptyVocabRepository([this.words = const []]);
  final List<VocabWord> words;

  @override
  Future<Either<Failure, void>> removeWord(VocabWord word) async =>
      const Right(null);

  @override
  Future<Either<Failure, void>> addWord(VocabWord word) async {
    return const Right(null);
  }

  @override
  Future<Either<Failure, List<VocabWord>>> getWords() async {
    return Right(words);
  }
}

void main() {
  testWidgets(
    'mastery follows confirmed status for the same collection ID only',
    (tester) async {
      String? status;
      final repo = _EmptyVocabRepository([
        VocabWord(word: 'play', definition: 'note'),
      ]);
      final provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: ApiClient(
          baseUrl: 'http://test.local',
          networkInfo: _AlwaysConnectedNetworkInfo(),
          enableLogging: false,
          client: MockClient(
            (_) async => http.Response(
              jsonEncode({
                'items': [
                  {
                    'id': 'v1',
                    'status': status,
                    'vocabulary': {'word': 'play'},
                  },
                ],
              }),
              200,
              headers: {'content-type': 'application/json'},
            ),
          ),
        ),
      );
      addTearDown(provider.dispose);
      await tester.pumpWidget(
        ChangeNotifierProvider.value(
          value: provider,
          child: const MaterialApp(
            home: Scaffold(body: MasteryMark(wordId: 'v1')),
          ),
        ),
      );
      Future<void> show(String? next) async {
        status = next;
        await tester.runAsync(provider.loadWords);
        await tester.pump();
      }

      await show(null);
      expect(find.byIcon(Icons.verified_rounded), findsNothing);
      await show('mastered');
      expect(find.byIcon(Icons.verified_rounded), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await show('reviewing');
      await show('mastered');
      expect(FxFrameMonitor.instance.activeEffects, 1);
      await tester.pumpAndSettle();
      await show('mastered');
      expect(FxFrameMonitor.instance.activeEffects, 0);
      provider.reset();
      await tester.pump();
      expect(find.byIcon(Icons.verified_rounded), findsNothing);
      await show('mastered');
      expect(FxFrameMonitor.instance.activeEffects, 0);
    },
  );

  test('does not combine noun and verb cards with the same spelling', () async {
    final repo = _EmptyVocabRepository([
      VocabWord(word: 'play', definition: 'local noun', partOfSpeech: 'noun'),
    ]);
    final api = ApiClient(
      client: MockClient(
        (request) async => http.Response(
          jsonEncode({
            'items': [
              for (final part in ['noun', 'verb'])
                {
                  'id': 'id-$part',
                  'vocabulary': {
                    'word': 'play',
                    'definition': 'remote $part',
                    'part_of_speech': part,
                    'translation': {'vi': part == 'noun' ? 'vở kịch' : 'chơi'},
                  },
                },
            ],
          }),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        ),
      ),
      baseUrl: 'http://test.local',
      networkInfo: _AlwaysConnectedNetworkInfo(),
      enableLogging: false,
    );
    final provider = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
      apiClient: api,
    );
    addTearDown(provider.dispose);
    await provider.loadWords();
    expect(provider.words.map((w) => w.userVocabularyId), [
      'id-noun',
      'id-verb',
    ]);
    expect(provider.words.map((w) => w.gloss('vi')), ['vở kịch', 'chơi']);
    expect(provider.words.first.definition, 'local noun');
  });

  test(
    'ID and spelling matches consume only unique rows in local order',
    () async {
      VocabWord note(String word, {String? id}) =>
          VocabWord(word: word, definition: 'note', userVocabularyId: id);
      final repo = _EmptyVocabRepository([
        note('run'), // ambiguous
        note('renamed', id: 'noun'),
        note('RUN'), // only the verb is still available
        note('again', id: 'verb'), // already taken by spelling
        note('bank', id: 'missing'), // no fallback for a stale ID
        note('duplicate', id: 'dup'),
      ]);
      Map<String, Object> row(String id, String word, {int? day}) => {
        'id': id,
        if (day != null)
          'added_at': DateTime.utc(2026, 1, day).toIso8601String(),
        'vocabulary': {'word': word},
      };
      final api = ApiClient(
        client: MockClient(
          (_) async => http.Response(
            jsonEncode({
              'items': [
                row('noun', 'run', day: 1),
                row('dup', 'first'),
                row('verb', 'run', day: 2),
                row('bank', 'bank', day: 2),
                row('dup', 'second'),
              ],
            }),
            200,
          ),
        ),
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
      );
      final provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: api,
      );
      addTearDown(provider.dispose);
      await provider.loadWords();

      expect(provider.words.map((w) => (w.word, w.userVocabularyId)), [
        ('run', null),
        ('again', 'verb'),
        ('bank', 'missing'),
        ('duplicate', 'dup'),
        ('RUN', 'verb'),
        ('bank', 'bank'),
        ('renamed', 'noun'),
        ('first', 'dup'),
        ('second', 'dup'),
      ]);
    },
  );

  test('tag and search snapshots follow local reloads and reset', () async {
    final notes = [
      VocabWord(word: 'pear', definition: 'fruit', tags: ['food', 'basic']),
      VocabWord(word: 'apple', definition: 'fruit', tags: ['food']),
    ];
    final repo = _EmptyVocabRepository(notes);
    final provider = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
    );
    addTearDown(provider.dispose);
    await provider.loadWords();
    final tags = provider.availableTags;
    expect(tags, ['basic', 'food']);
    provider.setTagFilter('basic');
    expect(provider.filteredWords.single.word, 'pear');
    provider.setSearch(' apple ');
    expect(provider.filteredWords, isEmpty);
    provider.setTagFilter('food');
    final matches = provider.filteredWords;
    expect(matches.single.word, 'apple');
    expect(provider.availableTags, same(tags));
    expect(() => matches.clear(), throwsUnsupportedError);
    expect(() => tags.clear(), throwsUnsupportedError);

    notes[1] = VocabWord(word: 'apple', definition: 'tree', tags: ['nature']);
    await provider.loadWords();
    expect(provider.filteredWords, isEmpty);
    expect(provider.availableTags, ['basic', 'food', 'nature']);
    provider.setTagFilter('nature');
    expect(provider.filteredWords.single.definition, 'tree');
    provider.reset();
    expect(provider.searchQuery, isEmpty);
    expect(provider.selectedTag, isNull);
    expect(provider.availableTags, isEmpty);
    expect(provider.filteredWords, isEmpty);
  });

  test('refreshes translations only on a new catalog revision', () async {
    var revision = '1';
    var collections = 0;
    final api = ApiClient(
      client: MockClient((request) async {
        final isRevision = request.url.path == '/vocabulary/items/revision';
        if (!isRevision) collections++;
        return http.Response(
          jsonEncode(
            isRevision
                ? {'revision': revision}
                : {
                    'items': [
                      {
                        'vocabulary': {
                          'word': 'apple',
                          'definition': 'a fruit',
                          'tags': ['tag-$revision'],
                          'translation': {
                            'vi': 'táo $revision',
                            'definitions': {'vi': 'trái cây $revision'},
                          },
                        },
                      },
                    ],
                  },
          ),
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }),
      baseUrl: 'http://test.local',
      networkInfo: _AlwaysConnectedNetworkInfo(),
      enableLogging: false,
    );
    final repo = _EmptyVocabRepository();
    final provider = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repo),
      addWordUseCase: AddWordUseCase(repo),
      apiClient: api,
    );
    addTearDown(provider.dispose);
    await provider.checkRevision();
    await provider.checkRevision();
    expect(collections, 1);
    expect(provider.words.single.gloss('vi'), 'táo 1');
    provider.setSearch('TRÁI CÂY 1');
    expect(provider.filteredWords.single.word, 'apple');
    expect(provider.availableTags, ['tag-1']);
    revision = '2';
    await provider.checkRevision();
    expect(collections, 2);
    expect(provider.words.single.gloss('vi'), 'táo 2');
    expect(provider.filteredWords, isEmpty);
    expect(provider.availableTags, ['tag-2']);
    provider.reset();
    expect(provider.revision, isNull);
  });

  test(
    'loads older saved words and keeps page one on partial failure',
    () async {
      var failNext = false;
      final api = ApiClient(
        client: MockClient((request) async {
          final second = request.url.queryParameters['offset'] == '100';
          if (second && failNext) return http.Response('{}', 400);
          return http.Response(
            jsonEncode({
              'items': List.generate(
                second ? 1 : 100,
                (i) => {
                  'id': second ? 'old' : 'id-$i',
                  'vocabulary': {'word': second ? 'older' : 'word$i'},
                },
              ),
              'total': 101,
              'offset': second ? 100 : 0,
              'has_more': !second,
            }),
            200,
          );
        }),
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
      );
      final repo = _EmptyVocabRepository();
      final provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: api,
      );
      addTearDown(provider.dispose);
      await provider.loadWords();
      expect(provider.words, hasLength(101));
      expect(provider.words.last.userVocabularyId, 'old');
      failNext = true;
      await provider.loadWords();
      expect(provider.words, hasLength(100));
      expect(provider.words.first.word, 'word0');
    },
  );

  test(
    'saved words are newest first and can be searched and filtered',
    () async {
      Map<String, Object?> item(
        String word,
        int day, {
        bool due = false,
        bool deck = false,
        bool basic = false,
      }) => {
        'id': word,
        'added_at': DateTime.utc(2026, 6, day).toIso8601String(),
        'source_type': 'youtube',
        'is_due': due,
        'in_deck': deck,
        'vocabulary': {
          'word': word,
          'definition': 'meaning of $word',
          'is_basic': basic,
          'translation': {
            'definitions': {'vi': 'nghia cua $word'},
          },
        },
      };
      final api = ApiClient(
        client: MockClient(
          (request) async => http.Response(
            jsonEncode({
              'items': [
                item('old', 1, due: true, deck: true),
                item('new', 9),
                item('the', 5, due: true, basic: true),
              ],
              'total': 3,
            }),
            200,
          ),
        ),
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
      );
      final repo = _EmptyVocabRepository();
      final provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: api,
      );
      addTearDown(provider.dispose);
      await provider.loadWords();
      List<String> shown() => [for (final w in provider.filteredWords) w.word];

      expect(shown(), ['new', 'the', 'old']);
      expect(provider.words.first.source, 'youtube');
      provider.setTagFilter(VocabProvider.dueFilter);
      expect(shown(), ['old']);
      provider.setTagFilter(VocabProvider.noDeckFilter);
      expect(shown(), ['new', 'the']);
      provider.setTagFilter(null);
      provider.setSearch('OF OL');
      expect(shown(), ['old']);
      provider.setSearch('cua new');
      expect(shown(), ['new']);
    },
  );

  for (final failures in [
    <int>{},
    {2},
    {0, 1, 2, 3, 4},
  ]) {
    test(
      'five destinations, ${failures.length} failed: refresh once after writes',
      () async {
        final calls = <String>[];
        final client = ApiClient(
          baseUrl: 'http://test.local',
          networkInfo: _AlwaysConnectedNetworkInfo(),
          enableLogging: false,
          client: MockClient((request) async {
            final path = request.url.path;
            calls.add('${request.method} $path');
            if (path == '/vocabulary/collection/quick-save') {
              return http.Response('{"user_vocabulary":{"id":"saved"}}', 201);
            }
            if (path == '/vocabulary/decks') return http.Response('[]', 200);
            if (path == '/vocabulary/collection') {
              return http.Response(
                jsonEncode({
                  'items': [
                    {
                      'id': 'saved',
                      'in_deck': failures.length < 5,
                      'vocabulary': {'word': 'fern'},
                    },
                  ],
                }),
                200,
              );
            }
            final index = int.parse(request.url.pathSegments[2]);
            if (failures.contains(index)) {
              return http.Response('{"detail":"full"}', 400);
            }
            return http.Response('{}', 201);
          }),
        );
        final service = QuickSaveVocabularyService(apiClient: client);
        addTearDown(service.dispose);
        final repo = _EmptyVocabRepository();
        final provider = VocabProvider(
          getWordsUseCase: GetWordsUseCase(repo),
          addWordUseCase: AddWordUseCase(repo),
          apiClient: client,
          quickSaveService: service,
        );
        addTearDown(provider.dispose);
        final added = await provider.batchDeckUpdates(() async {
          final saved = await service.quickSaveWord(
            word: 'fern',
            sourceType: 'news',
          );
          return [
            for (var i = 0; i < 5; i++)
              if (await provider.addWordToDeck('$i', saved.userVocabularyId!) ==
                  DeckAddResult.added)
                i,
          ];
        });
        await _waitUntil(() => provider.words.isNotEmpty);
        expect(added, [
          for (var i = 0; i < 5; i++)
            if (!failures.contains(i)) i,
        ]);
        expect(provider.words.single.inDeck, added.isNotEmpty);
        expect(calls, [
          'POST /vocabulary/collection/quick-save',
          for (var i = 0; i < 5; i++) 'POST /vocabulary/decks/$i/items',
          if (added.isNotEmpty) 'GET /vocabulary/decks',
          'GET /vocabulary/collection',
        ]);
      },
    );
  }

  test(
    'duplicates never count as additions or trigger extra reads in a batch',
    () async {
      final calls = <String>[];
      final client = ApiClient(
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
        client: MockClient((request) async {
          final path = request.url.path;
          calls.add(path);
          if (path.endsWith('/existing/items')) {
            return http.Response('{"already_in_deck":true}', 200);
          }
          if (path == '/vocabulary/decks') return http.Response('[]', 200);
          if (path == '/vocabulary/collection') {
            return http.Response('{"items":[]}', 200);
          }
          return http.Response('{"already_in_deck":false}', 201);
        }),
      );
      final repo = _EmptyVocabRepository();
      final provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: client,
      );
      addTearDown(provider.dispose);
      await provider.batchDeckUpdates(() async {
        expect(
          await provider.addWordToDeck('existing', 'uv'),
          DeckAddResult.alreadyInDeck,
        );
      });
      expect(calls, ['/vocabulary/decks/existing/items']);
      calls.clear();
      await provider.batchDeckUpdates(() async {
        expect(await provider.addWordToDeck('new', 'uv'), DeckAddResult.added);
        expect(
          await provider.addWordToDeck('existing', 'uv'),
          DeckAddResult.alreadyInDeck,
        );
        expect(calls, hasLength(2));
      });
      await _waitUntil(() => !provider.isLoading);
      expect(calls, [
        '/vocabulary/decks/new/items',
        '/vocabulary/decks/existing/items',
        '/vocabulary/decks',
        '/vocabulary/collection',
      ]);
    },
  );

  test(
    'reset during a deck write drops the old refresh and releases batching',
    () async {
      final calls = <String>[];
      late VocabProvider provider;
      final client = ApiClient(
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
        client: MockClient((request) async {
          calls.add(request.url.path);
          if (request.url.path.endsWith('/second/items')) provider.reset();
          return http.Response('{}', 200);
        }),
      );
      final repo = _EmptyVocabRepository();
      provider = VocabProvider(
        getWordsUseCase: GetWordsUseCase(repo),
        addWordUseCase: AddWordUseCase(repo),
        apiClient: client,
      );
      addTearDown(provider.dispose);
      await provider.batchDeckUpdates(() async {
        expect(
          await provider.addWordToDeck('first', 'old'),
          DeckAddResult.added,
        );
        expect(
          await provider.addWordToDeck('second', 'old'),
          DeckAddResult.failed,
        );
      });
      expect(calls, [
        '/vocabulary/decks/first/items',
        '/vocabulary/decks/second/items',
      ]);
      calls.clear();
      expect(await provider.addWordToDeck('next', 'new'), DeckAddResult.added);
      await _waitUntil(() => !provider.isLoading);
      expect(calls, [
        '/vocabulary/decks/next/items',
        '/vocabulary/decks',
        '/vocabulary/collection',
      ]);
    },
  );

  test('reloads backend collection after a global quick-save event', () async {
    var saved = false;
    final apiClient = ApiClient(
      client: MockClient((request) async {
        if (request.method == 'POST') {
          saved = true;
          return http.Response(
            jsonEncode({
              'normalized_word': 'resilient',
              'created_new_item': true,
              'already_in_collection': false,
              'vocabulary': {'id': 'vocab-1'},
            }),
            201,
            headers: {'content-type': 'application/json'},
          );
        }

        expect(request.url.path, '/vocabulary/collection');
        expect(request.url.queryParameters['limit'], '100');

        return http.Response(
          jsonEncode({
            'items': saved
                ? [
                    {
                      'status': 'learning',
                      'vocabulary': {
                        'word': 'resilient',
                        'definition': 'able to recover quickly',
                        'pronunciation': '/rɪˈzɪliənt/',
                        'audio_url': null,
                        'part_of_speech': 'adjective',
                      },
                    },
                  ]
                : <Object>[],
            'total': saved ? 1 : 0,
            'limit': 100,
            'offset': 0,
            'has_more': false,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      }),
      baseUrl: 'http://test.local',
      networkInfo: _AlwaysConnectedNetworkInfo(),
      enableLogging: false,
    );
    final quickSaveService = QuickSaveVocabularyService(apiClient: apiClient);
    final repository = _EmptyVocabRepository();
    final provider = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repository),
      addWordUseCase: AddWordUseCase(repository),
      apiClient: apiClient,
      quickSaveService: quickSaveService,
    );

    await _waitUntil(() => !provider.isLoading);
    expect(provider.words, isEmpty);

    await quickSaveService.quickSaveWord(
      word: 'resilient',
      sourceType: 'topic_chat',
      sourceReference: 'message-2',
    );
    await _waitUntil(
      () => provider.words.any((word) => word.word == 'resilient'),
    );

    expect(provider.words.single.definition, 'able to recover quickly');
    provider.dispose();
    quickSaveService.dispose();
  });
}

Future<void> _waitUntil(bool Function() condition) async {
  final deadline = DateTime.now().add(const Duration(seconds: 2));
  while (!condition()) {
    if (DateTime.now().isAfter(deadline)) {
      fail('Timed out waiting for asynchronous vocabulary refresh');
    }
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
}
