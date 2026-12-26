import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:sign_in_with_apple/sign_in_with_apple.dart';

import '../utils/app_logger.dart';

const _tag = 'AppleSignInService';

/// What the backend needs to verify a Sign in with Apple.
class AppleCredential {
  const AppleCredential({
    required this.identityToken,
    required this.rawNonce,
    this.givenName,
    this.familyName,
  });

  final String identityToken;

  /// Apple received only its sha256; the server hashes this and compares.
  final String rawNonce;

  /// Apple shares the name only at the first authorization.
  final String? givenName;
  final String? familyName;
}

typedef AppleAuthorize =
    Future<AuthorizationCredentialAppleID> Function({required String nonce});

/// Sign in with Apple, native on iOS only. Web and Android need a Service ID and
/// a redirect endpoint, macOS its own entitlement and profile; none is wired.
class AppleSignInService {
  AppleSignInService({AppleAuthorize? authorize, Random? random})
    : _authorize = authorize ?? _nativeAuthorize,
      _random = random ?? Random.secure();

  final AppleAuthorize _authorize;
  final Random _random;
  String? _lastError;

  String? get lastError => _lastError;

  static bool get isSupported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.iOS;

  static Future<AuthorizationCredentialAppleID> _nativeAuthorize({
    required String nonce,
  }) => SignInWithApple.getAppleIDCredential(
    scopes: const [
      AppleIDAuthorizationScopes.email,
      AppleIDAuthorizationScopes.fullName,
    ],
    nonce: nonce,
  );

  static String sha256OfNonce(String rawNonce) =>
      sha256.convert(utf8.encode(rawNonce)).toString();

  String newRawNonce([int length = 32]) {
    const charset =
        '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-._';
    return List.generate(
      length,
      (_) => charset[_random.nextInt(charset.length)],
    ).join();
  }

  /// Null when the learner closed the sheet or Apple failed ([lastError]).
  Future<AppleCredential?> signIn() async {
    _lastError = null;
    final rawNonce = newRawNonce();
    try {
      final credential = await _authorize(nonce: sha256OfNonce(rawNonce));
      final token = credential.identityToken;
      if (token == null || token.isEmpty) {
        _lastError = 'Apple returned no identity token';
        return null;
      }
      return AppleCredential(
        identityToken: token,
        rawNonce: rawNonce,
        givenName: credential.givenName,
        familyName: credential.familyName,
      );
    } on SignInWithAppleAuthorizationException catch (e) {
      if (e.code != AuthorizationErrorCode.canceled) {
        logError(_tag, 'Apple authorization failed: ${e.code}');
        _lastError = e.message;
      }
      return null;
    } catch (e) {
      logError(_tag, 'Apple sign in error: $e');
      _lastError = e.toString();
      return null;
    }
  }
}
