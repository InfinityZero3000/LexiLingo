import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/system/data/system_repository.dart';
import 'package:lexilingo_app/features/admin/features/system/presentation/widgets/system_actions.dart';
import 'package:provider/provider.dart';

import '../auth/test_admin_actor.dart';
import '../users/admin_screen_host.dart';
import '../users/admin_test_api.dart';

const _reports = '/admin/ops/error-report/settings';

Future<void> _pump(
  WidgetTester tester,
  FakeAdminApi api, {
  int level = 2,
}) async {
  final actor = await testAdminActor(level: level);
  await pumpAdminScreen(
    tester,
    ChangeNotifierProvider.value(
      value: actor,
      child: Scaffold(
        body: ReportActions(repository: SystemRepository(api: api.client)),
      ),
    ),
    all: true,
    size: const Size(320, 640),
    themeMode: ThemeMode.dark,
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  for (final level in [0, 1]) {
    testWidgets(
      'error-report settings need a super admin even with all grants (level $level)',
      (tester) async {
        final api = FakeAdminApi((m, p, q) async => (200, {}));
        await _pump(tester, api, level: level);
        expect(find.byType(TextButton), findsNothing);
        expect(api.sent, isEmpty);
      },
    );
  }

  testWidgets('a test report is sent once it is confirmed', (tester) async {
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(tester, api);
    await _tap(tester, find.text('adminDesk.sendTest'));
    expect(api.sent, isEmpty);
    await _tap(tester, find.byType(FilledButton));
    expect(api.where('POST', '/admin/ops/error-report/test'), hasLength(1));
  });

  for (final changeRecipients in [false, true]) {
    testWidgets(
      'reports submit only changed settings (recipients changed=$changeRecipients)',
      (tester) async {
        final api = FakeAdminApi(
          (m, p, q) async => (
            200,
            {
              'data': {
                'enabled': true,
                'recipients': ['a@example.org', 'b@example.org'],
                'digest_interval_minutes': 60,
                'spike_threshold': 30,
                'client_spike_threshold': 20,
                'cooldown_minutes': 5,
              },
            },
          ),
        );
        await _pump(tester, api);
        await _tap(tester, find.text('adminDesk.reports'));
        expect(api.where('GET', _reports), hasLength(1));
        await _tap(tester, find.byType(FilledButton));
        expect(find.text('adminDesk.unchanged'), findsOneWidget);
        expect(api.sent, hasLength(1));
        if (changeRecipients) {
          await tester.enterText(
            find.byType(TextFormField).first,
            ' c@example.org, , d@example.org ',
          );
        } else {
          await _tap(tester, find.byType(SwitchListTile));
        }
        await _tap(tester, find.byType(FilledButton));
        expect(
          api.where('PUT', _reports).single.body,
          changeRecipients
              ? {
                  'recipients': ['c@example.org', 'd@example.org'],
                }
              : {'enabled': false},
        );
      },
    );
  }
}
