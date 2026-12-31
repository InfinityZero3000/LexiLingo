class GrammarLessonSummary {
  const GrammarLessonSummary({
    required this.id,
    required this.title,
    required this.level,
    this.topic,
    this.summary = '',
  });

  factory GrammarLessonSummary.fromJson(Map<String, dynamic> json) =>
      GrammarLessonSummary(
        id: json['id'] as String,
        title: json['title'] as String? ?? '',
        level: json['level'] as String? ?? 'A1',
        topic: json['topic'] as String?,
        summary: json['summary'] as String? ?? '',
      );

  final String id;
  final String title;
  final String level;
  final String? topic;
  final String summary;
}

class GrammarLesson {
  const GrammarLesson({
    required this.card,
    required this.content,
    this.summaryVi = '',
    this.examples = const [],
  });

  factory GrammarLesson.fromJson(Map<String, dynamic> json) => GrammarLesson(
    card: GrammarLessonSummary.fromJson(json),
    content: json['content'] as String? ?? '',
    summaryVi: json['summary_vi'] as String? ?? '',
    examples: [for (final e in json['examples'] as List? ?? const []) '$e'],
  );

  final GrammarLessonSummary card;
  final String content;

  /// Markdown, for learners who use the app in Vietnamese.
  final String summaryVi;
  final List<String> examples;
}
