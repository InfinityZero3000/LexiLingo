import 'dart:io';

import 'package:audio_service/audio_service.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/injection_container.dart' as di;
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  SharedPreferences.setMockInitialValues({});

  test('initializeDependencies completes with skipDatabase=true', () async {
    // AudioService starts its artwork cache before native audio is available.
    // Without a path provider, both directory lookups can fail after DI returns.
    final directory = await Directory.systemTemp.createTemp('lexilingo-di-');
    const paths = MethodChannel('plugins.flutter.io/path_provider');
    final messenger = binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(paths, (call) async {
      switch (call.method) {
        case 'getTemporaryDirectory':
        case 'getApplicationSupportDirectory':
          return directory.path;
        default:
          throw MissingPluginException(call.method);
      }
    });
    addTearDown(() async {
      messenger.setMockMethodCallHandler(paths, null);
      await directory.delete(recursive: true);
    });

    await di.initializeDependencies(skipDatabase: true);
    // Wait for the async cache initialization before removing its directory.
    final cache = AudioService.cacheManager;
    addTearDown(cache.dispose);
    expect(await cache.getFileFromCache('di-smoke'), isNull);
  });
}
