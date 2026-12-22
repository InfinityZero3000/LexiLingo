import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_delete_action.dart';
import 'package:provider/provider.dart';

import '../auth/test_admin_actor.dart';
import '../users/admin_screen_host.dart';
import '../users/admin_test_api.dart';

const _id = 'item-12345678';
const _grants = ['courses:read', 'courses:delete'];

Future<void> _pump(
  WidgetTester tester,
  FakeAdminApi api, {
  List<String> grants = _grants,
  String id = _id,
  int level = 1,
  AdminContent kind = AdminContent.course,
  VoidCallback? refresh,
}) async {
  final actor = await testAdminActor(level: level);
  await pumpAdminScreen(
    tester,
    ChangeNotifierProvider.value(
      value: actor,
      child: Scaffold(
        body: Center(
          child: AdminDeleteAction(
            kind: kind,
            id: id,
            title: 'Basics',
            refresh: refresh ?? () {},
            api: api.client,
          ),
        ),
      ),
    ),
    slugs: grants,
    size: const Size(320, 640),
    themeMode: ThemeMode.dark,
  );
  await tester.pumpAndSettle();
}

Future<void> _open(WidgetTester tester) async {
  await tester.tap(find.byIcon(Icons.delete_outline_rounded));
  await tester.pumpAndSettle();
}

Future<void> _confirm(WidgetTester tester, String value) async {
  await tester.enterText(find.byType(TextFormField), value);
  await tester.tap(find.byType(FilledButton));
  await tester.pumpAndSettle();
}

void main() {
  for (final scenario in const [
    ('learner', 0, _id, _grants),
    ('missing read', 1, _id, ['courses:delete']),
    ('missing delete', 1, _id, ['courses:read', 'courses:update']),
    ('wrong resource', 1, _id, ['content:manage']),
    ('empty ID', 1, '', _grants),
    ('ambiguous path', 1, 'one/two', _grants),
  ]) {
    testWidgets('delete is hidden for ${scenario.$1}', (tester) async {
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(
        tester,
        api,
        level: scenario.$2,
        id: scenario.$3,
        grants: scenario.$4,
      );
      expect(find.byIcon(Icons.delete_outline_rounded), findsNothing);
      expect(api.sent, isEmpty);
    });
  }

  testWidgets(
    'wrong suffix sends nothing and a 409 keeps the form open without refreshing',
    (tester) async {
      var refreshed = 0;
      final api = FakeAdminApi(
        (m, p, q) async => (
          409,
          {
            'error': {'message': 'referenced'},
          },
        ),
      );
      await _pump(tester, api, refresh: () => refreshed++);
      await _open(tester);
      await _confirm(tester, '12345679');
      expect(find.text('adminDesk.mismatch'), findsOneWidget);
      expect(api.sent, isEmpty);
      await _confirm(tester, '12345678');
      expect(api.where('DELETE', '/admin/courses/$_id'), hasLength(1));
      expect(find.text('adminDesk.inUse'), findsOneWidget);
      expect(find.byType(TextFormField), findsOneWidget);
      expect(refreshed, 0);
    },
  );

  testWidgets(
    'revoking delete between opening and confirming prevents the request',
    (tester) async {
      var refreshed = 0;
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      await _pump(tester, api, refresh: () => refreshed++);
      await _open(tester);
      tester
          .element(find.byType(AdminDeleteAction))
          .read<AdminPermissions>()
          .apply({
            'permissions': ['courses:read'],
          });
      await tester.pumpAndSettle();
      await _confirm(tester, '12345678');
      expect(find.text('adminDesk.denied'), findsOneWidget);
      expect(api.sent, isEmpty);
      expect(refreshed, 0);
    },
  );

  for (final entry in const {
    AdminContent.course: ('courses', '/admin/courses'),
    AdminContent.unit: ('courses', '/admin/units'),
    AdminContent.lesson: ('courses', '/admin/lessons'),
    AdminContent.word: ('content', '/admin/vocabulary'),
    AdminContent.grammar: ('content', '/admin/grammar'),
    AdminContent.question: ('content', '/admin/questions'),
    AdminContent.exam: ('content', '/admin/test-exams'),
    AdminContent.category: ('categories', '/categories'),
    AdminContent.ielts: ('ielts', '/admin/ielts/tests'),
  }.entries) {
    testWidgets(
      '${entry.key.name} delete confirms the exact short ID and refreshes once',
      (tester) async {
        var refreshed = 0;
        final api = FakeAdminApi((m, p, q) async => (200, {'success': true}));
        await _pump(
          tester,
          api,
          kind: entry.key,
          id: 'a_42',
          grants: ['${entry.value.$1}:manage'],
          refresh: () => refreshed++,
        );
        await _open(tester);
        expect(api.sent, isEmpty);
        expect(refreshed, 0);
        await _confirm(tester, 'a_42');
        expect(api.sent.single.method, 'DELETE');
        expect(api.sent.single.path, '${entry.value.$2}/a_42');
        expect(find.byType(TextFormField), findsNothing);
        expect(refreshed, 1);
      },
    );
  }
}
