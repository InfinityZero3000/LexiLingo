import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/content_time_ledger.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/data/services/game_pronunciation_service.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/voice/data/datasources/voice_remote_datasource.dart';

/// Register Games feature dependencies.
///
/// Phase 3: English Games + XP System.
void registerGamesModule() {
  // Repository
  sl.registerLazySingleton<GamesRepository>(
    () => GamesRepository(apiClient: sl()),
  );

  // Outlives any one screen: a chunk may still be unpaid when its reader closes.
  sl.registerLazySingleton<ContentTimeLedger>(
    () => ContentTimeLedger(
      // The server prices the chunk itself; these two only fill the request.
      send:
          ({required source, required sourceId, required sourceDetail}) async {
            await sl<GamesRepository>().awardXP(
              source: source,
              baseXp: 5,
              sourceId: sourceId,
              sourceDetail: sourceDetail,
              durationSeconds: ContentTimeTracker.chunk.inSeconds,
            );
          },
    ),
  );

  // Pronunciation service (Spelling Bee TTS/audio)
  sl.registerFactory<GamePronunciationService>(
    () =>
        GamePronunciationService(voiceDataSource: sl<VoiceRemoteDataSource>()),
  );

  // Provider
  sl.registerFactory<GamesProvider>(
    () => GamesProvider(repository: sl<GamesRepository>()),
  );
}
