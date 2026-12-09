import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/recommendations/data/datasources/recommendations_remote_datasource.dart';
import 'package:lexilingo_app/features/recommendations/data/repositories/recommendations_repository_impl.dart';
import 'package:lexilingo_app/features/recommendations/domain/repositories/recommendations_repository.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';

void registerRecommendationsModule() {
  sl.registerLazySingleton<RecommendationsRemoteDataSource>(
    () => RecommendationsRemoteDataSource(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<RecommendationsRepository>(
    () => RecommendationsRepositoryImpl(remoteDataSource: sl()),
  );
  sl.registerLazySingleton<RecommendationsProvider>(
    () => RecommendationsProvider(repository: sl()),
  );
}
