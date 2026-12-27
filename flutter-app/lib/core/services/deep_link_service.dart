import 'dart:async';

import 'package:lexilingo_app/core/navigation/link_routes.dart';
import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:app_links/app_links.dart';
import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/app_navigation_service.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';

/// Handles incoming deep links and universal links.
///
/// URL scheme: lexilingo-app:// or lexilingo://, or  https://www.lexilingo.me/ (`APP_PUBLIC_URL` on the
/// backend; the apex https://lexilingo.me/ is declared too, see [appLinkHosts])
///
/// Supported paths:
///   /course/{id}          → course page (malformed id → course list)
///   /lesson/{id}?course={id} → start a lesson (no course id → course list)
///   /vocabulary/review    → open flashcard review
///   /leaderboard          → open leaderboard tab
///   /achievement/{id}     → open achievements screen
///   /settings             → open settings (notifications and reminders)
///   /referral/{code}      → store referral code, claim after sign-in
class DeepLinkService {
  static final DeepLinkService instance = DeepLinkService._();
  DeepLinkService._();

  /// Device data, not per account: the code is kept until a sign-in claims it,
  /// so a web reload before signing up does not lose it.
  static const pendingReferralKey = 'pending_referral_code';

  /// Hosts the app declares for App Links / Universal Links (AndroidManifest,
  /// Runner.entitlements). Links are built on www; the apex is kept for links
  /// already sent and for when its redirect to www is removed.
  static const appLinkHosts = {'lexilingo.me', 'www.lexilingo.me'};

  /// `lexilingo-app` is the one AndroidManifest registers.
  static const customSchemes = {'lexilingo', 'lexilingo-app'};

  final _appLinks = AppLinks();
  StreamSubscription<Uri>? _sub;

  /// Fallback for when storage fails; storage is read first.
  String? _pendingReferralCode;

  /// Password-reset token received before the reset page is built.
  String? pendingResetToken;

  /// Email-verification token received before the verify page is built.
  String? pendingVerifyToken;

  Future<void> init() async {
    // Handle cold-start link (app launched from a link)
    try {
      final initial = await _appLinks.getInitialLink();
      if (initial != null) _route(initial);
    } catch (e) {
      debugPrint('DeepLinkService initial link error: $e');
    }

    // On web the stream only repeats the page URL already handled above.
    if (kIsWeb) return;

    // Handle links when app is already open
    _sub = _appLinks.uriLinkStream.listen(
      (uri) => _route(uri),
      onError: (e) => debugPrint('DeepLinkService stream error: $e'),
    );
  }

  void dispose() => _sub?.cancel();

  Future<void> rememberReferralCode(String code) async {
    _pendingReferralCode = code;
    try {
      await (await freshPreferences()).setString(pendingReferralKey, code);
    } catch (e) {
      debugPrint('DeepLinkService could not store referral code: $e');
    }
  }

  /// The code waiting to be claimed, read fresh so another tab's claim counts.
  Future<String?> pendingReferralCode() async {
    try {
      return (await freshPreferences()).getString(pendingReferralKey) ??
          _pendingReferralCode;
    } catch (_) {
      return _pendingReferralCode;
    }
  }

  Future<void> forgetReferralCode() async {
    _pendingReferralCode = null;
    try {
      await (await freshPreferences()).remove(pendingReferralKey);
    } catch (e) {
      debugPrint('DeepLinkService could not clear referral code: $e');
    }
  }

  /// Error codes for a refusal no retry can change: 400 (own code, too old),
  /// 404 (no such code), 409 (already referred), 422 (malformed code).
  static const _definitiveRefusals = {
    ErrorCodes.invalidInput,
    ErrorCodes.notFound,
    ErrorCodes.conflict,
    ErrorCodes.validationError,
  };

  /// Sends the stored code once a learner is signed in. It is forgotten when
  /// the claim lands or is definitively refused. Anything else (403 email not
  /// verified yet, auth, rate limit, server or network error) keeps it, and the
  /// next sign-in or the verification that follows tries again.
  Future<void> claimPendingReferral(Future<void> Function(String) claim) async {
    final code = await pendingReferralCode();
    if (code == null || code.isEmpty) return;
    try {
      await claim(code);
      await forgetReferralCode();
      debugPrint('Referral code $code claimed successfully');
    } on ApiErrorException catch (e) {
      if (_definitiveRefusals.contains(e.code)) {
        await forgetReferralCode();
      }
      debugPrint('Referral claim refused: ${e.code}');
    } catch (e) {
      debugPrint('Referral claim failed (non-blocking): $e');
    }
  }

  /// The path a link points at, or null when it is not one of ours.
  ///
  /// On web the link is the page's own URL, so its host is whatever serves the
  /// app and is not checked. Flutter web routes by hash, so a referral link
  /// opened as `/#/referral/<code>` is read from the fragment; other hash routes
  /// are left to the router, which already opens them.
  @visibleForTesting
  static List<String>? linkSegments(Uri uri, {required bool isWeb}) {
    if (uri.scheme == 'http' || uri.scheme == 'https') {
      if (!isWeb && !appLinkHosts.contains(uri.host.toLowerCase())) return null;
      if (isWeb && uri.pathSegments.isEmpty && uri.fragment.startsWith('/')) {
        final fragment = Uri.tryParse(uri.fragment);
        final segments = fragment?.pathSegments ?? const <String>[];
        if (segments.isNotEmpty && segments.first == 'referral') {
          return segments;
        }
      }
      return uri.pathSegments;
    }
    return [
      if (customSchemes.contains(uri.scheme) && uri.host.isNotEmpty) uri.host,
      ...uri.pathSegments,
    ];
  }

  /// The screen a link opens, or null for links that open none (referral,
  /// account actions) or that the app does not know.
  @visibleForTesting
  static String? routeFor(List<String> segments, Map<String, String> query) {
    if (segments.isEmpty) return null;
    final second = segments.length > 1 ? segments[1] : null;
    switch (segments[0]) {
      case 'course':
        return courseLinkRoute(second);
      case 'lesson':
        return lessonLinkRoute(second, query['course']);
      case 'vocabulary':
        if (second == 'review') return '/vocabulary/review';
        if (second == 'word-of-day') {
          return dailyWordRoute(query['vocabulary_id']);
        }
        return null;
      case 'leaderboard':
        return '/leaderboard';
      case 'achievement':
        return '/achievements';
      case 'settings':
        return '/settings';
    }
    return null;
  }

  @visibleForTesting
  void handleLink(Uri uri, {bool isWeb = kIsWeb}) => _route(uri, isWeb: isWeb);

  void _route(Uri uri, {bool isWeb = kIsWeb}) {
    debugPrint('DeepLink: /${uri.pathSegments.join('/')}');
    final segments = linkSegments(uri, isWeb: isWeb);
    if (segments == null) {
      debugPrint('DeepLink: ignored host ${uri.host}');
      return;
    }

    if (segments.isEmpty) return;

    final route = routeFor(segments, uri.queryParameters);
    if (route != null) {
      AppNavigationService.openRoute(route);
      return;
    }

    switch (segments[0]) {
      case 'referral':
        // Device data: a link tapped while signed in is kept on purpose and
        // claimed at the next sign-in (the current account may be too old).
        if (segments.length > 1 && segments[1].isNotEmpty) {
          unawaited(rememberReferralCode(segments[1]));
        }
      case 'reset-password':
        final token = uri.queryParameters['token'];
        if (token != null && token.isNotEmpty) {
          pendingResetToken = token;
          AppNavigationService.openRoute('/reset-password?token=$token');
        }
      case 'verify-email':
        final token = uri.queryParameters['token'];
        if (token != null && token.isNotEmpty) {
          pendingVerifyToken = token;
          AppNavigationService.openRoute('/verify-email?token=$token');
        }
      default:
        debugPrint('DeepLink: unhandled path ${uri.path}');
    }
  }
}
