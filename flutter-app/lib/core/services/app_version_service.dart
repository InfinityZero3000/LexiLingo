import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/envelope.dart';
import 'package:package_info_plus/package_info_plus.dart';

/// Set when this build is too old to run; [storeUrl] is null when the server knows no store page.
class AppUpdateRequirement {
  const AppUpdateRequirement({this.storeUrl});

  final Uri? storeUrl;
}

/// Asks the server which versions may still run. Any doubt (web, offline, odd
/// answer) means "let the learner in".
class AppVersionService {
  AppVersionService({
    required ApiClient apiClient,
    Future<String> Function()? installedVersion,
  }) : _apiClient = apiClient,
       _installedVersion =
           installedVersion ??
           (() async => (await PackageInfo.fromPlatform()).version);

  final ApiClient _apiClient;
  final Future<String> Function() _installedVersion;

  Future<AppUpdateRequirement?> fetch() async {
    final platform = switch (defaultTargetPlatform) {
      _ when kIsWeb => null,
      TargetPlatform.iOS => 'ios',
      TargetPlatform.android => 'android',
      _ => null,
    };
    if (platform == null) return null;
    try {
      final body = unwrapEnvelope(await _apiClient.get('/public/app-version'));
      final entry = body is Map ? body[platform] : null;
      if (entry is! Map) return null;
      final min = parseAppVersion(entry['min_version']);
      final installed = parseAppVersion(await _installedVersion());
      if (min == null || installed == null || !_isOlder(installed, min)) {
        return null;
      }
      final url = Uri.tryParse('${entry['store_url'] ?? ''}');
      return AppUpdateRequirement(
        storeUrl: url != null && url.scheme == 'https' ? url : null,
      );
    } catch (_) {
      return null;
    }
  }

  static bool _isOlder(List<int> a, List<int> b) {
    for (var i = 0; i < 3; i++) {
      if (a[i] != b[i]) return a[i] < b[i];
    }
    return false;
  }
}

/// `1.19.0`, `1.19.0+28` or `1.19.0-beta` as three numbers; null when it is not a version.
@visibleForTesting
List<int>? parseAppVersion(Object? value) {
  final match = RegExp(
    r'^(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$',
  ).firstMatch('${value ?? ''}');
  if (match == null) return null;
  return [for (var i = 1; i <= 3; i++) int.parse(match.group(i)!)];
}
