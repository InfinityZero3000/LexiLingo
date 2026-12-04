import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/pages/profile_page.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/progress/domain/entities/user_progress_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/domain/usecases/get_course_progress_usecase.dart';
import 'package:lexilingo_app/features/progress/domain/usecases/get_my_progress_usecase.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/features/user/domain/entities/user_stats_entity.dart';
import 'package:lexilingo_app/features/user/domain/entities/weekly_activity_entity.dart';
import 'package:lexilingo_app/features/user/domain/repositories/user_repository.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Strings extends AssetLoader {
  const _Strings();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _AuthRepository extends Fake implements AuthRepository {
  final user = UserEntity(
    id: 'activation-user',
    email: 'learner@example.test',
    username: 'learner',
    displayName: 'Learner',
    isVerified: true,
    createdAt: DateTime(2026),
  );
  @override
  Future<bool> isAuthenticated() async => true;
  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async => Right(user);
}

class _Google extends Fake implements GoogleSignInService {
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;
}

class _Facebook extends Fake implements FacebookSignInService {}

const _stats = UserStatsEntity(
  totalXP: 6375,
  currentStreak: 1,
  totalCoursesCompleted: 0,
  totalLessonsCompleted: 1,
  totalVocabularyMastered: 0,
  totalVocabularyReviewed: 39,
  totalTestsPassed: 0,
  totalCertificatesEarned: 0,
  averageTestScore: 0,
);

class _Users extends Fake implements UserRepository {
  int requests = 0;
  Completer<Either<Failure, UserStatsEntity>>? pending;
  Failure? failure;
  @override
  Future<Either<Failure, UserStatsEntity>> getUserStats() {
    requests++;
    return pending?.future ??
        Future.value(failure == null ? const Right(_stats) : Left(failure!));
  }

  @override
  Future<Either<Failure, List<WeeklyActivityEntity>>>
  getWeeklyActivity() async => const Right([]);
}

class _Progress extends Fake implements ProgressRepository {
  int requests = 0;
  @override
  Future<Either<Failure, ProgressStatsEntity>> getMyProgress() async {
    requests++;
    return const Right(
      ProgressStatsEntity(
        summary: UserProgressSummary(
          totalXp: 6375,
          coursesEnrolled: 1,
          coursesCompleted: 0,
          lessonsCompleted: 1,
          currentStreak: 1,
          longestStreak: 1,
          achievementsUnlocked: 0,
        ),
        courseProgress: [],
      ),
    );
  }
}

class _Gems extends Fake implements GamificationRepository {
  int requests = 0;
  @override
  Future<WalletEntity> getWallet() async {
    requests++;
    return const WalletEntity(id: 'wallet', userId: 'activation-user', gems: 4);
  }
}

class _Fixture {
  final users = _Users();
  final progressRepo = _Progress();
  final gems = _Gems();
  final active = ValueNotifier(true);
  final coordinator = ProgressRefreshCoordinator()
    ..setSession('activation-user');
  late final AuthProvider auth;
  late final ProfileProvider profile;
  late final ProgressProvider progress;
  late final LevelProvider level;
  late final ProficiencyProvider proficiency;
  late final GamificationProvider wallet;
  late final ApiClient client;
  int globalLoads = 0;
  int httpReads = 0;

  Future<void> show(WidgetTester tester) async {
    final repository = _AuthRepository();
    auth = AuthProvider(
      signInWithGoogleUseCase: SignInWithGoogleUseCase(repository),
      signInWithFacebookUseCase: SignInWithFacebookUseCase(repository),
      signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(
        repository,
      ),
      signOutUseCase: SignOutUseCase(repository),
      getCurrentUserUseCase: GetCurrentUserUseCase(repository),
      registerUseCase: RegisterUseCase(repository),
      authRepository: repository,
      googleSignInService: _Google(),
      facebookSignInService: _Facebook(),
    );
    for (var i = 0; i < 5; i++) {
      await tester.pump();
    }
    expect(auth.isAuthenticated, isTrue);
    client = ApiClient(
      baseUrl: 'https://api.example.test',
      networkInfo: _Online(),
      client: MockClient((_) async {
        httpReads++;
        return http.Response('{"data":{}}', 200);
      }),
    );
    level = LevelProvider(apiClient: client);
    proficiency = ProficiencyProvider(
      dataSource: ProficiencyDataSource(apiClient: client),
    );
    progress = ProgressProvider(
      getMyProgressUseCase: GetMyProgressUseCase(progressRepo),
      getCourseProgressUseCase: GetCourseProgressUseCase(progressRepo),
    );
    profile = ProfileProvider(
      getUserStatsUseCase: GetUserStatsUseCase(users),
      getWeeklyActivityUseCase: GetWeeklyActivityUseCase(users),
    );
    wallet = GamificationProvider(repository: gems, enableStarterReward: false);
    sl.registerSingleton<ProgressRefreshCoordinator>(coordinator);
    coordinator.attach(() async {
      globalLoads++;
    });
    await tester.pump();
    await tester.pump();
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        startLocale: const Locale('en'),
        path: 'assets/i18n',
        saveLocale: false,
        assetLoader: const _Strings(),
        child: Builder(
          builder: (context) => MultiProvider(
            providers: [
              ChangeNotifierProvider.value(value: auth),
              ChangeNotifierProvider.value(value: profile),
              ChangeNotifierProvider.value(value: progress),
              ChangeNotifierProvider.value(value: level),
              ChangeNotifierProvider.value(value: proficiency),
              ChangeNotifierProvider.value(value: wallet),
            ],
            child: MaterialApp(
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              theme: ThemeData(useMaterial3: true, fontFamily: 'Roboto'),
              home: ValueListenableBuilder<bool>(
                valueListenable: active,
                builder: (_, value, __) => ProfilePage(isActive: value),
              ),
            ),
          ),
        ),
      ),
    );
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    addTearDown(() async {
      await sl.unregister<ProgressRefreshCoordinator>();
      coordinator.dispose();
      auth.dispose();
      profile.dispose();
      progress.dispose();
      level.dispose();
      proficiency.dispose();
      wallet.dispose();
      active.dispose();
      client.close();
    });
  }

  Future<void> activate(WidgetTester tester) async {
    active.value = false;
    await tester.pump();
    active.value = true;
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 20));
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    await initializeDateFormatting('en');
  });
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  testWidgets(
    'ten passive Profile activations reuse local data without refreshing all tabs',
    (tester) async {
      final fixture = _Fixture();
      await fixture.show(tester);
      final globalBefore = fixture.globalLoads;
      final networkBefore = fixture.httpReads;
      expect(fixture.users.requests, 1);
      expect(fixture.profile.stats, isNotNull);
      for (var i = 0; i < 10; i++) {
        await fixture.activate(tester);
      }
      expect(fixture.globalLoads, globalBefore);
      expect(fixture.users.requests, 1);
      expect(fixture.gems.requests, 1);
      expect(fixture.progressRepo.requests, 1);
      expect(fixture.httpReads, networkBefore);
      final refresh = tester.widget<RefreshIndicator>(
        find.byType(RefreshIndicator),
      );
      await refresh.onRefresh();
      await tester.pump();
      expect(fixture.globalLoads, globalBefore + 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'activations while Profile is loading share the pending projection',
    (tester) async {
      final fixture = _Fixture();
      fixture.users.pending = Completer();
      await fixture.show(tester);
      final globalBefore = fixture.globalLoads;
      for (var i = 0; i < 10; i++) {
        await fixture.activate(tester);
      }
      expect(fixture.users.requests, 1);
      expect(fixture.gems.requests, 1);
      fixture.users.pending!.complete(const Right(_stats));
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(fixture.profile.stats, isNotNull);
      expect(fixture.globalLoads, globalBefore);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a failed local Profile load is retried on the next activation', (
    tester,
  ) async {
    final fixture = _Fixture();
    fixture.users.failure = const ServerFailure(
      'Statistics temporarily unavailable',
    );
    await fixture.show(tester);
    expect(fixture.users.requests, 1);
    expect(fixture.profile.stats, isNull);
    expect(fixture.profile.statsError, isNotNull);
    final globalBefore = fixture.globalLoads;
    fixture.users.failure = null;
    await fixture.activate(tester);
    for (var i = 0; i < 5; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(fixture.users.requests, 2);
    expect(fixture.profile.stats, isNotNull);
    expect(fixture.profile.statsError, isNull);
    expect(fixture.globalLoads, globalBefore);
    expect(tester.takeException(), isNull);
  });
  testWidgets(
    'a later error bypasses freshness even while last valid stats remain',
    (tester) async {
      final fixture = _Fixture();
      await fixture.show(tester);
      expect(fixture.users.requests, 1);
      final globalBefore = fixture.globalLoads;
      fixture.users.failure = const ServerFailure('Temporary refresh failure');
      await fixture.profile.loadStats();
      await tester.pump();
      expect(fixture.profile.stats, isNotNull);
      expect(fixture.profile.statsError, isNotNull);
      fixture.users.failure = null;
      await fixture.activate(tester);
      for (var i = 0; i < 5; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(fixture.users.requests, 3);
      expect(fixture.profile.statsError, isNull);
      expect(fixture.globalLoads, globalBefore);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'an initially hidden Profile sends no local reads until activation',
    (tester) async {
      final fixture = _Fixture();
      fixture.active.value = false;
      await fixture.show(tester);
      final globalBefore = fixture.globalLoads;
      expect(fixture.users.requests, 0);
      expect(fixture.gems.requests, 0);
      expect(fixture.progressRepo.requests, 0);
      expect(fixture.httpReads, 0);
      fixture.active.value = true;
      for (var i = 0; i < 8; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(fixture.users.requests, 1);
      expect(fixture.gems.requests, 1);
      expect(fixture.progressRepo.requests, 1);
      expect(fixture.httpReads, 2); // One level read and one proficiency read.
      expect(fixture.globalLoads, globalBefore);
      expect(tester.takeException(), isNull);
    },
  );
}
