import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite/sqflite.dart';

/// Which queued rows the end of a session deletes, seen at the sqflite channel.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final deletes = <String>[];

  setUpAll(() => databaseFactory = databaseFactorySqflitePlugin);

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await UserScopeService.setActiveUserId('u1');
    deletes.clear();
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(
      const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
      (_) async => null,
    );
    messenger.setMockMethodCallHandler(
      const MethodChannel('com.tekartik.sqflite'),
      (call) async {
        final args = call.arguments is Map ? call.arguments as Map : const {};
        final sql = '${args['sql'] ?? ''}';
        final values = (args['arguments'] as List?) ?? const [];
        switch (call.method) {
          case 'getDatabasesPath':
            return '/tmp';
          case 'openDatabase':
            return {'id': 1};
          case 'query':
            if (sql.contains('user_version')) {
              return {
                'columns': ['user_version'],
                'rows': [
                  [1000],
                ],
              };
            }
            if (sql.contains('sync_queue')) {
              return {
                'columns': ['id', 'payload'],
                'rows': [
                  [
                    values.contains('lexi.chat.send.v1') ? 7 : 8,
                    jsonEncode({}),
                  ],
                ],
              };
            }
            return {'columns': <String>[], 'rows': <List<Object?>>[]};
          case 'update':
            if (sql.startsWith('DELETE FROM sync_queue')) {
              deletes.add('$sql $values');
            }
            return 1;
        }
        return null;
      },
    );
  });

  test('an expired session keeps the words waiting to be sent', () async {
    await TokenStorage().clearTokens(expired: true);
    expect(deletes, ['DELETE FROM sync_queue WHERE id = ? [7]']);
  });

  test('a deliberate sign-out leaves nothing queued', () async {
    await TokenStorage().clearTokens();
    expect(deletes, ['DELETE FROM sync_queue WHERE user_scope = ? [u1]']);
  });
}
