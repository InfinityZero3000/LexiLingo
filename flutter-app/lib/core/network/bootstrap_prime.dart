import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';

/// Fetches the Home/Profile bundle so the reads that follow cost no requests. Never throws and
/// never waits longer than [wait]: if the bundle is slow the screen loads the usual way.
Future<void> primeBootstrap({
  Duration wait = const Duration(seconds: 3),
}) async {
  if (!sl.isRegistered<ApiClient>()) return;
  try {
    await sl<ApiClient>().primeBootstrap().timeout(wait, onTimeout: () {});
  } catch (_) {}
}
