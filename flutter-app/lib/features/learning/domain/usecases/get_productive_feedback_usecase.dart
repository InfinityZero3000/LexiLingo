import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/productive_feedback_repository.dart';

class GetProductiveFeedbackUseCase
    implements UseCase<List<ProductiveFeedbackItem>, String> {
  GetProductiveFeedbackUseCase({
    required ProductiveFeedbackRepository repository,
  }) : _repository = repository;

  final ProductiveFeedbackRepository _repository;

  @override
  Future<Either<Failure, List<ProductiveFeedbackItem>>> call(
    String attemptId,
  ) => _repository.getFeedback(attemptId);
}
