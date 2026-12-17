import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failure_mapper.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/recommendations/data/datasources/recommendations_remote_datasource.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';
import 'package:lexilingo_app/features/recommendations/domain/repositories/recommendations_repository.dart';

class RecommendationsRepositoryImpl implements RecommendationsRepository {
  RecommendationsRepositoryImpl({required this.remoteDataSource});

  final RecommendationsRemoteDataSource remoteDataSource;

  @override
  Future<Either<Failure, Recommendations>> getHome({required int limit}) async {
    try {
      return Right(await remoteDataSource.getHome(limit: limit));
    } catch (e) {
      return Left(mapFailure(e));
    }
  }
}
