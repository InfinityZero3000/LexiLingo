import 'dart:async';

import 'package:device_info_plus/device_info_plus.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';
import 'package:lexilingo_app/core/storage/secure_storage_options.dart';
import 'package:uuid/uuid.dart';

/// The one id this install registers with, at sign-in and for push alike, so
/// both land on the same device row on the server.
class DeviceIdentity {
  DeviceIdentity({
    Future<String?> Function()? vendorId,
    Future<String?> Function()? firmwareId,
  }) : _vendorId =
           vendorId ??
           (() async => (await DeviceInfoPlugin().iosInfo).identifierForVendor),
       _firmwareId =
           firmwareId ??
           (() async => (await DeviceInfoPlugin().androidInfo).id);

  static final DeviceIdentity instance = DeviceIdentity();

  static const preferencesKey = 'lexilingo_device_uuid';
  static const _installKey = 'device_install_id';

  // Not part of a backup, unlike preferences: a phone restored from another
  // one must not take over its id.
  static const _secureStorage = FlutterSecureStorage(
    aOptions: androidSecureStorage,
  );

  final Future<String?> Function() _vendorId;
  final Future<String?> Function() _firmwareId;
  Future<String>? _id;

  Future<String> id() => _id ??= _load();

  Future<String> _load() async {
    if (!kIsWeb) {
      if (defaultTargetPlatform == TargetPlatform.android) return _installId();
      if (defaultTargetPlatform == TargetPlatform.iOS) {
        try {
          final vendor = await _vendorId();
          if (vendor != null) return vendor;
        } catch (_) {}
      }
    }
    return _preferencesId();
  }

  Future<String> _installId() async {
    final fresh = 'android-${const Uuid().v4()}';
    try {
      const limit = Duration(seconds: 2);
      final stored = await _secureStorage.read(key: _installKey).timeout(limit);
      if (stored != null && stored.isNotEmpty) return stored;
      await _secureStorage.write(key: _installKey, value: fresh).timeout(limit);
    } catch (e) {
      debugPrint('Install id not stored, used for this run only: $e');
    }
    return fresh;
  }

  Future<String> _preferencesId() async {
    final fresh = '${kIsWeb ? 'web' : 'flutter'}-${const Uuid().v4()}';
    try {
      final prefs = await freshPreferences();
      final stored = prefs.getString(preferencesKey);
      if (stored != null) return stored;
      await prefs.setString(preferencesKey, fresh);
    } catch (_) {}
    return fresh;
  }

  /// What Android installs registered with before they had an id of their own.
  /// It names the firmware, so it only serves to give up an old registration.
  Future<String?> legacyId() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return null;
    try {
      return await _firmwareId();
    } catch (_) {
      return null;
    }
  }
}
