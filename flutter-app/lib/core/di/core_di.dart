import 'dart:async';
import 'dart:convert';
import '../services/progress_refresh_coordinator.dart';

import 'package:flutter/foundation.dart' show visibleForTesting;
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/backend_auth_header_provider.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/ai_answer_report_service.dart';
import 'package:lexilingo_app/core/services/database_helper.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/services/app_version_service.dart';
import 'package:lexilingo_app/core/services/entitlement_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/session_expired_service.dart';
import 'package:lexilingo_app/core/services/dictionary_service.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/services/sync_queue_lifecycle_runner.dart';
import 'package:lexilingo_app/core/services/theme_preference_store.dart';
import 'package:lexilingo_app/core/network/api_config.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:lexilingo_app/features/auth/data/models/auth_models.dart';
// import 'package:lexilingo_app/core/services/course_import_service.dart'; // Disabled - old schema
import 'package:lexilingo_app/features/recommendations/recommendation_store.dart';
import 'service_locator.dart';

// Mutex to prevent concurrent token refresh races.
// When multiple 401s fire simultaneously, only the first triggers a real
// refresh; the rest wait on the same Completer and reuse the result.
Completer<bool>? _tokenRefreshCompleter;

// A request that was already in flight when the token was renewed still comes
// back 401. Refresh tokens are single-use, so re-refreshing for that straggler
// spends a rotation for nothing — its retry will pick up the token we just
// stored.
DateTime? _lastRefreshAt;
const _refreshCooldown = Duration(seconds: 10);

/// Answers that mean the server looked at this refresh token and refused it.
/// Anything else (a restart's 502/503, a 500, 429, a timeout) says nothing
/// about the token, so the session must survive it: signing out here wiped the
/// tokens, the encrypted cache and the offline sync queue of a learner whose
/// session was perfectly good.
const _refreshTokenRejectedStatuses = {400, 401, 403};

bool _refreshTokenWasRejected(int statusCode) =>
    _refreshTokenRejectedStatuses.contains(statusCode);

@visibleForTesting
void resetTokenRefreshStateForTest() {
  _tokenRefreshCompleter = null;
  _lastRefreshAt = null;
}

Future<bool> refreshBackendToken(
  TokenStorage tokenStorage, {
  http.Client? httpClient,
}) async {
  if (_tokenRefreshCompleter != null) {
    return _tokenRefreshCompleter!.future;
  }

  final lastRefreshAt = _lastRefreshAt;
  if (lastRefreshAt != null &&
      DateTime.now().difference(lastRefreshAt) < _refreshCooldown) {
    return true;
  }

  _tokenRefreshCompleter = Completer<bool>();
  final completer = _tokenRefreshCompleter!;

  try {
    final held = await tokenStorage.getTokens();
    // Refresh tokens are single-use: sending one another tab already spent makes
    // the server revoke the whole session, so read what is stored right now.
    await tokenStorage.reload();
    final tokens = await tokenStorage.getTokens();
    if (tokens == null || tokens.refreshToken.isEmpty) {
      await tokenStorage.clearTokens(expired: true);
      SessionExpiredService.instance.notifyExpired();
      completer.complete(false);
      return false;
    }

    if (held != null && held.refreshToken != tokens.refreshToken) {
      if (!isAccessTokenExpiring(tokens.accessToken)) {
        completer.complete(true);
        return true;
      }
    }

    final post = httpClient?.post ?? http.post;
    final response = await post(
      Uri.parse('${ApiConfig.baseUrl}/auth/refresh'),
      headers: const {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
      body: jsonEncode({'refresh_token': tokens.refreshToken}),
    ).timeout(const Duration(seconds: 15));

    if (response.statusCode < 200 || response.statusCode >= 300) {
      if (_refreshTokenWasRejected(response.statusCode)) {
        await tokenStorage.reload();
        final latest = await tokenStorage.getTokens();
        if (latest != null && latest.refreshToken != tokens.refreshToken) {
          // Another tab rotated the tokens while this request was in flight.
          completer.complete(true);
          return true;
        }
        // Expired, revoked or reused: the only case that ends the session.
        await tokenStorage.clearTokens(expired: true);
        SessionExpiredService.instance.notifyExpired();
      }
      completer.complete(false);
      return false;
    }

    final body = jsonDecode(response.body) as Map<String, dynamic>;
    // Support both flat response and envelope-wrapped {data: {...}} format.
    final data = body.containsKey('data')
        ? body['data'] as Map<String, dynamic>
        : body;
    final accessToken = data['access_token'] as String?;
    final refreshToken = data['refresh_token'] as String?;
    if (accessToken == null || refreshToken == null) {
      // A 2xx without tokens is a server fault, not a verdict on the session.
      completer.complete(false);
      return false;
    }

    AuthTokens? stored = tokens;
    try {
      await tokenStorage.reload();
      stored = await tokenStorage.getTokens();
    } catch (_) {
      // Unreadable proves nothing, and the old refresh token is spent.
    }
    if (stored?.refreshToken != tokens.refreshToken) {
      // Signed out, or signed in again, while this request was in flight.
      completer.complete(stored != null);
      return stored != null;
    }

    await tokenStorage.updateTokens(
      accessToken: accessToken,
      refreshToken: refreshToken,
    );
    _lastRefreshAt = DateTime.now();
    completer.complete(true);
    return true;
  } catch (_) {
    completer.complete(false);
    return false;
  } finally {
    _tokenRefreshCompleter = null;
  }
}

/// Registers cross-cutting core dependencies.
Future<void> registerCore({required bool skipDatabase}) async {
  final sharedPreferences = await SharedPreferences.getInstance();
  sl.registerLazySingleton<SharedPreferences>(() => sharedPreferences);
  sl.registerLazySingleton<ThemePreferenceStore>(
    () => ThemePreferenceStore(sl<SharedPreferences>()),
  );

  sl.registerLazySingleton<NetworkInfo>(() => NetworkInfoImpl());

  // Register TokenStorage for backend JWT authentication
  sl.registerLazySingleton<TokenStorage>(() => TokenStorage());

  // Register BackendAuthHeaderProvider instead of FirebaseAuthHeaderProvider
  sl.registerLazySingleton<BackendAuthHeaderProvider>(
    () => BackendAuthHeaderProvider(
      tokenStorage: sl<TokenStorage>(),
      refreshTokens: () => refreshBackendToken(sl<TokenStorage>()),
    ),
  );

  sl.registerLazySingleton<ProgressRefreshCoordinator>(
    () => ProgressRefreshCoordinator(),
  );

  // Main API Client for Backend Service (Auth, Courses, Gamification)
  sl.registerLazySingleton<ApiClient>(
    () => ApiClient(
      progressCoordinator: sl<ProgressRefreshCoordinator>(),
      networkInfo: sl<NetworkInfo>(),
      authHeaderProvider: sl<BackendAuthHeaderProvider>().call,
      onUnauthorized: () => refreshBackendToken(sl<TokenStorage>()),
    ),
  );

  // AI API Client for AI Service (Chat, STT, TTS, AI Analysis)
  sl.registerLazySingleton<AiApiClient>(
    () => AiApiClient(
      networkInfo: sl<NetworkInfo>(),
      authHeaderProvider: sl<BackendAuthHeaderProvider>().call,
      onUnauthorized: () => refreshBackendToken(sl<TokenStorage>()),
    ),
  );

  sl.registerLazySingleton<AppVersionService>(
    () => AppVersionService(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<AnalyticsService>(
    () => AnalyticsService(apiClient: sl<ApiClient>()),
    dispose: (service) => service.dispose(),
  );
  sl.registerLazySingleton<RecommendationStore>(
    () =>
        RecommendationStore(sl<ApiClient>(), sl<ProgressRefreshCoordinator>()),
    dispose: (store) => store.dispose(),
  );
  sl.registerLazySingleton<EntitlementService>(
    () => EntitlementService(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<AiAnswerReportService>(
    () => AiAnswerReportService(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<QuickSaveVocabularyService>(
    () => QuickSaveVocabularyService(apiClient: sl<ApiClient>()),
  );
  sl.registerLazySingleton<SyncQueueLifecycleRunner>(
    () => SyncQueueLifecycleRunner(apiClient: sl<ApiClient>()),
    dispose: (runner) => runner.stop(),
  );
  sl.registerLazySingleton<NotificationService>(() => NotificationService());
  sl.registerLazySingleton<DictionaryService>(() => DictionaryService());

  if (!skipDatabase) {
    sl.registerLazySingleton<DatabaseHelper>(() => DatabaseHelper.instance);
  }
}

/// AI API Client - connects to AI Service for chat, STT, TTS
class AiApiClient extends ApiClient {
  AiApiClient({
    super.networkInfo,
    super.interceptors,
    super.authHeaderProvider,
    super.onUnauthorized,
  }) : super(baseUrl: ApiConfig.aiServiceUrl);
}
