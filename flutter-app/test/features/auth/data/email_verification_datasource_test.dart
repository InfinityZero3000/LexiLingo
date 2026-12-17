import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/features/auth/data/datasources/auth_backend_datasource.dart';
import 'package:lexilingo_app/features/auth/data/datasources/device_manager.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Connected implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _Storage implements TokenStorage {
  String? cached;

  @override
  Future<void> saveSessionUser(String json) async => cached = json;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Device implements DeviceManager {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(
    () => SharedPreferences.setMockInitialValues({'active_user_id': 'user-1'}),
  );

  test(
    'email correction sends authenticated address/password and caches corrected profile',
    () async {
      late http.Request sent;
      final client = ApiClient(
        baseUrl: 'https://api.example.test/api/v1',
        networkInfo: _Connected(),
        authHeaderProvider: () async => {'Authorization': 'Bearer own-session'},
        client: MockClient((request) async {
          sent = request;
          return http.Response(
            jsonEncode({
              'data': {
                'id': 'user-1',
                'email': 'learner@gmail.com',
                'username': 'learner',
                'display_name': 'Learner',
                'is_verified': false,
                'can_correct_email': true,
                'created_at': '2026-01-01T00:00:00Z',
              },
              'meta': {
                'request_id': 'correction',
                'timestamp': '2026-01-01T00:00:00Z',
              },
            }),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
      );
      addTearDown(client.close);
      final storage = _Storage();
      final datasource = AuthBackendDataSource(
        apiClient: client,
        tokenStorage: storage,
        deviceManager: _Device(),
      );

      final updated = await datasource.changeUnverifiedEmail(
        email: 'learner@gmail.com',
        currentPassword: 'Current-password-42!',
      );

      expect(sent.method, 'POST');
      expect(sent.url.path, '/api/v1/auth/change-unverified-email');
      expect(sent.headers['Authorization'], 'Bearer own-session');
      expect(jsonDecode(sent.body), {
        'email': 'learner@gmail.com',
        'current_password': 'Current-password-42!',
      });
      expect(updated.email, 'learner@gmail.com');
      expect(updated.isVerified, isFalse);
      expect(updated.canCorrectEmail, isTrue);
      expect(
        (jsonDecode(storage.cached!) as Map)['email'],
        'learner@gmail.com',
      );
      expect(storage.cached, isNot(contains('Current-password-42!')));
    },
  );

  test(
    'authenticated resend cannot supply or choose another recipient',
    () async {
      late http.Request sent;
      final client = ApiClient(
        baseUrl: 'https://api.example.test/api/v1',
        networkInfo: _Connected(),
        authHeaderProvider: () async => {'Authorization': 'Bearer own-session'},
        client: MockClient((request) async {
          sent = request;
          return http.Response(
            '{"message":"Verification email has been sent."}',
            200,
          );
        }),
      );
      addTearDown(client.close);
      final datasource = AuthBackendDataSource(
        apiClient: client,
        tokenStorage: _Storage(),
        deviceManager: _Device(),
      );
      await datasource.resendCurrentUserVerificationEmail();
      expect(sent.url.path, '/api/v1/auth/resend-verification/me');
      expect(sent.headers['Authorization'], 'Bearer own-session');
      expect(jsonDecode(sent.body), isEmpty);
    },
  );

  test(
    'SMTP failure remains an error for the caller instead of a sent receipt',
    () async {
      final client = ApiClient(
        baseUrl: 'https://api.example.test/api/v1',
        networkInfo: _Connected(),
        client: MockClient(
          (_) async => http.Response(
            jsonEncode({
              'error': {
                'code': 'SERVER_ERROR',
                'message':
                    'Unable to send verification email. Please try again later.',
              },
              'meta': {
                'request_id': 'failed-send',
                'timestamp': '2026-01-01T00:00:00Z',
              },
            }),
            503,
            headers: {'content-type': 'application/json'},
          ),
        ),
      );
      addTearDown(client.close);
      final datasource = AuthBackendDataSource(
        apiClient: client,
        tokenStorage: _Storage(),
        deviceManager: _Device(),
      );
      await expectLater(
        datasource.resendCurrentUserVerificationEmail(),
        throwsA(
          isA<ApiErrorException>().having(
            (error) => error.message,
            'message',
            'Unable to send verification email. Please try again later.',
          ),
        ),
      );
    },
  );

  test(
    'a correction arriving after account switch cannot replace the new account cache',
    () async {
      final response = Completer<http.Response>();
      final client = ApiClient(
        baseUrl: 'https://api.example.test/api/v1',
        networkInfo: _Connected(),
        client: MockClient((_) => response.future),
      );
      addTearDown(client.close);
      final storage = _Storage();
      final datasource = AuthBackendDataSource(
        apiClient: client,
        tokenStorage: storage,
        deviceManager: _Device(),
      );
      final pending = datasource.changeUnverifiedEmail(
        email: 'learner@gmail.com',
        currentPassword: 'Current-password-42!',
      );
      await pumpEventQueue();
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('active_user_id', 'new-user');
      response.complete(
        http.Response(
          jsonEncode({
            'data': {
              'id': 'user-1',
              'email': 'learner@gmail.com',
              'username': 'learner',
              'is_verified': false,
            },
            'meta': {
              'request_id': 'late-correction',
              'timestamp': '2026-01-01T00:00:00Z',
            },
          }),
          200,
        ),
      );
      final oldProfile = await pending;
      expect(
        oldProfile.canCorrectEmail,
        isFalse,
        reason: 'missing server permission must default to disabled',
      );
      expect(storage.cached, isNull);
      expect(prefs.getString('active_user_id'), 'new-user');
    },
  );
}
