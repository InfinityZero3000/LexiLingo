import 'dart:async';

import 'package:audio_service/audio_service.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart' show MissingPluginException;
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/utils/app_logger.dart';
import 'package:lexilingo_app/features/podcast/data/repositories/podcast_repository.dart';
import 'package:lexilingo_app/features/podcast/data/services/listening_history_recorder.dart';
import 'package:lexilingo_app/features/podcast/presentation/providers/podcast_provider.dart';

/// Register Podcast feature dependencies.
///
/// Async because [AudioService.init] must be awaited on mobile/desktop.
/// On web, AudioService is not supported — we skip it to avoid startup hang.
Future<void> registerPodcastModule() async {
  // Repository
  sl.registerLazySingleton<PodcastRepository>(() => PodcastRepository());

  // Outlives any one screen: playback goes on after the player is popped.
  sl.registerLazySingleton<ListeningHistoryRecorder>(
    () => ListeningHistoryRecorder(sl<PodcastRepository>()),
  );

  // Provider
  sl.registerFactory<PodcastProvider>(
    () => PodcastProvider(repository: sl<PodcastRepository>()),
  );

  // Background audio handler — mobile/desktop only.
  // Keep initialization non-blocking so app can render first frame immediately.
  if (!kIsWeb) {
    unawaited(_registerPodcastAudioHandler());
  } else {
    // Web playback starts on demand. Avoid creating a player and stream
    // subscriptions for learners who never open a podcast.
    if (!sl.isRegistered<PodcastAudioHandler>()) {
      sl.registerLazySingleton<PodcastAudioHandler>(PodcastAudioHandler.new);
    }
  }
}

// No timeout: nothing waits for this, and a handler that is ready late must
// still be registered, or podcasts stay dead until the app restarts.
Future<void> _registerPodcastAudioHandler() async {
  try {
    final audioHandler = await AudioService.init<PodcastAudioHandler>(
      builder: () => PodcastAudioHandler(),
      config: const AudioServiceConfig(
        androidNotificationChannelId: 'com.lexilingo.podcast.channel',
        androidNotificationChannelName: 'LexiLingo Podcast',
        androidNotificationOngoing: true,
        androidShowNotificationBadge: true,
        // The lock screen labels its skip buttons with these; the handler
        // and the in-app buttons skip 15 s.
        fastForwardInterval: PodcastAudioHandler.skipInterval,
        rewindInterval: PodcastAudioHandler.skipInterval,
      ),
    );

    if (!sl.isRegistered<PodcastAudioHandler>()) {
      sl.registerSingleton<PodcastAudioHandler>(audioHandler);
    }
  } on MissingPluginException {
    // Native audio plugins unavailable (e.g. unit test environment) — skip.
  } catch (e) {
    // Keep podcast audio optional during app bootstrap.
    logWarn('Podcast', 'Audio service did not start: $e');
  }
}
