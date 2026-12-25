import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';

/// Kept apart from LearningRepository so its many test doubles need not grow.
abstract class ProductiveFeedbackRepository {
  /// A NotFoundFailure means the server has feedback switched off (or the
  /// attempt is not this learner's): ask no more this session.
  Future<Either<Failure, List<ProductiveFeedbackItem>>> getFeedback(
    String attemptId,
  );
}
