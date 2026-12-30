import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/features/notifications/data/datasources/notification_remote_datasource.dart';
import 'package:lexilingo_app/features/notifications/data/repositories/notification_repository_impl.dart';
import 'package:lexilingo_app/features/notifications/domain/entities/notification_entity.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'notification_repository_test.dart' show MockNotificationLocalDataSource;

String _id(int n) => '3f2b6c1e-8a4d-4f7e-9b2a-${n.toString().padLeft(12, '0')}';

NotificationEntity _item(String id, {int minutesAgo = 0}) => NotificationEntity(
  id: id,
  type: NotificationType.system,
  title: id,
  body: '',
  timestamp: DateTime(2026).subtract(Duration(minutes: minutesAgo)),
);

class _Server implements NotificationRemoteDataSource {
  List<NotificationEntity> rows = [];
  bool deletesFail = false;

  @override
  Future<List<NotificationEntity>> getNotifications() async =>
      rows.take(NotificationRemoteDataSource.pageSize).toList();

  @override
  Future<void> deleteNotification(String id) async {
    if (deletesFail) throw ServerException('failed with status 503');
    if (!rows.any((n) => n.id == id)) {
      throw ServerException('failed with status 404');
    }
    rows = [...rows]..removeWhere((n) => n.id == id);
  }

  @override
  Future<void> deleteAllNotifications() async {
    if (deletesFail) throw ServerException('failed with status 503');
    rows = [];
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  late _Server server;
  late NotificationRepositoryImpl repository;

  Future<List<String>> inbox() async => [
    for (final n in await repository.getNotifications()) n.id,
  ];

  setUp(() {
    SharedPreferences.setMockInitialValues({'active_user_id': 'u1'});
    server = _Server();
    repository = NotificationRepositoryImpl(
      MockNotificationLocalDataSource(),
      remoteDataSource: server,
    );
  });

  test('a notification deleted on another device leaves this one', () async {
    server.rows = [_item(_id(1)), _item(_id(2), minutesAgo: 1)];
    await repository.addNotification(_item('local-reminder', minutesAgo: 2));
    expect(await inbox(), [_id(1), _id(2), 'local-reminder']);

    server.rows = [_item(_id(2), minutesAgo: 1)];
    expect(await inbox(), [_id(2), 'local-reminder']);
  });

  test('older ones beyond a full page stay', () async {
    server.rows = [for (var i = 0; i < 50; i++) _item(_id(i), minutesAgo: i)];
    await inbox();
    server.rows = [_item(_id(99), minutesAgo: -1), ...server.rows];
    final ids = await inbox();
    expect(ids, hasLength(51));
    expect(ids.last, _id(49));
  });

  test(
    'a delete the server did not take stays deleted and is sent again',
    () async {
      server
        ..rows = [_item(_id(1)), _item(_id(2), minutesAgo: 1)]
        ..deletesFail = true;
      await inbox();
      await repository.deleteNotification(_id(1));
      expect(await inbox(), [_id(2)]);

      await repository.deleteAllNotifications();
      expect(await inbox(), isEmpty);

      server.deletesFail = false;
      expect(await inbox(), isEmpty);
      expect(server.rows, isEmpty);
    },
  );

  test('an undone delete comes back to this device', () async {
    server.rows = [_item(_id(1))];
    final deleted = (await repository.getNotifications()).single;
    await repository.deleteNotification(deleted.id);
    expect(await inbox(), isEmpty);
    await repository.addNotification(deleted);
    final restored = await repository.getNotifications();
    expect(restored.single.title, deleted.title);
  });
}
