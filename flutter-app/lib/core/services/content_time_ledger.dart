import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Sends one award; throws like `ApiClient` when it is not paid.
typedef SendChunk =
    Future<void> Function({
      required String source,
      required String sourceId,
      required String sourceDetail,
    });

/// What a chunk's send says about it.
enum _Outcome {
  paid,

  /// The id is taken: an earlier visit, another device, or a lost reply.
  taken,

  /// Certainly not paid now, may be later.
  later,

  /// No clear answer; the server may have paid it.
  unknown,

  /// The server will never pay this one.
  refused,
}

/// Remembers, per learner and piece of content, which chunk id is next and
/// which finished chunks are still unpaid.
///
/// Every chunk has its own id and the server pays an id once, so a later visit
/// has to carry on where the last one stopped. Lives outside the screens: a
/// chunk finished just before one closes still has to be delivered.
class ContentTimeLedger with ResetEpoch {
  ContentTimeLedger({required SendChunk send, DateTime Function()? now})
    : _send = send,
      _now = now ?? DateTime.now;

  static const _baseKey = 'content_time_ledger';

  /// The server pays about one chunk per five minutes; asking sooner is refused.
  static const retryAfter = Duration(minutes: 5);

  /// An unpaid chunk older than this is dropped, so opening an article never
  /// credits a day with reading from long before.
  static const keepUnpaid = Duration(hours: 24);

  /// Requests one delivery may spend looking for a free id. The step doubles,
  /// so this passes 63 used ids; the next delivery carries on from there.
  static const maxProbes = 6;

  static const _maxEntries = 300;

  final SendChunk _send;
  final DateTime Function() _now;

  Future<void> _queue = Future.value();
  Timer? _retry;

  /// A whole chunk was spent on [prefix]; the award id is `<prefix>:<index>`.
  Future<void> completed({
    required String source,
    required String prefix,
    required String detail,
  }) {
    final at = _now().millisecondsSinceEpoch;
    return _enqueue((epoch, key) async {
      await _update(key, '$source|$prefix', (entry) {
        entry.detail = detail;
        entry.unpaid.add(at);
      });
      await _deliver(epoch, key);
    });
  }

  /// Sends what an earlier visit left unpaid.
  Future<void> resume() => _enqueue(_deliver);

  /// Sign-out or account switch. Unpaid chunks stay under their learner's key.
  void reset() {
    bumpResetEpoch();
    _retry?.cancel();
    _retry = null;
  }

  Future<void> _enqueue(Future<void> Function(int epoch, String key) step) {
    final epoch = resetEpoch;
    return _queue = _queue
        .then((_) async {
          if (isStale(epoch)) return;
          final key = await UserScopeService.scopedKey(_baseKey);
          if (isStale(epoch)) return;
          await step(epoch, key);
        })
        .catchError((Object e) {
          debugPrint('ContentTimeLedger: $e');
        });
  }

  Future<void> _deliver(int epoch, String key) async {
    _retry?.cancel();
    _retry = null;
    final owing = [
      for (final e in _read(await freshPreferences(), key).entries)
        if (e.value.unpaid.isNotEmpty) e.key,
    ];
    var waiting = false;
    for (final id in owing) {
      if (isStale(epoch)) return;
      if (await _deliverContent(epoch, key, id)) continue;
      // The budget and the connection are shared: the rest would fare no better.
      waiting = true;
      break;
    }
    if (waiting && !isStale(epoch)) {
      _retry = Timer(retryAfter, () => unawaited(resume()));
    }
  }

  /// False when something is still unpaid and has to wait.
  Future<bool> _deliverContent(int epoch, String key, String id) async {
    final split = id.indexOf('|');
    final source = id.substring(0, split);
    final prefix = id.substring(split + 1);
    var probes = 0;
    var step = 1;
    while (!isStale(epoch)) {
      var maybePaid = false;
      // Marked before the send: whatever cuts it off, the same id goes out
      // again, and a "taken" answer then means this chunk was paid.
      final entry = await _update(key, id, (entry) {
        final oldest = _now().subtract(keepUnpaid).millisecondsSinceEpoch;
        entry.unpaid.removeWhere((at) => at < oldest);
        maybePaid = entry.maybePaid;
        entry.maybePaid = entry.unpaid.isNotEmpty;
      });
      if (entry.unpaid.isEmpty) return true;
      if (isStale(epoch)) return true;
      final chunk = entry.unpaid.first;
      final index = entry.next;
      final outcome = await _attempt(source, '$prefix:$index', entry.detail);
      final settled =
          outcome == _Outcome.paid ||
          outcome == _Outcome.refused ||
          (outcome == _Outcome.taken && maybePaid);
      await _update(key, id, (entry) {
        if (settled) entry.unpaid.remove(chunk);
        entry.maybePaid = switch (outcome) {
          _Outcome.unknown => true,
          _Outcome.later => maybePaid,
          _ => false,
        };
        final next = switch (outcome) {
          _Outcome.paid => index + 1,
          _Outcome.taken => index + (settled ? 1 : step),
          _ => index,
        };
        if (next > entry.next) entry.next = next;
      });
      if (settled) continue;
      if (outcome != _Outcome.taken || ++probes >= maxProbes) return false;
      step *= 2;
    }
    return true;
  }

  Future<_Outcome> _attempt(String source, String id, String detail) async {
    try {
      await _send(source: source, sourceId: id, sourceDetail: detail);
      return _Outcome.paid;
    } on ApiErrorException catch (e) {
      debugPrint('ContentTimeLedger: $source $id not awarded: ${e.code}');
      if (e.code == ErrorCodes.conflict) return _Outcome.taken;
      if (e.isRateLimited || e.isAuthError) return _Outcome.later;
      return e.isServerError ? _Outcome.unknown : _Outcome.refused;
    } on RateLimitedException {
      return _Outcome.later;
    } catch (e) {
      debugPrint('ContentTimeLedger: $source $id not awarded: $e');
      return _Outcome.unknown;
    }
  }

  Future<_Entry> _update(
    String key,
    String id,
    void Function(_Entry entry) change,
  ) async {
    final prefs = await freshPreferences();
    final entries = _read(prefs, key);
    // Re-inserted, so the map stays ordered by last use.
    final entry = entries.remove(id) ?? _Entry();
    change(entry);
    entries[id] = entry;
    while (entries.length > _maxEntries) {
      entries.remove(
        entries.keys.firstWhere(
          (k) => entries[k]!.unpaid.isEmpty,
          orElse: () => entries.keys.first,
        ),
      );
    }
    await prefs.setString(
      key,
      jsonEncode({for (final e in entries.entries) e.key: e.value.toJson()}),
    );
    return entry;
  }

  Map<String, _Entry> _read(SharedPreferences prefs, String key) {
    try {
      final stored = jsonDecode(prefs.getString(key) ?? '{}') as Map;
      return {
        for (final e in stored.entries)
          e.key as String: _Entry.fromJson(e.value as Map),
      };
    } catch (_) {
      // Unreadable: start over, the server still refuses ids already paid.
      return {};
    }
  }
}

class _Entry {
  _Entry();

  _Entry.fromJson(Map json)
    : next = json['next'] as int,
      detail = json['detail'] as String,
      maybePaid = json['maybe_paid'] == true,
      unpaid = (json['unpaid'] as List).cast<int>().toList();

  int next = 0;
  String detail = '';

  /// The id [next] was sent and no clear answer came back.
  bool maybePaid = false;

  /// When each unpaid chunk was finished, oldest first.
  List<int> unpaid = [];

  Map<String, dynamic> toJson() => {
    'next': next,
    'detail': detail,
    if (maybePaid) 'maybe_paid': true,
    'unpaid': unpaid,
  };
}
