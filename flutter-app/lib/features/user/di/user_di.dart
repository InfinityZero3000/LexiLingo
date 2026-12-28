import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/database_helper.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:lexilingo_app/core/services/firebase_messaging_service.dart';
import 'package:lexilingo_app/core/services/learner_timezone_sync.dart';
import 'package:lexilingo_app/features/notifications/domain/services/push_permission_gateway.dart';
import 'package:lexilingo_app/core/services/theme_preference_store.dart';
import 'package:lexilingo_app/features/user/data/datasources/settings_local_data_source.dart';
import 'package:lexilingo_app/features/user/data/datasources/settings_local_data_source_web.dart';
import 'package:lexilingo_app/features/user/data/datasources/settings_remote_data_source.dart';
import 'package:lexilingo_app/features/user/data/datasources/user_backend_data_source.dart';
import 'package:lexilingo_app/features/user/data/repositories/settings_repository_impl.dart';
import 'package:lexilingo_app/features/user/data/repositories/user_repository_impl.dart';
import 'package:lexilingo_app/features/user/domain/repositories/settings_repository.dart';
import 'package:lexilingo_app/features/user/domain/repositories/user_repository.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';

void registerUserModule({required bool skipDatabase}) {
  sl.registerLazySingleton<SettingsLocalDataSource>(
    () => skipDatabase
        ? SettingsLocalDataSourceWeb(sharedPreferences: sl())
        : SettingsLocalDataSourceImpl(databaseHelper: sl<DatabaseHelper>()),
  );
  sl.registerLazySingleton<UserBackendDataSource>(
    () => UserBackendDataSourceImpl(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<SettingsRemoteDataSource>(
    () => SettingsRemoteDataSource(apiClient: sl<ApiClient>()),
  );

  sl.registerLazySingleton<UserRepository>(
    () => UserRepositoryImpl(backendDataSource: sl<UserBackendDataSource>()),
  );
  sl.registerLazySingleton<SettingsRepository>(
    () => SettingsRepositoryImpl(
      localDataSource: sl(),
      remoteDataSource: sl<SettingsRemoteDataSource>(),
    ),
  );
  sl.registerLazySingleton(() => GetUserStatsUseCase(sl<UserRepository>()));
  sl.registerLazySingleton(
    () => GetWeeklyActivityUseCase(sl<UserRepository>()),
  );

  // Register SettingsProvider for Task 4.5 (Language preferences & Daily goal)
  sl.registerFactory<SettingsProvider>(
    () => SettingsProvider(
      repository: sl<SettingsRepository>(),
      notificationService: sl(),
      themePreferenceStore: sl<ThemePreferenceStore>(),
      apiClient: sl<ApiClient>(),
      hasServerPush: () => FirebaseMessagingService.instance.token != null,
      deviceTimezone: _readDeviceTimezone,
    ),
  );

  _registerLearnerTimezoneSync();

  if (!sl.isRegistered<PushPermissionGateway>()) {
    sl.registerLazySingleton<PushPermissionGateway>(
      () => FirebaseMessagingService.instance,
    );
  }
}

void _registerLearnerTimezoneSync() {
  if (sl.isRegistered<LearnerTimezoneSync>()) return;
  sl.registerLazySingleton<LearnerTimezoneSync>(
    () => LearnerTimezoneSync(
      deviceZone: _readDeviceTimezone,
      send: (zone) async {
        await sl<ApiClient>().put('/users/me', body: {'timezone': zone});
      },
    ),
  );
}

Future<String?> _readDeviceTimezone() async {
  try {
    return (await FlutterTimezone.getLocalTimezone()).identifier;
  } catch (_) {
    return null;
  }
}
