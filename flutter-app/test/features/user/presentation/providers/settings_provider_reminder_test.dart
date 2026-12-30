import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/theme_preference_store.dart';
import 'package:lexilingo_app/features/user/domain/entities/settings.dart';
import 'package:lexilingo_app/features/user/domain/repositories/settings_repository.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _RecordingNotifications extends NotificationService {
  int permissionRequests = 0;
  int scheduled = 0;
  int cancelled = 0;
  int channelsEnsured = 0;

  @override
  Future<void> ensureInitialized() async {}

  @override
  Future<bool> requestPermissions() async {
    permissionRequests += 1;
    return true;
  }

  @override
  Future<void> scheduleDailyReminder(TimeOfDay time) async {
    scheduled += 1;
  }

  @override
  Future<void> ensureChannels() async {
    channelsEnsured += 1;
  }

  @override
  Future<void> cancelDailyReminder() async {
    cancelled += 1;
  }
}

class _Repo implements SettingsRepository {
  _Repo(this.settings);

  Settings settings;
  Completer<Either<Failure, Settings>>? pending;
  Either<Failure, void> updateResult = const Right(null);
  final List<Settings> updates = [];

  @override
  Future<Either<Failure, Settings>> getSettings(String userId) async =>
      await pending?.future ?? Right(settings);

  @override
  Future<Either<Failure, void>> updateSettings(Settings next) async {
    updates.add(next);
    return updateResult;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<(SettingsProvider, _Repo, _RecordingNotifications)> _build({
  bool serverPush = false,
  Settings settings = const Settings(id: 1, userId: 'u1'),
}) async {
  SharedPreferences.setMockInitialValues({});
  final repo = _Repo(settings);
  final notifications = _RecordingNotifications();
  final provider = SettingsProvider(
    repository: repo,
    notificationService: notifications,
    themePreferenceStore: ThemePreferenceStore(
      await SharedPreferences.getInstance(),
    ),
    apiClient: ApiClient(enableLogging: false),
    hasServerPush: () => serverPush,
  );
  return (provider, repo, notifications);
}

Future<void> _settle() => Future<void>.delayed(Duration.zero);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('opening the app never asks for notification permission', () async {
    final (provider, _, notifications) = await _build();

    await provider.loadSettings('u1');
    await _settle();

    expect(notifications.permissionRequests, 0);
  });

  test(
    'switching reminders on asks for permission and schedules locally',
    () async {
      final (provider, _, notifications) = await _build(
        settings: const Settings(
          id: 1,
          userId: 'u1',
          notificationEnabled: false,
        ),
      );
      await provider.loadSettings('u1');
      await _settle();

      await provider.updateNotificationSettings(enabled: true);
      await _settle();

      expect(notifications.permissionRequests, 1);
      expect(notifications.scheduled, 1);
    },
  );

  test(
    'with server push available the local reminder is cancelled, not duplicated',
    () async {
      final (provider, _, notifications) = await _build(serverPush: true);
      await provider.loadSettings('u1');
      await _settle();

      await provider.updateReminderChannels(pushEnabled: true);
      await _settle();

      expect(notifications.scheduled, 0);
      expect(notifications.cancelled, greaterThan(0));
      // The server's pushes name these channels; without them they would
      // land in FCM's generic one.
      expect(notifications.channelsEnsured, greaterThan(0));
    },
  );

  test('allowing notifications schedules the reminder again', () async {
    final (provider, _, notifications) = await _build();
    await provider.loadSettings('u1');
    await pumpEventQueue();
    final before = notifications.scheduled;
    NotificationService.permissionGrants.value++;
    await pumpEventQueue();
    expect(notifications.scheduled, before + 1);
    expect(notifications.permissionRequests, 0);
    provider.dispose();
    NotificationService.permissionGrants.value++;
    await pumpEventQueue();
    expect(notifications.scheduled, before + 1);
  });

  test('settings that arrive after a sign-out are dropped', () async {
    final (provider, repo, notifications) = await _build();
    final answer = Completer<Either<Failure, Settings>>();
    repo.pending = answer;
    final load = provider.loadSettings('u1');

    provider.reset();
    answer.complete(Right(repo.settings));
    await load;
    await _settle();

    expect(provider.settings, isNull);
    expect(provider.isLoading, isFalse);
    expect(notifications.scheduled, 0);
  });

  test('a save that ends after a sign-out touches nothing', () async {
    final (provider, repo, _) = await _build();
    await provider.loadSettings('u1');
    await _settle();
    repo.updateResult = const Left(ServerFailure('offline'));

    final save = provider.updateReminderChannels(emailEnabled: true);
    provider.reset();
    await save;

    expect(provider.settings, isNull);
    expect(provider.error, isNull);
  });

  test('a rejected reminder save rolls the toggle back', () async {
    final (provider, repo, _) = await _build();
    await provider.loadSettings('u1');
    await _settle();
    repo.updateResult = Left(ServerFailure('boom'));

    await provider.updateReminderChannels(emailEnabled: true);

    expect(provider.settings?.emailReminderEnabled, isFalse);
    expect(provider.error, 'boom');
  });

  group('nurture emails', () {
    test('switching off shows at once and is sent to the server', () async {
      final (provider, repo, _) = await _build();
      await provider.loadSettings('u1');
      await _settle();
      repo.updates.clear();

      final pending = provider.setNurtureEmails(false);
      expect(provider.nurtureEmailsEnabled, isFalse);

      expect(await pending, isTrue);
      expect(repo.updates.single.nurtureEmailsEnabled, isFalse);
    });

    test('a refused save puts the switch back and reports failure', () async {
      final (provider, repo, _) = await _build();
      await provider.loadSettings('u1');
      await _settle();
      repo.updateResult = const Left(ServerFailure('offline'));

      final saved = await provider.setNurtureEmails(false);

      expect(saved, isFalse);
      expect(provider.nurtureEmailsEnabled, isTrue);
      expect(provider.error, 'offline');
    });

    test('setting the value it already has writes nothing', () async {
      final (provider, repo, _) = await _build();
      await provider.loadSettings('u1');
      await _settle();
      repo.updates.clear();

      expect(await provider.setNurtureEmails(true), isTrue);
      expect(repo.updates, isEmpty);
    });

    test('it never asks for notification permission', () async {
      final (provider, _, notifications) = await _build();
      await provider.loadSettings('u1');
      await _settle();

      await provider.setNurtureEmails(false);

      expect(notifications.permissionRequests, 0);
    });
  });
}
