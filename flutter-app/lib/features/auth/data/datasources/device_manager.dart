import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:device_info_plus/device_info_plus.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:lexilingo_app/core/services/device_identity.dart';
import '../models/auth_models.dart';

/// Service to manage device information and registration
/// Handles device tracking for backend Phase 1 user_devices table
class DeviceManager {
  final DeviceInfoPlugin _deviceInfo = DeviceInfoPlugin();

  final DeviceIdentity _identity;

  DeviceManager({DeviceIdentity? identity})
    : _identity = identity ?? DeviceIdentity.instance;

  /// Get current device information
  Future<DeviceInfo> getDeviceInfo() async {
    final packageInfo = await PackageInfo.fromPlatform();
    final deviceId = await _identity.id();
    String deviceType;
    String? deviceName;
    String? osVersion;

    if (kIsWeb) {
      // Web platform
      try {
        final webInfo = await _deviceInfo.webBrowserInfo;
        deviceType = 'web';
        deviceName = webInfo.browserName.name;
        osVersion = webInfo.platform ?? 'Web';
      } catch (e) {
        deviceType = 'web';
        deviceName = 'Web Browser';
        osVersion = 'Web';
      }
    } else {
      // Native platforms
      try {
        final baseInfo = await _deviceInfo.deviceInfo;
        if (baseInfo.data.containsKey('brand')) {
          // Android
          deviceType = 'android';
          deviceName = '${baseInfo.data['brand']} ${baseInfo.data['model']}';
          osVersion =
              'Android ${baseInfo.data['version']?['release'] ?? 'Unknown'}';
        } else if (baseInfo.data.containsKey('systemName')) {
          // iOS
          deviceType = 'ios';
          deviceName = '${baseInfo.data['name']} ${baseInfo.data['model']}';
          osVersion =
              '${baseInfo.data['systemName']} ${baseInfo.data['systemVersion']}';
        } else {
          deviceType = 'unknown';
          deviceName = 'Unknown Device';
          osVersion = 'Unknown';
        }
      } catch (e) {
        deviceType = 'unknown';
        deviceName = 'Unknown Device';
        osVersion = 'Unknown';
      }
    }

    return DeviceInfo(
      deviceId: deviceId,
      deviceType: deviceType,
      deviceName: deviceName,
      fcmToken: null, // FCM handled separately
      appVersion: packageInfo.version,
      osVersion: osVersion,
    );
  }
}
