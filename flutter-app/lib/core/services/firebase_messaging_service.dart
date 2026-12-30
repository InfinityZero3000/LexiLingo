import 'dart:async';
import 'dart:io' show Platform;
import 'package:device_info_plus/device_info_plus.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart'
    show debugPrint, kDebugMode, kIsWeb, visibleForTesting;
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/notifications/domain/entities/notification_entity.dart';
import 'package:lexilingo_app/features/notifications/domain/services/notification_navigation_service.dart';
import 'package:lexilingo_app/features/notifications/domain/services/push_permission_gateway.dart';
import 'package:lexilingo_app/core/services/device_identity.dart';
import 'package:lexilingo_app/core/services/locale_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/services/web_notification_taps.dart';

/// Firebase Cloud Messaging Service
/// Handles push notifications from Firebase
class FirebaseMessagingService implements PushPermissionGateway {
  static FirebaseMessagingService? _instance;
  final FirebaseMessaging? _injected;
  final String? _vapidKeyOverride;
  final DeviceIdentity _identity;
  FirebaseMessaging get _messaging => _injected ?? FirebaseMessaging.instance;

  String? _fcmToken;
  ApiClient? _apiClient;
  static const String _kRegisteredTokenKey = 'registered_fcm_token';
  final StreamController<RemoteMessage> _messageController =
      StreamController<RemoteMessage>.broadcast();

  FirebaseMessagingService._()
    : _injected = null,
      _vapidKeyOverride = null,
      _identity = DeviceIdentity.instance;

  @visibleForTesting
  FirebaseMessagingService.forTesting({
    required FirebaseMessaging messaging,
    String? vapidKey,
    DeviceIdentity? identity,
  }) : _injected = messaging,
       _vapidKeyOverride = vapidKey,
       _identity = identity ?? DeviceIdentity.instance;

  static FirebaseMessagingService get instance {
    _instance ??= FirebaseMessagingService._();
    return _instance!;
  }

  /// Stream of incoming messages when app is in foreground
  Stream<RemoteMessage> get onMessage => _messageController.stream;

  /// Get current FCM token
  String? get token => _fcmToken;

  /// Web push needs a VAPID key from the Firebase console; without one the
  /// browser cannot mint a token, so web stays silent instead of failing.
  String? get _vapidKey {
    if (_vapidKeyOverride != null) return _vapidKeyOverride;
    if (!dotenv.isInitialized) return null;
    final value = dotenv.maybeGet('FCM_VAPID_KEY')?.trim();
    return (value == null || value.isEmpty) ? null : value;
  }

  /// Wire listeners and, when permission was already granted, load the token.
  /// Never shows a permission prompt: that is [requestPermission]'s job.
  Future<void> initialize() async {
    try {
      if (await status() == PushPermission.granted) {
        await _loadToken();
      }

      _messaging.onTokenRefresh.listen((newToken) {
        _fcmToken = newToken;
        if (kDebugMode) {
          debugPrint(' FCM Token refreshed: ${_maskToken(newToken)}');
        }
        final client = _apiClient;
        if (client != null) {
          registerTokenWithBackend(client, forceUpdate: true);
        }
      });

      FirebaseMessaging.onMessage.listen((RemoteMessage message) {
        debugPrint(
          ' Foreground message received: ${message.notification?.title}',
        );
        _messageController.add(message);
        _handleMessage(message);
      });

      FirebaseMessaging.onMessageOpenedApp.listen((RemoteMessage message) {
        debugPrint(' Message opened app: ${message.notification?.title}');
        _handleMessageTap(message);
      });

      // Firebase reports no taps on the web; its service worker does.
      webNotificationTaps().listen(
        (data) => _handleMessageTap(RemoteMessage(data: data)),
      );

      final initialMessage = await _messaging.getInitialMessage();
      if (initialMessage != null) {
        debugPrint(' Initial message: ${initialMessage.notification?.title}');
        _handleMessageTap(initialMessage);
      }

      debugPrint(' FirebaseMessagingService initialized');
    } catch (e) {
      debugPrint(' FirebaseMessagingService initialization failed: $e');
    }
  }

  @override
  Future<PushPermission> status() async {
    try {
      final settings = await _messaging.getNotificationSettings();
      return _mapStatus(settings.authorizationStatus);
    } catch (e) {
      debugPrint('Notification settings unavailable: $e');
      return PushPermission.unsupported;
    }
  }

  /// Show the system permission prompt, then load and register the token.
  @override
  Future<PushPermission> requestPermission() async {
    try {
      final settings = await _messaging.requestPermission(
        alert: true,
        badge: true,
        sound: true,
      );
      debugPrint(' Notification permission: ${settings.authorizationStatus}');
      final result = _mapStatus(settings.authorizationStatus);
      if (result == PushPermission.granted) {
        await _loadToken();
        final client = _apiClient;
        if (client != null) await registerTokenWithBackend(client);
        // After the token: whether pushes replace the local reminder is known now.
        NotificationService.permissionGrants.value++;
      }
      return result;
    } catch (e) {
      debugPrint('Notification permission request failed: $e');
      return PushPermission.unsupported;
    }
  }

  PushPermission _mapStatus(AuthorizationStatus status) {
    switch (status) {
      case AuthorizationStatus.authorized:
      case AuthorizationStatus.provisional:
        return PushPermission.granted;
      case AuthorizationStatus.denied:
      case AuthorizationStatus.deniedPermanently:
        return PushPermission.denied;
      case AuthorizationStatus.notDetermined:
        return PushPermission.notDetermined;
    }
  }

  Future<void> _loadToken() async {
    if (kIsWeb && _vapidKey == null) return;
    if (!kIsWeb && Platform.isIOS) {
      try {
        final iosInfo = await DeviceInfoPlugin().iosInfo;
        if (!iosInfo.isPhysicalDevice) return;
      } catch (_) {}
    }
    try {
      _fcmToken = await _messaging
          .getToken(vapidKey: kIsWeb ? _vapidKey : null)
          .timeout(const Duration(seconds: 5));
      if (kDebugMode) debugPrint('FCM Token: ${_maskToken(_fcmToken)}');
    } catch (e) {
      debugPrint('Could not get FCM token: $e');
    }
  }

  /// Handle incoming message (show local notification)
  void _handleMessage(RemoteMessage message) {
    final notification = message.notification;
    if (notification == null) return;

    // For foreground messages, you may want to show a local notification
    // This is handled by the NotificationService
    debugPrint(' Message: ${notification.title} - ${notification.body}');
  }

  // ──────────────────────────────────────────────────────────────────────────
  //  Device Token Registration
  // ──────────────────────────────────────────────────────────────────────────

  /// Register the current FCM token with the LexiLingo backend.
  ///
  /// - Deduplicates: skips the API call if this account already sent this
  ///   token under this device id (unless [forceUpdate] is true, e.g. on token refresh).
  /// - Safe to call multiple times; the backend performs an upsert.
  /// - Call after sign-in and whenever a stored session is restored.
  /// - Does nothing until the learner has granted permission.
  Future<void> registerTokenWithBackend(
    ApiClient client, {
    bool forceUpdate = false,
  }) async {
    _apiClient = client;
    if (_fcmToken == null && await status() == PushPermission.granted) {
      await _loadToken();
    }
    final token = _fcmToken;
    if (token == null || token.isEmpty) return;

    final deviceId = await _identity.id();
    final registration =
        '${await UserScopeService.getActiveUserId()}|$deviceId|$token';

    // Dedup: skip if token was already registered and force-update is off.
    if (!forceUpdate) {
      final prefs = await SharedPreferences.getInstance();
      final last = prefs.getString(_kRegisteredTokenKey);
      if (last == registration) {
        debugPrint('FCM token already registered – skipping.');
        return;
      }
    }

    try {
      final deviceType = _getDeviceType();

      await client.post(
        '/devices',
        body: {
          'device_id': deviceId,
          'device_type': deviceType,
          'fcm_token': token,
          // Picks the language of the welcome push this request may send;
          // onboarding has usually not saved the learner's language yet.
          'locale': await LocaleService.getSavedLocale(),
        },
      );

      // Persist the successfully registered token to skip future duplicates.
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(_kRegisteredTokenKey, registration);
      debugPrint('FCM token registered with backend ($deviceType)');
    } catch (e) {
      debugPrint('FCM token registration failed: $e');
    }
  }

  /// Tell the backend this device no longer belongs to the signed-in user, so
  /// the next account on it is the only one that gets its pushes. Best-effort:
  /// call while the session is still valid, before the sign-out request.
  Future<void> unregisterFromBackend(ApiClient client) async {
    final prefs = await SharedPreferences.getInstance();
    final last = prefs.getString(_kRegisteredTokenKey);
    // A bare token was sent under the old id and has not moved to this one yet.
    final legacyId = last != null && !last.contains('|')
        ? await _identity.legacyId()
        : null;
    for (final deviceId in [await _identity.id(), ?legacyId]) {
      try {
        await client.delete('/devices/${Uri.encodeComponent(deviceId)}');
      } catch (e) {
        debugPrint('Device unregister failed (ignored): $e');
      }
    }
  }

  /// Clear the stored registered token so it will be re-registered on next
  /// call to [registerTokenWithBackend]. Call on sign-out.
  Future<void> clearRegisteredToken() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kRegisteredTokenKey);
    _apiClient = null;
    debugPrint(' FCM registered-token cache cleared.');
  }

  String _getDeviceType() {
    if (kIsWeb) return 'web';
    try {
      if (Platform.isAndroid) return 'android';
      if (Platform.isIOS) return 'ios';
    } catch (_) {}
    return 'unknown';
  }

  /// Handle message tap (navigate to relevant screen)
  void _handleMessageTap(RemoteMessage message) {
    final data = message.data;
    debugPrint('Message data: $data');

    final notification = NotificationEntity.fromFcm(
      id: message.messageId ?? 'fcm_${DateTime.now().microsecondsSinceEpoch}',
      title:
          message.notification?.title ??
          _readDataString(data, 'title') ??
          'Notification',
      body: message.notification?.body ?? _readDataString(data, 'body') ?? '',
      data: Map<String, dynamic>.from(data),
    );

    NotificationNavigationService.open(notification);
    debugPrint(
      'Navigate notification to ${notification.destinationRoute ?? 'root'}',
    );
  }

  String? _readDataString(Map<String, dynamic> data, String key) {
    final value = data[key];
    if (value is! String) return null;
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  /// Subscribe to a topic
  Future<void> subscribeToTopic(String topic) async {
    if (kIsWeb) {
      debugPrint('Topic subscription not supported on web');
      return;
    }
    await _messaging.subscribeToTopic(topic);
    debugPrint(' Subscribed to topic: $topic');
  }

  /// Unsubscribe from a topic
  Future<void> unsubscribeFromTopic(String topic) async {
    if (kIsWeb) {
      debugPrint('Topic unsubscription not supported on web');
      return;
    }
    await _messaging.unsubscribeFromTopic(topic);
    debugPrint(' Unsubscribed from topic: $topic');
  }

  /// Get APNS token (iOS only)
  Future<String?> getAPNSToken() async {
    if (kIsWeb) return null;
    return await _messaging.getAPNSToken();
  }

  /// Dispose resources
  void dispose() {
    _messageController.close();
  }

  String _maskToken(String? token) {
    if (token == null || token.isEmpty) return '<empty>';
    if (token.length <= 10) return '***';
    final head = token.substring(0, 6);
    final tail = token.substring(token.length - 4);
    return '$head...$tail';
  }
}

/// Background message handler (must be top-level function)
@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  debugPrint(' Background message: ${message.notification?.title}');
  // Handle background message here
}
