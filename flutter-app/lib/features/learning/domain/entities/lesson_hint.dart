/// What one lesson hint reveals (server-built, see backend lesson_hints.py).
class LessonHint {
  const LessonHint({
    required this.kind,
    this.eliminated = const [],
    this.text,
    required this.hintsRemaining,
  });

  /// `eliminate`: strike [eliminated] options. `text`: show [text].
  final String kind;
  final List<String> eliminated;
  final String? text;
  final int hintsRemaining;

  bool get strikesOptions => kind == 'eliminate';

  factory LessonHint.fromJson(Map<String, dynamic> json) => LessonHint(
    kind: json['kind'] as String? ?? 'text',
    eliminated: [
      for (final option in json['eliminated'] as List? ?? const []) '$option',
    ],
    text: json['text'] as String?,
    hintsRemaining: (json['hints_remaining'] as num?)?.toInt() ?? 0,
  );
}
