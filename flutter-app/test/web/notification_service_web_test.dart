@TestOn('browser')
library;

import 'package:flutter/material.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';

// The analyzer sees the plugin's non-web stub, which lacks these members.
// ignore_for_file: undefined_method, undefined_getter
void main() {
  testWidgets('reminders do nothing in a browser', (tester) async {
    await tester.runAsync(() async {
      WebFlutterLocalNotificationsPlugin.registerWith(Object());
      final service = NotificationService();
      const time = TimeOfDay(hour: 20, minute: 0);

      await service.ensureInitialized();
      await service.scheduleDailyReminder(time);
      await service.cancelDailyReminder();
      await service.scheduleCheckinReminders(
        time,
        currentStreak: 1,
        longestStreak: 1,
        doneToday: false,
      );
      await service.cancelCheckinReminders();

      expect(WebFlutterLocalNotificationsPlugin.instance, isNull);
    });
  });
}
