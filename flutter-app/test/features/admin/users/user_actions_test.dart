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

void main() {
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
    await _tap(tester, find.text('adminDesk.grading'));
    expect(
      api.where('GET', '/admin/users/target/productive-grading'),
      hasLength(1),
    );
    expect(find.text('87'), findsOneWidget);
  });

  testWidgets('administrators can rename learners', (tester) async {
    var changed = 0;
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(tester, api, onChanged: () => changed++);
    await _tap(tester, find.text('adminDesk.rename'));
    await tester.enterText(find.byType(TextFormField), '  Ana  ');
    await _tap(tester, find.byType(FilledButton));
    expect(api.where('PUT', '/admin/users/target').single.body, {
      'display_name': 'Ana',
    });
    expect(changed, 1);
  });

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

  testWidgets('a super admin gets no more than rename and grading', (
    tester,
  ) async {
    final api = FakeAdminApi((m, p, q) async => (200, {}));
    await _pump(tester, api, superAdmin: true);
    expect(find.byType(ListTile), findsNWidgets(2));
    expect(find.text('adminDesk.rename'), findsOneWidget);
    expect(find.text('adminDesk.grading'), findsOneWidget);
  });
}
