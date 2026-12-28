import 'dart:convert';
import 'dart:io';

// ignore: implementation_imports
import 'package:easy_localization/src/localization.dart';
// ignore: implementation_imports
import 'package:easy_localization/src/translations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/starter_reward_dialog.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('shows gem amount and requires the action button', (
    tester,
  ) async {
    Localization.load(
      const Locale('vi'),
      translations: Translations(
        jsonDecode(File('assets/i18n/vi.json').readAsStringSync()),
      ),
    );
    await tester.pumpWidget(
      const MaterialApp(home: Scaffold(body: StarterRewardDialog(gems: 100))),
    );
    await tester.pumpAndSettle();

    expect(find.text('+100 đá quý'), findsOneWidget);
    expect(find.byIcon(Icons.diamond_rounded), findsOneWidget);
    expect(find.byType(FilledButton), findsOneWidget);
  });
}
