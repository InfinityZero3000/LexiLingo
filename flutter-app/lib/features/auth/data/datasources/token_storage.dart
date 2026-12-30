import 'dart:convert';

import 'package:flutter/foundation.dart' show TargetPlatform, defaultTargetPlatform, kIsWeb;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:lexilingo_app/core/storage/secure_storage_options.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../../../../core/services/account_data_cleaner.dart';
import '../../../../core/services/background_sync_queue_service.dart';
import '../../../../core/services/encrypted_local_cache_service.dart';
import '../../../../core/services/user_scope_service.dart';
import '../../../../core/storage/fresh_preferences.dart';
import '../../../../core/utils/app_logger.dart';
import '../../../../core/network/token_subject.dart';
import '../models/auth_models.dart';

export '../../../../core/network/token_subject.dart' show tokenSubject;

const _tag = 'TokenStorage';

/// Secure storage for authentication tokens
/// Uses flutter_secure_storage for encrypted storage on mobile,
/// and SharedPreferences (LocalStorage) on Web for reliable persistence across reloads.
class TokenStorage {
  static const String _accessTokenKey = 'access_token';
  static const String _refreshTokenKey = 'refresh_token';
  static const String _tokenTypeKey = 'token_type';
  static const String _sessionUserKey = 'session_user';

  final FlutterSecureStorage _secureStorage = const FlutterSecureStorage(
    aOptions: androidSecureStorage,
    iOptions: IOSOptions(
      accessibility: KeychainAccessibility.first_unlock_this_device,
    ),
  );

  /// The account this tab is signed in as. Browser tabs share storage, so what
  /// is stored may now belong to whoever signed in last in another one.
  String? _account;

  /// Whether [accessToken] is someone else's. A tab that has no account yet
  /// takes the first one it reads.
  bool _isForeign(String? accessToken) {
    final subject = accessToken == null ? null : tokenSubject(accessToken);
    if (subject == null) return false;
    return (_account ??= subject) != subject;
  }

  /// True when the stored tokens are someone else's: this tab must then neither
  /// send them nor delete them.
  Future<bool> heldByAnotherAccount() async {
    await reload();
    return _isForeign(await _read(_accessTokenKey));
  }

  Future<void> _write(String key, String value) async {
    if (kIsWeb) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(key, value);
    } else {
      await _secureStorage.write(key: key, value: value);
    }
  }

  Future<String?> _read(String key) async {
    if (kIsWeb) {
      final prefs = await SharedPreferences.getInstance();
      return prefs.getString(key);
    }
    try {
      return await _secureStorage.read(key: key);
    } catch (_) {
      // The Android keystore can refuse a read for a moment (right after boot,
      // or while the device is still unlocking). One retry turns that into a
      // delay instead of a signed-out learner.
      await Future<void>.delayed(const Duration(milliseconds: 300));
      return await _secureStorage.read(key: key);
    }
  }

  Future<void> _delete(String key) async {
    if (kIsWeb) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove(key);
    } else {
      await _secureStorage.delete(key: key);
    }
  }

  /// Picks up a rotation another browser tab made; see [freshPreferences].
  Future<void> reload() async {
    await freshPreferences();
  }

  /// Runs [action], once more after a moment, and on Android a last time with an
  /// emptied storage. When the storage key is lost every call fails, deleting
  /// included, so without this nobody could sign in or out on that phone. What
  /// it held was unreadable already.
  Future<void> _orStartOver(Future<void> Function() action) async {
    try {
      return await action();
    } catch (_) {
      await Future<void>.delayed(const Duration(milliseconds: 300));
    }
    try {
      return await action();
    } catch (_) {
      if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) rethrow;
      logWarn(_tag, 'Secure storage started over: it failed twice');
      await const FlutterSecureStorage(
        aOptions: androidSecureStorageReset,
      ).deleteAll();
    }
    await action();
  }

  Future<void> _writeTokens(AuthTokens tokens) async {
    // Refresh token first: it is single-use, so if the process dies between
    // writes the learner must be left holding the newest one.
    await _write(_refreshTokenKey, tokens.refreshToken);
    await _write(_accessTokenKey, tokens.accessToken);
    await _write(_tokenTypeKey, tokens.tokenType);
  }

  /// Save authentication tokens securely
  Future<void> saveTokens(AuthTokens tokens) async {
    logDebug(_tag, 'Saving tokens...');
    logDebug(_tag, 'Access token length: ${tokens.accessToken.length}');
    try {
      await _orStartOver(() => _writeTokens(tokens));
      _account = tokenSubject(tokens.accessToken);
      logInfo(_tag, 'Tokens saved successfully');
    } catch (e) {
      logError(_tag, 'Error saving tokens', e);
      rethrow;
    }
  }

  /// Get stored access token
  Future<String?> getAccessToken() async {
    final token = await _read(_accessTokenKey);
    return _isForeign(token) ? null : token;
  }

  /// Get stored refresh token
  Future<String?> getRefreshToken() async {
    if (await heldByAnotherAccount()) return null;
    return await _read(_refreshTokenKey);
  }

  /// The stored tokens; null means there are none. Storage that cannot be read
  /// throws: a caller that took that for "signed out" would delete a good
  /// session.
  Future<AuthTokens?> getTokens() async {
    final accessToken = await getAccessToken();
    final refreshToken = await getRefreshToken();
    final tokenType = await _read(_tokenTypeKey);

    if (accessToken == null || refreshToken == null) {
      logWarn(_tag, 'Tokens not found');
      return null;
    }

    return AuthTokens(
      accessToken: accessToken,
      refreshToken: refreshToken,
      tokenType: tokenType ?? 'bearer',
    );
  }

  /// The learner as the server last described them (`/users/me`), so a cold
  /// start can open the app at once, and offline, instead of waiting on the
  /// network to learn who is signed in.
  Future<void> saveSessionUser(String userJson) async {
    if (await heldByAnotherAccount()) return;
    await _write(_sessionUserKey, userJson);
  }

  Future<String?> readSessionUser() async {
    try {
      if (await heldByAnotherAccount()) return null;
      final user = await _read(_sessionUserKey);
      final owner = await _read(_accessTokenKey);
      return _belongsTo(user, owner) ? user : null;
    } catch (_) {
      return null;
    }
  }

  /// False when the cached learner and the stored token name different
  /// accounts; either side being unreadable proves nothing.
  static bool _belongsTo(String? userJson, String? accessToken) {
    final subject = accessToken == null ? null : tokenSubject(accessToken);
    if (userJson == null || subject == null) return true;
    try {
      final id = (jsonDecode(userJson) as Map)['id']?.toString();
      return id == null || id == subject;
    } catch (_) {
      return true;
    }
  }

  /// Update only access token (after refresh)
  Future<void> updateAccessToken(String accessToken) async {
    await _write(_accessTokenKey, accessToken);
  }

  /// Update both tokens (token rotation)
  Future<void> updateTokens({
    required String accessToken,
    required String refreshToken,
  }) async {
    await saveTokens(
      AuthTokens(accessToken: accessToken, refreshToken: refreshToken),
    );
  }

  /// Check if tokens exist
  Future<bool> hasTokens() async {
    final accessToken = await getAccessToken();
    final refreshToken = await getRefreshToken();
    return accessToken != null && refreshToken != null;
  }

  /// Clear all stored tokens (logout). When the session [expired] instead of
  /// being ended by the learner, the words they added stay queued under their
  /// own scope and go out when they sign in again.
  Future<void> clearTokens({bool expired = false}) async {
    // Signing this tab out must not sign the other account out. [_account]
    // stays, so this tab keeps refusing their tokens until it signs in again.
    var othersTokens = false;
    await _orStartOver(() async => othersTokens = await heldByAnotherAccount());
    if (othersTokens) return;
    _account = null;

    final userScope = await UserScopeService.getActiveUserId();

    await _orStartOver(
      () => Future.wait([
        _delete(_accessTokenKey),
        _delete(_refreshTokenKey),
        _delete(_tokenTypeKey),
        _delete(_sessionUserKey),
      ]),
    );

    if (userScope != null && userScope.isNotEmpty) {
      // Security hardening: wipe scoped cache + pending jobs on logout.
      await EncryptedLocalCacheService.instance.clearUserScope(userScope);
      final queue = BackgroundSyncQueueService.instance;
      if (expired) {
        // A chat turn sent days later would answer a conversation long left.
        await queue.removeWhere(
          userScope: userScope,
          queueType: BackgroundSyncQueueService.lexiChatQueue,
          matches: (_) => true,
        );
      } else {
        await queue.clearUserScope(userScope);
      }
    }

    await AccountDataCleaner.clear();
    await UserScopeService.clearActiveUserId();
  }

  /// Clear all secure storage (complete wipe)
  Future<void> clearAll() async {
    _account = null;
    if (kIsWeb) {
      final prefs = await SharedPreferences.getInstance();
      await prefs.clear();
    } else {
      await _orStartOver(_secureStorage.deleteAll);
    }

    await EncryptedLocalCacheService.instance.clearAll();
    await AccountDataCleaner.clear();
    // Clear pending mutation queue to avoid replay across users.
    await BackgroundSyncQueueService.instance.clearAll();
  }
}
