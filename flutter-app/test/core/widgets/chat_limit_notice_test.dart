import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/widgets/chat_limit_notice.dart';

Widget _host(Widget child) => MaterialApp(home: Scaffold(body: child));

void main() {
  setUp(() => PurchasesService.instance.debugSetAvailable(true));
  tearDown(() => PurchasesService.instance.debugSetAvailable(false));

  testWidgets('nothing to buy: the Free cap shows no Premium button', (
    tester,
  ) async {
    PurchasesService.instance.debugSetAvailable(false);
    await tester.pumpWidget(
      _host(const ChatLimitNotice(text: 'limit', offersPremium: true)),
    );

    expect(find.byType(TextButton), findsNothing);
  });

  testWidgets('the Free cap offers Premium; dismiss calls back', (
    tester,
  ) async {
    var dismissed = 0;
    await tester.pumpWidget(
      _host(
        ChatLimitNotice(
          text: 'limit reached',
          offersPremium: true,
          onDismiss: () => dismissed++,
        ),
      ),
    );

    expect(find.text('limit reached'), findsOneWidget);
    expect(find.byType(TextButton), findsOneWidget);
    await tester.tap(find.byIcon(Icons.close_rounded));
    expect(dismissed, 1);
  });

  testWidgets('another 429 shows the message without an upgrade button', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(const ChatLimitNotice(text: 'slow down', offersPremium: false)),
    );

    expect(find.text('slow down'), findsOneWidget);
    expect(find.byType(TextButton), findsNothing);
  });
}
