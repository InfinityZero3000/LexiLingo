import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:sqflite/sqflite.dart';
import 'database_helper.dart';
import 'ram_cache.dart';

/// Local SQLite cache for API responses (Layer 1 in 3-layer cache).
///
/// Provides offline-first data access with configurable TTL per content type.
/// Falls back to stale cached data when network is unavailable.
///
/// Phase 0 Infrastructure: Required by all content features.
class LocalCacheService {
  static final LocalCacheService instance = LocalCacheService._();
  LocalCacheService._() : _memoryOnly = kIsWeb, _now = DateTime.now;

  @visibleForTesting
  LocalCacheService.memory({DateTime Function()? now})
    : _memoryOnly = true,
      _now = now ?? DateTime.now;

  final bool _memoryOnly;
  final DateTime Function() _now;

  static const String _tableName = 'api_cache';
  late final _memoryCache = RamCache<_MemoryCacheEntry>(
    now: _now,
    maxEntries: 256,
    maxBytes: 8 * 1024 * 1024,
  );

  // Only idempotent, public feed reads with fully specified cache keys.
  // Keep writes, generated quizzes/transcripts and learner data independent.
  // A key with no joiners needs no completer or JSON copy.
  final _reads = <(int, String, String), Completer<String?>?>{};
  static bool _shareable(String type, String key) => switch (type) {
    'news' => key == 'news:categories' || key.startsWith('news:articles:'),
    'podcast' =>
      key == 'podcast:curated' ||
          key.startsWith('podcast:episodes:') ||
          key.startsWith('podcast:search:'),
    'book' =>
      key.startsWith('books:recommended:') ||
          key.startsWith('books:search:') ||
          key.startsWith('books:browse:'),
    'youtube' =>
      key.startsWith('youtube:captions:') ||
          key.startsWith('youtube:search:') ||
          key.startsWith('youtube:channel_videos:'),
    _ => false,
  };

  void clearMemory() => _memoryCache.clear();

  int pruneMemory() => _memoryCache.prune();

  /// TTL per content type — how long local cache is considered "fresh"
  static const Map<String, Duration> ttlConfig = {
    'news': Duration(hours: 2),
    'youtube': Duration(hours: 24),
    'podcast': Duration(hours: 6),
    'book': Duration(days: 7),
    'dictionary': Duration(days: 30),
    'game': Duration(hours: 12),
    'flashcard': Duration(hours: 6),
  };

  /// Get cached data or fetch from network.
  ///
  /// 1. Check local SQLite cache
  /// 2. If fresh → return cached data
  /// 3. If stale/missing → call [fetchFn]
  /// 4. On network error → return stale cache if available
  ///
  /// A failed fetch with no cached value propagates to the repository.
  Future<Map<String, dynamic>?> getOrFetch({
    required String key,
    required String type,
    required Future<Map<String, dynamic>> Function() fetchFn,
  }) async {
    if (!_shareable(type, key)) return _readMap(key, type, fetchFn);

    // Invalidation, sign-out and memory pressure all advance this generation.
    final id = (_memoryCache.generation, type, key);
    if (_reads.containsKey(id)) {
      final copies = _reads[id] ??= Completer<String?>();
      final encoded = await copies.future;
      return encoded == null
          ? null
          : jsonDecode(encoded) as Map<String, dynamic>;
    }
    _reads[id] = null;
    try {
      final data = await _readMap(
        key,
        type,
        () => fetchFn().timeout(const Duration(seconds: 30)),
      );
      // Snapshot once before the first caller can mutate its own result.
      _reads[id]?.complete(data == null ? null : jsonEncode(data));
      return data;
    } catch (error, stack) {
      _reads[id]?.completeError(error, stack);
      rethrow;
    } finally {
      _reads.remove(id);
    }
  }

  Future<Map<String, dynamic>?> _readMap(
    String key,
    String type,
    Future<Map<String, dynamic>> Function() fetchFn,
  ) async {
    if (_memoryOnly) {
      return _getOrFetchMemory<Map<String, dynamic>>(
        key: key,
        type: type,
        fetchFn: fetchFn,
      );
    }

    final generation = _memoryCache.generation;
    final db = await DatabaseHelper.instance.database;

    // 1. Check local cache
    final cached = await db.query(
      _tableName,
      where: 'cache_key = ?',
      whereArgs: [key],
      limit: 1,
    );

    if (cached.isNotEmpty) {
      final entry = cached.first;
      final updatedAt = DateTime.parse(entry['updated_at'] as String);
      final age = DateTime.now().difference(updatedAt);
      final maxAge = ttlConfig[type] ?? const Duration(hours: 1);

      if (age < maxAge) {
        // Fresh cache
        return jsonDecode(entry['data'] as String) as Map<String, dynamic>;
      }
    }

    // 2. Fetch from backend
    try {
      final result = await fetchFn();
      await _upsert(key, type, jsonEncode(result), generation: generation);
      return result;
    } catch (e) {
      // 3. Serve stale cache on error (offline-first)
      if (cached.isNotEmpty) {
        return jsonDecode(cached.first['data'] as String)
            as Map<String, dynamic>;
      }
      rethrow;
    }
  }

  /// Get cached list data or fetch from network.
  Future<List<dynamic>?> getOrFetchList({
    required String key,
    required String type,
    required Future<List<dynamic>> Function() fetchFn,
  }) async {
    if (_memoryOnly) {
      return _getOrFetchMemory<List<dynamic>>(
        key: key,
        type: type,
        fetchFn: fetchFn,
      );
    }

    final generation = _memoryCache.generation;
    final db = await DatabaseHelper.instance.database;

    final cached = await db.query(
      _tableName,
      where: 'cache_key = ?',
      whereArgs: [key],
      limit: 1,
    );

    if (cached.isNotEmpty) {
      final entry = cached.first;
      final updatedAt = DateTime.parse(entry['updated_at'] as String);
      final age = DateTime.now().difference(updatedAt);
      final maxAge = ttlConfig[type] ?? const Duration(hours: 1);

      if (age < maxAge) {
        return jsonDecode(entry['data'] as String) as List<dynamic>;
      }
    }

    try {
      final result = await fetchFn();
      await _upsert(key, type, jsonEncode(result), generation: generation);
      return result;
    } catch (e) {
      if (cached.isNotEmpty) {
        return jsonDecode(cached.first['data'] as String) as List<dynamic>;
      }
      rethrow;
    }
  }

  /// Store data in cache manually (e.g., after a successful API call).
  Future<void> put(String key, String type, dynamic data) async {
    if (_memoryOnly) {
      _putMemory(key, type, jsonEncode(data));
      return;
    }
    await _upsert(key, type, jsonEncode(data));
  }

  /// Get cached data without fetching (for checking if cache exists).
  Future<dynamic> get(String key) async {
    if (_memoryOnly) {
      final entry = _memoryCache.get(key);
      if (entry == null) return null;
      return jsonDecode(entry.dataJson);
    }

    final db = await DatabaseHelper.instance.database;
    final result = await db.query(
      _tableName,
      where: 'cache_key = ?',
      whereArgs: [key],
      limit: 1,
    );

    if (result.isNotEmpty) {
      return jsonDecode(result.first['data'] as String);
    }
    return null;
  }

  /// Check if a cache entry exists and is fresh.
  Future<bool> isFresh(String key, String type) async {
    if (_memoryOnly) {
      final entry = _memoryCache.get(key);
      if (entry == null) return false;
      final age = _now().difference(entry.updatedAt);
      final maxAge = ttlConfig[type] ?? const Duration(hours: 1);
      return age < maxAge;
    }

    final db = await DatabaseHelper.instance.database;
    final result = await db.query(
      _tableName,
      where: 'cache_key = ?',
      whereArgs: [key],
      limit: 1,
    );

    if (result.isEmpty) return false;

    final updatedAt = DateTime.parse(result.first['updated_at'] as String);
    final age = DateTime.now().difference(updatedAt);
    final maxAge = ttlConfig[type] ?? const Duration(hours: 1);
    return age < maxAge;
  }

  /// Remove a specific cache entry.
  Future<void> invalidate(String key) async {
    _memoryCache.remove(key);
    if (_memoryOnly) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(_tableName, where: 'cache_key = ?', whereArgs: [key]);
  }

  /// Remove all cache entries of a specific type.
  Future<int> invalidateType(String type) async {
    final removed = _memoryCache.removeWhere(
      (_, entry) => entry.contentType == type,
    );
    if (_memoryOnly) return removed;

    final db = await DatabaseHelper.instance.database;
    return await db.delete(
      _tableName,
      where: 'content_type = ?',
      whereArgs: [type],
    );
  }

  /// Remove expired cache entries to free storage.
  Future<int> clearExpired() async {
    if (_memoryOnly) {
      return pruneMemory();
    }

    final db = await DatabaseHelper.instance.database;
    int totalCleared = 0;

    for (final entry in ttlConfig.entries) {
      final cutoff = DateTime.now().subtract(entry.value * 2).toIso8601String();
      final count = await db.delete(
        _tableName,
        where: 'content_type = ? AND updated_at < ?',
        whereArgs: [entry.key, cutoff],
      );
      totalCleared += count;
    }

    return totalCleared;
  }

  /// Get total cache size (number of entries).
  Future<int> getCacheSize() async {
    if (_memoryOnly) {
      pruneMemory();
      return _memoryCache.length;
    }

    final db = await DatabaseHelper.instance.database;
    final result = await db.rawQuery(
      'SELECT COUNT(*) as count FROM $_tableName',
    );
    return Sqflite.firstIntValue(result) ?? 0;
  }

  /// Get cache entry counts grouped by content type.
  Future<Map<String, int>> getCacheCountsByType() async {
    if (_memoryOnly) {
      pruneMemory();
      final counts = <String, int>{};
      for (final entry in _memoryCache.values) {
        counts.update(
          entry.contentType,
          (value) => value + 1,
          ifAbsent: () => 1,
        );
      }
      return counts;
    }

    final db = await DatabaseHelper.instance.database;
    final rows = await db.rawQuery(
      'SELECT content_type, COUNT(*) as count FROM $_tableName GROUP BY content_type',
    );

    return {
      for (final row in rows)
        row['content_type'] as String: (row['count'] as int?) ?? 0,
    };
  }

  /// Keys holding the signed-in learner's own data. Everything else here is
  /// public content (news, books, podcasts, videos, dictionary) and stays
  /// across a sign-out, so it is still there offline for the next learner.
  static const List<String> perUserKeyPrefixes = [
    'proficiency:',
    'due_vocab_',
    'xp:',
  ];

  static bool isPerUserKey(String key) =>
      perUserKeyPrefixes.any(key.startsWith);

  /// Drops the learner's entries held in memory, at once. Sign-out calls it
  /// before anything awaits, so a screen built a moment later cannot read the
  /// previous learner's XP or proficiency out of the web cache.
  void clearUserMemory() {
    _memoryCache.removeWhere((key, _) => isPerUserKey(key));
  }

  @visibleForTesting
  void debugPutMemory(String key, dynamic data, [String type = 'game']) {
    _putMemory(key, type, jsonEncode(data));
  }

  @visibleForTesting
  Set<String> get debugMemoryKeys => _memoryCache.keys.toSet();

  /// Remove the entries in [perUserKeyPrefixes], stored and in memory.
  Future<void> clearUserEntries() async {
    clearUserMemory();
    if (_memoryOnly) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(
      _tableName,
      where: perUserKeyPrefixes
          .map((p) => 'substr(cache_key, 1, ${p.length}) = ?')
          .join(' OR '),
      whereArgs: perUserKeyPrefixes,
    );
  }

  /// Clear all cache data.
  Future<void> clearAll() async {
    clearMemory();
    if (_memoryOnly) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(_tableName);
  }

  // ──── Private helpers ────

  Future<void> _upsert(
    String key,
    String type,
    String dataJson, {
    int? generation,
  }) async {
    final expectedGeneration = generation ?? _memoryCache.generation;
    final db = await DatabaseHelper.instance.database;
    if (expectedGeneration != _memoryCache.generation) return;
    final now = DateTime.now().toIso8601String();

    await db.insert(_tableName, {
      'cache_key': key,
      'content_type': type,
      'data': dataJson,
      'updated_at': now,
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  void _putMemory(String key, String type, String dataJson) {
    _memoryCache.put(
      key,
      _MemoryCacheEntry(
        contentType: type,
        dataJson: dataJson,
        updatedAt: _now(),
      ),
      sizeBytes: (key.length + dataJson.length) * 2,
      retention: (ttlConfig[type] ?? const Duration(hours: 1)) * 2,
    );
  }

  Future<T> _getOrFetchMemory<T>({
    required String key,
    required String type,
    required Future<T> Function() fetchFn,
  }) async {
    final cached = _memoryCache.get(key);
    final ttl = ttlConfig[type] ?? const Duration(hours: 1);
    if (cached != null && _now().difference(cached.updatedAt) < ttl) {
      return jsonDecode(cached.dataJson) as T;
    }

    final generation = _memoryCache.generation;
    try {
      final result = await fetchFn();
      if (generation == _memoryCache.generation) {
        _putMemory(key, type, jsonEncode(result));
      }
      return result;
    } catch (_) {
      if (generation == _memoryCache.generation) {
        final fallback = _memoryCache.get(key);
        if (fallback != null) return jsonDecode(fallback.dataJson) as T;
      }
      rethrow;
    }
  }

  /// Create the cache table (called from DatabaseHelper migration).
  static Future<void> createTable(Database db) async {
    await db.execute('''
CREATE TABLE IF NOT EXISTS $_tableName (
  cache_key TEXT PRIMARY KEY,
  content_type TEXT NOT NULL,
  data TEXT NOT NULL,
  updated_at TEXT NOT NULL
)
''');
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_cache_type ON $_tableName (content_type)',
    );
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_cache_updated ON $_tableName (updated_at)',
    );
  }
}

class _MemoryCacheEntry {
  final String contentType;
  final String dataJson;
  final DateTime updatedAt;

  _MemoryCacheEntry({
    required this.contentType,
    required this.dataJson,
    required this.updatedAt,
  });
}
