import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/vocabulary/data/repositories/vocab_repository_impl.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/add_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_words_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/remove_word_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _pendingKey = 'u:anonymous:vocab_pending_words';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late List<String> deleted;
  late int status;
  late VocabProvider provider;

  final word = VocabWord(
    userVocabularyId: 'uv-1',
    word: 'Harbor',
    definition: 'a place for ships',
  );

  setUp(() {
    SharedPreferences.setMockInitialValues({
      _pendingKey: jsonEncode([
        {'word': 'harbor', 'definition': 'a place for ships'},
        {'word': 'anchor', 'definition': 'a heavy hook'},
      ]),
    });
    deleted = [];
    status = 200;
    final api = ApiClient(
      baseUrl: 'http://api.test',
      networkInfo: _Online(),
      client: MockClient((request) async {
        if (request.method == 'DELETE') {
          deleted.add(request.url.path);
          return http.Response('{}', status);
        }
        return http.Response('{"data": []}', 200);
      }),
    );
    final repository = VocabRepositoryImpl(localDataSource: null);
    provider = VocabProvider(
      getWordsUseCase: GetWordsUseCase(repository),
      addWordUseCase: AddWordUseCase(repository),
      removeWordUseCase: RemoveWordUseCase(repository),
      apiClient: api,
    );
    addTearDown(provider.dispose);
  });

  Future<List<String>> pending() async {
    final prefs = await SharedPreferences.getInstance();
    return [
      for (final w in jsonDecode(prefs.getString(_pendingKey)!) as List)
        w['word'] as String,
    ];
  }

  test('deletes the server card, then only that word on this device', () async {
    expect(await provider.removeWord(word), isTrue);
    expect(deleted, ['/vocabulary/collection/uv-1']);
    expect(await pending(), ['anchor']);
  });

  test('a card already deleted elsewhere is still forgotten here', () async {
    status = 404;
    expect(await provider.removeWord(word), isTrue);
    expect(await pending(), ['anchor']);
  });

  test('a failed delete keeps the word', () async {
    status = 500;
    expect(await provider.removeWord(word), isFalse);
    expect(await pending(), ['harbor', 'anchor']);
  });
}
