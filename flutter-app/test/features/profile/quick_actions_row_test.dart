import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/quick_actions_row.dart';

void main() {
  for (final brightness in Brightness.values) {
    testWidgets(
      'profile action gradients, contrast and layout in $brightness',
      (tester) async {
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.reset);
        final gradients = {
          Icons.store: AppColors.warmGradient,
          Icons.leaderboard: AppColors.successGradient,
          Icons.people: brightness == Brightness.dark
              ? AppColors.primaryGradientDark
              : AppColors.indigoGradient,
          Icons.insights_rounded: AppColors.purpleGradient,
        };
        for (final width in [320.0, 1440.0]) {
          tester.view.physicalSize = Size(width, 800);
          final compact = width == 320;
          await tester.pumpWidget(
            MaterialApp(
              theme: ThemeData(brightness: brightness),
              home: Scaffold(
                body: MediaQuery(
                  data: MediaQueryData(
                    textScaler: TextScaler.linear(compact ? 2 : 1),
                  ),
                  child: const QuickActionsRow(),
                ),
              ),
            ),
          );
          expect(tester.takeException(), isNull);
          final cells = <Rect>[];
          for (final entry in gradients.entries) {
            final ink = find.ancestor(
              of: find.byIcon(entry.key),
              matching: find.byType(Ink),
            );
            final decoration =
                tester.widget<Ink>(ink).decoration as ShapeDecoration;
            final colors = decoration.gradient!.colors;
            expect(colors, entry.value);
            final label = tester.widget<Text>(
              find.descendant(of: ink, matching: find.byType(Text)),
            );
            final fg = label.style!.color!.computeLuminance();
            final bg = Color.lerp(
              colors.first,
              colors.last,
              .65,
            )!.computeLuminance();
            expect(
              (math.max(fg, bg) + .05) / (math.min(fg, bg) + .05),
              greaterThanOrEqualTo(4.5),
              reason: label.data,
            );
            cells.add(tester.getRect(ink));
          }
          expect(
            cells.map((cell) => cell.top).toSet(),
            hasLength(compact ? 2 : 1),
          );
          expect(
            cells.map((cell) => cell.left).toSet(),
            hasLength(compact ? 2 : 4),
          );
        }
      },
    );
  }
}
