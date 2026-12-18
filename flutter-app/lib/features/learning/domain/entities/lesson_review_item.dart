enum LessonReviewStatus { correct, wrong, skipped }

final class LessonReviewItem {
  const LessonReviewItem({
    required this.index,
    required this.question,
    required this.userAnswer,
    required this.status,
    this.correctAnswer,
    this.explanation,
  });

  final int index;
  final String question;
  final String userAnswer;
  final LessonReviewStatus status;
  final String? correctAnswer;
  final String? explanation;
}
