import '../entities/user_stats_entity.dart';
import '../entities/weekly_activity_entity.dart';
import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';

abstract class UserRepository {
  Future<Either<Failure, UserStatsEntity>> getUserStats();
  Future<Either<Failure, List<WeeklyActivityEntity>>> getWeeklyActivity();
}
