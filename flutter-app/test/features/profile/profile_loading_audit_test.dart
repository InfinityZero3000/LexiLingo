import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/social_stats_row.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_ui_components.dart';
import 'package:lexilingo_app/features/user/domain/entities/user_stats_entity.dart';
import 'package:lexilingo_app/features/user/domain/repositories/user_repository.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:provider/provider.dart';

class _Repository extends Fake implements UserRepository {
  Completer<Either<Failure, UserStatsEntity>> pending = Completer();
  int requests = 0;
  @override
  Future<Either<Failure, UserStatsEntity>> getUserStats() {
    requests++;
    return pending.future;
  }
}

UserStatsEntity _stats({int words = 39, int lessons = 1, int streak = 1}) =>
    UserStatsEntity(
      totalXP: 6375,
      currentStreak: streak,
      totalCoursesCompleted: 0,
      totalLessonsCompleted: lessons,
      totalVocabularyMastered: 0,
      totalVocabularyReviewed: words,
      totalTestsPassed: 0,
      totalCertificatesEarned: 0,
      averageTestScore: 0,
    );

Future<ProfileProvider> _show(
  WidgetTester tester,
  _Repository repository,
) async {
  final profile = ProfileProvider(
    getUserStatsUseCase: GetUserStatsUseCase(repository),
    getWeeklyActivityUseCase: GetWeeklyActivityUseCase(repository),
  );
  addTearDown(profile.dispose);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: profile,
      child: MaterialApp(home: Scaffold(body: const SocialStatsRow())),
    ),
  );
  return profile;
}

void main() {
  setUp(() => EasyLocalization.logger.enableLevels = []);

  testWidgets(
    'uninitialized and loading stats never render fabricated zeroes',
    (tester) async {
      final repository = _Repository();
      final profile = await _show(tester, repository);
      expect(find.byType(SkeletonBox), findsNWidgets(3));
      expect(find.text('0'), findsNothing);
      final loading = profile.loadStats();
      await tester.pump();
      expect(find.byType(SkeletonBox), findsNWidgets(3));
      expect(find.byType(AnimatedSocialStat), findsNothing);
      repository.pending.complete(Right(_stats()));
      await loading;
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('39'), findsOneWidget);
      expect(find.text('1'), findsNWidgets(2));
      expect(find.byType(SkeletonBox), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'first-load error offers retry and a successful zero remains valid',
    (tester) async {
      final repository = _Repository();
      final profile = await _show(tester, repository);
      final loading = profile.loadStats();
      repository.pending.complete(
        const Left(ServerFailure('Unable to load statistics')),
      );
      await loading;
      await tester.pump();
      expect(find.text('Unable to load statistics'), findsOneWidget);
      expect(find.byType(TextButton), findsOneWidget);
      expect(find.text('0'), findsNothing);
      repository.pending = Completer();
      await tester.tap(find.byType(TextButton));
      await tester.pump();
      expect(repository.requests, 2);
      expect(find.byType(SkeletonBox), findsNWidgets(3));
      repository.pending.complete(
        Right(_stats(words: 0, lessons: 0, streak: 0)),
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(find.text('0'), findsNWidgets(3));
      expect(find.byType(TextButton), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('refresh keeps the last valid stats during delay and failure', (
    tester,
  ) async {
    final repository = _Repository();
    final profile = await _show(tester, repository);
    final first = profile.loadStats();
    repository.pending.complete(Right(_stats()));
    await first;
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    repository.pending = Completer();
    final refresh = profile.loadStats();
    await tester.pump();
    expect(find.text('39'), findsOneWidget);
    expect(find.byType(SkeletonBox), findsNothing);
    repository.pending.complete(const Left(ServerFailure('Temporary failure')));
    await refresh;
    await tester.pump();
    expect(find.text('39'), findsOneWidget);
    expect(find.text('1'), findsNWidgets(2));
    expect(find.text('0'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}
