import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/learner_timezone_sync.dart';

void main() {
  late List<String> sent;
  late String? device;
  late DateTime now;

  LearnerTimezoneSync build({bool failSend = false}) => LearnerTimezoneSync(
    deviceZone: () async => device,
    send: (zone) async {
      if (failSend) throw Exception('offline');
      sent.add(zone);
    },
    clock: () => now,
  );

  setUp(() {
    sent = [];
    device = 'Asia/Ho_Chi_Minh';
    now = DateTime.utc(2027, 2, 1);
  });

  test('sends the device zone when the server has another one', () async {
    final sync = build();
    expect(await sync.sync(userId: 'a', serverZone: null), isTrue);
    expect(sent, ['Asia/Ho_Chi_Minh']);
  });

  test(
    'sends nothing when the zones agree or the device zone is unknown',
    () async {
      final sync = build();
      expect(
        await sync.sync(userId: 'a', serverZone: 'Asia/Ho_Chi_Minh'),
        isFalse,
      );
      device = null;
      expect(await sync.sync(userId: 'a', serverZone: 'UTC'), isFalse);
      expect(sent, isEmpty);
    },
  );

  test('waits out the server cooldown before asking again', () async {
    final sync = build();
    final available = now.add(const Duration(hours: 10));
    expect(
      await sync.sync(
        userId: 'a',
        serverZone: 'UTC',
        changeAvailableAt: available,
      ),
      isFalse,
    );
    now = available.add(const Duration(minutes: 1));
    expect(
      await sync.sync(
        userId: 'a',
        serverZone: 'UTC',
        changeAvailableAt: available,
      ),
      isTrue,
    );
  });

  test('asks once per account and zone, and again after a reset', () async {
    final sync = build();
    await sync.sync(userId: 'a', serverZone: 'UTC');
    expect(await sync.sync(userId: 'a', serverZone: 'UTC'), isFalse);
    expect(await sync.sync(userId: 'b', serverZone: 'UTC'), isTrue);
    sync.reset();
    expect(await sync.sync(userId: 'a', serverZone: 'UTC'), isTrue);
    expect(sent.length, 3);
  });

  test('a failed send is not reported as sent', () async {
    expect(
      await build(failSend: true).sync(userId: 'a', serverZone: 'UTC'),
      isFalse,
    );
  });
}
