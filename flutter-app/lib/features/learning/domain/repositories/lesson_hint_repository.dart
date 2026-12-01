import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_hint.dart';

/// Kept apart from LearningRepository so its many test doubles need not grow.
abstract class LessonHintRepository {
  /// Spends one hint on [questionId]; asking again for it is free.
  /// A ConflictFailure('no_hints_left') means the pool is empty.
  Future<Either<Failure, LessonHint>> requestHint({
    required String attemptId,
    required String questionId,
  });
}
