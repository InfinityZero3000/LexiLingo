enum RecommendationKind { lesson, course }

class RecommendationItem {
  const RecommendationItem({
    required this.id,
    required this.kind,
    required this.title,
    this.topic,
    this.level,
    this.reasonCode,
    this.reasonArgs = const {},
    this.courseId,
  });

  final String id;
  final RecommendationKind kind;
  final String title;
  final String? topic;
  final String? level;
  final String? reasonCode;
  final Map<String, String> reasonArgs;
  final String? courseId;
}

class Recommendations {
  const Recommendations({required this.items, this.degraded = false});

  final List<RecommendationItem> items;
  final bool degraded;
}
