import 'dart:math';
import 'package:lexilingo_app/core/services/ram_cache.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import '../../domain/services/video_discovery.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../../data/repositories/youtube_repository.dart';
import '../../domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';

/// State management for YouTube feature.
///
/// Phase 1: YouTube Video Integration.
class YouTubeProvider extends ChangeNotifier with ResetEpoch {
  final YouTubeRepository _repository;

  final Random _random;
  final Map<String, double> _completion = {};
  int _feedRequest = 0;
  Future<List<YouTubeVideo>>? _pendingVideos;
  String? recommendationError;
  List<YouTubeVideo> _fallbackVideos = [];
  List<YouTubeVideo> get fallbackVideos => _fallbackVideos;
  bool _isLoadingChannels = false;
  bool get isLoadingChannels => _isLoadingChannels;
  String? channelsError;
  int _channelsRequest = 0;

  void invalidateDiscovery() => _repository.invalidateDiscovery();
  final _skipped = <String>{};

  YouTubeProvider({YouTubeRepository? repository, Random? random})
    : _random = random ?? Random(),
      _repository = repository ?? YouTubeRepository();

  // ── State ──
  List<YouTubeChannel> _channels = [];
  List<YouTubeVideo> _searchResults = [];
  List<CaptionSegment> _captions = [];
  CaptionsStatus _captionsStatus = CaptionsStatus.loading;
  String? _nextPageToken;
  bool _isLoading = false;
  bool _isSearching = false;
  bool _isLoadingCaptions = false;
  String? _error;
  String _searchQuery = '';
  String _activeChannelName = '';
  String _activeChannelId = '';
  bool _isCachedBrowse = false;
  bool get isCachedBrowse => _isCachedBrowse;

  // ── Saved videos (persisted) ──
  // videoId -> SavedVideo (insertion order = save order, newest first via LinkedHashMap)
  final Map<String, SavedVideo> _savedVideos = {};
  // Per learner and not on the server: stored under a user-scoped key.
  static const _prefsSavedKey = 'youtube_saved_videos';

  // ── Watch History (persisted) ──
  final List<YouTubeVideo> _watchHistory = [];
  static const _prefsHistoryKey = 'youtube_watch_history';

  // ── Recommended videos ──
  List<YouTubeVideo> _recommendedVideos = [];
  bool _isLoadingRecommendations = false;

  // ── Translation session state ──
  // Bound the redundant lookup index, never the learner's visible history.
  final _translationMemCache = RamCache<WordTranslation>(
    maxEntries: 256,
    maxBytes: 512 * 1024,
  );
  final _pendingTranslations =
      <(String, String, String), Future<WordTranslation>>{};

  // Per-video history: videoId -> ordered list of looked-up words (newest first)
  final Map<String, List<WordTranslation>> _videoTranslationHistory = {};

  // ── Getters ──
  List<YouTubeChannel> get channels => _channels;
  List<YouTubeVideo> get searchResults => _searchResults;
  List<CaptionSegment> get captions => _captions;
  bool get isLoading => _isLoading;
  bool get isSearching => _isSearching;
  bool get isLoadingCaptions => _isLoadingCaptions;
  CaptionsStatus get captionsStatus => _captionsStatus;
  String? get error => _error;
  String get searchQuery => _searchQuery;
  String get activeChannelName => _activeChannelName;
  bool get isBrowsingChannel => _activeChannelId.isNotEmpty;

  Future<void> retryResults() => isBrowsingChannel
      ? loadChannelVideos(_activeChannelId, channelName: _activeChannelName)
      : searchVideos(_searchQuery);
  bool get hasMore => _nextPageToken != null;

  /// Saved videos, newest first.
  List<SavedVideo> get savedVideos =>
      _savedVideos.values.toList().reversed.toList();

  /// Watch history, newest first.
  List<YouTubeVideo> get watchHistory => List.unmodifiable(_watchHistory);

  /// Recommended videos.
  List<YouTubeVideo> get recommendedVideos => _recommendedVideos;
  bool get isLoadingRecommendations => _isLoadingRecommendations;

  bool isVideoSaved(String videoId) => _savedVideos.containsKey(videoId);

  /// Returns looked-up words for a specific video (newest first).
  List<WordTranslation> translationHistoryFor(String videoId) =>
      List.unmodifiable(_videoTranslationHistory[videoId] ?? const []);

  // ── Init ──

  /// Load persisted saved videos from SharedPreferences.
  Future<void> loadSavedVideos() => _loaded = _loadStored();

  /// The stored lists must be in memory before anything rewrites them: a save
  /// writes the whole list from memory, and after a reset memory is empty
  /// until the explore screen has been opened.
  Future<void>? _loaded;

  /// On the web the lists are re-read before each change: writing this tab's
  /// memory back would undo what another tab saved or removed.
  Future<void> _ensureLoaded() =>
      kIsWeb ? loadSavedVideos() : _loaded ?? loadSavedVideos();

  Future<void> _loadStored() async {
    final epoch = resetEpoch;
    try {
      final prefs = await freshPreferences();
      final raw = prefs.getString(
        await UserScopeService.scopedKey(_prefsSavedKey),
      );
      if (isStale(epoch)) return;
      if (raw != null) {
        final list = jsonDecode(raw) as List<dynamic>;
        _savedVideos.clear();
        for (final item in list) {
          final v = SavedVideo.fromJson(item as Map<String, dynamic>);
          _savedVideos[v.videoId] = v;
        }
      }

      // Also load watch history
      final rawHist = prefs.getString(
        await UserScopeService.scopedKey(_prefsHistoryKey),
      );
      if (isStale(epoch)) return;
      _watchHistory.clear();
      _completion.clear();
      if (rawHist != null) {
        for (final item in jsonDecode(rawHist) as List<dynamic>) {
          final video = YouTubeVideo.fromJson(item as Map<String, dynamic>);
          _watchHistory.add(video);
          final fraction = item['watched_fraction'];
          if (fraction is num) {
            _completion[video.videoId] = fraction.toDouble().clamp(0, 1);
          }
        }
      }
      notifyListeners();
    } catch (_) {}
  }

  Future<void> loadWatchHistory() => loadSavedVideos();

  // ── Actions ──

  /// Load curated channels (no API cost).
  Future<void> loadChannels({String? category}) async {
    final request = ++_channelsRequest;
    final epoch = resetEpoch;
    bool current() => request == _channelsRequest && !isStale(epoch);
    _isLoadingChannels = true;
    channelsError = null;
    notifyListeners();

    try {
      final channels = await _repository.getCuratedChannels(category: category);
      if (current()) _channels = channels;
    } catch (e) {
      if (current()) channelsError = e.toString();
    } finally {
      if (current()) {
        _isLoadingChannels = false;
        notifyListeners();
      }
    }
  }

  int _resultsEpoch = 0;
  int _captionsEpoch = 0;

  /// Search for videos by query.
  Future<void> searchVideos(String query, {String? channelId}) async {
    if (query.length < 2) return;
    final epoch = ++_resultsEpoch;

    _isLoading = false;
    _searchQuery = query;
    _activeChannelName = '';
    _activeChannelId = '';
    _isSearching = true;
    _error = null;
    _searchResults = [];
    _isCachedBrowse = false;
    _nextPageToken = null;
    notifyListeners();

    try {
      final result = await _repository.searchVideos(
        query: query,
        channelId: channelId,
      );
      if (epoch != _resultsEpoch) return;
      _searchResults = result.videos;
      _isCachedBrowse = result.isCachedBrowse;
      _nextPageToken = result.nextPageToken;
    } catch (e) {
      if (epoch != _resultsEpoch) return;
      _error = e.toString();
    } finally {
      if (epoch == _resultsEpoch) {
        _isSearching = false;
        notifyListeners();
      }
    }
  }

  /// Load next page of search results or channel videos.
  Future<void> loadMoreResults() async {
    if (_nextPageToken == null || _isSearching || _isLoading) return;

    final epoch = _resultsEpoch;
    _isSearching = true;
    _error = null;
    notifyListeners();

    try {
      final YouTubeSearchResult result;
      if (_activeChannelId.isNotEmpty) {
        // Paginate channel videos using the channel endpoint (not search)
        result = await _repository.getChannelVideos(
          _activeChannelId,
          pageToken: _nextPageToken,
        );
      } else {
        result = await _repository.searchVideos(
          query: _searchQuery,
          pageToken: _nextPageToken,
        );
      }
      if (epoch != _resultsEpoch) return;
      final ids = _searchResults.map((v) => v.videoId).toSet();
      _searchResults.addAll(result.videos.where((v) => ids.add(v.videoId)));
      _isCachedBrowse = _isCachedBrowse || result.isCachedBrowse;
      _nextPageToken = result.nextPageToken;
    } catch (e) {
      if (epoch != _resultsEpoch) return;
      _error = e.toString();
    } finally {
      if (epoch == _resultsEpoch) {
        _isSearching = false;
        notifyListeners();
      }
    }
  }

  /// Load videos from a specific channel.
  /// Sets [_searchQuery] to a non-empty sentinel so the UI switches to
  /// the results view (same as search results) to display the loaded videos.
  Future<void> loadChannelVideos(
    String channelId, {
    String channelName = '',
  }) async {
    final epoch = ++_resultsEpoch;
    _isSearching = false;
    _isLoading = true;
    _error = null;
    _searchResults = [];
    // Set query so Consumer switches to _buildSearchResults
    _searchQuery = channelName.isNotEmpty ? channelName : channelId;
    _activeChannelName = channelName;
    _activeChannelId = channelId;
    _isCachedBrowse = false;
    _nextPageToken = null;
    notifyListeners();

    try {
      final result = await _repository.getChannelVideos(channelId);
      if (epoch != _resultsEpoch) return;
      _searchResults = result.videos;
      _isCachedBrowse = result.isCachedBrowse;
      _nextPageToken = result.nextPageToken;
    } catch (e) {
      if (epoch != _resultsEpoch) return;
      _error = e.toString();
    } finally {
      if (epoch == _resultsEpoch) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  /// Load captions for a video; call again to retry after [CaptionsStatus.unavailable].
  Future<void> loadCaptions(String videoId, {String lang = 'en'}) async {
    final epoch = ++_captionsEpoch;
    _isLoadingCaptions = true;
    _captionsStatus = CaptionsStatus.loading;
    _captions = [];
    notifyListeners();

    try {
      final result = await _repository.getCaptions(videoId, lang: lang);
      if (epoch != _captionsEpoch) return;
      _captions = result.segments;
      _captionsStatus = result.status;
    } catch (e) {
      debugPrint('Failed to load captions: $e');
      if (epoch != _captionsEpoch) return;
      _captionsStatus = CaptionsStatus.unavailable;
    } finally {
      if (epoch == _captionsEpoch) {
        _isLoadingCaptions = false;
        notifyListeners();
      }
    }
  }

  /// Find the active caption at a given playback position.
  CaptionSegment? getActiveCaptionAt(int positionMs) {
    for (final segment in _captions) {
      if (segment.isActiveAt(positionMs)) return segment;
    }
    return null;
  }

  // ── Save / Unsave Videos ──

  Future<void> saveVideo(YouTubeVideo video) async {
    // A sign-out during the load would otherwise write this into the next
    // account's list and storage.
    final epoch = resetEpoch;
    await _ensureLoaded();
    if (isStale(epoch)) return;
    _savedVideos[video.videoId] = SavedVideo.fromVideo(video);
    notifyListeners();
    await _persistSavedVideos();
  }

  Future<void> unsaveVideo(String videoId) async {
    final epoch = resetEpoch;
    await _ensureLoaded();
    if (isStale(epoch)) return;
    _savedVideos.remove(videoId);
    notifyListeners();
    await _persistSavedVideos();
  }

  Future<void> _persistSavedVideos() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final list = _savedVideos.values.map((v) => v.toJson()).toList();
      await prefs.setString(
        await UserScopeService.scopedKey(_prefsSavedKey),
        jsonEncode(list),
      );
    } catch (_) {}
  }

  // ── Translation ──

  /// Translate / look up a word.
  ///
  /// Checks in-memory cache first (instant). On cache miss, calls the backend
  /// and stores the result in both the memory cache and the video's history.
  /// Always resolves — never throws.
  Future<WordTranslation> translateWord(
    String word, {
    String lang = 'vi',
    String? videoId,
    String? contextSentence,
  }) async {
    final clean = word.trim().toLowerCase();
    final context = contextSentence ?? '';
    final memKey = '$clean:$lang:$context';
    final epoch = resetEpoch;
    final generation = _translationMemCache.generation;
    var result = _translationMemCache.get(memKey);
    if (result == null) {
      // A live dictionary request can depend on the caption sentence.
      final key = (clean, lang, context);
      final pending = _pendingTranslations[key];
      final request =
          pending ??
          _repository.translateWord(clean, lang: lang, context: context);
      if (pending == null) _pendingTranslations[key] = request;
      try {
        result = await request;
      } finally {
        if (identical(_pendingTranslations[key], request)) {
          _pendingTranslations.remove(key);
        }
      }
      if (isStale(epoch) || generation != _translationMemCache.generation) {
        return result;
      }
      if (pending == null && result.hasTranslation && !result.fromStaleCache) {
        _rememberTranslation(memKey, result);
      }
    }

    if (videoId != null && !isStale(epoch)) {
      final withCtx = result.copyWith(contextSentence: contextSentence);
      _addToHistory(videoId, withCtx);
      return withCtx;
    }

    return result;
  }

  void _rememberTranslation(String memKey, WordTranslation result) {
    // Estimate the retained UTF-16 payload, not the VM's object overhead.
    final units =
        memKey.length +
        result.word.length +
        result.translation.length +
        result.phonetic.length +
        result.definition.length +
        result.partOfSpeech.length +
        (result.contextSentence?.length ?? 0) +
        result.examples.fold<int>(0, (sum, text) => sum + text.length);
    _translationMemCache.put(
      memKey,
      result,
      sizeBytes: units * 2,
      retention: const Duration(days: 30),
    );
  }

  void _addToHistory(String videoId, WordTranslation entry) {
    final list = _videoTranslationHistory[videoId] ??= [];
    final idx = list.indexWhere((t) => t.word == entry.word);
    if (idx >= 0) {
      final previous = list[idx];
      // Evicting a memoized word must not erase a usable offline history row.
      if (!entry.hasContent && previous.hasContent) return;
      if (previous.contextSentence == entry.contextSentence &&
          previous.fromStaleCache == entry.fromStaleCache &&
          previous.translation == entry.translation &&
          previous.definition == entry.definition &&
          previous.phonetic == entry.phonetic &&
          previous.partOfSpeech == entry.partOfSpeech &&
          listEquals(previous.examples, entry.examples)) {
        return;
      }
      list[idx] = entry;
    } else {
      list.insert(0, entry); // newest first
    }
    notifyListeners();
  }

  // ── Watch History Actions ──

  Future<void> addToHistory(YouTubeVideo video, {double? fraction}) async {
    final epoch = resetEpoch;
    await _ensureLoaded();
    if (isStale(epoch)) return;
    _watchHistory.removeWhere((v) => v.videoId == video.videoId);
    _watchHistory.insert(0, video);
    _recommendedVideos.removeWhere((v) => v.videoId == video.videoId);
    _skipped.remove(video.videoId);
    if (fraction != null) {
      _completion[video.videoId] = max(
        _completion[video.videoId] ?? 0.0,
        fraction.clamp(0, 1),
      );
    }
    if (_watchHistory.length > 20) {
      _completion.remove(_watchHistory.removeLast().videoId);
    }
    notifyListeners();
    await _persistWatchHistory();
  }

  Future<void> clearWatchHistory() async {
    final epoch = resetEpoch;
    await _ensureLoaded();
    if (isStale(epoch)) return;
    _watchHistory.clear();
    _completion.clear();
    _skipped.clear();
    notifyListeners();
    await _persistWatchHistory();
  }

  Future<void> _persistWatchHistory() async {
    try {
      final epoch = resetEpoch;
      final prefs = await SharedPreferences.getInstance();
      final key = await UserScopeService.scopedKey(_prefsHistoryKey);
      if (isStale(epoch)) return;
      final list = [
        for (final v in _watchHistory)
          {
            ...v.toJson(),
            if (_completion.containsKey(v.videoId))
              'watched_fraction': _completion[v.videoId],
          },
      ];
      await prefs.setString(key, jsonEncode(list));
    } catch (_) {}
  }

  // ── Recommendations Actions ──

  // Short visits affect only the current session and never become history.
  void skipVideo(String id) {
    _skipped.add(id);
    if (_skipped.length > 20) _skipped.remove(_skipped.first);
  }

  Future<void> loadRecommendations({
    String level = '',
    Iterable<String> studyTerms = const [],
  }) async {
    final request = ++_feedRequest;
    final epoch = resetEpoch;
    bool current() => !isStale(epoch) && request == _feedRequest;
    _isLoadingRecommendations = true;
    recommendationError = null;
    notifyListeners();
    try {
      await _ensureLoaded();
      if (!current()) return;
      final pending = _pendingVideos ??= _repository.discoveryVideos();
      final List<YouTubeVideo> videos;
      try {
        videos = await pending;
      } finally {
        if (identical(_pendingVideos, pending)) _pendingVideos = null;
      }
      if (!current()) return;
      _fallbackVideos = _repository.fallbackVideos;
      if (videos.isEmpty && _repository.discoveryStatus == 'unavailable') {
        recommendationError = '503 discovery unavailable';
      }
      final discovery = VideoDiscovery(
        random: _random,
        level: level,
        studyTerms: studyTerms,
        history: _watchHistory,
        saved: savedVideos,
        completion: _completion,
      );
      _recommendedVideos = discovery.rank(
        videos: videos.where((v) => !_skipped.contains(v.videoId)).toList(),
        previous: _recommendedVideos,
      );
      if (_recommendedVideos.isNotEmpty) {
        trackProductEvent('youtube_feed_loaded', source: 'youtube_explore');
      }
    } catch (e) {
      if (!current()) return;
      recommendationError = e.toString();
      final excluded = {
        ..._skipped,
        for (final video in _watchHistory) video.videoId,
      };
      _recommendedVideos.removeWhere((v) => excluded.contains(v.videoId));
    } finally {
      if (current()) {
        _isLoadingRecommendations = false;
        notifyListeners();
      }
    }
  }

  // ── Clear ──

  /// Clear search results and return to channels view.
  /// Translation history and memory cache are intentionally preserved so
  /// words looked up during this session survive channel navigation.
  void clearSearch() {
    ++_resultsEpoch;
    _isLoading = false;
    _isSearching = false;
    _searchResults = [];
    _searchQuery = '';
    _activeChannelName = '';
    _activeChannelId = '';
    _isCachedBrowse = false;
    _nextPageToken = null;
    _error = null;
    notifyListeners();
  }

  /// Clear everything including translation history.
  /// Call this when the user navigates away from the YouTube section entirely.
  void clearAll() {
    _pendingTranslations.clear();
    _translationMemCache.clear();
    _videoTranslationHistory.clear();
    clearSearch();
  }

  /// Drops everything tied to the signed-in learner. Saved videos and watch
  /// history live under a per-user storage key, so they come back on sign-in.
  void reset() {
    bumpResetEpoch();
    _loaded = null;
    ++_channelsRequest;
    ++_captionsEpoch;
    _isLoadingChannels = false;
    channelsError = null;
    _fallbackVideos = [];
    _pendingVideos = null;
    _channels = [];
    _captions = [];
    _captionsStatus = CaptionsStatus.loading;
    _isLoading = false;
    _isLoadingCaptions = false;
    _isSearching = false;
    _savedVideos.clear();
    _watchHistory.clear();
    _completion.clear();
    _skipped.clear();
    recommendationError = null;
    _recommendedVideos = [];
    _isLoadingRecommendations = false;
    clearAll();
  }

  @override
  void dispose() {
    bumpResetEpoch();
    _pendingTranslations.clear();
    _translationMemCache.clear();
    _videoTranslationHistory.clear();
    super.dispose();
  }

  /// Clear error state.
  void clearError() {
    _error = null;
    notifyListeners();
  }
}
