import 'dart:async';

import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:app_links/app_links.dart';
import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/app_navigation_service.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';

/// Handles incoming deep links and universal links.
///
/// URL scheme: lexilingo://  or  https://lexilingo.me/ (`APP_PUBLIC_URL` on the backend)
///
/// Supported paths:
///   /course/{id}          → navigate to course roadmap
///   /lesson/{id}          → start a lesson
///   /vocabulary/review    → open flashcard review
///   /leaderboard          → open leaderboard tab
///   /achievement/{id}     → open achievements screen
///   /referral/{code}      → store referral code, claim after sign-in
class DeepLinkService {
  static final DeepLinkService instance = DeepLinkService._();
  DeepLinkService._();

  /// Device data, not per account: the code is kept until a sign-in claims it,
  /// so a web reload before signing up does not lose it.
  static const pendingReferralKey = 'pending_referral_code';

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

    // Handle links when app is already open
    _sub = _appLinks.uriLinkStream.listen(
      _route,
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

  void _route(Uri uri) {
    debugPrint('DeepLink: /${uri.pathSegments.join('/')}');
    final segments = [
      if (uri.scheme == 'lexilingo' && uri.host.isNotEmpty) uri.host,
      ...uri.pathSegments,
    ];

    if (segments.isEmpty) return;

    switch (segments[0]) {
      case 'course':
        if (segments.length > 1) {
          AppNavigationService.openRoute('/course/${segments[1]}');
        }
      case 'lesson':
        if (segments.length > 1) {
          AppNavigationService.openRoute('/lesson/${segments[1]}');
        }
      case 'vocabulary':
        if (segments.length > 1 && segments[1] == 'review') {
          AppNavigationService.openRoute('/vocabulary/review');
        } else if (segments.length > 1 && segments[1] == 'word-of-day') {
          AppNavigationService.openRoute(
            dailyWordRoute(uri.queryParameters['vocabulary_id']),
          );
        }
      case 'leaderboard':
        AppNavigationService.openRoute('/leaderboard');
      case 'achievement':
        AppNavigationService.openRoute('/achievements');
      case 'referral':
        // Device data: a link tapped while signed in is kept on purpose and
        // claimed at the next sign-in (the current account may be too old).
        if (segments.length > 1) {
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
