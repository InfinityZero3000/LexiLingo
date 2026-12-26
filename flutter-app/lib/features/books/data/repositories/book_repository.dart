import 'package:lexilingo_app/core/storage/fresh_preferences.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';

import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_config.dart';
import '../../../../core/network/response_models.dart';
import '../../../../core/services/local_cache_service.dart';
import '../../../../core/services/ram_cache.dart';
import '../../domain/entities/book_entities.dart';

/// Data access layer for books.
///
/// Combines backend API (Gutendex + Open Library proxy) with
/// local SQLite cache and SharedPreferences for offline access.
///
/// Phase 5: Book Reading.
class BookRepository {
  final http.Client _client;
  final LocalCacheService _cache;
  final ApiClient? _apiClient;

  BookRepository({
    http.Client? client,
    LocalCacheService? cache,
    ApiClient? apiClient,
    DateTime Function()? now,
  }) : _client = client ?? http.Client(),
       _cache = cache ?? LocalCacheService.instance,
       _apiClient = apiClient,
       _textCache = RamCache<String>(
         maxEntries: 3,
         maxBytes: 4 * 1024 * 1024,
         now: now,
       );

  String get _baseUrl => '${ApiConfig.baseUrl}/books';

  String _stableFingerprint(String value) {
    var hash = 0x811c9dc5;
    for (final codeUnit in value.codeUnits.take(2000)) {
      hash ^= codeUnit;
      hash = (hash * 0x01000193) & 0xffffffff;
    }
    return hash.toRadixString(16).padLeft(8, '0');
  }

  // ── Book Discovery ────────────────────────────────────────────

  /// Fetch curated books, optionally filtered by [cefrLevel].
  Future<List<Book>> getRecommendedBooks({String? cefrLevel}) async {
    final params = <String, String>{if (cefrLevel != null) 'level': cefrLevel};
    final cacheKey = 'books:recommended:${cefrLevel ?? 'all'}';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'book',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/recommended',
        ).replace(queryParameters: params.isEmpty ? null : params);
        final response = await _client.get(uri);
        if (response.statusCode != 200) {
          throw Exception(
            'Failed to load recommended books: ${response.statusCode}',
          );
        }
        return jsonDecode(response.body) as Map<String, dynamic>;
      },
    );

    final books = (data?['books'] as List<dynamic>? ?? [])
        .map((e) => Book.fromJson(e as Map<String, dynamic>))
        .toList();
    return books;
  }

  /// Search for books across Gutendex + Open Library.
  Future<List<Book>> searchBooks({
    required String query,
    String? cefrLevel,
    int page = 1,
  }) async {
    final params = <String, String>{
      'q': query,
      'page': page.toString(),
      if (cefrLevel != null) 'level': cefrLevel,
    };
    final cacheKey =
        'books:search:${query.toLowerCase()}:lvl:${cefrLevel ?? 'all'}:p:$page';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'book',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/search',
        ).replace(queryParameters: params);
        final response = await _client.get(uri);
        if (response.statusCode != 200) {
          throw Exception('Book search failed: ${response.statusCode}');
        }
        return jsonDecode(response.body) as Map<String, dynamic>;
      },
    );

    return (data?['books'] as List<dynamic>? ?? [])
        .map((e) => Book.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  /// Browse books by CEFR level — triggered by horizontal scroll pagination.
  Future<List<Book>> browseByLevel({
    required String level,
    int page = 1,
    String? topic,
  }) async {
    final params = <String, String>{
      'level': level,
      'page': page.toString(),
      if (topic != null) 'topic': topic,
    };
    final cacheKey =
        'books:browse:${level.toLowerCase()}:t:${topic ?? 'all'}:p:$page';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'book',
      fetchFn: () async {
        final uri = Uri.parse(
          '$_baseUrl/browse',
        ).replace(queryParameters: params);
        final response = await _client.get(uri);
        if (response.statusCode != 200) {
          throw Exception('Browse failed: ${response.statusCode}');
        }
        return jsonDecode(response.body) as Map<String, dynamic>;
      },
    );

    return (data?['books'] as List<dynamic>? ?? [])
        .map((e) => Book.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  // ── Quiz ─────────────────────────────────────────────────────

  /// Fetch the comprehension quiz for [bookId] chapter [chapter].
  Future<BookQuiz> getChapterQuiz({
    required String bookId,
    required int chapter,
    Book? book,
    String? chapterExcerpt,
  }) async {
    final hasContext = chapterExcerpt?.trim().isNotEmpty == true;
    // v2: quizzes now ship without their key and carry a quiz_key.
    final cacheKey = hasContext
        ? 'books:quiz:v2:$bookId:ch:$chapter:ctx:${_stableFingerprint(chapterExcerpt!.trim())}'
        : 'books:quiz:v2:$bookId:ch:$chapter';

    final data = await _cache.getOrFetch(
      key: cacheKey,
      type: 'book',
      fetchFn: () async {
        final params = <String, String>{
          'chapter': chapter.toString(),
          if (book?.title.isNotEmpty == true) 'book_title': book!.title,
          if (book?.cefrLevel.isNotEmpty == true) 'cefr_level': book!.cefrLevel,
          if (hasContext) 'chapter_text': chapterExcerpt!.trim(),
        };
        final uri = Uri.parse(
          '$_baseUrl/$bookId/quiz',
        ).replace(queryParameters: params);
        final response = await _client.get(uri);
        if (response.statusCode != 200) {
          throw Exception('Quiz fetch failed: ${response.statusCode}');
        }
        return jsonDecode(response.body) as Map<String, dynamic>;
      },
    );

    return BookQuiz.fromJson(data ?? {});
  }

  /// Reading state is the learner's own and not on the server: keyed by user,
  /// so it outlives a sign-out and never shows to the next account.
  Future<String> _k(String base) => UserScopeService.scopedKey(base);

  // ── Reading Progress ──────────────────────────────────────────

  static const _progressKeyPrefix = 'book_progress_';

  Future<UserBook?> getProgress(String bookId) async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(await _k('$_progressKeyPrefix$bookId'));
    if (raw == null) return null;
    return UserBook.fromJson(jsonDecode(raw) as Map<String, dynamic>);
  }

  Future<void> saveProgress(UserBook progress) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      await _k('$_progressKeyPrefix${progress.bookId}'),
      jsonEncode(progress.toJson()),
    );
  }

  /// Every stored progress record; a corrupt one is skipped, not fatal.
  Future<List<UserBook>> getAllProgress() async {
    final prefs = await SharedPreferences.getInstance();
    final result = <UserBook>[];
    final prefix = await _k(_progressKeyPrefix);
    for (final key in prefs.getKeys().where((k) => k.startsWith(prefix))) {
      try {
        result.add(
          UserBook.fromJson(
            jsonDecode(prefs.getString(key)!) as Map<String, dynamic>,
          ),
        );
      } catch (_) {
        continue;
      }
    }
    return result;
  }

  // ── Continue reading ──────────────────────────────────────────

  // Not under _progressKeyPrefix: getAllProgress would try to parse it.
  static const _readingDataPrefix = 'book_reading_data_';

  /// Remember the book itself next to its progress, so a "continue reading"
  /// card can be drawn without refetching it.
  Future<void> saveReadingSnapshot(Book book) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      await _k('$_readingDataPrefix${book.id}'),
      jsonEncode(book.toJson()),
    );
  }

  /// Started-but-unfinished books, most recently read first. A book with no
  /// stored snapshot (read before snapshots existed) falls back to its saved
  /// copy, and is left out if there is neither.
  Future<List<ReadingEntry>> getContinueReading({int limit = 5}) async {
    final prefs = await SharedPreferences.getInstance();
    final inProgress =
        (await getAllProgress())
            .where(
              (p) =>
                  p.lastReadAt != null &&
                  p.totalPages > 0 &&
                  p.currentPage > 0 &&
                  p.currentPage < p.totalPages - 1,
            )
            .toList()
          ..sort((a, b) => b.lastReadAt!.compareTo(a.lastReadAt!));

    final entries = <ReadingEntry>[];
    for (final progress in inProgress) {
      final book =
          _storedBook(
            prefs,
            await _k('$_readingDataPrefix${progress.bookId}'),
          ) ??
          _storedBook(
            prefs,
            await _k('$_savedBookDataPrefix${progress.bookId}'),
          );
      if (book != null) {
        entries.add(ReadingEntry(book: book, progress: progress));
      }
      if (entries.length == limit) break;
    }
    return entries;
  }

  Book? _storedBook(SharedPreferences prefs, String key) {
    final raw = prefs.getString(key);
    if (raw == null) return null;
    try {
      return Book.fromJson(jsonDecode(raw) as Map<String, dynamic>);
    } catch (_) {
      return null;
    }
  }

  // ── Saved Books ───────────────────────────────────────────────

  static const _savedBooksKey = 'book_saved_ids';
  static const _savedBookDataPrefix = 'book_saved_data_';

  Future<bool> isBookSaved(String bookId) async {
    final prefs = await SharedPreferences.getInstance();
    final ids = prefs.getStringList(await _k(_savedBooksKey)) ?? [];
    return ids.contains(bookId);
  }

  Future<void> saveBook(Book book) async {
    final prefs = await freshPreferences();
    final ids = prefs.getStringList(await _k(_savedBooksKey)) ?? [];
    if (!ids.contains(book.id)) {
      ids.add(book.id);
      await prefs.setStringList(await _k(_savedBooksKey), ids);
    }
    // Persist enough data to restore book without API call
    final data = jsonEncode(book.toJson());
    await prefs.setString(await _k('$_savedBookDataPrefix${book.id}'), data);
  }

  Future<void> unsaveBook(String bookId) async {
    final prefs = await freshPreferences();
    final ids = prefs.getStringList(await _k(_savedBooksKey)) ?? [];
    ids.remove(bookId);
    await prefs.setStringList(await _k(_savedBooksKey), ids);
    await prefs.remove(await _k('$_savedBookDataPrefix$bookId'));
  }

  Future<List<Book>> getSavedBooks() async {
    final prefs = await SharedPreferences.getInstance();
    final ids = prefs.getStringList(await _k(_savedBooksKey)) ?? [];
    final books = <Book>[];
    for (final id in ids) {
      final raw = prefs.getString(await _k('$_savedBookDataPrefix$id'));
      if (raw != null) {
        try {
          books.add(Book.fromJson(jsonDecode(raw) as Map<String, dynamic>));
        } catch (_) {}
      }
    }
    return books;
  }

  // ── Bookmarks ─────────────────────────────────────────────────

  static const _bookmarksKeyPrefix = 'book_bookmarks_';

  Future<List<Bookmark>> getBookmarks(String bookId) async {
    final prefs = await freshPreferences();
    final raw = prefs.getString(await _k('$_bookmarksKeyPrefix$bookId'));
    if (raw == null) return [];
    final list = jsonDecode(raw) as List<dynamic>;
    return list
        .map((e) => Bookmark.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  Future<void> addBookmark(Bookmark bookmark) async {
    final bookmarks = await getBookmarks(bookmark.bookId);
    final updated = [...bookmarks.where((b) => b.id != bookmark.id), bookmark]
      ..sort(
        (a, b) => (a.offset ?? 0) != (b.offset ?? 0)
            ? (a.offset ?? 0).compareTo(b.offset ?? 0)
            : a.page.compareTo(b.page),
      );

    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      await _k('$_bookmarksKeyPrefix${bookmark.bookId}'),
      jsonEncode(updated.map((b) => b.toJson()).toList()),
    );
  }

  Future<void> removeBookmarks(String bookId, Set<String> ids) async {
    final bookmarks = await getBookmarks(bookId);
    final updated = bookmarks.where((b) => !ids.contains(b.id)).toList();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      await _k('$_bookmarksKeyPrefix$bookId'),
      jsonEncode(updated.map((b) => b.toJson()).toList()),
    );
  }

  Future<void> removeBookmark(String bookId, int page) async {
    final bookmarks = await getBookmarks(bookId);
    final updated = bookmarks.where((b) => b.page != page).toList();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      await _k('$_bookmarksKeyPrefix$bookId'),
      jsonEncode(updated.map((b) => b.toJson()).toList()),
    );
  }

  Future<bool> isBookmarked(String bookId, int page) async {
    final bookmarks = await getBookmarks(bookId);
    return bookmarks.any((b) => b.page == page);
  }

  // ── Reader Settings ───────────────────────────────────────────

  static const _settingsKey = 'reader_settings';

  Future<ReaderSettings> getReaderSettings() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_settingsKey);
    if (raw == null) return const ReaderSettings();
    return ReaderSettings.fromJson(jsonDecode(raw) as Map<String, dynamic>);
  }

  Future<void> saveReaderSettings(ReaderSettings settings) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_settingsKey, jsonEncode(settings.toJson()));
  }

  // ── Offline Download (plain text) ─────────────────────────────

  static const _downloadedKeyPrefix = 'book_downloaded_';

  /// Download and cache the plain-text content of [book].
  ///
  /// Returns the local file path on success.
  Future<String> downloadBook(Book book) async {
    if (kIsWeb) {
      throw UnsupportedError('Book downloading is not supported on Web.');
    }
    final appDir = await getApplicationDocumentsDirectory();
    final booksDir = Directory('${appDir.path}/books');
    if (!booksDir.existsSync()) booksDir.createSync(recursive: true);

    final safeId = book.id.replaceAll(RegExp(r'[^\w-]'), '_');
    final filePath = '${booksDir.path}/$safeId.txt';

    if (!File(filePath).existsSync()) {
      final request = http.Request('GET', Uri.parse(book.downloadUrl))
        ..followRedirects = true
        ..maxRedirects = 5
        ..headers['User-Agent'] = 'LexiLingo/1.0 (English learning app)';
      var streamed = await _client.send(request);
      // Handle redirect manually if needed
      if (streamed.statusCode == 301 || streamed.statusCode == 302) {
        final location = streamed.headers['location'];
        if (location != null) {
          final redirectRequest = http.Request('GET', Uri.parse(location))
            ..followRedirects = true
            ..maxRedirects = 5
            ..headers['User-Agent'] = 'LexiLingo/1.0 (English learning app)';
          streamed = await _client.send(redirectRequest);
        }
      }
      if (streamed.statusCode >= 400) {
        throw Exception('Download failed: HTTP ${streamed.statusCode}');
      }
      final bytes = await streamed.stream.toBytes();
      final text = utf8.decode(bytes, allowMalformed: true);
      _assertPlainText(text, book.downloadUrl);
      await File(filePath).writeAsString(text);
    }

    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('$_downloadedKeyPrefix${book.id}', filePath);
    return filePath;
  }

  Future<String?> getDownloadedPath(String bookId) async {
    if (kIsWeb) return null;
    final prefs = await SharedPreferences.getInstance();
    final path = prefs.getString('$_downloadedKeyPrefix$bookId');
    if (path == null) return null;
    return File(path).existsSync() ? path : null;
  }

  Future<void> deleteDownload(String bookId) async {
    if (kIsWeb) return;
    final prefs = await SharedPreferences.getInstance();
    final path = prefs.getString('$_downloadedKeyPrefix$bookId');
    if (path != null && File(path).existsSync()) {
      await File(path).delete();
    }
    await prefs.remove('$_downloadedKeyPrefix$bookId');
  }

  bool isDownloaded(String bookId, {required String downloadedPath}) =>
      !kIsWeb && downloadedPath.isNotEmpty && File(downloadedPath).existsSync();

  /// Grade one quiz answer on the server. The first answer to a question is
  /// the one that counts; the result carries `correct`, `correct_index` and
  /// `explanation`.
  Future<Map<String, dynamic>> answerQuizQuestion({
    required String quizKey,
    required String questionId,
    required int selectedIndex,
  }) async {
    final client = _apiClient;
    if (client == null) throw StateError('BookRepository has no ApiClient');
    return client.post(
      '/content-quiz/answer',
      body: {
        'quiz_key': quizKey,
        'question_id': questionId,
        'selected_index': selectedIndex,
      },
    );
  }

  /// Close a section quiz: the server pays its XP and records the evidence.
  Future<Map<String, dynamic>> completeQuiz({
    required String quizKey,
    String? cefrLevel,
  }) async {
    final client = _apiClient;
    if (client == null) throw StateError('BookRepository has no ApiClient');
    return client.post(
      '/content-quiz/complete',
      body: {
        'quiz_key': quizKey,
        if (cefrLevel != null && cefrLevel.isNotEmpty) 'cefr_level': cefrLevel,
      },
    );
  }

  // ── XP Award ─────────────────────────────────────────────────

  /// Award XP for book activity (quiz completion, reading milestone).
  ///
  /// Silently returns on failure — XP awards should never block UX.
  Future<void> awardXP({
    required int baseXp,
    required String sourceId,
    String sourceDetail = 'book_reading',
  }) async {
    final client = _apiClient;
    if (client == null) return;

    try {
      await client.post(
        '/xp/award',
        body: {
          'source': 'book',
          'base_xp': baseXp,
          'source_id': sourceId,
          'source_detail': sourceDetail,
        },
      );
    } catch (e) {
      debugPrint('BookRepository.awardXP: $e');
    }
  }

  /// Refusals that mean "not yet": keep reading and the milestone pays later.
  static const milestoneRetryReasons = {
    'milestone_not_reached',
    'content_budget',
  };

  /// Claim a reading milestone; false when the server asked to try again later.
  ///
  /// Silent like [awardXP]: a refusal never reaches the reader as an error.
  Future<bool> awardMilestone({
    required int baseXp,
    required String sourceId,
    required String sourceDetail,
  }) async {
    final client = _apiClient;
    if (client == null) return true;
    try {
      await client.post(
        '/xp/award',
        body: {
          'source': 'book',
          'base_xp': baseXp,
          'source_id': sourceId,
          'source_detail': sourceDetail,
        },
      );
      return true;
    } on ApiErrorException catch (e) {
      final reason = e.details?['reason'];
      debugPrint('BookRepository.awardMilestone: ${e.code} $reason');
      return !milestoneRetryReasons.contains(reason);
    } catch (e) {
      debugPrint('BookRepository.awardMilestone: $e');
      return false;
    }
  }

  // ── Text Content ──────────────────────────────────────────────

  // Public-domain text is shared across accounts; reading state remains scoped.
  final RamCache<String> _textCache;
  final _textRequests = <String, Future<String>>{};
  static const textFetchTimeout = Duration(seconds: 25);
  static const _textRetention = Duration(minutes: 30);

  void clearTextCache() {
    _textCache.clear();
    _textRequests.clear();
  }

  void pruneTextCache() => _textCache.prune();

  /// Reuse recently read books and coalesce concurrent opens of the same URL.
  Future<String> fetchBookText(Book book) async {
    final key = '${book.id}:${book.downloadUrl}';
    final cached = _textCache.get(key);
    if (cached != null) return cached;
    final pending = _textRequests[key];
    if (pending != null) return pending;

    final generation = _textCache.generation;
    final request = _fetchBookText(book);
    _textRequests[key] = request;
    try {
      final text = await request;
      if (_textCache.generation == generation) {
        _textCache.put(
          key,
          text,
          sizeBytes: text.length * 2,
          retention: _textRetention,
        );
      }
      return text;
    } finally {
      if (identical(_textRequests[key], request)) {
        _textRequests.remove(key);
      }
    }
  }

  Future<String> _fetchBookText(Book book) async {
    if (!kIsWeb) {
      final localPath = await getDownloadedPath(book.id);
      if (localPath != null) {
        final text = await File(localPath).readAsString();
        _assertPlainText(text, book.downloadUrl);
        return text;
      }
    }
    final response = await _client
        .get(
          Uri.parse(book.downloadUrl),
          headers: kIsWeb
              ? null
              : {'User-Agent': 'LexiLingo/1.0 (English learning app)'},
        )
        .timeout(textFetchTimeout);
    if (response.statusCode != 200) {
      throw Exception('Failed to fetch book text: HTTP ${response.statusCode}');
    }
    final text = utf8.decode(response.bodyBytes);
    _assertPlainText(text, book.downloadUrl);
    if (text.trim().isEmpty) throw const FormatException('Empty book text');
    return text;
  }

  /// Throws if the content appears to be HTML rather than plain text.
  void _assertPlainText(String content, String url) {
    final trimmed = content.replaceFirst('\uFEFF', '').trimLeft();
    if (RegExp(
      r'^<(?:!doctype|html|head|body)\b',
      caseSensitive: false,
    ).hasMatch(trimmed)) {
      throw Exception(
        'Book source returned HTML instead of plain text. '
        'The server may be rate-limiting requests. Please try again later.',
      );
    }
  }
}
