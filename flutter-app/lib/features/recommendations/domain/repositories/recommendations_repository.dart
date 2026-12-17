import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';

abstract class RecommendationsRepository {
  Future<Either<Failure, Recommendations>> getHome({required int limit});
}
