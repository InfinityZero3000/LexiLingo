import 'package:flutter/foundation.dart';
import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import '../../domain/entities/user_stats_entity.dart';
import '../../domain/entities/weekly_activity_entity.dart';
import '../../domain/repositories/user_repository.dart';
import '../datasources/user_backend_data_source.dart';

class UserRepositoryImpl implements UserRepository {
  final UserBackendDataSource backendDataSource;

  UserRepositoryImpl({required this.backendDataSource});

  @override
  Future<Either<Failure, UserStatsEntity>> getUserStats() async {
    try {
      final stats = await backendDataSource.getUserStats();
      return Right(stats);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } catch (e) {
      debugPrint('Failed to get user stats: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, List<WeeklyActivityEntity>>>
  getWeeklyActivity() async {
    try {
      final activities = await backendDataSource.getWeeklyActivity();
      return Right(activities);
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } catch (e) {
      debugPrint('Failed to get weekly activity: $e');
      return const Left(ServerFailure());
    }
  }
}
