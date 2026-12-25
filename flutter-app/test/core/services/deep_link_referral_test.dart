import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/deep_link_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

ApiErrorException _refused() => ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {'code': 'BAD_REQUEST', 'message': 'already used'},
    'meta': {'request_id': 'r1', 'timestamp': '2026-12-25T00:00:00Z'},
  }),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final service = DeepLinkService.instance;

  setUp(() => SharedPreferences.setMockInitialValues({}));

  test(
    'a stored code survives a reload, because it lives in storage',
    () async {
      await service.rememberReferralCode('ABCD1234');

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString(DeepLinkService.pendingReferralKey), 'ABCD1234');
      expect(await service.pendingReferralCode(), 'ABCD1234');
    },
  );

  test(
    'a code stored before this page load is claimed and then cleared',
    () async {
      SharedPreferences.setMockInitialValues({
        DeepLinkService.pendingReferralKey: 'WXYZ5678',
      });
      final claimed = <String>[];

      await service.claimPendingReferral((code) async => claimed.add(code));

      expect(claimed, ['WXYZ5678']);
      expect(await service.pendingReferralCode(), isNull);
    },
  );

  test('a refused code is cleared, a network failure keeps it', () async {
    await service.rememberReferralCode('NETFAIL1');
    await service.claimPendingReferral(
      (_) async => throw NetworkException('offline'),
    );
    expect(await service.pendingReferralCode(), 'NETFAIL1');

    await service.claimPendingReferral((_) async => throw _refused());
    expect(await service.pendingReferralCode(), isNull);
  });

  test('nothing is sent when no code is waiting', () async {
    var calls = 0;
    await service.claimPendingReferral((_) async => calls++);
    expect(calls, 0);
  });
}
