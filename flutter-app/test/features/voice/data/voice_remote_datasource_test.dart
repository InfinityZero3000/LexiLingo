import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/backend_auth_header_provider.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:lexilingo_app/features/voice/data/datasources/voice_remote_datasource.dart';

class _TestAuthHeaders extends BackendAuthHeaderProvider {
  _TestAuthHeaders() : super(tokenStorage: TokenStorage());

  @override
  Future<Map<String, String>> call() async => {
    'Authorization': 'Bearer test-token',
  };
}

void main() {
  for (final language in [null, 'en']) {
    test(
      'uploads audio with language query set to ${language ?? 'default'}',
      () async {
        final client = MockClient((request) async {
          expect(request.method, 'POST');
          expect(request.url.path, '/api/v1/stt/transcribe');
          expect(request.url.queryParameters['language'], language);
          expect(request.headers['authorization'], 'Bearer test-token');
          expect(
            request.headers['content-type'],
            startsWith('multipart/form-data;'),
          );
          expect(
            request.body,
            contains('name="audio"; filename="recording.wav"'),
          );
          expect(request.body, contains('RIFF'));
          expect(request.body, isNot(contains('name="language"')));
          return http.Response('{"text":"Hello","language":"en"}', 200);
        });
        addTearDown(client.close);
        final dataSource = VoiceRemoteDataSourceImpl(
          client: client,
          baseUrl: 'https://example.test/api/v1',
          authHeaderProvider: _TestAuthHeaders(),
        );

        expect(
          await dataSource.transcribeAudio(
            audioData: Uint8List.fromList('RIFF'.codeUnits),
            filename: 'recording.wav',
            language: language,
          ),
          {'text': 'Hello', 'language': 'en'},
        );
      },
    );
  }
}
