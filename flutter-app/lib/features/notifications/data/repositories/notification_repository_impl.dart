import 'dart:async';
import 'package:flutter/foundation.dart';
import '../../domain/entities/notification_entity.dart';
import '../../domain/repositories/notification_repository.dart';
import '../datasources/notification_local_datasource.dart';
import '../datasources/notification_pending_deletes.dart';
import '../datasources/notification_remote_datasource.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';

/// Notification Repository Implementation
/// Manages notifications from local storage and FCM
class NotificationRepositoryImpl implements NotificationRepository {
  final NotificationLocalDataSource _localDataSource;
  final NotificationRemoteDataSource? _remoteDataSource;
  final NotificationPendingDeletes _pendingDeletes;

  // Stream controllers for real-time updates
  final _notificationsController =
      StreamController<List<NotificationEntity>>.broadcast();
  final _unreadCountController = StreamController<int>.broadcast();

  NotificationRepositoryImpl(
    this._localDataSource, {
    NotificationRemoteDataSource? remoteDataSource,
    NotificationPendingDeletes pendingDeletes =
        const NotificationPendingDeletes(),
  }) : _remoteDataSource = remoteDataSource,
       _pendingDeletes = pendingDeletes {
    // Initialize streams with current data
    _refreshStreams();
  }

  Future<void> _refreshStreams() async {
    try {
      final notifications = await _localDataSource.getNotifications();
      _notificationsController.add(notifications);

      final unreadCount = await _localDataSource.getUnreadCount();
      _unreadCountController.add(unreadCount);
    } catch (e) {
      debugPrint('Error refreshing notification streams: $e');
    }
  }

  @override
  Future<List<NotificationEntity>> getNotifications() async {
    final local = await _localDataSource.getNotifications();
    if (_remoteDataSource == null) return local;

    try {
      await _sendPendingDeletes(_remoteDataSource);
      final deleted = await _pendingDeletes.read();
      final remote = await _remoteDataSource.getNotifications();
      deleted.addAll(await _pendingDeletes.read());
      // A full page says nothing about what is older than its last item.
      final oldest = remote.length < NotificationRemoteDataSource.pageSize
          ? null
          : remote.last.timestamp;
      final merged = <String, NotificationEntity>{
        for (final item in await _localDataSource.getNotifications())
          if (!_isServerId(item.id) ||
              (oldest != null && item.timestamp.isBefore(oldest)))
            item.id: item,
        for (final item in remote)
          if (!deleted.contains(item.id)) item.id: item,
      }.values.toList()..sort((a, b) => b.timestamp.compareTo(a.timestamp));
      await _localDataSource.saveNotifications(merged);
      return merged;
    } catch (e) {
      debugPrint('Remote notification sync failed: $e');
      return local;
    }
  }

  /// Deletes the server has not confirmed, before asking what it still has.
  Future<void> _sendPendingDeletes(NotificationRemoteDataSource remote) async {
    final scope = await UserScopeService.getScopeOrDefault();
    for (final id in await _pendingDeletes.read()) {
      if (await UserScopeService.getScopeOrDefault() != scope) return;
      if (!await _deleteRemote(remote, id)) return;
    }
  }

  /// True once the server no longer has the notification.
  Future<bool> _deleteRemote(
    NotificationRemoteDataSource remote,
    String id,
  ) async {
    try {
      await remote.deleteNotification(id);
    } catch (e) {
      if (httpStatusOf(e) != 404) {
        debugPrint('Notification delete kept for a later sync: $e');
        return false;
      }
    }
    await _pendingDeletes.remove([id]);
    return true;
  }

  @override
  Future<int> getUnreadCount() async {
    return _localDataSource.getUnreadCount();
  }

  @override
  Future<NotificationEntity?> getNotificationById(String id) async {
    return _localDataSource.getNotificationById(id);
  }

  @override
  Future<void> addNotification(NotificationEntity notification) async {
    // Added here, by a push or an undone delete, it is this device's own copy:
    // under a server id it would leave with the server's row.
    await _localDataSource.addNotification(
      _remoteDataSource != null && _isServerId(notification.id)
          ? notification.copyWith(id: 'local_${notification.id}')
          : notification,
    );
    await _refreshStreams();
  }

  @override
  Future<void> markAsRead(String notificationId) async {
    await _localDataSource.markAsRead(notificationId);
    try {
      if (_isServerId(notificationId)) {
        await _remoteDataSource?.markAsRead(notificationId);
      }
    } catch (e) {
      debugPrint('Remote mark notification read failed: $e');
    }
    await _refreshStreams();
  }

  @override
  Future<void> markAllAsRead() async {
    await _localDataSource.markAllAsRead();
    try {
      await _remoteDataSource?.markAllAsRead();
    } catch (e) {
      debugPrint('Remote mark all notifications read failed: $e');
    }
    await _refreshStreams();
  }

  @override
  Future<void> deleteNotification(String notificationId) async {
    final remote = _isServerId(notificationId) ? _remoteDataSource : null;
    if (remote != null) await _pendingDeletes.add([notificationId]);
    await _localDataSource.deleteNotification(notificationId);
    if (remote != null) await _deleteRemote(remote, notificationId);
    await _refreshStreams();
  }

  @override
  Future<void> deleteAllNotifications() async {
    final remote = _remoteDataSource;
    if (remote != null) {
      final local = await _localDataSource.getNotifications();
      await _pendingDeletes.add(local.map((n) => n.id).where(_isServerId));
    }
    await _localDataSource.deleteAllNotifications();
    if (remote != null) {
      try {
        await remote.deleteAllNotifications();
        await _pendingDeletes.remove(await _pendingDeletes.read());
      } catch (e) {
        debugPrint('Remote delete all notifications failed: $e');
      }
    }
    await _refreshStreams();
  }

  @override
  Future<List<NotificationGroup>> getGroupedNotifications() async {
    final notifications = await getNotifications();

    final today = <NotificationEntity>[];
    final yesterday = <NotificationEntity>[];
    final earlier = <NotificationEntity>[];

    for (final notification in notifications) {
      if (notification.isToday) {
        today.add(notification);
      } else if (notification.isYesterday) {
        yesterday.add(notification);
      } else {
        earlier.add(notification);
      }
    }

    final groups = <NotificationGroup>[];

    if (today.isNotEmpty) {
      groups.add(
        NotificationGroup(title: 'datetime.today'.tr(), notifications: today),
      );
    }

    if (yesterday.isNotEmpty) {
      groups.add(
        NotificationGroup(
          title: 'datetime.yesterday'.tr(),
          notifications: yesterday,
        ),
      );
    }

    if (earlier.isNotEmpty) {
      groups.add(
        NotificationGroup(
          title: 'datetime.earlier'.tr(),
          notifications: earlier,
        ),
      );
    }

    return groups;
  }

  @override
  Stream<List<NotificationEntity>> get notificationsStream =>
      _notificationsController.stream;

  @override
  Stream<int> get unreadCountStream => _unreadCountController.stream;

  /// Dispose stream controllers
  void dispose() {
    _notificationsController.close();
    _unreadCountController.close();
  }

  /// Server notifications have UUID ids; local ones (such as the review
  /// reminder) exist only on this device and the server would answer 422.
  static final _serverId = RegExp(
    r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
    caseSensitive: false,
  );

  static bool _isServerId(String id) => _serverId.hasMatch(id);
}
