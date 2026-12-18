import 'package:dartz/dartz.dart';
import 'package:equatable/equatable.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';

/// UseCase: Submit Vocabulary Review
/// Submits a review result and updates SRS parameters
class SubmitReviewUseCase
    implements UseCase<ReviewResultEntity, SubmitReviewParams> {
  final VocabularyRepository repository;

  SubmitReviewUseCase(this.repository);

  @override
  Future<Either<Failure, ReviewResultEntity>> call(
    SubmitReviewParams params,
  ) async {
    final id = params.userVocabularyId;
    if (!id.startsWith(ReviewCardEntity.draftIdPrefix)) {
      return _submit(id, params);
    }
    final added = await repository.addToCollection(
      id.substring(ReviewCardEntity.draftIdPrefix.length),
      source: 'topic_study',
    );
    return added.fold(Left.new, (saved) => _submit(saved.id, params));
  }

  Future<Either<Failure, ReviewResultEntity>> _submit(
    String userVocabularyId,
    SubmitReviewParams params,
  ) => repository.submitReview(
    userVocabularyId,
    params.quality,
    timeSpentMs: params.timeSpentMs,
    reviewId: params.reviewId,
  );
}

class SubmitReviewParams extends Equatable {
  final String userVocabularyId;
  final ReviewQuality quality;
  final int? timeSpentMs;
  final String? reviewId;

  const SubmitReviewParams({
    required this.userVocabularyId,
    required this.quality,
    this.timeSpentMs,
    this.reviewId,
  });

  @override
  List<Object?> get props => [userVocabularyId, quality, timeSpentMs, reviewId];
}
