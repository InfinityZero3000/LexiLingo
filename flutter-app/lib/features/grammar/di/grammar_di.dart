import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/grammar/data/grammar_remote_datasource.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_repository.dart';

void registerGrammarModule() {
  if (!sl.isRegistered<GrammarRepository>()) {
    sl.registerLazySingleton<GrammarRepository>(
      () => GrammarRemoteDataSource(sl<ApiClient>()),
    );
  }
}
