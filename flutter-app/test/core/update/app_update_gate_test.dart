import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/app_version_service.dart';
import 'package:lexilingo_app/core/widgets/app_button.dart';
import 'package:lexilingo_app/core/widgets/app_update_gate.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

const _store = 'https://play.google.com/store/apps/details?id=x';

http.Response _floor(String min, {String store = _store}) => http.Response(
  jsonEncode({
    'android': {'min_version': min, 'latest_version': '', 'store_url': store},
    'ios': {'min_version': '', 'latest_version': '', 'store_url': ''},
  }),
  200,
);

Future<AppUpdateRequirement?> _fetch(
  String installed,
  http.Response Function(http.Request) handler,
) => AppVersionService(
  apiClient: ApiClient(
    baseUrl: 'http://version.invalid/api/v1',
    networkInfo: _Online(),
    client: MockClient((request) async => handler(request)),
  ),
  installedVersion: () async => installed,
).fetch();

void main() {
  test('a version below the floor must update', () async {
    final result = await _fetch('1.9.9', (_) => _floor('1.10.0'));
    expect(result?.storeUrl, Uri.parse(_store));
  });

  test('the floor itself and anything newer may run', () async {
    expect(await _fetch('1.10.0', (_) => _floor('1.10.0')), isNull);
    expect(await _fetch('1.10.0+31', (_) => _floor('1.10.0')), isNull);
    expect(await _fetch('2.0.0', (_) => _floor('1.10.0')), isNull);
  });

  test(
    'an error, an empty floor or an odd answer lets the learner in',
    () async {
      expect(await _fetch('1.0.0', (_) => http.Response('down', 500)), isNull);
      expect(
        await _fetch('1.0.0', (_) => throw http.ClientException('offline')),
        isNull,
      );
      expect(await _fetch('1.0.0', (_) => _floor('')), isNull);
      expect(await _fetch('1.0.0', (_) => _floor('latest')), isNull);
      expect(await _fetch('1.0.0', (_) => http.Response('[]', 200)), isNull);
    },
  );

  test('the other platform\'s floor does not block this one', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    addTearDown(() => debugDefaultTargetPlatformOverride = null);
    expect(await _fetch('1.0.0', (_) => _floor('9.0.0')), isNull);
  });

  Future<void> pump(
    WidgetTester tester,
    AppUpdateRequirement? requirement, {
    Future<void> Function(Uri)? openStore,
  }) async {
    await tester.pumpWidget(
      MaterialApp(
        builder: (_, child) => AppUpdateGate(
          loadRequirement: () async => requirement,
          openStore: openStore,
          child: child!,
        ),
        home: const Text('the app'),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('blocks the app and opens the store', (tester) async {
    Uri? opened;
    await pump(
      tester,
      AppUpdateRequirement(storeUrl: Uri.parse(_store)),
      openStore: (url) async => opened = url,
    );
    expect(find.text('the app'), findsNothing);

    await tester.tap(find.byType(AppButton));
    await tester.pumpAndSettle();
    expect(opened, Uri.parse(_store));
  });

  testWidgets('has no button without a store page', (tester) async {
    await pump(tester, const AppUpdateRequirement());
    expect(find.text('the app'), findsNothing);
    expect(find.byType(AppButton), findsNothing);
  });

  testWidgets('shows the app when no update is needed', (tester) async {
    await pump(tester, null);
    expect(find.text('the app'), findsOneWidget);
  });
}
