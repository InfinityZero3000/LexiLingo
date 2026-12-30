import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('purchases_flutter');
  late List<String> calls;
  late String sdkUser;
  late bool offline;
  late PurchasesService service;

  final info = {
    'entitlements': {
      'all': <String, dynamic>{},
      'active': <String, dynamic>{},
      'verification': 'NOT_REQUESTED',
    },
    'allPurchaseDates': <String, dynamic>{},
    'activeSubscriptions': <String>[],
    'allPurchasedProductIdentifiers': <String>[],
    'nonSubscriptionTransactions': <dynamic>[],
    'firstSeen': '2026-01-01T00:00:00Z',
    'originalAppUserId': 'x',
    'allExpirationDates': <String, dynamic>{},
    'requestDate': '2026-01-01T00:00:00Z',
  };

  setUp(() {
    calls = [];
    sdkUser = r'$RCAnonymousID:1';
    offline = false;
    service = PurchasesService.forTest();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async {
          switch (call.method) {
            case 'getAppUserID':
              return sdkUser;
            case 'logIn':
              if (offline) throw PlatformException(code: '10');
              sdkUser = (call.arguments as Map)['appUserID'] as String;
              calls.add('logIn:$sdkUser');
              return {'customerInfo': info, 'created': false};
            case 'logOut':
              sdkUser = r'$RCAnonymousID:2';
              calls.add('logOut');
              return info;
            case 'restorePurchases':
              calls.add('restore:$sdkUser');
              return info;
          }
          return null;
        });
  });

  tearDown(
    () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null),
  );

  Future<void> init() => service.init(iosApiKey: 'k', androidApiKey: 'k');

  test(
    'a learner known before the SDK is ready is linked when it is',
    () async {
      await service.identifyUser('a');
      expect(calls, isEmpty);
      await init();
      expect(calls, ['logIn:a']);
      expect(service.availability.value, isTrue);
    },
  );

  test('a restart keeps the link without the network', () async {
    sdkUser = 'a';
    offline = true;
    await service.identifyUser('a');
    await init();
    await service.restore();
    expect(calls, ['restore:a']);
  });

  test('nothing is restored for nobody', () async {
    await init();
    expect(await service.restore(), isFalse);
    await service.identifyUser('a');
    await service.logout();
    expect(await service.restore(), isFalse);
    expect(calls, ['logIn:a', 'logOut']);
  });

  test('a failed link is tried again when it is needed', () async {
    offline = true;
    await service.identifyUser('a');
    await init();
    expect(await service.restore(), isFalse);
    offline = false;
    await service.restore();
    expect(calls, ['logIn:a', 'restore:a']);
  });

  test('a fast account switch ends on the last learner', () async {
    await init();
    await Future.wait([
      service.identifyUser('a'),
      service.logout(),
      service.identifyUser('b'),
    ]);
    expect(sdkUser, 'b');
    await service.restore();
    expect(calls.last, 'restore:b');
  });
}
