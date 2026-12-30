import 'package:lexilingo_app/core/storage/fresh_preferences.dart';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;

import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_remote_datasource.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:shared_preferences/shared_preferences.dart';

class MistakeNotebookRepository {
  static const _storageKey = 'mistake_notebook_entries_v1';
  static const _pendingOpsKey = 'mistake_notebook_pending_ops_v1';

  final Future<SharedPreferences> Function() _prefsFactory;
  final MistakeNotebookRemoteDataSource? _remoteDataSource;
  final bool _syncEnabled;

  const MistakeNotebookRepository({
    Future<SharedPreferences> Function()? prefsFactory,
    MistakeNotebookRemoteDataSource? remoteDataSource,
    bool syncEnabled = true,
  }) : _prefsFactory = prefsFactory ?? freshPreferences,
       _remoteDataSource = remoteDataSource,
       _syncEnabled = syncEnabled;

  Future<List<MistakeNotebookEntry>> getEntries({
    bool localOnly = false,
  }) async {
    final localEntries = await _getLocalEntries();
    // Writes persist the complete sorted snapshot before sync or enqueue.
    // Only opening and explicit refresh need to fetch every remote page.
    if (localOnly) return localEntries;
    final remote = _remote;
    if (remote == null) return localEntries;

    try {
      await _flushPendingOps(remote);
      final pendingIds = await _pendingEntryIds();
      final remoteEntries = (await remote.getEntries(
        status: 'all',
      )).where((entry) => !pendingIds.contains(entry.id)).toList();
      final merged = _mergeEntries(localEntries, remoteEntries);
      await _saveEntries(merged);
      return merged;
    } catch (_) {
      return localEntries;
    }
  }

  Future<void> saveMistake(MistakeNotebookEntry entry) async {
    final entries = (await _getLocalEntries()).toList();
    final index = entries.indexWhere((item) => item.id == entry.id);

    final nextEntry = index == -1
        ? entry
        : entry.copyWith(
            reviewCount: entries[index].reviewCount,
            clearReviewedAt: true,
          );

    if (index == -1) {
      entries.add(nextEntry);
    } else {
      entries[index] = nextEntry;
    }

    await _saveEntries(sortMistakes(entries));
    await _syncOrQueue({'type': 'upsert', 'entry': nextEntry.toJson()});
  }

  // Return the persisted ordering to the caller. Reading preferences again
  // would decode and sort the entire notebook twice for a single action.
  Future<List<MistakeNotebookEntry>> markReviewed(String id) async {
    final entries = (await _getLocalEntries()).toList();
    final index = entries.indexWhere((entry) => entry.id == id);
    if (index == -1) return entries;

    entries[index] = entries[index].copyWith(
      reviewedAt: DateTime.now(),
      reviewCount: entries[index].reviewCount + 1,
    );
    return _commit(sortMistakes(entries), 'review', id);
  }

  Future<List<MistakeNotebookEntry>> reopen(String id) async {
    final entries = (await _getLocalEntries()).toList();
    final index = entries.indexWhere((entry) => entry.id == id);
    if (index == -1) return entries;

    entries[index] = entries[index].copyWith(clearReviewedAt: true);
    return _commit(sortMistakes(entries), 'reopen', id);
  }

  Future<List<MistakeNotebookEntry>> delete(String id) async {
    final entries = (await _getLocalEntries()).toList();
    entries.removeWhere((entry) => entry.id == id);
    return _commit(entries, 'delete', id);
  }

  Future<void> clearReviewed() async {
    final entries = (await _getLocalEntries()).toList();
    final reviewedIds = entries
        .where((entry) => entry.isReviewed)
        .map((entry) => entry.id)
        .toList();
    entries.removeWhere((entry) => entry.isReviewed);
    await _saveEntries(entries);

    for (final id in reviewedIds) {
      await _syncOrQueue({'type': 'delete', 'id': id});
    }
  }

  MistakeNotebookRemoteDataSource? get _remote {
    if (!_syncEnabled) return null;
    if (_remoteDataSource != null) return _remoteDataSource;
    if (!sl.isRegistered<ApiClient>()) return null;
    return ApiMistakeNotebookRemoteDataSource(apiClient: sl<ApiClient>());
  }

  Future<List<MistakeNotebookEntry>> _getLocalEntries() async {
    final prefs = await _prefsFactory();
    return _decodeEntries(prefs.getString(await _scopedKey(_storageKey)));
  }

  List<MistakeNotebookEntry> _decodeEntries(String? raw) {
    if (raw == null || raw.isEmpty) return const [];

    try {
      final decoded = jsonDecode(raw) as List<dynamic>;
      return sortMistakes(
        decoded
            .whereType<Map<String, dynamic>>()
            .map(MistakeNotebookEntry.fromJson)
            .where((entry) => entry.id.isNotEmpty)
            .toList(),
      );
    } catch (_) {
      return const [];
    }
  }

  Future<({SharedPreferences prefs, String key, String raw})> _saveEntries(
    List<MistakeNotebookEntry> entries,
  ) async {
    final prefs = await _prefsFactory();
    final key = await _scopedKey(_storageKey);
    final raw = jsonEncode(entries.map((entry) => entry.toJson()).toList());
    await prefs.setString(key, raw);
    return (prefs: prefs, key: key, raw: raw);
  }

  Future<List<MistakeNotebookEntry>> _commit(
    List<MistakeNotebookEntry> entries,
    String type,
    String id,
  ) async {
    final saved = await _saveEntries(entries);
    await _syncOrQueue({'type': type, 'id': id});
    // A different route or web tab can write while the server is responding.
    // Decode again only if the same learner's stored snapshot changed.
    if (kIsWeb) await saved.prefs.reload();
    final current = saved.prefs.getString(saved.key);
    return current == saved.raw ? entries : _decodeEntries(current);
  }

  Future<void> _syncOrQueue(Map<String, dynamic> op) async {
    final remote = _remote;
    if (remote == null) {
      await _queuePendingOp(op);
      return;
    }

    try {
      await _flushPendingOps(remote);
      await _applyRemoteOp(remote, op);
    } catch (_) {
      await _queuePendingOp(op);
    }
  }

  static Future<void>? _flushInFlight;

  /// One flush at a time: two would send the same review twice.
  Future<void> _flushPendingOps(MistakeNotebookRemoteDataSource remote) =>
      _flushInFlight ??= _sendPendingOps(
        remote,
      ).whenComplete(() => _flushInFlight = null);

  /// The queue is re-read after every request and only the sent operation is
  /// removed, so one queued meanwhile, here or in another tab, survives.
  Future<void> _sendPendingOps(MistakeNotebookRemoteDataSource remote) async {
    final pendingOpsKey = await _scopedKey(_pendingOpsKey);
    while (true) {
      final ops = _decodePendingOps(
        (await _prefsFactory()).getString(pendingOpsKey),
      );
      if (ops.isEmpty) return;
      // The request carries the current token: never send these as someone else.
      if (await _scopedKey(_pendingOpsKey) != pendingOpsKey) return;

      try {
        await _applyRemoteOp(remote, ops.first);
      } catch (_) {
        return;
      }

      final sent = jsonEncode(ops.first);
      final prefs = await _prefsFactory();
      final latest = _decodePendingOps(prefs.getString(pendingOpsKey));
      final at = latest.indexWhere((op) => jsonEncode(op) == sent);
      if (at != -1) latest.removeAt(at);
      await prefs.setString(pendingOpsKey, jsonEncode(latest));
    }
  }

  Future<void> _queuePendingOp(Map<String, dynamic> op) async {
    final prefs = await _prefsFactory();
    final pendingOpsKey = await _scopedKey(_pendingOpsKey);
    final ops = _decodePendingOps(prefs.getString(pendingOpsKey));
    ops.add(op);
    await prefs.setString(pendingOpsKey, jsonEncode(ops));
  }

  Future<void> _applyRemoteOp(
    MistakeNotebookRemoteDataSource remote,
    Map<String, dynamic> op,
  ) async {
    try {
      await _sendRemoteOp(remote, op);
    } on ApiErrorException catch (e) {
      // Deleted on another device: nothing is left to change, and keeping the
      // operation would hold back every one queued behind it.
      if (e.code != ErrorCodes.notFound || op['type'] == 'upsert') rethrow;
    }
  }

  Future<void> _sendRemoteOp(
    MistakeNotebookRemoteDataSource remote,
    Map<String, dynamic> op,
  ) async {
    switch (op['type']) {
      case 'upsert':
        final rawEntry = op['entry'];
        if (rawEntry is Map<String, dynamic>) {
          await remote.saveMistake(MistakeNotebookEntry.fromJson(rawEntry));
        }
        break;
      case 'review':
        final id = op['id'] as String?;
        if (id != null && id.isNotEmpty) await remote.markReviewed(id);
        break;
      case 'reopen':
        final id = op['id'] as String?;
        if (id != null && id.isNotEmpty) await remote.reopen(id);
        break;
      case 'delete':
        final id = op['id'] as String?;
        if (id != null && id.isNotEmpty) await remote.delete(id);
        break;
    }
  }

  List<Map<String, dynamic>> _decodePendingOps(String? raw) {
    if (raw == null || raw.isEmpty) return [];
    try {
      final decoded = jsonDecode(raw) as List<dynamic>;
      return decoded.whereType<Map<String, dynamic>>().toList();
    } catch (_) {
      return [];
    }
  }

  Future<Set<String>> _pendingEntryIds() async {
    final prefs = await _prefsFactory();
    final ops = _decodePendingOps(
      prefs.getString(await _scopedKey(_pendingOpsKey)),
    );
    final ids = <String>{};
    for (final op in ops) {
      final id = op['id'] as String?;
      if (id != null && id.isNotEmpty) {
        ids.add(id);
        continue;
      }
      final rawEntry = op['entry'];
      if (rawEntry is Map<String, dynamic>) {
        final entryId = rawEntry['id'] as String?;
        if (entryId != null && entryId.isNotEmpty) ids.add(entryId);
      }
    }
    return ids;
  }

  List<MistakeNotebookEntry> _mergeEntries(
    List<MistakeNotebookEntry> localEntries,
    List<MistakeNotebookEntry> remoteEntries,
  ) {
    final merged = <String, MistakeNotebookEntry>{};
    for (final entry in [...remoteEntries, ...localEntries]) {
      final current = merged[entry.id];
      if (current == null || !entry.createdAt.isBefore(current.createdAt)) {
        merged[entry.id] = entry;
      }
    }
    return sortMistakes(merged.values.toList());
  }

  Future<String> _scopedKey(String baseKey) async {
    final scope = await UserScopeService.getScopeOrDefault();
    if (scope == 'anonymous') return baseKey;
    return '$baseKey:$scope';
  }
}

List<MistakeNotebookEntry> sortMistakes(List<MistakeNotebookEntry> entries) {
  final sorted = [...entries];
  sorted.sort((a, b) {
    if (a.isReviewed != b.isReviewed) {
      return a.isReviewed ? 1 : -1;
    }
    return b.createdAt.compareTo(a.createdAt);
  });
  return sorted;
}
