import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:sqflite/sqflite.dart';

import '../error/exceptions.dart';
import 'database_helper.dart';

class SyncQueueItem {
  SyncQueueItem({
    required this.id,
    required this.userScope,
    required this.queueType,
    required this.payload,
    required this.idempotencyKey,
    required this.retryCount,
    required this.nextRetryAt,
  });

  final int id;
  final String userScope;
  final String queueType;
  final Map<String, dynamic> payload;
  final String idempotencyKey;
  final int retryCount;
  final DateTime nextRetryAt;
}

/// Thrown by a processor when the server refused an item for good: it leaves
/// the queue (a retry cannot succeed) and is reported on `onItemRejected`.
class SyncItemRejectedException implements Exception {
  const SyncItemRejectedException(this.reason);
  final String reason;
  @override
  String toString() => 'SyncItemRejectedException: $reason';
}

class SyncQueueSummary {
  const SyncQueueSummary({
    required this.persistentQueueAvailable,
    required this.readyCount,
    required this.scheduledCount,
    required this.retryingCount,
    required this.totalCount,
  });

  final bool persistentQueueAvailable;
  final int readyCount;
  final int scheduledCount;
  final int retryingCount;
  final int totalCount;

  static const unsupported = SyncQueueSummary(
    persistentQueueAvailable: false,
    readyCount: 0,
    scheduledCount: 0,
    retryingCount: 0,
    totalCount: 0,
  );
}

/// Persistent background sync queue with exponential backoff.
class BackgroundSyncQueueService {
  BackgroundSyncQueueService._();
  static final BackgroundSyncQueueService instance =
      BackgroundSyncQueueService._();

  static const String tableName = 'sync_queue';
  static const String addWordQueue = 'vocab.add_word.v1';
  static const String lexiChatQueue = 'lexi.chat.send.v1';

  final StreamController<String> _enqueuedController =
      StreamController<String>.broadcast();

  /// The queue type of each item as it is stored.
  Stream<String> get onItemEnqueued => _enqueuedController.stream;
  final StreamController<SyncQueueItem> _processedController =
      StreamController<SyncQueueItem>.broadcast();

  Stream<SyncQueueItem> get onItemProcessed => _processedController.stream;

  final StreamController<(SyncQueueItem, String)> _rejectedController =
      StreamController<(SyncQueueItem, String)>.broadcast();

  /// Items the server refused for good, with the processor's reason.
  Stream<(SyncQueueItem, String)> get onItemRejected =>
      _rejectedController.stream;

  bool get _supportsPersistentQueue => !kIsWeb;

  Future<void> enqueue({
    required String userScope,
    required String queueType,
    required Map<String, dynamic> payload,
    required String idempotencyKey,
  }) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    final now = DateTime.now().toIso8601String();

    await db.insert(tableName, {
      'user_scope': userScope,
      'queue_type': queueType,
      'payload': jsonEncode(payload),
      'idempotency_key': idempotencyKey,
      'retry_count': 0,
      'next_retry_at': now,
      'created_at': now,
      'updated_at': now,
    }, conflictAlgorithm: ConflictAlgorithm.ignore);
    _enqueuedController.add(queueType);
  }

  /// Makes items waiting for their next retry due now.
  Future<void> retryNow({
    required String userScope,
    required String queueType,
  }) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    await db.update(
      tableName,
      {'next_retry_at': DateTime.now().toIso8601String()},
      where: 'user_scope = ? AND queue_type = ?',
      whereArgs: [userScope, queueType],
    );
  }

  Future<List<SyncQueueItem>> getPending({
    required String userScope,
    int limit = 50,
  }) async {
    if (!_supportsPersistentQueue) {
      return const [];
    }

    final db = await DatabaseHelper.instance.database;
    final now = DateTime.now().toIso8601String();

    final rows = await db.query(
      tableName,
      where: 'user_scope = ? AND next_retry_at <= ?',
      whereArgs: [userScope, now],
      orderBy: 'created_at ASC',
      limit: limit,
    );

    return rows
        .map(
          (row) => SyncQueueItem(
            id: row['id'] as int,
            userScope: row['user_scope'] as String,
            queueType: row['queue_type'] as String,
            payload:
                jsonDecode(row['payload'] as String) as Map<String, dynamic>,
            idempotencyKey: row['idempotency_key'] as String,
            retryCount: row['retry_count'] as int,
            nextRetryAt: DateTime.parse(row['next_retry_at'] as String),
          ),
        )
        .toList();
  }

  Future<SyncQueueSummary> getSummary({required String userScope}) async {
    if (!_supportsPersistentQueue) {
      return SyncQueueSummary.unsupported;
    }

    final db = await DatabaseHelper.instance.database;
    final now = DateTime.now().toIso8601String();
    final rows = await db.rawQuery(
      '''
SELECT
  COUNT(*) as total_count,
  SUM(CASE WHEN next_retry_at <= ? THEN 1 ELSE 0 END) as ready_count,
  SUM(CASE WHEN next_retry_at > ? THEN 1 ELSE 0 END) as scheduled_count,
  SUM(CASE WHEN retry_count > 0 THEN 1 ELSE 0 END) as retrying_count
FROM $tableName
WHERE user_scope = ?
''',
      [now, now, userScope],
    );

    final row = rows.isEmpty ? const <String, Object?>{} : rows.first;
    return SyncQueueSummary(
      persistentQueueAvailable: true,
      readyCount: _readCount(row['ready_count']),
      scheduledCount: _readCount(row['scheduled_count']),
      retryingCount: _readCount(row['retrying_count']),
      totalCount: _readCount(row['total_count']),
    );
  }

  Future<void> processPending({
    required String userScope,
    required Future<void> Function(SyncQueueItem item) processor,
    int limit = 50,
  }) async {
    final pending = await getPending(userScope: userScope, limit: limit);
    for (final item in pending) {
      // Removed since this batch was read, such as a word deleted meanwhile.
      if (!await _stillQueued(item.id)) continue;
      try {
        await processor(item);
        await _markDone(item.id);
        _processedController.add(item);
      } on SyncItemRejectedException catch (e) {
        await _markDone(item.id);
        _rejectedController.add((item, e.reason));
      } on UnauthorizedException {
        // The owner's session is no longer available. Leave this batch
        // untouched until they return, without penalising their retry budget.
        return;
      } catch (_) {
        await _scheduleRetry(item);
      }
    }
  }

  /// Drops this user's queued items of one type that [matches] accepts.
  Future<void> removeWhere({
    required String userScope,
    required String queueType,
    required bool Function(Map<String, dynamic> payload) matches,
  }) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    final rows = await db.query(
      tableName,
      columns: ['id', 'payload'],
      where: 'user_scope = ? AND queue_type = ?',
      whereArgs: [userScope, queueType],
    );
    for (final row in rows) {
      final payload = jsonDecode(row['payload'] as String);
      if (matches(payload as Map<String, dynamic>)) {
        await _markDone(row['id'] as int);
      }
    }
  }

  Future<bool> _stillQueued(int id) async {
    final db = await DatabaseHelper.instance.database;
    final rows = await db.query(
      tableName,
      columns: ['id'],
      where: 'id = ?',
      whereArgs: [id],
    );
    return rows.isNotEmpty;
  }

  Future<void> clearUserScope(String userScope) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(tableName, where: 'user_scope = ?', whereArgs: [userScope]);
  }

  Future<void> clearAll() async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(tableName);
  }

  Future<void> _markDone(int id) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    await db.delete(tableName, where: 'id = ?', whereArgs: [id]);
  }

  Future<void> _scheduleRetry(SyncQueueItem item) async {
    if (!_supportsPersistentQueue) return;

    final db = await DatabaseHelper.instance.database;
    final nextRetry = _computeBackoff(item.retryCount + 1);

    await db.update(
      tableName,
      {
        'retry_count': item.retryCount + 1,
        'next_retry_at': nextRetry.toIso8601String(),
        'updated_at': DateTime.now().toIso8601String(),
      },
      where: 'id = ?',
      whereArgs: [item.id],
    );
  }

  DateTime _computeBackoff(int retryCount) {
    const baseSeconds = 5;
    const maxSeconds = 300;
    final factor = pow(2, retryCount.clamp(0, 8)).toInt();
    final backoff = min(maxSeconds, baseSeconds * factor);
    return DateTime.now().add(Duration(seconds: backoff));
  }

  int _readCount(Object? value) {
    if (value is int) return value;
    if (value is num) return value.toInt();
    return int.tryParse(value?.toString() ?? '') ?? 0;
  }

  static Future<void> createTable(Database db) async {
    await db.execute('''
CREATE TABLE IF NOT EXISTS $tableName (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_scope TEXT NOT NULL,
  queue_type TEXT NOT NULL,
  payload TEXT NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE,
  retry_count INTEGER NOT NULL DEFAULT 0,
  next_retry_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
)
''');

    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_sync_queue_scope ON $tableName (user_scope)',
    );
    await db.execute(
      'CREATE INDEX IF NOT EXISTS idx_sync_queue_retry ON $tableName (next_retry_at)',
    );
  }
}
