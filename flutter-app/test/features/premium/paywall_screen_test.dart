import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/features/premium/presentation/screens/paywall_screen.dart';
import 'package:purchases_flutter/purchases_flutter.dart';

void main() {
  setUp(() => PurchasesService.instance.debugSetAvailable(true));
  tearDown(() => PurchasesService.instance.debugSetAvailable(false));

  testWidgets('not configured says so, with nothing to retry', (tester) async {
    PurchasesService.instance.debugSetAvailable(false);
    await tester.pumpWidget(const MaterialApp(home: PaywallScreen()));
    await tester.pumpAndSettle();

    expect(find.text('premium.notAvailableYet'), findsOneWidget);
    expect(find.byType(TextButton), findsNothing);
  });

  testWidgets('short screen scrolls instead of overflowing', (tester) async {
    tester.view.physicalSize = const Size(375, 480);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(const MaterialApp(home: PaywallScreen()));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(SingleChildScrollView), findsOneWidget);
  });

  testWidgets('no offerings shows a retry that reloads', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: PaywallScreen()));
    await tester.pumpAndSettle();

    final retry = find.widgetWithText(TextButton, 'common.retry');
    expect(retry, findsOneWidget);

    await tester.tap(retry);
    await tester.pumpAndSettle();
    expect(retry, findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('one plan is the primary action, the others are quieter', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 480);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    Package plan(String id, PackageType type) => Package(
      id,
      type,
      StoreProduct(id, '', '', 1, '1', 'USD'),
      const PresentedOfferingContext('o', null, null),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: PaywallScreen(
          loadPackages: () async => [
            plan('annual', PackageType.annual),
            plan('monthly', PackageType.monthly),
          ],
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.widgetWithText(FilledButton, 'premium.annual'), findsOneWidget);
    expect(
      find.widgetWithText(OutlinedButton, 'premium.monthly'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('sells only what Premium gives, with terms and privacy', (
    tester,
  ) async {
    await tester.pumpWidget(const MaterialApp(home: PaywallScreen()));
    await tester.pumpAndSettle();

    for (final benefit in ['ai', 'hearts', 'freezes', 'offline', 'ads']) {
      expect(find.text('premium.feature_$benefit'), findsOneWidget);
    }
    expect(find.text('legal.terms_title'), findsOneWidget);
    expect(find.text('legal.privacy_title'), findsOneWidget);
  });
}
