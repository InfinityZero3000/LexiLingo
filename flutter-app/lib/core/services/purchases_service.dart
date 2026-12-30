import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:purchases_flutter/purchases_flutter.dart';

/// RevenueCat wrapper for subscription management.
///
/// Set REVENUECAT_API_KEY_IOS and REVENUECAT_API_KEY_ANDROID in your
/// environment / .env before enabling premium features in production.
class PurchasesService {
  static final PurchasesService instance = PurchasesService._();
  PurchasesService._();

  @visibleForTesting
  PurchasesService.forTest();

  static const String _entitlementId = 'premium';

  final ValueNotifier<bool> _available = ValueNotifier(false);

  /// Whether anything can be bought in this build: false on web and without a
  /// RevenueCat key. Turns true late, when [init] finishes.
  ValueListenable<bool> get availability => _available;

  bool _isConfigured = false;
  String? _wantedUserId;
  String? _identifiedUserId;
  Future<void> _identity = Future.value();

  @visibleForTesting
  void debugSetAvailable(bool value) => _available.value = value;

  Future<void> init({
    required String? iosApiKey,
    required String? androidApiKey,
  }) async {
    if (kIsWeb) return;
    final key = defaultTargetPlatform == TargetPlatform.iOS
        ? iosApiKey
        : androidApiKey;
    if (key == null || key.isEmpty) {
      debugPrint(
        'PurchasesService: no API key for ${defaultTargetPlatform.name}; skipping init',
      );
      return;
    }
    try {
      await Purchases.setLogLevel(kDebugMode ? LogLevel.debug : LogLevel.warn);
      await Purchases.configure(PurchasesConfiguration(key));
      _isConfigured = true;
      await _applyIdentity();
      _available.value = true;
      debugPrint('RevenueCat configured');
    } catch (e) {
      debugPrint('PurchasesService init error: $e');
    }
  }

  Future<bool> get isPremium async {
    if (!await _isIdentified()) return false;
    try {
      final info = await Purchases.getCustomerInfo();
      return info.entitlements.active.containsKey(_entitlementId);
    } catch (e) {
      debugPrint('isPremium check error: $e');
      return false;
    }
  }

  Future<List<Package>> getOfferings() async {
    if (!_isConfigured) return [];
    try {
      final offerings = await Purchases.getOfferings();
      return offerings.current?.availablePackages ?? [];
    } catch (e) {
      debugPrint('getOfferings error: $e');
      return [];
    }
  }

  /// Returns true on success, false on user cancellation.
  /// Throws [PlatformException] for payment/network errors so the caller can
  /// surface a meaningful error message, and [StateError] when the store account
  /// is not linked to the learner.
  Future<bool> purchase(Package package) async {
    if (!_isConfigured) return false;
    if (!await _isIdentified()) throw StateError('No learner to buy for');
    try {
      final info = await Purchases.purchasePackage(package);
      return info.entitlements.active.containsKey(_entitlementId);
    } on PlatformException catch (e) {
      final errorCode = PurchasesErrorHelper.getErrorCode(e);
      if (errorCode == PurchasesErrorCode.purchaseCancelledError) return false;
      rethrow;
    }
  }

  Future<bool> restore() async {
    if (!await _isIdentified()) return false;
    try {
      final info = await Purchases.restorePurchases();
      return info.entitlements.active.containsKey(_entitlementId);
    } catch (e) {
      debugPrint('Restore error: $e');
      return false;
    }
  }

  /// Links the store account to this learner. Safe before [init] has finished:
  /// the link is made when it does.
  Future<void> identifyUser(String userId) {
    _wantedUserId = userId;
    return _applyIdentity();
  }

  /// The learner's session ended; nothing can be bought until the next one.
  Future<void> logout() {
    _wantedUserId = null;
    return _applyIdentity();
  }

  /// One change at a time, always towards the latest wanted learner.
  Future<void> _applyIdentity() => _identity = _identity.then((_) async {
    final wanted = _wantedUserId;
    if (!_isConfigured || wanted == _identifiedUserId) return;
    _identifiedUserId = null;
    try {
      if (wanted == null) {
        await Purchases.logOut();
      } else {
        // The SDK remembers its user across starts, so this works offline too.
        if (await Purchases.appUserID != wanted) await Purchases.logIn(wanted);
        _identifiedUserId = wanted;
      }
    } catch (e) {
      debugPrint('RevenueCat identity error: $e');
    }
  });

  /// Whether the store account is the signed-in learner's; retries a link that
  /// failed. Without it a purchase would go to an anonymous or earlier account.
  Future<bool> _isIdentified() async {
    if (!_isConfigured) return false;
    await _applyIdentity();
    return _identifiedUserId != null && _identifiedUserId == _wantedUserId;
  }
}
