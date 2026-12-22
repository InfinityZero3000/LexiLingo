import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';
import 'package:lexilingo_app/features/admin/features/users/data/users_repository.dart';
import 'package:lexilingo_app/features/admin/features/users/presentation/user_actions.dart';
import 'package:provider/provider.dart';

import '../auth/test_admin_actor.dart';
import 'admin_screen_host.dart';
import 'admin_test_api.dart';

const _email = 'target@example.org';

Future<void> _pump(
  WidgetTester tester,
  FakeAdminApi api, {
  bool superAdmin = false,
  bool canEdit = true,
  List<String> grants = const [],
  String id = 'target',
  int level = 0,
  VoidCallback? onChanged,
}) async {
  final actor = await testAdminActor(level: superAdmin ? 2 : 1);
  await pumpAdminScreen(
    tester,
    ChangeNotifierProvider.value(
      value: actor,
      child: Scaffold(
        body: SingleChildScrollView(
          child: UserActions(
            user: AdminUserDetail.fromJson({
              'id': id,
              'email': _email,
              'role_level': level,
              'display_name': 'Ada',
            }),
            repository: UsersRepository(api: api.client),
            onChanged: onChanged ?? () {},
          ),
        ),
      ),
    ),
    all: superAdmin,
    slugs: ['users:read', if (canEdit) 'users:update', ...grants],
    size: const Size(320, 640),
    themeMode: ThemeMode.dark,
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

const _giftGrants = ['gifts:grant', 'gifts:read', 'courses:read', 'shop:read'];

FakeAdminApi _gifts({int limit = 2}) =>
    FakeAdminApi((method, path, query) async {
      if (path == '/admin/courses') {
        return (
          200,
          {
            'data': {
              'courses': [
                {'id': 'c', 'title': 'Basic grammar'},
              ],
            },
          },
        );
      }
      if (path == '/admin/shop') {
        return (
          200,
          {
            'data': {
              'items': [
                {'id': 'a', 'name': 'Cat', 'item_type': 'avatar'},
                {'id': 's', 'name': 'Freeze', 'item_type': 'streak_freeze'},
              ],
            },
          },
        );
      }
      if (path == '/admin/gem-limits') {
        return (
          200,
          {
            'data': {
              'usage': {'item_gift_max_qty': limit},
            },
          },
        );
      }
      return (200, {'success': true});
    });

void main() {
  for (final scenario in const [
    ('no grant', ['courses:read', 'shop:read'], false, false),
    ('no catalog', ['gifts:grant'], false, false),
    ('course catalog', ['gifts:grant', 'courses:read'], true, false),
    ('shop catalog', ['gifts:grant', 'shop:read'], false, true),
  ]) {
    testWidgets(
      'gift visibility requires both grant and catalog access (${scenario.$1})',
      (tester) async {
        final api = _gifts();
        await _pump(tester, api, grants: scenario.$2);
        expect(
          find.text('adminDesk.course'),
          scenario.$3 ? findsOneWidget : findsNothing,
        );
        for (final kind in ['avatar', 'shop_item']) {
          expect(
            find.text('adminDesk.$kind'),
            scenario.$4 ? findsOneWidget : findsNothing,
          );
        }
        expect(api.sent, isEmpty);
      },
    );
  }

  testWidgets('ordinary administrators cannot send gifts to themselves', (
    tester,
  ) async {
    await _pump(tester, _gifts(), id: 'actor', level: 1, grants: _giftGrants);
    for (final kind in ['course', 'shop_item', 'avatar']) {
      expect(find.text('adminDesk.$kind'), findsNothing);
    }
  });

  for (final choice in const [
    ('course', 'Basic grammar', 'c'),
    ('shop_item', 'Freeze', 's'),
    ('avatar', 'Cat', 'a'),
  ]) {
    final kind = choice.$1;
    testWidgets('$kind gifts use the selected ID and require confirmation', (
      tester,
    ) async {
      final api = _gifts();
      var changes = 0;
      await _pump(
        tester,
        api,
        canEdit: false,
        grants: _giftGrants,
        onChanged: () => changes++,
      );
      await _tap(tester, find.text('adminDesk.$kind'));
      await _tap(tester, find.byType(DropdownButtonFormField<String>));
      await _tap(tester, find.text(choice.$2).last);
      final inputs = find.byType(TextFormField);
      final hasAmount = kind == 'shop_item';
      expect(inputs, findsNWidgets(hasAmount ? 3 : 2));
      expect(
        api.where('GET', '/admin/gem-limits'),
        hasLength(hasAmount ? 1 : 0),
      );
      await tester.enterText(inputs.at(hasAmount ? 1 : 0), '  Contest prize  ');
      await tester.enterText(inputs.last, 'incorrect');
      if (hasAmount) {
        await tester.enterText(inputs.first, '3');
      }
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.mismatch'), findsOneWidget);
      if (hasAmount) {
        expect(find.text('adminDesk.invalidNumber'), findsOneWidget);
        await tester.enterText(inputs.first, '2');
      }
      expect(api.sent.where((r) => r.method == 'POST'), isEmpty);
      await tester.enterText(inputs.last, _email);
      await _tap(tester, find.byType(FilledButton));
      expect(api.where('POST', '/admin/users/target/gift').single.body, {
        'reason': 'Contest prize',
        'gift_type': kind,
        if (kind == 'course')
          'course_id': choice.$3
        else
          'shop_item_id': choice.$3,
        if (hasAmount) 'amount': 2,
      });
      expect(changes, 1);
    });
  }

  testWidgets('zero shop quantity limit blocks the form', (tester) async {
    final api = _gifts(limit: 0);
    await _pump(tester, api, grants: _giftGrants);
    await _tap(tester, find.text('adminDesk.shop_item'));
    expect(find.text('adminDesk.denied'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
    expect(api.sent.where((r) => r.method == 'POST'), isEmpty);
  });

  testWidgets(
    'losing course read access while the gift is open prevents submission',
    (tester) async {
      final api = _gifts();
      await _pump(tester, api, grants: _giftGrants);
      await _tap(tester, find.text('adminDesk.course'));
      await _tap(tester, find.byType(DropdownButtonFormField<String>));
      await _tap(tester, find.text('Basic grammar').last);
      await tester.enterText(find.byType(TextFormField).first, 'Contest prize');
      await tester.enterText(find.byType(TextFormField).last, _email);
      tester.element(find.byType(UserActions)).read<AdminPermissions>().apply({
        'permissions': ['users:read', 'gifts:grant'],
      });
      await tester.pumpAndSettle();
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.denied'), findsOneWidget);
      expect(api.sent.where((r) => r.method == 'POST'), isEmpty);
    },
  );

  testWidgets('readers fetch grading lazily and cannot modify a learner', (
    tester,
  ) async {
    final api = FakeAdminApi(
      (m, p, q) async => (
        200,
        {
          'data': {'score': 87},
        },
      ),
    );
    await _pump(tester, api, canEdit: false);
    expect(api.sent, isEmpty);
    expect(find.text('adminDesk.rename'), findsNothing);
    expect(find.text('adminDesk.adjust'), findsNothing);
    await _tap(tester, find.text('adminDesk.grading'));
    expect(
      api.where('GET', '/admin/users/target/productive-grading'),
      hasLength(1),
    );
    expect(find.text('87'), findsOneWidget);
  });

  testWidgets(
    'ordinary administrators can rename learners but not adjust their wallets',
    (tester) async {
      var changed = 0;
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(tester, api, onChanged: () => changed++);
      expect(find.text('adminDesk.adjust'), findsNothing);
      expect(find.text('adminDesk.role'), findsNothing);
      expect(find.text('adminDesk.deleteUser'), findsNothing);
      await _tap(tester, find.text('adminDesk.rename'));
      await tester.enterText(find.byType(TextFormField), '  Ana  ');
      await _tap(tester, find.byType(FilledButton));
      expect(api.where('PUT', '/admin/users/target').single.body, {
        'display_name': 'Ana',
      });
      expect(changed, 1);
    },
  );

  testWidgets(
    'an open rename form rechecks access after permission revocation',
    (tester) async {
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(tester, api);
      await _tap(tester, find.text('adminDesk.rename'));
      tester.element(find.byType(UserActions)).read<AdminPermissions>().clear();
      await tester.pumpAndSettle();
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.denied'), findsOneWidget);
      expect(api.sent, isEmpty);
    },
  );

  testWidgets('a regular admin cannot rename another admin', (tester) async {
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(tester, api, level: 1);
    expect(find.text('adminDesk.rename'), findsNothing);
  });

  testWidgets(
    'super admins cannot change their own role, wallet or premium or delete themselves',
    (tester) async {
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(tester, api, id: 'actor', level: 2, superAdmin: true);
      expect(find.text('adminDesk.rename'), findsOneWidget);
      for (final key in ['role', 'adjust', 'premium', 'deleteUser']) {
        expect(find.text('adminDesk.$key'), findsNothing);
      }
    },
  );

  testWidgets('permanent deletion is not offered for a second super admin', (
    tester,
  ) async {
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(tester, api, superAdmin: true, level: 2);
    expect(find.text('adminDesk.deleteUser'), findsNothing);
  });

  testWidgets(
    'wallet adjustment needs non-zero amount, reason and matching identity',
    (tester) async {
      var changes = 0;
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(tester, api, superAdmin: true, onChanged: () => changes++);
      await _tap(tester, find.text('adminDesk.adjust'));
      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), '0');
      await tester.enterText(fields.at(1), 'fix');
      await tester.enterText(fields.last, 'another@example.org');
      await _tap(tester, find.byType(FilledButton));
      expect(api.sent, isEmpty);
      expect(find.text('adminDesk.invalidNumber'), findsOneWidget);
      expect(find.text('adminDesk.mismatch'), findsOneWidget);
      await tester.enterText(fields.at(0), '-10');
      await tester.enterText(fields.at(1), 'double credit');
      await tester.enterText(fields.last, _email);
      await _tap(tester, find.byType(FilledButton));
      expect(
        api.where('POST', '/admin/users/target/wallet/adjust').single.body,
        {'delta': -10, 'reason': 'double credit'},
      );
      expect(changes, 1);
    },
  );

  testWidgets(
    'active store subscription cannot be revoked through the admin action',
    (tester) async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': {'is_active': true, 'source': 'store'},
          },
        ),
      );
      await _pump(tester, api, superAdmin: true);
      await _tap(tester, find.text('adminDesk.premium'));
      expect(find.text('adminDesk.store'), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
      expect(api.sent.single.path, '/admin/users/target/entitlements');
      expect(api.sent.single.method, 'GET');
    },
  );

  for (final accept in [true, false]) {
    testWidgets(
      'password removal on role change requires explicit confirmation (accept=$accept)',
      (tester) async {
        var attempts = 0;
        var changes = 0;
        final api = FakeAdminApi((m, p, q) async {
          if (p == '/admin/rbac/roles') {
            return (
              200,
              {
                'data': [
                  {'slug': 'user', 'is_active': true},
                  {'slug': 'admin', 'is_active': true},
                ],
              },
            );
          }
          if (attempts++ == 0) {
            return (
              409,
              {
                'error': {
                  'details': {'reason': 'password_will_be_removed'},
                },
              },
            );
          }
          return (200, {'success': true});
        });
        await _pump(tester, api, superAdmin: true, onChanged: () => changes++);
        await _tap(tester, find.text('adminDesk.role'));
        await _tap(tester, find.byType(DropdownButtonFormField<String>));
        await _tap(tester, find.text('admin').last);
        await tester.enterText(find.byType(TextFormField), _email);
        // The submit spinner remains active until the confirmation closes.
        await tester.tap(find.byType(FilledButton));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 350));
        final writes = api.where('PUT', '/admin/users/target/role');
        expect(writes.single.body, {'slug': 'admin'});
        expect(changes, 0);
        await _tap(
          tester,
          find.descendant(
            of: find.byType(AlertDialog),
            matching: accept
                ? find.byType(FilledButton)
                : find.byType(TextButton),
          ),
        );
        if (accept) {
          expect(writes, hasLength(2));
          expect(writes.last.body, {'slug': 'admin', 'remove_password': true});
          expect(changes, 1);
        } else {
          expect(writes, hasLength(1));
          expect(changes, 0);
          expect(find.text('adminDesk.unchanged'), findsOneWidget);
        }
      },
    );
  }
}
