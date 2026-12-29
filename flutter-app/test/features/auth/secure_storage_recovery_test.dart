import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:lexilingo_app/features/auth/data/models/auth_models.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Behaves like flutter_secure_storage 10 on Android: every call opens the
/// storage first, and a storage whose key is lost opens only with resetOnError,
/// emptied.
class _AndroidStorage {
  final values = <String, String>{};
  bool keyLost = false;
  int refusals = 0;
  int resets = 0;

  Future<Object?> call(MethodCall call) async {
    final args = call.arguments as Map;
    if (refusals > 0) {
      refusals--;
      throw PlatformException(code: 'Exception encountered');
    }
    if (keyLost) {
      if ((args['options'] as Map)['resetOnError'] != 'true') {
        throw PlatformException(code: 'Exception encountered');
      }
      values.clear();
      keyLost = false;
      resets++;
    }
    final key = args['key'] as String?;
    switch (call.method) {
      case 'write':
        values[key!] = args['value'] as String;
      case 'read':
        return values[key];
      case 'delete':
        values.remove(key);
      case 'deleteAll':
        values.clear();
    }
    return null;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  final tokens = AuthTokens(accessToken: 'a', refreshToken: 'r');
  late _AndroidStorage storage;

  setUp(() {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    SharedPreferences.setMockInitialValues({});
    resetTokenRefreshStateForTest();
    storage = _AndroidStorage();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, storage.call);
  });

  tearDown(() => debugDefaultTargetPlatformOverride = null);

  test('a read refused once keeps the learner signed in', () async {
    await TokenStorage().saveTokens(tokens);
    storage.refusals = 1;
    expect((await TokenStorage().getTokens())!.refreshToken, 'r');
    expect(storage.resets, 0);
  });

  test('a refresh that cannot read the storage deletes nothing', () async {
    await TokenStorage().saveTokens(tokens);
    storage.refusals = 2;
    expect(await refreshBackendToken(TokenStorage()), isFalse);
    expect(storage.values['refresh_token'], 'r');
    expect(storage.resets, 0);
  });

  test('signing in works again after the storage key is lost', () async {
    storage
      ..values['saved_password'] = 'unreadable'
      ..keyLost = true;
    await TokenStorage().saveTokens(tokens);
    expect((await TokenStorage().getTokens())!.accessToken, 'a');
    expect(storage.values.containsKey('saved_password'), isFalse);
    expect(storage.resets, 1);
  });

  test('signing out works after the storage key is lost', () async {
    await TokenStorage().saveTokens(tokens);
    storage.keyLost = true;
    await TokenStorage().clearTokens();
    expect(storage.values, isEmpty);
  });

  test('iOS storage is never emptied to get a write through', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    storage
      ..values['saved_password'] = 'kept'
      ..refusals = 2;
    await expectLater(
      TokenStorage().saveTokens(tokens),
      throwsA(isA<PlatformException>()),
    );
    expect(storage.values['saved_password'], 'kept');
  });

  test('every FlutterSecureStorage uses the shared Android options', () {
    final bare = <String>[];
    for (final file
        in Directory('lib').listSync(recursive: true).whereType<File>()) {
      if (!file.path.endsWith('.dart')) continue;
      final source = file.readAsStringSync();
      for (final use in RegExp(r'FlutterSecureStorage\(').allMatches(source)) {
        final head = source.substring(
          use.end,
          (use.end + 60).clamp(0, source.length),
        );
        if (!head.trimLeft().startsWith('aOptions: androidSecureStorage')) {
          bare.add(file.path);
        }
      }
    }
    expect(bare, isEmpty);
  });

  test('backups leave the secure storage files out', () {
    for (final name in ['data_extraction_rules', 'backup_rules']) {
      final rules = File(
        'android/app/src/main/res/xml/$name.xml',
      ).readAsStringSync();
      expect(rules, contains('path="FlutterSecureStorage.xml"'));
      expect(rules, contains('path="FlutterSecureKeyStorage.xml"'));
    }
  });
}
