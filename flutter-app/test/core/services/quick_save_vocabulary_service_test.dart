import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';

class _AlwaysConnectedNetworkInfo implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

void main() {
  test(
    'keeps the selected word in a bounded Unicode context and URL',
    () async {
      final api = ApiClient(
        client: MockClient((request) async {
          final body = jsonDecode(utf8.decode(request.bodyBytes));
          expect(body['source_reference'].runes.length, 255);
          expect(body['context_sentence'].runes.length, 240);
          expect(body['context_sentence'], endsWith('Won’t forget.'));
          expect(body['word'], "won't");
          return http.Response(jsonEncode({'normalized_word': "won't"}), 201);
        }),
        baseUrl: 'http://test.local',
        networkInfo: _AlwaysConnectedNetworkInfo(),
        enableLogging: false,
      );
      final service = QuickSaveVocabularyService(apiClient: api);
      addTearDown(service.dispose);
      await service.quickSaveWord(
        word: "won't",
        sourceType: 'news',
        sourceReference: 'https://example.org/${'a' * 300}',
        contextSentence: '${'🌱 ' * 800}Won’t forget.',
      );
    },
  );

  test('emits saved word after quick-save succeeds', () async {
    final apiClient = ApiClient(
      client: MockClient((request) async {
        expect(request.method, 'POST');
        expect(request.url.path, '/vocabulary/collection/quick-save');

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
      }),
      baseUrl: 'http://test.local',
      networkInfo: _AlwaysConnectedNetworkInfo(),
      enableLogging: false,
    );
    final service = QuickSaveVocabularyService(apiClient: apiClient);
    final emittedResult = service.savedWords.first;

    final result = await service.quickSaveWord(
      word: 'Resilient',
      sourceType: 'lexi_chat',
      sourceReference: 'message-1',
    );

    expect(result.normalizedWord, 'resilient');
    expect((await emittedResult).vocabularyId, 'vocab-1');
    service.dispose();
  });

  test('parses review_scheduled and defaults it to false for old servers', () {
    final scheduled = QuickSaveVocabularyResult.fromJson({
      'normalized_word': 'resilient',
      'already_in_collection': true,
      'review_scheduled': true,
    });
    final legacy = QuickSaveVocabularyResult.fromJson({
      'normalized_word': 'resilient',
      'already_in_collection': true,
    });

    expect(scheduled.reviewScheduled, isTrue);
    expect(legacy.reviewScheduled, isFalse);
  });
}
