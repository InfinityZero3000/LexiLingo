import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_async_body.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_error_view.dart';

DioException _failure(int status) {
  final request = RequestOptions(path: '/admin/records');
  return DioException(
    requestOptions: request,
    type: DioExceptionType.badResponse,
    response: Response(requestOptions: request, statusCode: status),
  );
}

Future<void> _pump(WidgetTester tester, Future<String> Function() load) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: AdminAsyncBody<String>(
          load: load,
          builder: (_, value) => ListView(children: [Text(value)]),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  for (final code in [401, 403, 500]) {
    testWidgets(
      'refresh after $code ${code == 500 ? "keeps" : "drops"} the data from the previous response',
      (tester) async {
        var calls = 0;
        await _pump(tester, () async {
          if (++calls == 1) return 'previous record';
          throw _failure(code);
        });
        expect(find.text('previous record'), findsOneWidget);
        await tester
            .widget<RefreshIndicator>(find.byType(RefreshIndicator))
            .onRefresh();
        await tester.pumpAndSettle();
        expect(calls, 2);
        if (code == 500) {
          expect(find.text('previous record'), findsOneWidget);
          expect(find.byType(RefreshIndicator), findsOneWidget);
        } else {
          expect(find.text('previous record'), findsNothing);
          expect(find.byType(AdminErrorView), findsOneWidget);
          expect(find.byType(RefreshIndicator), findsNothing);
        }
        if (code == 403) {
          expect(find.text('admin.access.forbiddenTitle'), findsOneWidget);
        }
      },
    );
  }

  testWidgets(
    'a late successful response cannot reveal records after a newer 403',
    (tester) async {
      final delayed = Completer<String>();
      var calls = 0;
      await _pump(tester, () async {
        switch (++calls) {
          case 1:
            return 'previous record';
          case 2:
            return delayed.future;
          default:
            throw _failure(403);
        }
      });
      final refresh = tester
          .widget<RefreshIndicator>(find.byType(RefreshIndicator))
          .onRefresh;
      final old = refresh();
      await refresh();
      await tester.pumpAndSettle();
      expect(find.text('previous record'), findsNothing);
      delayed.complete('late record');
      await old;
      await tester.pumpAndSettle();
      expect(find.text('late record'), findsNothing);
      expect(find.text('admin.access.forbiddenTitle'), findsOneWidget);
    },
  );
}
