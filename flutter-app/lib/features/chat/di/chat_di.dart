import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/chat/data/datasources/story_api_data_source.dart';
import 'package:lexilingo_app/features/chat/data/repositories/story_repository_impl.dart';
import 'package:lexilingo_app/features/chat/domain/repositories/story_repository.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/story_provider.dart';

void registerChatModule() {
  sl.registerLazySingleton<StoryApiDataSource>(
    () => StoryApiDataSource(apiClient: sl<AiApiClient>()),
  );

  sl.registerLazySingleton<StoryRepository>(
    () => StoryRepositoryImpl(apiDataSource: sl<StoryApiDataSource>()),
  );

  sl.registerFactory<StoryProvider>(
    () => StoryProvider(repository: sl<StoryRepository>()),
  );
}
