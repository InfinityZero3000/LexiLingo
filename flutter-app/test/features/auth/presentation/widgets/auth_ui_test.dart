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
}
