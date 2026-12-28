import 'dart:async';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/progress_refresh_gate.dart';

import 'package:intl/date_symbol_data_local.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/startup/auth_emulator.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/services/app_version_service.dart';
import 'package:lexilingo_app/core/widgets/app_update_gate.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart' show kIsWeb, kReleaseMode, debugPrint;
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/app_localizations.dart' show AppLocales;
import 'package:lexilingo_app/core/l10n/cached_translation_loader.dart';
import 'package:sqflite/sqflite.dart';
import 'package:sqflite_common_ffi_web/sqflite_ffi_web.dart';
import 'package:provider/provider.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:lexilingo_app/core/widgets/keyboard_dismisser.dart';
import 'package:lexilingo_app/core/widgets/locale_refresher.dart';
import 'package:lexilingo_app/core/widgets/startup_splash.dart';
import 'package:lexilingo_app/core/widgets/error_widget.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_crashlytics/firebase_crashlytics.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:lexilingo_app/firebase_options.dart';
import 'package:lexilingo_app/core/services/deep_link_service.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/services/firebase_messaging_service.dart';
import 'package:lexilingo_app/core/services/app_navigation_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/navigation/deferred_page.dart';
import 'package:lexilingo_app/core/di/injection_container.dart' as di;
import 'package:lexilingo_app/core/network/api_config.dart';
import 'package:lexilingo_app/core/utils/app_logger.dart';
// import 'package:lexilingo_app/core/services/course_import_service.dart'; // Already disabled
import 'package:lexilingo_app/core/services/health_check_service.dart';
import 'package:lexilingo_app/core/startup/startup_coordinator.dart';
import 'package:lexilingo_app/core/startup/startup_task.dart';
import 'package:lexilingo_app/core/startup/local_state_migration_service.dart';
import 'package:lexilingo_app/core/services/sync_queue_lifecycle_runner.dart';
import 'package:lexilingo_app/core/services/encrypted_local_cache_service.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/achievements/presentation/screens/achievements_screen.dart';
import 'package:lexilingo_app/features/achievements/presentation/providers/achievement_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/user_session_sync.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/reset_password_page.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/verify_email_page.dart';
import 'package:lexilingo_app/core/navigation/link_routes.dart';
import 'package:lexilingo_app/core/navigation/token_routes.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/leaderboard_screen.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_session_screen.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/auth_wrapper.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/chat_provider.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/story_provider.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/level/presentation/pages/placement_test_page.dart';
import 'package:lexilingo_app/features/level/presentation/pages/level_exam_page.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_exam_provider.dart';
import 'package:lexilingo_app/features/learning_eval/presentation/pages/learning_eval_page.dart'
    deferred as learning_eval;
import 'package:lexilingo_app/features/learning_eval/presentation/providers/learning_eval_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/placement_test_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/notifications/presentation/providers/notification_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/pages/edit_profile_screen.dart';
import 'package:lexilingo_app/features/user/presentation/pages/settings_page.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/features/social/presentation/providers/social_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/flashcard_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/word_of_day_screen.dart';
import 'package:lexilingo_app/features/vocabulary/vocabulary_di.dart'
    as vocab_di;
import 'package:lexilingo_app/features/user/presentation/providers/user_provider.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/home/presentation/providers/promo_banner_provider.dart';
import 'package:lexilingo_app/features/home/presentation/pages/today_plan_page.dart'
    deferred as today_plan;
import 'package:lexilingo_app/features/voice/presentation/providers/voice_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/tts_settings_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/speech_recognition_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/content_activity_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/features/social/presentation/screens/social_screen.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';
import 'package:lexilingo_app/features/youtube/presentation/screens/youtube_explore_screen.dart'
    deferred as yt_explore;
import 'package:lexilingo_app/features/youtube/presentation/screens/youtube_player_screen.dart'
    deferred as yt_player;
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';
import 'package:lexilingo_app/features/news/presentation/screens/news_list_screen.dart'
    deferred as news_list;
import 'package:lexilingo_app/features/news/presentation/screens/news_detail_screen.dart'
    deferred as news_detail;
import 'package:lexilingo_app/features/news/presentation/screens/news_quiz_screen.dart'
    deferred as news_quiz;
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/games_hub_screen.dart'
    deferred as games_hub;
import 'package:lexilingo_app/features/podcast/presentation/providers/podcast_provider.dart';
import 'package:lexilingo_app/features/podcast/presentation/screens/podcast_explore_screen.dart'
    deferred as pod_explore;
import 'package:lexilingo_app/features/podcast/presentation/screens/podcast_detail_screen.dart'
    deferred as pod_detail;
import 'package:lexilingo_app/features/podcast/presentation/screens/podcast_player_screen.dart'
    deferred as pod_player;
import 'package:lexilingo_app/features/podcast/domain/entities/podcast_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_library_screen.dart'
    deferred as book_library;
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart'
    deferred as mistakes;
import 'package:lexilingo_app/features/grammar/presentation/pages/grammar_library_page.dart'
    deferred as grammar;
import 'package:lexilingo_app/features/offline/presentation/pages/offline_sync_center_page.dart'
    deferred as offline_sync;
import 'package:lexilingo_app/features/premium/presentation/screens/paywall_screen.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/pages/lexi_chat_page.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/core/services/image_cache_limits.dart';

String? _lastFlutterError;
bool _announcedRepeat = false;

// A throw inside MouseTracker leaves `_debugDuringDeviceUpdate` stuck, so every
// later pointer event re-asserts; print the first and swallow the identical rest.
void _onFlutterError(FlutterErrorDetails details) {
  final key = details.exceptionAsString();
  if (key == _lastFlutterError) {
    if (!_announcedRepeat) {
      _announcedRepeat = true;
      debugPrint(
        'Flutter Error repeating; duplicates suppressed. The first occurrence '
        'above is the root cause — hot restart to clear a stuck assertion.',
      );
    }
    return;
  }
  _lastFlutterError = key;
  _announcedRepeat = false;
  FlutterError.presentError(details);
  debugPrint('Flutter Error: ${details.exception}');
}

var _firebaseReady = false;

Future<void> _loadPublicConfig() async {
  try {
    // Load only public client config. Raw .env files may contain server
    // secrets and must never be bundled into Flutter web assets.
    final envFile = kReleaseMode
        ? 'assets/env/prod_config'
        : 'assets/env/dev_config';
    await dotenv.load(fileName: envFile);
  } catch (e) {
    debugPrint('Warning: Could not load public config: $e');
  }
}

Future<void> _initFirebase() async {
  try {
    await Firebase.initializeApp(
      options: DefaultFirebaseOptions.currentPlatform,
    );
    _firebaseReady = true;
  } catch (e) {
    debugPrint('Warning: Firebase initialization failed: $e');
  }
}

void main() {
  // One zone for the whole start-up: the engine's callbacks belong to the zone
  // of the first runApp, and uncaught async errors must reach Crashlytics.
  // Release only — dev keeps the default red-screen behavior.
  if (!kIsWeb && kReleaseMode) {
    runZonedGuarded(_bootstrap, (error, stack) {
      if (_firebaseReady) {
        FirebaseCrashlytics.instance.recordError(error, stack, fatal: true);
      } else {
        debugPrint('Uncaught start-up error: $error\n$stack');
      }
    });
  } else {
    _bootstrap();
  }
}

Future<void> _bootstrap() async {
  WidgetsFlutterBinding.ensureInitialized();
  // Add error handler for Flutter and Dart errors
  FlutterError.onError = _onFlutterError;
  // The animation plays while everything below runs. The web keeps the HTML
  // splash of index.html, which leaves with Flutter's first frame.
  if (!kIsWeb) runApp(const StartupSplash());

  await Future.wait([
    EasyLocalization.ensureInitialized(),
    initializeDateFormatting(),
    _loadPublicConfig(),
    _initFirebase(),
  ]);

  if (kIsWeb) applyWebImageCacheLimits(PaintingBinding.instance.imageCache);

  if (kIsWeb) {
    // Avoid sqflite web worker boot failures when sqflite_sw.js is not deployed.
    databaseFactory = databaseFactoryFfiWebNoWebWorker;
  }

  debugPrint('Backend API base URL: ${ApiConfig.baseUrl}');
  debugPrint('AI service base URL: ${ApiConfig.aiServiceUrl}');

  if (_firebaseReady) {
    await connectAuthEmulatorIfConfigured();
    if (!kIsWeb) {
      FlutterError.onError = kReleaseMode
          ? FirebaseCrashlytics.instance.recordFlutterFatalError
          : _onFlutterError;
    }
    FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);
  }

  await LocalStateMigrationService().runIfNeeded();
  // Initialize Dependency Injection (skip database on web)
  await di.initializeDependencies(skipDatabase: kIsWeb);

  // Run startup tasks (health check, seeding). Keep non-blocking for first frame.
  if (!kIsWeb) {
    final coordinator = StartupCoordinator(
      tasks: [
        StartupTask(
          id: 'health_check',
          label: 'Ping backend /health',
          action: () async {
            final ok = await di.sl<HealthCheckService>().ping();
            if (!ok) throw Exception('Backend health check failed');
          },
        ),
      ],
    );

    unawaited(
      coordinator.run(
        onProgress: (result) => logDebug(
          'Startup',
          '${result.id}: ${result.status.name} ${result.message ?? ''}',
        ),
      ),
    );
  }

  if (kIsWeb) {
    await di.sl<NotificationService>().ensureInitialized();
    runApp(_localizedApp());
    WidgetsBinding.instance.addPostFrameCallback((_) => _startUiServices());
  } else {
    runApp(StartupSplash(app: _localizedApp(), onAppMounted: _startUiServices));
  }
}

/// Services that may navigate, so they start only once the app is mounted.
Future<void> _startUiServices() async {
  if (!kIsWeb) {
    // Not awaited: every use of the service waits for this same future. It
    // opens the reminder that launched the app, which needs the navigator.
    unawaited(
      di.sl<NotificationService>().ensureInitialized().catchError(
        (Object e) => debugPrint('Warning: Local notifications failed: $e'),
      ),
    );
  }
  try {
    await FirebaseMessagingService.instance.initialize();
    debugPrint('Firebase Messaging initialized successfully');
  } catch (e) {
    debugPrint('Warning: Firebase Messaging initialization failed: $e');
  }
  try {
    await DeepLinkService.instance.init();
    debugPrint('Deep link service initialized');
  } catch (e) {
    debugPrint('Warning: Deep link service initialization failed: $e');
  }
  if (!kIsWeb) {
    try {
      await PurchasesService.instance.init(
        iosApiKey: dotenv.maybeGet('REVENUECAT_API_KEY_IOS'),
        androidApiKey: dotenv.maybeGet('REVENUECAT_API_KEY_ANDROID'),
      );
    } catch (e) {
      debugPrint('Warning: RevenueCat initialization failed: $e');
    }
  }
}

const _translationsPath = CachedTranslationLoader.translationsPath;

Widget _localizedApp() => EasyLocalization(
  supportedLocales: AppLocales.supportedLocales,
  path: _translationsPath,
  assetLoader: const CachedTranslationLoader(),
  fallbackLocale: const Locale('vi'),
  startLocale: const Locale('vi'),
  useOnlyLangCode: true,
  child: const LexiLingoApp(),
);

class LexiLingoApp extends StatefulWidget {
  const LexiLingoApp({super.key});

  @override
  State<LexiLingoApp> createState() => _LexiLingoAppState();
}

class _LexiLingoAppState extends State<LexiLingoApp>
    with WidgetsBindingObserver {
  SyncQueueLifecycleRunner? _syncQueueRunner;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (!kIsWeb) {
      _syncQueueRunner = SyncQueueLifecycleRunner(
        apiClient: di.sl<ApiClient>(),
      );
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _syncQueueRunner?.start();
      });
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _syncQueueRunner?.stop();
    DeepLinkService.instance.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      LocalCacheService.instance.pruneMemory();
      EncryptedLocalCacheService.instance.pruneMemory();
      if (di.sl.isRegistered<BookRepository>()) {
        di.sl<BookRepository>().pruneTextCache();
      }
      _syncQueueRunner?.onAppResumed();
    }
  }

  @override
  void didHaveMemoryPressure() {
    LocalCacheService.instance.clearMemory();
    EncryptedLocalCacheService.instance.clearMemory();
    if (di.sl.isRegistered<BookRepository>()) {
      di.sl<BookRepository>().clearTextCache();
    }
    // PaintingBinding already clears its decoded image cache on this signal.
  }

  String? _extractResetTokenFromDeepLink() {
    final pending = DeepLinkService.instance.pendingResetToken;
    if (pending != null && pending.isNotEmpty) {
      DeepLinkService.instance.pendingResetToken = null;
      return pending;
    }
    return _tokenFromPageUrl();
  }

  String? _extractVerifyTokenFromDeepLink() {
    final pending = DeepLinkService.instance.pendingVerifyToken;
    if (pending != null && pending.isNotEmpty) {
      DeepLinkService.instance.pendingVerifyToken = null;
      return pending;
    }
    return _tokenFromPageUrl();
  }

  // Flutter web uses hash URLs, so a mailed link like /verify-email?token=… opens "/" and the
  // token is only in the page URL (query or fragment).
  String? _tokenFromPageUrl() {
    final queryToken = Uri.base.queryParameters['token'];
    if (queryToken != null && queryToken.isNotEmpty) {
      return queryToken;
    }

    final fragment = Uri.base.fragment;
    if (fragment.isNotEmpty) {
      final fragmentUri = Uri.tryParse(fragment);
      final fragmentToken = fragmentUri?.queryParameters['token'];
      if (fragmentToken != null && fragmentToken.isNotEmpty) {
        return fragmentToken;
      }
    }

    return null;
  }

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider(create: (_) => di.sl<AuthProvider>()),
        UserSessionSync.provider(() => di.sl<UserProvider>()),
        UserSessionSync.provider(() => di.sl<HomeProvider>()),
        ChangeNotifierProvider(create: (_) => di.sl<PromoBannerProvider>()),
        UserSessionSync.provider(() => di.sl<ProfileProvider>()),
        UserSessionSync.provider(() => di.sl<ChatProvider>()),
        UserSessionSync.provider(() => di.sl<StoryProvider>()),
        UserSessionSync.provider(() => di.sl<CourseProvider>()),
        UserSessionSync.provider(() => di.sl<LearningProvider>()),
        UserSessionSync.provider(() => di.sl<ProgressProvider>()),
        UserSessionSync.provider(() => di.sl<VocabProvider>()),
        UserSessionSync.provider(() => di.sl<FlashcardProvider>()),
        UserSessionSync.provider(() => di.sl<VoiceProvider>()),
        UserSessionSync.provider(() => di.sl<SpeechRecognitionProvider>()),
        ChangeNotifierProvider(
          create: (_) => di.sl<TtsSettingsProvider>()..init(),
        ),
        // Loaded by UserSessionSync once someone is signed in; an eager load
        // here ran with no token and 401'd on every cold start.
        UserSessionSync.provider(() => di.sl<StreakProvider>()),
        UserSessionSync.provider(() => di.sl<DailyChallengesProvider>()),
        // No eager load: the Content tab calls load() when first opened.
        UserSessionSync.provider(() => di.sl<ContentActivityProvider>()),
        UserSessionSync.provider(() => di.sl<AchievementProvider>()),
        UserSessionSync.provider(() => di.sl<NotificationProvider>()),
        UserSessionSync.provider(() => di.sl<LevelProvider>()),
        UserSessionSync.provider(() => di.sl<ProficiencyProvider>()),
        ChangeNotifierProvider(create: (_) => di.sl<SettingsProvider>()),
        UserSessionSync.provider(() => di.sl<GamificationProvider>()),
        UserSessionSync.provider(() => di.sl<SocialProvider>()),
        // Phase 1: YouTube Video Integration
        UserSessionSync.provider(() => di.sl<YouTubeProvider>()),
        // Phase 2: News Reading
        UserSessionSync.provider(() => di.sl<NewsProvider>()),
        // Phase 3: English Games + XP System
        // The XP profile loads from UserSessionSync once someone is signed in.
        UserSessionSync.provider(() => di.sl<GamesProvider>()),
        // Phase 4: Podcast
        // On web: defer curated podcast load (AudioService not available on web)
        UserSessionSync.provider(() {
          final p = di.sl<PodcastProvider>();
          if (!kIsWeb) p.loadCuratedPodcasts();
          return p;
        }),
        // Phase 5: Book Reading
        UserSessionSync.provider(() => di.sl<BookProvider>()),
        // Phase 6: Lexi Chat — Story Adventure
        UserSessionSync.provider(() => di.sl<LexiChatProvider>()),
        UserSessionSync.provider(() => di.sl<RecommendationsProvider>()),
      ],
      child: Consumer<SettingsProvider>(
        builder: (context, settings, child) {
          final routes = <String, WidgetBuilder>{
            '/youtube': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: yt_explore.loadLibrary,
                builder: (_) => yt_explore.YouTubeExploreScreen(),
              ),
            ),
            '/youtube/player': LearnerRoute.builder((context) {
              final video = ModalRoute.of(context)?.settings.arguments;
              if (video is! YouTubeVideo) return const _MissingRouteArgs();
              return DeferredPage(
                loadLibrary: yt_player.loadLibrary,
                builder: (_) => yt_player.YouTubePlayerScreen(video: video),
              );
            }),
            '/news': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: news_list.loadLibrary,
                builder: (_) => news_list.NewsListScreen(),
              ),
            ),
            '/news/detail': LearnerRoute.builder((context) {
              final article = ModalRoute.of(context)?.settings.arguments;
              if (article is! NewsArticle) return const _MissingRouteArgs();
              return DeferredPage(
                loadLibrary: news_detail.loadLibrary,
                builder: (_) => news_detail.NewsDetailScreen(article: article),
              );
            }),
            '/news/quiz': LearnerRoute.builder((context) {
              final article = ModalRoute.of(context)?.settings.arguments;
              if (article is! NewsArticle) return const _MissingRouteArgs();
              return DeferredPage(
                loadLibrary: news_quiz.loadLibrary,
                builder: (_) => news_quiz.NewsQuizScreen(article: article),
              );
            }),
            // Phase 3: English Games
            '/games': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: games_hub.loadLibrary,
                builder: (_) => games_hub.GamesHubScreen(),
              ),
            ),
            '/courses': LearnerRoute.builder(
              (context) => const MainScreen(initialIndex: 1),
            ),
            '/today-plan': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: today_plan.loadLibrary,
                builder: (_) => today_plan.TodayPlanPage(),
              ),
            ),
            '/practice-lab': LearnerRoute.builder(
              (context) => const MainScreen(initialIndex: 3),
            ),
            '/mistake-notebook': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: mistakes.loadLibrary,
                builder: (_) => mistakes.MistakeNotebookPage(),
              ),
            ),
            '/grammar': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: grammar.loadLibrary,
                builder: (_) => grammar.GrammarLibraryPage(),
              ),
            ),
            '/profile': LearnerRoute.builder(
              (context) => const MainScreen(initialIndex: 4),
            ),
            '/profile/edit': LearnerRoute.builder(
              (context) => const EditProfileScreen(),
            ),
            // Reminder emails link here (`settings_link`, AASA `/settings`).
            '/settings': LearnerRoute.builder(
              (context) => const SettingsPage(),
            ),
            '/leaderboard': LearnerRoute.builder(
              (context) => const LeaderboardScreen(),
            ),
            '/achievements': LearnerRoute.builder(
              (context) => const AchievementsScreen(),
            ),
            '/social': LearnerRoute.builder((context) => const SocialScreen()),
            '/premium': LearnerRoute.builder(
              (context) => const PaywallScreen(),
            ),
            '/offline-sync': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: offline_sync.loadLibrary,
                builder: (_) => offline_sync.OfflineSyncCenterPage(),
              ),
            ),
            '/placement-test': LearnerRoute.builder(
              (context) => ChangeNotifierProvider(
                create: (_) => di.sl<PlacementTestProvider>(),
                child: const PlacementTestPage(),
              ),
            ),
            '/level-exam': LearnerRoute.builder(
              (context) => ChangeNotifierProvider(
                create: (_) => di.sl<LevelExamProvider>(),
                child: const LevelExamPage(),
              ),
            ),
            '/learning-eval': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: learning_eval.loadLibrary,
                builder: (_) => ChangeNotifierProvider(
                  create: (_) => di.sl<LearningEvalProvider>(),
                  child: learning_eval.LearningEvalPage(),
                ),
              ),
            ),
            '/vocabulary/review': LearnerRoute.builder(
              (context) => ChangeNotifierProvider(
                create: (_) => vocab_di.getIt<FlashcardProvider>(),
                child: const FlashcardReviewScreen(),
              ),
            ),
            '/vocabulary/word-of-day': LearnerRoute.builder(
              (context) => const WordOfDayScreen(),
            ),
            // Phase 4: Podcast
            '/podcast': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: pod_explore.loadLibrary,
                builder: (_) => pod_explore.PodcastExploreScreen(),
              ),
            ),
            '/podcast/detail': LearnerRoute.builder((context) {
              final args = ModalRoute.of(context)?.settings.arguments;
              if (args is! Podcast) return const _MissingRouteArgs();
              return DeferredPage(
                loadLibrary: pod_detail.loadLibrary,
                builder: (_) => pod_detail.PodcastDetailScreen(podcast: args),
              );
            }),
            '/podcast/player': LearnerRoute.builder((context) {
              final args = ModalRoute.of(context)?.settings.arguments;
              if (args is! Map<String, dynamic> ||
                  args['episode'] is! PodcastEpisode ||
                  args['artworkUrl'] is! String) {
                return const _MissingRouteArgs();
              }
              return DeferredPage(
                loadLibrary: pod_player.loadLibrary,
                builder: (_) => pod_player.PodcastPlayerScreen(
                  episode: args['episode'] as PodcastEpisode,
                  artworkUrl: args['artworkUrl'] as String,
                ),
              );
            }),
            // Phase 5: Books
            '/books': LearnerRoute.builder(
              (context) => DeferredPage(
                loadLibrary: book_library.loadLibrary,
                builder: (_) => book_library.BookLibraryScreen(),
              ),
            ),
            // Phase 6: Lexi Chat
            '/lexi': LearnerRoute.builder((context) => const LexiChatPage()),
            '/reset-password': (context) {
              final args = ModalRoute.of(context)?.settings.arguments;
              String? token;
              if (args is String) {
                token = args;
              } else if (args is Map<String, dynamic>) {
                token = args['token'] as String?;
              }
              token ??= _extractResetTokenFromDeepLink();
              return ResetPasswordPage(initialToken: token);
            },
            '/verify-email': (context) {
              final args = ModalRoute.of(context)?.settings.arguments;
              String? token;
              if (args is String) {
                token = args;
              } else if (args is Map<String, dynamic>) {
                token = args['token'] as String?;
              }
              token ??= _extractVerifyTokenFromDeepLink();
              return VerifyEmailPage(token: token);
            },
          };
          return MaterialApp(
            title: 'LexiLingo',
            navigatorKey: AppNavigationService.navigatorKey,
            scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
            navigatorObservers: [AppNavigationService.routeObserver],
            debugShowCheckedModeBanner: false,
            theme: AppTheme.lightTheme,
            darkTheme: AppTheme.darkTheme,
            themeMode: settings.themeMode,
            themeAnimationDuration: Duration.zero,
            builder: (context, child) {
              return AnnotatedRegion<SystemUiOverlayStyle>(
                value: AppTheme.systemUiOverlayStyle(
                  Theme.of(context).brightness,
                ),
                child: KeyboardDismisser(
                  child: _TouchTargets(
                    child: LocaleRefresher(
                      child: AppUpdateGate(
                        loadRequirement: di.sl<AppVersionService>().fetch,
                        child: ProgressRefreshGate(
                          coordinator: di.sl<ProgressRefreshCoordinator>(),
                          child: child ?? const SizedBox.shrink(),
                        ),
                      ),
                    ),
                  ),
                ),
              );
            },
            // Localization — easy_localization handles locale state
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: const AuthWrapper(),
            initialRoute: kIsWeb ? emailLinkInitialRoute(Uri.base) : null,
            routes: routes,
            onGenerateRoute: (settings) =>
                queryRoute(settings, routes) ?? _contentLinkRoute(settings),
          );
        },
      ),
    );
  }
}

/// `/course/<id>` and `/lesson/<id>?course=<id>` from app links
/// (`DeepLinkService.routeFor`); the ids are checked by [parseContentLink].
Route<dynamic>? _contentLinkRoute(RouteSettings settings) {
  final link = parseContentLink(settings.name);
  if (link == null) return null;
  return MaterialPageRoute<void>(
    settings: settings,
    builder: LearnerRoute.builder(
      (context) => switch (link) {
        CourseLink(:final courseId) => CourseDetailScreen(courseId: courseId),
        LessonLink(:final lessonId, :final courseId) => LearningSessionScreen(
          lessonId: lessonId,
          courseId: courseId,
        ),
      },
    ),
  );
}

/// Shown when a named route is pushed without the arguments its screen
/// requires, instead of crashing on an unchecked `as` cast.
class _MissingRouteArgs extends StatelessWidget {
  const _MissingRouteArgs();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(),
      body: const SafeArea(
        child: ErrorDisplayWidget(errorType: ErrorType.notFound),
      ),
    );
  }
}

/// Flutter shrinks tap targets and tightens density on desktop platforms, so a
/// narrow browser window on a laptop or a touch Chromebook got 40 px buttons
/// and 32 px chips. Below the rail breakpoint the app is a touch layout
/// whatever the platform; the desktop layout is left as it was.
class _TouchTargets extends StatelessWidget {
  const _TouchTargets({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    // Keep the navigator under the same parent when moving between phone
    // and rail layouts, including when a text field or dialog has focus.
    final theme = Theme.of(context);
    final compact =
        MediaQuery.sizeOf(context).width < ContentWidth.touchLayoutBelow;
    return Theme(
      data: compact
          ? theme.copyWith(
              materialTapTargetSize: MaterialTapTargetSize.padded,
              visualDensity: VisualDensity.standard,
            )
          : theme,
      child: child,
    );
  }
}
