import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/network/api_client.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';
import 'package:lexilingo_app/features/admin/features/auth/presentation/auth_provider.dart';
import 'package:lexilingo_app/features/admin/features/console/console_widgets.dart';
import 'package:lexilingo_app/features/admin/features/console/monitor_screen.dart';
import 'package:lexilingo_app/features/admin/features/console/partner_screen.dart';
import 'package:lexilingo_app/features/admin/features/console/prerequisite_screen.dart';
import 'package:provider/provider.dart';

import '../auth/test_admin_actor.dart';

const _partner = '/admin/partner-keys';
const _kg = '/admin/kg/prerequisites';
const _ai = '/admin/ai-proxy/monitoring';

class _Api extends Fake implements ApiClient {
  final replies = <String, Object>{};
  final reads = <(String, RecordMap?)>[];
  final writes = <(String, dynamic)>[];
  Future<RecordMap> Function()? onWrite;

  @override
  Future<dynamic> getData(String path, {RecordMap? params}) async {
    reads.add((path, params));
    return replies[path] ?? <String, dynamic>{};
  }

  @override
  Future<RecordMap> post(String path, {dynamic data}) async {
    writes.add((path, data == null ? null : RecordMap.from(data)));
    return onWrite == null ? <String, dynamic>{} : await onWrite!();
  }
}

Future<void> _pump(
  WidgetTester tester,
  Widget screen, {
  bool superAdmin = false,
  List<String> permissions = const ['knowledge_graph:read'],
  double scale = 1,
}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(320, 640);
  tester.platformDispatcher.textScaleFactorTestValue = scale;
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>.value(
          value: await testAdminActor(level: superAdmin ? 2 : 1),
        ),
        ChangeNotifierProvider(
          create: (_) =>
              AdminPermissions()
                ..apply({'permissions': permissions, 'all': superAdmin}),
        ),
      ],
      child: MaterialApp(theme: ThemeData.dark(), home: screen),
    ),
  );
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  if (finder.hitTestable().evaluate().isEmpty) {
    await tester.ensureVisible(finder);
    await tester.pumpAndSettle();
  }
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  test(
    'signed changes reject zero and invalid integers, expiry is optional',
    () {
      const amount = DeskField('delta', number: true, min: -5, max: 5);
      for (final bad in ['-6', '0', ' ', '1.2', '6']) {
        expect(amount.validate(bad), isNotNull);
      }
      expect(amount.validate('-5'), isNull);
      expect(amount.validate(' 5 '), isNull);
      const expiry = DeskField(
        'expires_in_days',
        number: true,
        optional: true,
        min: 1,
        max: 730,
      );
      expect(expiry.validate('  '), isNull);
      expect(expiry.validate('0'), isNotNull);
      expect(expiry.validate('730'), isNull);
      expect(expiry.validate('731'), isNotNull);
    },
  );

  testWidgets('partner keys are never loaded for an ordinary admin', (
    tester,
  ) async {
    final api = _Api();
    await _pump(tester, PartnerScreen(api: api));
    expect(api.reads, isEmpty);
    expect(find.byType(FloatingActionButton), findsNothing);
  });

  testWidgets(
    'issue validates, submits once, and only reveals the secret in its dialog',
    (tester) async {
      final pending = Completer<RecordMap>();
      final api = _Api()
        ..replies[_partner] = []
        ..onWrite = () => pending.future;
      await _pump(
        tester,
        PartnerScreen(api: api),
        superAdmin: true,
        scale: 1.4,
      );
      await _tap(tester, find.byIcon(Icons.add));
      final inputs = find.byType(TextFormField);
      await tester.enterText(inputs.first, '  Campus  ');
      await tester.enterText(inputs.last, '731');
      final submit = find.byType(FilledButton);
      await _tap(tester, submit);
      expect(api.writes, isEmpty);
      expect(find.text('adminDesk.invalidNumber'), findsOneWidget);
      await tester.enterText(inputs.last, '730');
      await tester.tap(submit);
      await tester.tap(submit);
      await tester.pump();
      expect(api.writes, hasLength(1));
      expect(api.writes.single.$1, _partner);
      expect(api.writes.single.$2, {'owner': 'Campus', 'expires_in_days': 730});
      pending.complete({
        'data': {'key': 'one-time-value'},
      });
      await tester.pumpAndSettle();
      expect(find.text('one-time-value'), findsOneWidget);
      expect(api.reads, hasLength(2));
      await _tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(TextButton),
        ),
      );
      expect(find.text('one-time-value'), findsNothing);
    },
  );

  testWidgets(
    'revocation only targets active keys after exact public ID confirmation',
    (tester) async {
      final api = _Api()
        ..replies[_partner] = [
          for (final status in ['active', 'revoked', 'expired'])
            {
              'id': 'a/b',
              'key_id': 'partner-1',
              'owner': 'Campus',
              'scope': 'read',
              'key': 'raw-value',
              'status': status,
            },
        ];
      await _pump(tester, PartnerScreen(api: api), superAdmin: true);
      expect(find.textContaining('raw-value'), findsNothing);
      expect(find.byIcon(Icons.block), findsOneWidget);
      await _tap(tester, find.byIcon(Icons.block));
      await tester.enterText(find.byType(TextFormField), 'partner-2');
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('adminDesk.mismatch'), findsOneWidget);
      expect(api.writes, isEmpty);
      await tester.enterText(find.byType(TextFormField), 'partner-1');
      await _tap(tester, find.byType(FilledButton));
      expect(api.writes.single.$1, '$_partner/a%2Fb/revoke');
      expect(api.writes.single.$2, isNull);
    },
  );

  testWidgets(
    'a failed action keeps input and retries without a blank optional field',
    (tester) async {
      final api = _Api()
        ..replies[_partner] = []
        ..onWrite = () async => throw const DeskProblem('retry later');
      await _pump(tester, PartnerScreen(api: api), superAdmin: true);
      await _tap(tester, find.byIcon(Icons.add));
      await tester.enterText(find.byType(TextFormField).first, 'Campus');
      await _tap(tester, find.byType(FilledButton));
      expect(find.text('retry later'), findsOneWidget);
      expect(find.text('Campus'), findsOneWidget);
      api.onWrite = () async => {
        'data': {'key': 'retried'},
      };
      await _tap(tester, find.byType(FilledButton));
      expect(api.writes, hasLength(2));
      expect(api.writes.last.$2, {'owner': 'Campus'});
      expect(find.text('retried'), findsOneWidget);
    },
  );

  testWidgets(
    'graph readers can page and filter, but cannot create or review',
    (tester) async {
      final api = _Api()
        ..replies[_kg] = {
          'items': [
            {
              'id': 'edge',
              'status': 'proposed',
              'prerequisite_id': 'a',
              'dependent_id': 'b',
            },
          ],
          'total': 21,
        };
      await _pump(tester, PrerequisiteScreen(api: api), scale: 1.4);
      expect(find.text('a → b'), findsOneWidget);
      expect(find.byIcon(Icons.add), findsNothing);
      expect(find.text('adminDesk.approve'), findsNothing);
      expect(api.reads.single.$1, _kg);
      expect(api.reads.single.$2, {
        'status': 'proposed',
        'page': 1,
        'page_size': 20,
      });
      await _tap(tester, find.byIcon(Icons.chevron_right));
      expect(api.reads.last.$2?['page'], 2);
      await tester.enterText(find.byType(TextField), '  basics  ');
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pumpAndSettle();
      expect(api.reads.last.$2, {
        'status': 'proposed',
        'page': 1,
        'page_size': 20,
        'q': 'basics',
      });
      await _tap(tester, find.byIcon(Icons.clear));
      expect(api.reads.last.$2, isNot(contains('q')));
      await _tap(tester, find.text('adminDesk.coverage'));
      expect(api.reads.last.$1, '$_kg/coverage');
      await _tap(tester, find.text('adminDesk.file'));
      expect(api.reads.last.$1, '$_kg/file-edges');
      expect(api.writes, isEmpty);
    },
  );

  testWidgets('graph proposal rules out self loops and requires a rationale', (
    tester,
  ) async {
    final api = _Api()
      ..replies['$_kg/concepts'] = [
        {'id': 'a', 'title': 'Basics'},
        {'id': 'b', 'title': 'Phrases'},
      ];
    await _pump(
      tester,
      PrerequisiteScreen(api: api),
      permissions: ['knowledge_graph:read', 'knowledge_graph:create'],
    );
    await _tap(tester, find.byIcon(Icons.add));
    expect(api.reads.last.$1, '$_kg/concepts');
    await _tap(tester, find.text('Basics'));
    expect(
      tester.widget<ListTile>(find.widgetWithText(ListTile, 'Basics')).enabled,
      isFalse,
    );
    await _tap(tester, find.text('Phrases'));
    final input = find.byType(TextFormField);
    await tester.enterText(input, 'too short');
    await _tap(tester, find.byType(FilledButton));
    expect(api.writes, isEmpty);
    const reason = 'Phrases require basic vocabulary';
    await tester.enterText(input, '  $reason  ');
    await _tap(tester, find.byType(FilledButton));
    expect(api.writes.single.$1, _kg);
    expect(api.writes.single.$2, {
      'prerequisite_id': 'a',
      'dependent_id': 'b',
      'rationale': reason,
    });
    expect(api.reads.last.$2, {
      'status': 'proposed',
      'page': 1,
      'page_size': 20,
    });
  });

  for (final action in ['approve', 'reject', 'retire']) {
    testWidgets('graph $action uses the correct status, path and note rules', (
      tester,
    ) async {
      final api = _Api()
        ..replies[_kg] = {
          'items': [
            {
              'id': 'edge/42',
              'prerequisite_id': 'a',
              'dependent_id': 'b',
              'status': action == 'retire' ? 'approved' : 'proposed',
            },
          ],
          'total': 1,
        };
      await _pump(
        tester,
        PrerequisiteScreen(api: api),
        permissions: ['knowledge_graph:read', 'knowledge_graph:update'],
      );
      if (action == 'retire') {
        await _tap(tester, find.text('adminDesk.approved'));
      }
      await _tap(tester, find.text('adminDesk.$action'));
      const reason = 'This is a duplicate';
      if (action != 'approve') {
        await tester.enterText(find.byType(TextFormField), 'short');
        await _tap(tester, find.byType(FilledButton));
        expect(api.writes, isEmpty);
        await tester.enterText(find.byType(TextFormField), ' $reason ');
      }
      await _tap(tester, find.byType(FilledButton));
      expect(api.writes.single.$1, '$_kg/edge%2F42/$action');
      expect(api.writes.single.$2, {
        if (action != 'approve') 'review_note': reason,
      });
      expect(api.reads.last.$1, _kg);
    });
  }

  testWidgets('permissions are rechecked when submitting an open review', (
    tester,
  ) async {
    final api = _Api()
      ..replies[_kg] = {
        'items': [
          {
            'id': 'edge',
            'status': 'proposed',
            'prerequisite_id': 'a',
            'dependent_id': 'b',
          },
        ],
      };
    await _pump(
      tester,
      PrerequisiteScreen(api: api),
      permissions: ['knowledge_graph:read', 'knowledge_graph:update'],
    );
    await _tap(tester, find.text('adminDesk.approve'));
    tester
        .element(find.byType(PrerequisiteScreen))
        .read<AdminPermissions>()
        .apply({
          'permissions': ['knowledge_graph:read'],
        });
    await tester.pumpAndSettle();
    await _tap(tester, find.byType(FilledButton));
    expect(find.text('adminDesk.denied'), findsOneWidget);
    expect(api.writes, isEmpty);
  });

  testWidgets(
    'AI report uses the selected time window and expands nested rates',
    (tester) async {
      final api = _Api()
        ..replies['$_ai/chat'] = {
          'error_rate': 0.025,
          'cache': {'hit_rate': 0.75},
        };
      await _pump(
        tester,
        MonitorScreen(MonitorMode.chat, api: api),
        scale: 1.4,
        permissions: ['ops:read'],
      );
      expect(api.reads.first.$1, '$_ai/chat');
      expect(api.reads.first.$2, {'window': '24h'});
      expect(find.text('2.5%'), findsOneWidget);
      await _tap(tester, find.text('Cache'));
      expect(find.text('75.0%'), findsOneWidget);
      for (final period in ['1h', '7d']) {
        await _tap(tester, find.text(period));
        expect(api.reads.last.$1, '$_ai/chat');
        expect(api.reads.last.$2, {'window': period});
      }
      await _tap(tester, find.byIcon(Icons.refresh));
      expect(api.reads.last.$2, {'window': '7d'});
      await _tap(tester, find.text('adminDesk.spool'));
      expect(api.reads.last.$1, '$_ai/observation-spool');
      expect(api.reads.last.$2, isNull);
      expect(api.writes, isEmpty);
    },
  );

  for (final mode in [MonitorMode.models, MonitorMode.database]) {
    testWidgets('${mode.name} report tabs use their own read-only endpoints', (
      tester,
    ) async {
      final api = _Api();
      await _pump(tester, MonitorScreen(mode, api: api), superAdmin: true);
      final models = mode == MonitorMode.models;
      expect(
        api.reads.first.$1,
        models ? '$_ai/dashboard' : '/admin/monitoring/db-stats',
      );
      expect(find.byType(SegmentedButton<String>), findsNothing);
      await _tap(
        tester,
        find.text(models ? 'adminDesk.pool' : 'adminDesk.system'),
      );
      expect(
        api.reads.last.$1,
        models ? '$_ai/llm-keys' : '/admin/system-info',
      );
      expect(api.reads.last.$2, isNull);
      expect(api.writes, isEmpty);
    });
  }
}
