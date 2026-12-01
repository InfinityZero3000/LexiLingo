import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_hint.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/lesson_hint_repository.dart';

class RequestHintUseCase implements UseCase<LessonHint, RequestHintParams> {
  RequestHintUseCase({required LessonHintRepository repository})
    : _repository = repository;

  final LessonHintRepository _repository;

  @override
  Future<Either<Failure, LessonHint>> call(RequestHintParams params) =>
      _repository.requestHint(
        attemptId: params.attemptId,
        questionId: params.questionId,
      );
}

class RequestHintParams {
  RequestHintParams({required this.attemptId, required this.questionId});

  final String attemptId;
  final String questionId;
}
