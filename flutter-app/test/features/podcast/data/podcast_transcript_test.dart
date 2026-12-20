import 'dart:convert';

import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/features/podcast/data/repositories/podcast_repository.dart';
import 'package:lexilingo_app/features/podcast/domain/entities/podcast_entities.dart';

class _Cache extends Fake implements LocalCacheService {
  final entries = <String, Map<String, dynamic>>{};

  @override
  Future<Map<String, dynamic>?> getOrFetch({
    required String key,
    required String type,
    required Future<Map<String, dynamic>> Function() fetchFn,
  }) async => entries[key] ??= await fetchFn();
}

PodcastEpisode _episode(String feed) => PodcastEpisode(
  guid: 'episode-1',
  title: 'Episode 1',
  audioUrl: 'https://example.org/$feed/episode.mp3',
  durationSeconds: 360,
  feedUrl: 'https://example.org/$feed/rss',
);

void main() {
  test(
    'transcript cache separates identical episode GUIDs across feeds',
    () async {
      dotenv.loadFromString(envString: 'ENVIRONMENT=development');
      final requests = <String>[];
      final repo = PodcastRepository(
        cache: _Cache(),
        client: MockClient((request) async {
          final body = jsonDecode(request.body) as Map<String, dynamic>;
          final feed = body['feed_url'] as String;
          requests.add(feed);
          return http.Response(
            jsonEncode({'transcript': 'Transcript of $feed'}),
            200,
          );
        }),
      );
      final first = _episode('morning');
      final second = _episode('evening');
      for (final episode in [first, second, first, second]) {
        expect(
          await repo.generateTranscript(episode),
          'Transcript of ${episode.feedUrl}',
        );
      }
      expect(requests, [first.feedUrl, second.feedUrl]);
    },
  );
}
