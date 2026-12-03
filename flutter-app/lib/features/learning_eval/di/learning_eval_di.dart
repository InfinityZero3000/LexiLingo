import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/learning_eval/data/learning_eval_data_source.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/providers/learning_eval_provider.dart';

void registerLearningEvalModule() {
  sl.registerLazySingleton<LearningEvalDataSource>(
    () => LearningEvalDataSource(apiClient: sl<ApiClient>()),
  );
  // Factory, scoped to the page: no study state outlives the screen, so an
  // account switch can never show one learner's paper to another.
  sl.registerFactory<LearningEvalProvider>(
    () => LearningEvalProvider(dataSource: sl<LearningEvalDataSource>()),
  );
}
