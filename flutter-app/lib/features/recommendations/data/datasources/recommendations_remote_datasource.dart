import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';

class RecommendationsRemoteDataSource {
  RecommendationsRemoteDataSource({required ApiClient apiClient})
    : _apiClient = apiClient;

  final ApiClient _apiClient;

  Future<Recommendations> getHome({required int limit}) async {
    final data = await _apiClient.get(
      '/recommendations?surface=home&limit=$limit',
    );
    final raw = data['items'];
    final items = <RecommendationItem>[];
    if (raw is List) {
      for (final entry in raw) {
        final item = entry is Map<String, dynamic> ? _parse(entry) : null;
        if (item != null) items.add(item);
      }
    }
    return Recommendations(items: items, degraded: data['degraded'] == true);
  }
}

String? _string(Object? value) => value is String ? value : null;

RecommendationItem? _parse(Map<String, dynamic> json) {
  final kind = switch (json['item_type']) {
    'lesson' => RecommendationKind.lesson,
    'course' => RecommendationKind.course,
    _ => null,
  };
  final id = json['item_id'];
  final title = json['title'];
  if (kind == null || id is! String || id.isEmpty) return null;
  if (title is! String || title.trim().isEmpty) return null;

  final payload = json['payload'];
  final courseId = payload is Map ? payload['course_id'] : null;
  if (kind == RecommendationKind.lesson &&
      (courseId is! String || courseId.isEmpty)) {
    return null;
  }

  final args = json['reason_args'];
  return RecommendationItem(
    id: id,
    kind: kind,
    title: title.trim(),
    topic: _string(json['topic']),
    level: _string(json['level']),
    reasonCode: _string(json['reason_code']),
    reasonArgs: {
      if (args is Map)
        for (final e in args.entries)
          if (e.value is String) '${e.key}': e.value as String,
    },
    courseId: courseId is String ? courseId : null,
  );
}
