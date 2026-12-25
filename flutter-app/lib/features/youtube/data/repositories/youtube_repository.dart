import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import '../../../../core/network/api_config.dart';
import '../../../../core/services/local_cache_service.dart';
import '../../domain/entities/youtube_entities.dart';

/// Repository for YouTube feature — handles API calls and caching.
///
/// All calls go through the backend proxy (which handles YouTube API key,
/// quota management, and server-side caching).
///
/// Phase 1: YouTube Video Integration.
final _spaces = RegExp(r'\s+');

class YouTubeRepository {
  final http.Client _client;
  final LocalCacheService _cache;

  YouTubeRepository({http.Client? client, LocalCacheService? cache})
    : _client = client ?? http.Client(),
      _cache = cache ?? LocalCacheService.instance;

  String get _baseUrl => '${ApiConfig.baseUrl}/youtube';

  // Channel chips and the feed share the same public snapshot. Keep empty
  // snapshots short-lived while the first worker sync is still running.
  Future<Map<String, dynamic>>? _pending;
  Map<String, dynamic>? _snapshot;
  DateTime? _loadedAt;
  bool _refreshRequested = false;

  /// Bypass the short snapshot TTL on explicit retry/pull-to-refresh, while
  /// keeping the last good response available if the network is down.
  void invalidateDiscovery() => _refreshRequested = true;

  String? get discoveryStatus => _snapshot?['status'] as String?;

  List<YouTubeVideo> get fallbackVideos =>
      (_snapshot?['fallback_videos'] as List? ?? const [])
          .map((v) => YouTubeVideo.fromJson(v as Map<String, dynamic>))
          .toList();

  Future<Map<String, dynamic>> _discovery() =>
      _pending ??= _readDiscovery().whenComplete(() => _pending = null);

  Future<Map<String, dynamic>> _readDiscovery() async {
    final previous = _snapshot;
    final age = _loadedAt == null
        ? null
        : DateTime.now().difference(_loadedAt!);
    final refresh = _refreshRequested;
    _refreshRequested = false;
    if (!refresh && previous != null && age != null) {
      final ttl =
          (previous['videos'] as List).isEmpty ||
              previous['status'] == 'partial' ||
              previous['status'] == 'stale'
          ? const Duration(seconds: 30)
          : const Duration(minutes: 30);
      if (age < ttl) return previous;
    }
    try {
      final response = await _get(Uri.parse('$_baseUrl/discovery'));
      _checkResponse(response);
      final data =
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
      if (data['channels'] is! List ||
          data['videos'] is! List ||
          (data['fallback_videos'] != null &&
              data['fallback_videos'] is! List)) {
        throw const FormatException('Invalid discovery snapshot');
      }
      _loadedAt = DateTime.now();
      return _snapshot = data;
    } catch (_) {
      if (previous != null && age != null && age < const Duration(hours: 24)) {
        return previous;
      }
      rethrow;
    }
  }

  Future<List<YouTubeChannel>> getCuratedChannels({String? category}) async {
    final data = await _discovery();
    return (data['channels'] as List)
        .map((c) => YouTubeChannel.fromJson(c as Map<String, dynamic>))
        .where((c) => category == null || category == c.category)
        .toList();
  }

  Future<List<YouTubeVideo>> discoveryVideos() async {
    final data = await _discovery();
    return (data['videos'] as List)
        .map((v) => YouTubeVideo.fromJson(v as Map<String, dynamic>))
        .toList();
  }

  /// Search for YouTube videos.
  Future<YouTubeSearchResult> searchVideos({
    bool popular = false,
    required String query,
    int maxResults = 10,
    String? channelId,
    String? pageToken,
  }) async {
    final params = {
      'q': query,
      if (popular) 'popular': 'true',
      'max_results': maxResults.toString(),
      if (channelId != null) 'channel_id': channelId,
      if (pageToken != null) 'page_token': pageToken,
    };
    final cacheKey =
        'youtube:search:${params.entries.map((e) => '${e.key}:${e.value}').join(':')}';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'youtube',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/search',
        ).replace(queryParameters: params);
        final response = await _get(uri);
        _checkResponse(response);
        return jsonDecode(utf8.decode(response.bodyBytes))
            as Map<String, dynamic>;
      },
    );

    if (data == null) {
      return const YouTubeSearchResult(videos: [], totalResults: 0);
    }

    return YouTubeSearchResult.fromJson(data);
  }

  // ──── Captions ────

  /// Get captions/subtitles for a video.
  ///
  /// A lookup the backend could not make ("unavailable") is thrown out of the
  /// cache's fetch so it is never stored as "no subtitles"; a failed network
  /// call is the same case and reads back as unavailable too.
  Future<CaptionsResult> getCaptions(
    String videoId, {
    String lang = 'en',
  }) async {
    final cacheKey = 'youtube:captions:v2:$videoId:$lang';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'youtube',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/captions/$videoId',
        ).replace(queryParameters: {'lang': lang});
        final response = await _get(uri);
        _checkResponse(response);
        final body =
            jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
        if (body['status'] == 'unavailable') {
          throw StateError('captions unavailable');
        }
        return body;
      },
    );

    if (data == null) return const CaptionsResult.unavailable();

    final segments = (data['segments'] as List<dynamic>? ?? [])
        .map((s) => CaptionSegment.fromJson(s as Map<String, dynamic>))
        .toList();
    return CaptionsResult(
      segments,
      segments.isEmpty ? CaptionsStatus.none : CaptionsStatus.ready,
    );
  }

  // ──── Word Translation / Dictionary Lookup ────

  /// Look up an English word: phonetic + definition + contextual Vietnamese translation.
  ///
  /// [context] is the caption sentence the word appears in — passed to the LLM
  /// so it can pick the right meaning (e.g. "run a company" → "điều hành" not "chạy").
  /// The sentence is part of the cache key, or the first meaning looked up would
  /// answer for every later sentence.
  /// Never throws — returns a WordTranslation with empty fields on failure.
  Future<WordTranslation> translateWord(
    String word, {
    String lang = 'vi',
    String context = '',
  }) async {
    final cleanWord = word.toLowerCase().trim();
    final sentence = context.toLowerCase().trim().replaceAll(_spaces, ' ');
    final cacheKey = sentence.isEmpty
        ? 'youtube:translate:$cleanWord:$lang'
        : 'youtube:translate:$cleanWord:$lang:${sha1.convert(utf8.encode(sentence))}';
    var refreshFailed = false;

    try {
      final data = await _cache.getOrFetch(
        key: cacheKey,
        type: 'dictionary', // 30-day TTL in local SQLite
        fetchFn: () async {
          // If this fetch throws, getOrFetch may still return old data.
          refreshFailed = true;
          final params = <String, String>{
            'word': cleanWord,
            'lang': lang,
            if (context.isNotEmpty) 'context': context,
          };
          final uri = Uri.parse(
            '$_baseUrl/translate',
          ).replace(queryParameters: params);
          final response = await _get(uri);
          _checkResponse(response);
          final body =
              jsonDecode(utf8.decode(response.bodyBytes))
                  as Map<String, dynamic>;
          if (!WordTranslation.fromJson(body).hasContent) {
            // Let the cache fall back to a stale translation when offline.
            throw StateError('Empty dictionary result');
          }
          refreshFailed = false;
          return body;
        },
      );
      if (data == null) return WordTranslation(word: cleanWord);
      final result = WordTranslation.fromJson(
        data,
        fromStaleCache: refreshFailed,
      );
      // Older clients persisted HTTP error placeholders with a 30-day TTL.
      // A definition without a translation means the translator was busy: show it, ask again next time.
      if (!result.hasTranslation) await _cache.invalidate(cacheKey);
      return result;
    } catch (_) {
      return WordTranslation(word: cleanWord);
    }
  }

  // ──── Channel Videos ────

  /// Get latest videos from a specific channel.
  Future<YouTubeSearchResult> getChannelVideos(
    String channelId, {
    int maxResults = 10,
    String? pageToken,
  }) async {
    final params = {
      'max_results': maxResults.toString(),
      if (pageToken != null) 'page_token': pageToken,
    };
    final cacheKey =
        'youtube:channel_videos:$channelId:${params.values.join(':')}';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'youtube',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/channels/$channelId/videos',
        ).replace(queryParameters: params);
        final response = await _get(uri);
        _checkResponse(response);
        return jsonDecode(utf8.decode(response.bodyBytes))
            as Map<String, dynamic>;
      },
    );

    if (data == null) {
      return const YouTubeSearchResult(videos: [], totalResults: 0);
    }

    return YouTubeSearchResult.fromJson(data);
  }

  // ──── Helpers ────

  // http has no default timeout: on a dead connection a caption load spun
  // forever instead of falling back to the cache or "unavailable".
  static const _timeout = Duration(seconds: 20);

  Future<http.Response> _get(Uri uri) => _client.get(uri).timeout(_timeout);

  void _checkResponse(http.Response response) {
    if (response.statusCode >= 400) {
      throw HttpException(
        'HTTP ${response.statusCode}: ${response.reasonPhrase}',
        statusCode: response.statusCode,
      );
    }
  }
}

class HttpException implements Exception {
  final String message;
  final int statusCode;

  HttpException(this.message, {required this.statusCode});

  @override
  String toString() => 'HttpException($statusCode): $message';
}
