import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:uuid/uuid.dart';

enum RecSurface { home, course, vocab, path }

enum WordFeedback { known, skip }

class Recommendation {
  Recommendation._(this.surface, this.position, this.version, this._data);

  final RecSurface surface;
  final int position;
  final String? version;
  final Map<String, dynamic> _data;
  String get id => _data['item_id'] as String;
  String get type => _data['item_type'] as String;
  String get title => _data['title'] as String;
  String get description => _data['description']?.toString() ?? '';
  String? get level => _data['level']?.toString();
  String? get band => _data['difficulty_band']?.toString();
  String? get reason => _data['reason_code']?.toString();
  String? get recommendationId => _data['recommendation_id']?.toString();
  Map get _payload =>
      _data['payload'] is Map ? _data['payload'] as Map : const {};
  String? get courseId => _payload['course_id']?.toString();
  bool get isDue => _payload['is_due'] == true || band == 'review';
  String get channelId => _payload['channel_id']?.toString() ?? id;

  void track(String action) {
    trackContentInteraction(
      itemType: type,
      itemId: id,
      action: action,
      topic: _data['topic']?.toString(),
      source: 'recommendations',
      surface: surface == RecSurface.path ? 'learning_path' : surface.name,
      recommendationId: recommendationId,
      strategyVersion: version,
      position: position,
    );
  }
}

class RecommendationFeed {
  const RecommendationFeed(
    this.items, {
    this.enabled = true,
    this.weakSkills = const [],
  });
  final bool enabled;
  final List<Recommendation> items;
  final List<String> weakSkills;

  factory RecommendationFeed.parse(
    RecSurface surface,
    Map<String, dynamic> data,
  ) {
    if (data['enabled'] == false ||
        data['strategy'] == 'legacy' ||
        (surface != RecSurface.path && data['strategy'] == null)) {
      return const RecommendationFeed([], enabled: false);
    }
    final raw = surface == RecSurface.path
        ? [data['current_lesson'], data['next_course']]
        : data['items'];
    if (raw is! List) {
      throw const FormatException('Expected a recommendation list');
    }
    final items = <Recommendation>[];
    final seen = <String>{};
    for (final (index, row) in raw.indexed) {
      if (row is! Map<String, dynamic> ||
          row['item_id'] is! String ||
          row['title'] is! String ||
          !const {
            'course',
            'lesson',
            'vocab',
            'video',
          }.contains(row['item_type'])) {
        continue;
      }
      final item = Recommendation._(
        surface,
        index + 1,
        data['strategy_version']?.toString(),
        row,
      );
      if (item.id.isEmpty ||
          item.title.trim().isEmpty ||
          (item.type == 'lesson' && (item.courseId ?? '').isEmpty) ||
          (surface == RecSurface.vocab &&
              (item.type != 'vocab' || item.isDue)) ||
          (surface == RecSurface.course && item.type != 'course') ||
          !seen.add('${item.type}:${item.id}')) {
        continue;
      }
      items.add(item);
      if (items.length == 10) break;
    }
    return RecommendationFeed(
      items,
      weakSkills: (data['weak_skills'] as List? ?? const [])
          .whereType<String>()
          .toList(),
    );
  }
}

/// A single bounded in-memory snapshot per surface. Never retained across sign-ins.
class RecommendationStore extends ChangeNotifier {
  RecommendationStore(this._api, this.session) : _epoch = session.sessionEpoch {
    session.addListener(_sessionChanged);
  }
  final ApiClient _api;
  final ProgressRefreshCoordinator session;
  int _epoch;
  final _feeds =
      <RecSurface, ({DateTime until, int revision, RecommendationFeed feed})>{};
  final _loading = <RecSurface, ({int revision, Future<void> task})>{};
  final _failed = <RecSurface>{};
  final _removedDuringLoad = <RecSurface, Set<String>>{};
  final _impressions = <String>{};
  final _pendingIds = <(String, WordFeedback), String>{};

  RecommendationFeed? feed(RecSurface surface) => _feeds[surface]?.feed;
  bool failed(RecSurface surface) => _failed.contains(surface);
  bool loading(RecSurface surface) => _loading.containsKey(surface);

  void _sessionChanged() {
    if (_epoch == session.sessionEpoch) return;
    _epoch = session.sessionEpoch;
    _feeds.clear();
    _loading.clear();
    _failed.clear();
    _removedDuringLoad.clear();
    _impressions.clear();
    _pendingIds.clear();
    notifyListeners();
  }

  Future<void> load(RecSurface surface, {bool force = false}) {
    if (!session.hasSession) return Future.value();
    final active = _loading[surface];
    if (active != null && active.revision == session.revision) {
      return active.task;
    }
    final cached = _feeds[surface];
    if (!force &&
        cached != null &&
        cached.revision == session.revision &&
        DateTime.now().isBefore(cached.until)) {
      return Future.value();
    }

    return _start(surface, retryIfChanged: true);
  }

  Future<void> _start(RecSurface surface, {required bool retryIfChanged}) {
    final revision = session.revision;
    _removedDuringLoad[surface] = {};
    final task = _fetch(surface, _epoch, revision, retryIfChanged);
    _loading[surface] = (revision: revision, task: task);
    _failed.remove(surface);
    notifyListeners();
    return task;
  }

  Future<void> _fetch(
    RecSurface surface,
    int epoch,
    int revision,
    bool retryIfChanged,
  ) async {
    // A load started after a progress mutation takes ownership immediately.
    // Older replies cannot publish data, clear errors or release its slot.
    bool ownsSlot() =>
        epoch == _epoch && _loading[surface]?.revision == revision;
    try {
      final result = await _api.get(
        surface == RecSurface.path
            ? '/recommendations/learning-path'
            : '/recommendations?surface=${surface.name}&limit=10',
        timeout: const Duration(seconds: 6),
      );
      if (!ownsSlot() || revision != session.revision) return;
      final feed = RecommendationFeed.parse(surface, result);
      if (feed.enabled) {
        feed.items.removeWhere(
          (item) =>
              item.type == 'vocab' &&
              _removedDuringLoad[surface]!.contains(item.id),
        );
      }
      _feeds[surface] = (
        feed: feed,
        revision: revision,
        until: DateTime.now().add(const Duration(seconds: 90)),
      );
    } catch (_) {
      if (ownsSlot()) _failed.add(surface);
    } finally {
      if (ownsSlot()) {
        _removedDuringLoad.remove(surface);
        _loading.remove(surface);
        if (revision != session.revision && retryIfChanged) {
          // No replacement was requested. Retry once so a burst of writes
          // cannot keep the UI in a perpetual refresh loop.
          await _start(surface, retryIfChanged: false);
        } else {
          if (revision != session.revision) _failed.add(surface);
          notifyListeners();
        }
      }
    }
  }

  bool contains(Recommendation item) =>
      feed(item.surface)?.items.contains(item) == true;

  void impression(Recommendation item) {
    if (!contains(item)) return;
    final key = '${item.surface}:${item.recommendationId ?? item.id}';
    if (_impressions.add(key)) item.track('impression');
    if (_impressions.length > 200) _impressions.remove(_impressions.first);
  }

  Future<void> feedback(Recommendation item, WordFeedback action) async {
    final owner = session.sessionUserId;
    if (owner == null || !contains(item)) return;
    final epoch = _epoch;
    final key = (item.id, action);
    // The endpoint stores the interaction itself. Keep its key on failed
    // acknowledgements so a retry does not count twice.
    final eventId = _pendingIds.putIfAbsent(key, () => const Uuid().v4());
    if (_pendingIds.length > 50) _pendingIds.remove(_pendingIds.keys.first);
    await _api.postForUser(
      '/recommendations/feedback',
      userId: owner,
      body: {
        'item_id': item.id,
        'event_id': eventId,
        'action': action.name,
        'position': item.position,
        'surface': item.surface.name,
        if (item.recommendationId != null)
          'recommendation_id': item.recommendationId,
      },
    );
    if (epoch != _epoch) return;
    _pendingIds.remove(key);
    removeWord(item.id);
  }

  void removeWord(String id) {
    for (final removed in _removedDuringLoad.values) {
      removed.add(id);
    }
    for (final entry in _feeds.values) {
      if (entry.feed.enabled) {
        entry.feed.items.removeWhere(
          (item) => item.type == 'vocab' && item.id == id,
        );
      }
    }
    notifyListeners();
  }

  @override
  void dispose() {
    session.removeListener(_sessionChanged);
    _epoch++;
    super.dispose();
  }
}
