import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_config.dart';

void main() {
  tearDown(() => dotenv.loadFromString(envString: 'ENVIRONMENT=development'));

  for (final host in ['lexilingo.me', 'www.lexilingo.me']) {
    test('frontend API proxy $host uses the backend for uploaded media', () {
      dotenv.loadFromString(envString: 'API_BASE_URL=https://$host/api/v1');
      expect(ApiConfig.baseUrl, 'https://$host/api/v1');
      expect(ApiConfig.mediaBaseUrl, 'https://api.lexilingo.me');
      expect(
        Uri.parse(
          '${ApiConfig.mediaBaseUrl}/',
        ).resolve('/media/ielts/listening_part_1.mp3').toString(),
        'https://api.lexilingo.me/media/ielts/listening_part_1.mp3',
      );
    });
  }

  for (final entry in {
    'https://api.lexilingo.me/api/v1': 'https://api.lexilingo.me',
    'http://127.0.0.1:8000/api/v1': 'http://127.0.0.1:8000',
    'http://localhost:8000/api/v1': 'http://127.0.0.1:8000',
    'https://staging.example.org/api/v1': 'https://staging.example.org',
    'https://staging.example.org/service/api/v1':
        'https://staging.example.org/service',
    'https://staging.example.org': 'https://staging.example.org',
    'https://api.lexilingo.me/api/v1/': 'https://api.lexilingo.me',
  }.entries) {
    test('retains configured backend media origin for ${entry.key}', () {
      dotenv.loadFromString(envString: 'API_BASE_URL=${entry.key}');
      expect(ApiConfig.mediaBaseUrl, entry.value);
    });
  }
}
