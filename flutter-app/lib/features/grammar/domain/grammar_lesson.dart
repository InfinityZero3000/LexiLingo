class GrammarLessonCard {
  const GrammarLessonCard({
    required this.id,
    required this.title,
    required this.level,
    this.topic,
    this.summary = '',
  });

  factory GrammarLessonCard.fromJson(Map<String, dynamic> json) =>
      GrammarLessonCard(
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
    this.examples = const [],
  });

  factory GrammarLesson.fromJson(Map<String, dynamic> json) => GrammarLesson(
    card: GrammarLessonCard.fromJson(json),
    content: json['content'] as String? ?? '',
    examples: [for (final e in json['examples'] as List? ?? const []) '$e'],
  );

  final GrammarLessonCard card;
  final String content;
  final List<String> examples;
}
