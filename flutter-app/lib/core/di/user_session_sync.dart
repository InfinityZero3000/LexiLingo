import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'dart:async';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';

import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:flutter/widgets.dart';
import 'package:provider/provider.dart';

import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/account_data_cleaner.dart';
import 'package:lexilingo_app/core/services/content_time_ledger.dart';
import 'package:lexilingo_app/core/services/known_words_service.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/services/sync_queue_lifecycle_runner.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/admin/features/users/data/users_repository.dart';
import 'package:lexilingo_app/features/achievements/presentation/providers/achievement_provider.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/story_provider.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';
import 'package:lexilingo_app/features/notifications/presentation/providers/notification_provider.dart';
import 'package:lexilingo_app/features/podcast/data/services/listening_history_recorder.dart';
import 'package:lexilingo_app/features/podcast/presentation/providers/podcast_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/content_activity_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/social/presentation/providers/social_provider.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/speech_recognition_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/voice_provider.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';
import 'package:lexilingo_app/core/network/bootstrap_prime.dart';
import 'package:lexilingo_app/core/services/learner_timezone_sync.dart';

enum SessionChange { none, signedIn, signedOut, accountSwitched }

/// Turns the auth state of each build into what the session sync owes. An
/// account switch is its own case: it can arrive with no signed-out frame in
/// between, and the previous learner's data must still go first.
class SessionTracker {
  String? _userId;
  bool _active = false;

  SessionChange update({required bool authenticated, String? userId}) {
    if (!authenticated) {
      if (!_active) return SessionChange.none;
      _active = false;
      _userId = null;
      return SessionChange.signedOut;
    }
    if (!_active) {
      _active = true;
      _userId = userId;
      return SessionChange.signedIn;
    }
    if (_userId == null) {
      _userId = userId;
      return SessionChange.none;
    }
    if (userId != null && userId != _userId) {
      _userId = userId;
      return SessionChange.accountSwitched;
    }
    return SessionChange.none;
  }
}

/// Keeps per-user state tied to the signed-in user. Providers outlive a
/// session, so without this a sign-out left the last learner's numbers in
/// memory and a sign-in showed them until something happened to reload.
///
/// Every root provider that holds learner data is reset here, or is named in
/// the allowlist of `user_session_sync_guard_test.dart` with the reason it
/// does not need to be. A provider without a reset is how one learner's gems,
/// chats and words ended up on the next learner's screen.
abstract final class UserSessionSync {
  static final Set<Type> _unbuilt = <Type>{};
  static final Set<Type> _built = <Type>{};

  @visibleForTesting
  static void debugResetBuildTracking() {
    _unbuilt.clear();
    _built.clear();
  }

  /// A root provider that remembers whether anything has built it yet. Providers
  /// stay lazy, and sign-out must not construct one just to reset it: building
  /// runs its loads, with no session to load for.
  static ChangeNotifierProvider<T> provider<T extends ChangeNotifier>(
    T Function() create,
  ) {
    if (!_built.contains(T)) _unbuilt.add(T);
    return ChangeNotifierProvider<T>(
      create: (_) {
        final built = create();
        _unbuilt.remove(T);
        _built.add(T);
        return built;
      },
    );
  }

  /// First thing every sign-in does. Another account taking over has no
  /// signed-out frame, so it goes through exactly the sign-out path: every
  /// provider is reset at once (before this returns its future). Whatever the
  /// path, the previous learner's caches are cleared unless they are already
  /// this learner's; the new learner's loads wait for that future.
  static Future<void> beforeSignIn(
    BuildContext context,
    SessionChange change, {
    String? userId,
  }) async {
    LocalCacheService.instance.clearUserMemory();
    if (change == SessionChange.accountSwitched) {
      afterSignOut(context);
      // Start the stored half now: reads queue behind it on the database.
      unawaited(
        LocalCacheService.instance.clearUserEntries().catchError((Object _) {}),
      );
    }
    await AccountDataCleaner.clearForSignIn(userId);
  }

  /// Runs while the learner's token is still valid, before a deliberate
  /// sign-out: flashcard ratings and added words get a moment to arrive
  /// instead of being dropped. A session that expired cannot do this; its
  /// ratings are dropped, and their words simply come due again.
  static Future<void> beforeSignOut(BuildContext context) async {
    final flashcards = _unbuilt.contains(FlashcardProvider)
        ? null
        : _maybe<FlashcardProvider>(context);
    await Future.wait([
      if (flashcards != null) flashcards.flushDelivery(),
      if (!kIsWeb && sl.isRegistered<SyncQueueLifecycleRunner>())
        sl<SyncQueueLifecycleRunner>().sendWordsBeforeSignOut().timeout(
          const Duration(seconds: 5),
          onTimeout: () {},
        ),
    ]);
  }

  /// The signed-out transition seen by the app shell: reset everything in
  /// memory at once, then clear the caches. The clean-up is repeated here even
  /// though sign-out already ran it, because a session can end without one.
  static Future<void> onSignedOut(BuildContext context) async {
    afterSignOut(context);
    // In a browser tab left behind by another account's sign-in, those caches
    // are theirs now.
    if (sl.isRegistered<TokenStorage>() &&
        await sl<TokenStorage>().heldByAnotherAccount()) {
      return;
    }
    await AccountDataCleaner.clear();
  }

  /// The session ended while the app was closed, or in a version that left the
  /// learner's reminders on the phone.
  static void openedSignedOut() => _forgetReminders();

  static void _forgetReminders() {
    if (!sl.isRegistered<NotificationService>()) return;
    unawaited(sl<NotificationService>().forgetLearnerReminders());
  }

  static void afterSignOut(BuildContext context) {
    // Synchronous and first: nothing may await before the learner's cached
    // XP and proficiency are gone from memory.
    LocalCacheService.instance.clearUserMemory();
    _resetServices();
    _reset<SettingsProvider>(context, (p) => p.reset());
    _reset<HomeProvider>(context, (p) => p.clear());
    _reset<ProfileProvider>(context, (p) => p.clear());
    _reset<StoryProvider>(context, (p) => p.reset());
    _reset<CourseProvider>(context, (p) => p.reset());
    _reset<LearningProvider>(context, (p) => p.reset());
    _reset<ProgressProvider>(context, (p) => p.reset());
    _reset<VocabProvider>(context, (p) => p.reset());
    _reset<FlashcardProvider>(context, (p) => p.reset());
    _reset<VoiceProvider>(context, (p) => p.clearResults());
    _reset<SpeechRecognitionProvider>(context, (p) => p.reset());
    _reset<StreakProvider>(context, (p) => p.reset());
    _reset<DailyChallengesProvider>(context, (p) => p.reset());
    _reset<ContentActivityProvider>(context, (p) => p.reset());
    _reset<AchievementProvider>(context, (p) => p.reset());
    _reset<NotificationProvider>(context, (p) => p.reset());
    _reset<LevelProvider>(context, (p) => p.reset());
    _reset<ProficiencyProvider>(context, (p) => p.reset());
    _reset<GamificationProvider>(context, (p) => p.reset());
    _reset<SocialProvider>(context, (p) => p.reset());
    _reset<YouTubeProvider>(context, (p) => p.reset());
    _reset<NewsProvider>(context, (p) => p.reset());
    _reset<GamesProvider>(context, (p) => p.reset());
    _reset<PodcastProvider>(context, (p) => p.reset());
    _reset<BookProvider>(context, (p) => p.reset());
    _reset<LexiChatProvider>(context, (p) => p.reset());
    _reset<RecommendationsProvider>(context, (p) => p.reset());
  }

  /// Singletons outside the widget tree that hold learner data in memory.
  static void _resetServices() {
    if (sl.isRegistered<ProgressRefreshCoordinator>()) {
      sl<ProgressRefreshCoordinator>().setSession(null);
    }
    if (sl.isRegistered<KnownWordsService>()) sl<KnownWordsService>().reset();
    _forgetReminders();
    if (sl.isRegistered<LearnerTimezoneSync>()) {
      sl<LearnerTimezoneSync>().reset();
    }
    if (sl.isRegistered<ListeningHistoryRecorder>()) {
      sl<ListeningHistoryRecorder>().reset();
    }
    if (sl.isRegistered<ContentTimeLedger>()) sl<ContentTimeLedger>().reset();
    if (PodcastAudioHandler.isInstantiated) {
      unawaited(sl<PodcastAudioHandler>().stop().catchError((_) {}));
    }
    UsersRepository.resetPendingGifts();
  }

  static void _reset<T>(BuildContext context, void Function(T) reset) {
    if (_unbuilt.contains(T)) return;
    final provider = _maybe<T>(context);
    if (provider != null) reset(provider);
  }

  static Future<void> afterSignIn(BuildContext context) async {
    if (sl.isRegistered<ProgressRefreshCoordinator>()) {
      sl<ProgressRefreshCoordinator>().setSession(
        _maybe<AuthProvider>(context)?.currentUser?.id,
      );
    }
    // Started before the reads below, which then wait for it instead of repeating it.
    unawaited(primeBootstrap());
    unawaited(syncTimezone(context));
    final streak = _maybe<StreakProvider>(context);
    final level = _maybe<LevelProvider>(context);
    final home = _maybe<HomeProvider>(context);
    final challenges = _maybe<DailyChallengesProvider>(context);
    final vocab = _maybe<VocabProvider>(context);
    final games = _maybe<GamesProvider>(context);
    final story = _maybe<StoryProvider>(context);
    final notifications = _maybe<NotificationProvider>(context);
    await Future.wait([
      if (streak != null) streak.loadStreak(maxAge: kPassiveReloadWindow),
      if (level != null) level.fetchLevelFull(maxAge: kPassiveReloadWindow),
      if (home != null) home.loadWeeklyProgress(maxAge: kPassiveReloadWindow),
      if (challenges != null) challenges.loadChallenges(),
      if (vocab != null) ...[vocab.loadWords(), vocab.loadDecks()],
      if (games != null && !kIsWeb) games.loadXPProfile(),
      if (story != null) story.loadRecentlyUsed(),
      if (notifications != null)
        notifications.loadNotifications(maxAge: kPassiveReloadWindow),
    ]);
  }

  /// Sends the device zone when it differs from the learner's, so the server's
  /// day (streak, quests, daily reward) follows where the learner is.
  static Future<void> syncTimezone(BuildContext context) async {
    if (!sl.isRegistered<LearnerTimezoneSync>()) return;
    final auth = _maybe<AuthProvider>(context);
    final user = auth?.currentUser;
    if (auth == null || user == null) return;
    final sent = await sl<LearnerTimezoneSync>().sync(
      userId: user.id,
      serverZone: user.timezone,
      changeAvailableAt: user.timezoneChangeAvailableAt,
    );
    if (!sent || auth.currentUser?.id != user.id) return;
    auth.invalidateFreshness();
    await auth.refreshCurrentUser();
  }

  /// Refresh only providers already built by a page or session bootstrap.
  /// Lazy pages read from the server on their first load instead.
  static Future<void> refreshProgress(
    BuildContext context, {
    bool reviewsOnly = false,
  }) async {
    // One request replaces ~9 of the reads below.
    await primeBootstrap();
    if (!context.mounted) return;
    final failures = <Object>[];
    final tasks = <Future<void>>[];
    void load<T>(Future<void> Function(T) reload, String? Function(T) error) {
      if (_unbuilt.contains(T)) return;
      final provider = _maybe<T>(context);
      if (provider == null) return;
      tasks.add(() async {
        try {
          await reload(provider);
          final message = error(provider);
          if (message != null) failures.add(message);
        } catch (error) {
          failures.add(error);
        }
      }());
    }

    load<AuthProvider>((p) => p.refreshCurrentUser(), (p) => p.errorMessage);
    load<HomeProvider>(
      (p) => Future.wait([
        p.loadWeeklyProgress(),
        if (!reviewsOnly) p.loadEnrolledCourses(),
      ]),
      (p) => p.weeklyError ?? (reviewsOnly ? null : p.enrolledError),
    );
    load<ProfileProvider>(
      (p) => p.loadProfileData(),
      (p) => p.statsError ?? p.activityError ?? p.badgesError,
    );
    load<LevelProvider>((p) => p.fetchLevelFull(), (p) => p.errorMessage);
    load<StreakProvider>((p) => p.loadStreak(), (p) => p.errorMessage);
    load<ProficiencyProvider>((p) => p.loadProfile(), (p) => p.errorMessage);
    load<ProgressProvider>((p) async {
      await Future.wait([
        p.fetchMyProgress(),
        if (!reviewsOnly && p.courseProgress != null)
          p.fetchCourseProgress(p.courseProgress!.course.courseId),
      ]);
    }, (p) => p.errorMessage);
    load<DailyChallengesProvider>(
      (p) => p.loadChallenges(),
      (p) => p.errorMessage,
    );
    load<ContentActivityProvider>(
      (p) => p.load(days: p.days, force: true),
      (p) => p.errorMessage,
    );
    // A vocabulary rating updates XP, streak and proficiency but cannot
    // enroll the learner, complete a course lesson or move the roadmap.
    if (!reviewsOnly) {
      load<CourseProvider>(
        (p) => p.refreshProgress(),
        (p) =>
            p.coursesError ??
            p.enrolledError ??
            p.detailError ??
            p.categoryCoursesError,
      );
    }
    // A loaded roadmap also shows the global streak, which ratings can change.
    load<LearningProvider>((p) => p.refreshRoadmap(), (p) => p.roadmapError);
    load<GamesProvider>((p) async {
      await Future.wait([
        p.loadXPProfile(),
        if (p.leaderboard.isNotEmpty) p.loadLeaderboard(),
      ]);
    }, (p) => p.error ?? p.leaderboardError);
    load<GamificationProvider>(
      (p) => p.refreshProgress(),
      (p) =>
          p.walletError ??
          p.inventoryError ??
          p.leaderboardError ??
          p.leagueStatusError,
    );
    load<AchievementProvider>((p) => p.loadMyAchievements(), (p) => p.error);
    if (!_unbuilt.contains(RecommendationsProvider)) {
      final recommendations = _maybe<RecommendationsProvider>(context);
      if (recommendations != null) unawaited(recommendations.load());
    }
    await Future.wait(tasks);
    if (failures.isNotEmpty) throw StateError('Progress refresh incomplete');
  }

  static T? _maybe<T>(BuildContext context) {
    try {
      return Provider.of<T>(context, listen: false);
    } on ProviderNotFoundException {
      return null;
    }
  }
}
