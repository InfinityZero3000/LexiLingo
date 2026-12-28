import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_tactile_theme.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/auth_ui.dart';

/// Same colours as the app theme, without its downloaded font.
ThemeData _theme(bool dark) => ThemeData(
  colorScheme: ColorScheme.fromSeed(
    seedColor: AppColorRoles.primary(dark),
    brightness: dark ? Brightness.dark : Brightness.light,
  ),
  textTheme: Typography.material2021().black.apply(
    bodyColor: AppColorRoles.textPrimary(dark),
  ),
  extensions: [dark ? AppStatusColors.dark : AppStatusColors.light],
);

Color _ink(WidgetTester tester, String text) =>
    tester.renderObject<RenderParagraph>(find.text(text)).text.style!.color!;

void main() {
  for (final dark in [false, true]) {
    final mode = dark ? 'dark' : 'light';

    testWidgets('the mint button label is readable in $mode mode', (
      tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: _theme(dark),
          home: Scaffold(
            body: AuthSubmitButton(label: 'go', onPressed: () {}),
          ),
        ),
      );
      expect(
        AppTactileTheme.contrastRatio(_ink(tester, 'go'), AppColors.accentMint),
        greaterThanOrEqualTo(4.5),
      );
    });

    testWidgets('notices follow $mode mode and stay readable', (tester) async {
      for (final tone in AuthNoticeTone.values) {
        await tester.pumpWidget(
          MaterialApp(
            theme: _theme(dark),
            home: Scaffold(
              body: AuthNotice(message: 'note', tone: tone),
            ),
          ),
        );
        await tester.pumpAndSettle();
        final fill =
            (tester
                        .widget<Container>(
                          find.descendant(
                            of: find.byType(AuthNotice),
                            matching: find.byType(Container),
                          ),
                        )
                        .decoration!
                    as BoxDecoration)
                .color!;
        expect(fill.computeLuminance() < 0.2, dark, reason: '$tone');
        expect(
          AppTactileTheme.contrastRatio(_ink(tester, 'note'), fill),
          greaterThanOrEqualTo(4.5),
          reason: '$tone',
        );
      }
    });
  }

  test('the sign-in accent is readable on its page in both modes', () {
    for (final (dark, page) in [
      (false, AppColors.surfaceLight),
      (true, AppColors.accentMintDark),
    ]) {
      expect(
        AppTactileTheme.contrastRatio(AppColorRoles.authAccent(dark), page),
        greaterThanOrEqualTo(3),
      );
    }
  });

  for (final (label, scale) in [
    ('or', 1.0),
    ('oder mit einem anderen Konto weitermachen und anmelden', 2.0),
  ]) {
    testWidgets(
      'the divider rules are equal and reach the edges at ${scale}x',
      (tester) async {
        tester.view.physicalSize = const Size(320, 640);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        await tester.pumpWidget(
          MaterialApp(
            home: MediaQuery(
              data: MediaQueryData(
                size: const Size(320, 640),
                textScaler: TextScaler.linear(scale),
              ),
              child: Scaffold(
                body: AuthOrDivider(label: label, lineColor: Colors.grey),
              ),
            ),
          ),
        );

        final left = tester.getRect(find.byType(Divider).first);
        final right = tester.getRect(find.byType(Divider).last);
        expect(left.left, 0);
        expect(right.right, 320);
        expect(left.width, moreOrLessEquals(right.width));
        expect(left.width, greaterThan(20));
        expect(tester.takeException(), isNull);
      },
    );
  }
}
