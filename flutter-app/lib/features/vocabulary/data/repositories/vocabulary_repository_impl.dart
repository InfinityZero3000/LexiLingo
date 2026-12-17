import 'package:flutter/foundation.dart';

import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/pronunciation_evaluation_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';

/// Vocabulary Repository Implementation (Data Layer)
/// Implements the domain repository interface
/// Converts exceptions to failures (Either pattern)
class VocabularyRepositoryImpl implements VocabularyRepository {
  final VocabularyRemoteDataSource remoteDataSource;

  VocabularyRepositoryImpl({required this.remoteDataSource});

  @override
  Future<Either<Failure, List<VocabularyItemEntity>>> getVocabularyItems({
    String? courseId,
    String? lessonId,
    String? difficultyLevel,
    String? tag,
    String? search,
    bool excludeBasic = false,
    int limit = 50,
    int offset = 0,
  }) async {
    try {
      final models = await remoteDataSource.getVocabularyItems(
        courseId: courseId,
        lessonId: lessonId,
        difficultyLevel: difficultyLevel,
        tag: tag,
        search: search,
        excludeBasic: excludeBasic,
        limit: limit,
        offset: offset,
      );

      // Convert models to entities
      final entities = models.map((model) => model.toEntity()).toList();
      return Right(entities);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, List<VocabularyItemEntity>>> getStudyWords({
    String? tag,
    int limit = 20,
  }) async {
    try {
      final models = await remoteDataSource.getStudyWords(
        tag: tag,
        limit: limit,
      );
      return Right(models.map((model) => model.toEntity()).toList());
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, VocabularyItemEntity>> getVocabularyItem(
    String vocabularyId,
  ) async {
    try {
      final model = await remoteDataSource.getVocabularyItem(vocabularyId);
      return Right(model.toEntity());
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getUserCollection({
    VocabularyStatus? status,
    int limit = 50,
    int offset = 0,
  }) async {
    try {
      final statusString = status?.toString().split('.').last;

      final models = await remoteDataSource.getUserCollection(
        status: statusString,
        limit: limit,
        offset: offset,
      );

      final entities = models.map((model) => model.toEntity()).toList();
      return Right(entities);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, UserVocabularyEntity>> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    try {
      final model = await remoteDataSource.addToCollection(
        vocabularyId,
        source: source,
      );
      return Right(model.toEntity());
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDueVocabulary({
    int limit = 20,
  }) async {
    try {
      final models = await remoteDataSource.getDueVocabulary(limit: limit);
      final entities = models.map((model) => model.toEntity()).toList();
      return Right(entities);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, ReviewResultEntity>> submitReview(
    String userVocabularyId,
    ReviewQuality quality, {
    int? timeSpentMs,
    String? reviewId,
  }) async {
    try {
      final model = await remoteDataSource.submitReview(
        userVocabularyId,
        quality.value,
        timeSpentMs: timeSpentMs,
        reviewId: reviewId,
      );
      return Right(model.toEntity());
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, PronunciationEvaluationEntity>> evaluatePronunciation({
    required String vocabularyId,
    required Uint8List audioData,
    required String filename,
  }) async {
    try {
      final model = await remoteDataSource.evaluatePronunciation(
        vocabularyId: vocabularyId,
        audioData: audioData,
        filename: filename,
      );
      return Right(model);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, Map<String, dynamic>>> getVocabularyStats() async {
    try {
      final stats = await remoteDataSource.getVocabularyStats();
      return Right(stats);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, List<UserVocabularyEntity>>> getDeckItems(
    String deckId,
  ) async {
    try {
      final models = await remoteDataSource.getDeckItems(deckId);
      final entities = models.map((model) => model.toEntity()).toList();
      return Right(entities);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, VocabularyItemEntity>> getWordOfDay() async {
    try {
      final model = await remoteDataSource.getWordOfDay();
      return Right(model.toEntity());
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on NetworkException catch (e) {
      return Left(NetworkFailure(e.message));
    } catch (e) {
      debugPrint('Unexpected error: $e');
      return const Left(ServerFailure());
    }
  }
}
