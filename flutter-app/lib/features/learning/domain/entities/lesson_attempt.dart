class LessonAttempt {
  final String attemptId;
  final String lessonId;
  final DateTime startedAt;
  final int totalQuestions;
  final int livesRemaining;

  /// Premium: a wrong answer takes no heart.
  final bool unlimitedHearts;
  final int hintsAvailable;
  final List<String> answeredQuestionIds;

  const LessonAttempt({
    required this.attemptId,
    required this.lessonId,
    required this.startedAt,
    required this.totalQuestions,
    required this.livesRemaining,
    this.unlimitedHearts = false,
    required this.hintsAvailable,
    this.answeredQuestionIds = const [],
  });
}
