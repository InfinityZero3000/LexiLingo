import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/system/data/system_models.dart';
import 'package:lexilingo_app/features/admin/features/system/data/system_repository.dart';
import 'package:lexilingo_app/features/admin/features/system/presentation/widgets/system_actions.dart';
import 'package:provider/provider.dart';

import '../auth/test_admin_actor.dart';
import '../users/admin_screen_host.dart';
import '../users/admin_test_api.dart';

const _role = RoleSummary(slug: 'support', name: 'Support', level: 1);
const _reports = '/admin/ops/error-report/settings';
const _limits = '/admin/gem-limits';
const _roles = '/admin/rbac/roles';

Future<void> _pump(
  WidgetTester tester,
  FakeAdminApi api,
  String mode, {
  int level = 2,
  RoleSummary? role,
  VoidCallback? onSaved,
}) async {
  final actor = await testAdminActor(level: level);
  await pumpAdminScreen(
    tester,
    ChangeNotifierProvider.value(
      value: actor,
      child: Scaffold(
        body: SystemAction(
          mode: mode,
          role: role,
          repository: SystemRepository(api: api.client),
          onSaved: onSaved,
        ),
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
      'system actions require a super admin even with all grants (level $level)',
      (tester) async {
        final api = FakeAdminApi((m, p, q) async => (200, {}));
        await _pump(tester, api, 'permissions', level: level, role: _role);
        expect(find.text('adminDesk.permissions'), findsNothing);
        expect(api.sent, isEmpty);
      },
    );
  }

  testWidgets(
    'permission replacement preserves unlisted grants while filtering and editing',
    (tester) async {
      final api = FakeAdminApi((m, p, q) async {
        if (p == '/admin/rbac/permissions') {
          return (
            200,
            {
              'data': [
                {'slug': 'users:read'},
                {'slug': 'shop:read'},
              ],
            },
          );
        }
        return (
          200,
          {
            'data': {
              'permissions': [
                {'slug': 'users:read'},
                {'slug': 'legacy:manage'},
              ],
            },
          },
        );
      });
      var saved = 0;
      await _pump(
        tester,
        api,
        'permissions',
        role: _role,
        onSaved: () => saved++,
      );
      await _tap(tester, find.text('adminDesk.permissions'));
      expect(api.where('GET', '$_roles/support'), hasLength(1));
      expect(find.text('legacy:manage'), findsNothing);
      await tester.enterText(find.byType(TextFormField), 'support');
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.unchanged'), findsOneWidget);
      expect(api.sent.where((r) => r.method == 'PUT'), isEmpty);
      final search = find.widgetWithIcon(TextField, Icons.search);
      await tester.enterText(search, '  SHOP  ');
      await tester.pumpAndSettle();
      expect(find.text('users:read'), findsNothing);
      await _tap(tester, find.text('shop:read'));
      await _tap(tester, find.byType(FilledButton));
      expect(api.where('PUT', '$_roles/support/permissions').single.body, {
        'permission_slugs': ['legacy:manage', 'shop:read', 'users:read'],
      });
      expect(saved, 1);
    },
  );

  testWidgets(
    'a partial permission response never opens a destructive replacement form',
    (tester) async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': p == '/admin/rbac/permissions'
                ? [
                    {'slug': 'users:read'},
                  ]
                : {
                    'permissions': [
                      {'slug': 'users:read'},
                      {'name': 'unknown'},
                    ],
                  },
          },
        ),
      );
      await _pump(tester, api, 'permissions', role: _role);
      await _tap(tester, find.text('adminDesk.permissions'));
      expect(find.byType(CheckboxListTile), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
      expect(api.sent.map((r) => r.method), ['GET', 'GET']);
    },
  );

  testWidgets('built-in roles cannot be removed', (tester) async {
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(
      tester,
      api,
      'deleteRole',
      role: const RoleSummary(
        slug: 'admin',
        name: 'Admin',
        level: 1,
        isSystem: true,
      ),
    );
    await _tap(tester, find.text('adminDesk.deleteRole'));
    expect(find.text('adminDesk.denied'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
    expect(api.sent, isEmpty);
  });

  testWidgets(
    'gem limit update sends only the changed numeric field, including zero',
    (tester) async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': {
              'config': {
                'gift_max_admin': 10,
                'gift_max_super_admin': 50,
                'item_max_qty': 2,
                'budget_admin': 100,
                'budget_super_admin': 1000,
                'server_only': 42,
              },
            },
          },
        ),
      );
      await _pump(tester, api, 'limits');
      await _tap(tester, find.text('adminDesk.limits'));
      expect(api.where('GET', _limits), hasLength(1));
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.unchanged'), findsOneWidget);
      expect(api.sent, hasLength(1));
      await tester.enterText(find.byType(TextFormField).at(3), '0');
      await _tap(tester, find.byType(FilledButton));
      expect(api.where('PUT', _limits).single.body, {'budget_admin': 0});
    },
  );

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
        await _pump(tester, api, 'reports');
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
