import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/device_identity.dart';
import 'package:lexilingo_app/core/services/firebase_messaging_service.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/auth/data/datasources/device_manager.dart';
import 'package:mockito/mockito.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'firebase_messaging_service_test.dart' show MockNotificationSettings;
import 'firebase_messaging_service_test.mocks.dart';

const _firmware = 'AP3A.240905.015';

class _Api extends ApiClient {
  _Api() : super(baseUrl: 'http://test.local', enableLogging: false);

  final registered = <Map<String, dynamic>>[];
  final deleted = <String>[];

  @override
  Future<Map<String, dynamic>> post(
    String path, {
    Object? body,
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    registered.add(body! as Map<String, dynamic>);
    return {};
  }

  @override
  Future<Map<String, dynamic>> delete(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async {
    deleted.add(path);
    return {};
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Map<String, String> secure;
  late _Api api;

  DeviceIdentity install() => DeviceIdentity(
    vendorId: () async => 'vendor-1',
    firmwareId: () async => _firmware,
  );

  FirebaseMessagingService push(DeviceIdentity identity) {
    final messaging = MockFirebaseMessaging();
    when(
      messaging.getNotificationSettings(),
    ).thenAnswer((_) async => MockNotificationSettings());
    when(
      messaging.getToken(vapidKey: anyNamed('vapidKey')),
    ).thenAnswer((_) async => 'tok:1');
    return FirebaseMessagingService.forTesting(
      messaging: messaging,
      identity: identity,
    );
  }

  setUp(() async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    SharedPreferences.setMockInitialValues({});
    secure = {};
    api = _Api();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
          (call) async {
            final args = (call.arguments as Map).cast<String, dynamic>();
            if (call.method == 'read') return secure[args['key']];
            if (call.method == 'write') {
              secure[args['key'] as String] = args['value'] as String;
            }
            return null;
          },
        );
    await UserScopeService.setActiveUserId('u1');
  });
  tearDown(() => debugDefaultTargetPlatformOverride = null);

  test('two phones on one firmware have different ids', () async {
    final first = await install().id();
    secure.clear();
    final second = await install().id();

    expect(first, isNot(second));
    expect({first, second}, isNot(contains(_firmware)));
  });

  test('an install keeps its id across starts', () async {
    expect(await install().id(), await install().id());
  });

  test('an unreadable store still gives one id for the whole run', () async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          const MethodChannel('plugins.it_nomads.com/flutter_secure_storage'),
          (_) async => throw PlatformException(code: 'keystore'),
        );
    final identity = install();
    expect(await identity.id(), await identity.id());
  });

  test('iOS keeps the vendor id', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    expect(await install().id(), 'vendor-1');
  });

  test('sign-in and push register the same id', () async {
    PackageInfo.setMockInitialValues(
      appName: 'a',
      packageName: 'p',
      version: '1',
      buildNumber: '1',
      buildSignature: '',
    );
    final identity = install();
    final signIn = await DeviceManager(identity: identity).getDeviceInfo();
    await push(identity).registerTokenWithBackend(api);

    expect(api.registered.single['device_id'], signIn.deviceId);
    expect(api.registered.single['device_id'], isNot(_firmware));
  });

  test('an install that registered before moves its token once', () async {
    SharedPreferences.setMockInitialValues({'registered_fcm_token': 'tok:1'});
    await UserScopeService.setActiveUserId('u1');
    final identity = install();
    final service = push(identity);

    await service.registerTokenWithBackend(api);
    await service.registerTokenWithBackend(api);
    expect(api.registered, hasLength(1));
    expect(api.registered.single['fcm_token'], 'tok:1');
    expect(api.registered.single['device_id'], await identity.id());

    await service.unregisterFromBackend(api);
    expect(api.deleted, ['/devices/${await identity.id()}']);
  });

  test('signing out before the move gives up the old registration', () async {
    SharedPreferences.setMockInitialValues({'registered_fcm_token': 'tok:1'});
    final identity = install();
    await push(identity).unregisterFromBackend(api);
    expect(api.deleted, [
      '/devices/${await identity.id()}',
      '/devices/$_firmware',
    ]);
  });

  test('another account on this install registers the token again', () async {
    final service = push(install());
    await service.registerTokenWithBackend(api);
    await UserScopeService.setActiveUserId('u2');
    await service.registerTokenWithBackend(api);
    expect(api.registered, hasLength(2));
  });
}
