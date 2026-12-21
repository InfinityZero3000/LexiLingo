import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';

const _levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];

double _contrast(Color foreground, Color background) {
  final text = Color.alphaBlend(foreground, background).computeLuminance();
  final fill = background.computeLuminance();
  return (math.max(text, fill) + 0.05) / (math.min(text, fill) + 0.05);
}

void main() {
  Widget wrap(Widget child) => MaterialApp(
    theme: ThemeData.light(),
    home: Scaffold(body: Center(child: child)),
  );

  group('CefrBadge', () {
    test('colorForLevel returns cefrA for A1/A2', () {
      for (final level in ['A1', 'A2']) {
        final color = CefrBadge.colorForLevel(level);
        expect(color, AppColors.cefrA, reason: '$level should be cefrA');
      }
    });

    test('colorForLevel returns cefrB for B1/B2', () {
      for (final level in ['B1', 'B2']) {
        final color = CefrBadge.colorForLevel(level);
        expect(color, AppColors.cefrB, reason: '$level should be cefrB');
      }
    });

    test('colorForLevel returns cefrC for C1/C2', () {
      for (final level in ['C1', 'C2']) {
        final color = CefrBadge.colorForLevel(level);
        expect(color, AppColors.cefrC, reason: '$level should be cefrC');
      }
    });

    test('colorForLevel returns grey for unknown level', () {
      final color = CefrBadge.colorForLevel('X9');
      expect(color, AppColors.grey500);
    });

    testWidgets('renders level text', (tester) async {
      await tester.pumpWidget(wrap(const CefrBadge(level: 'B2')));
      expect(find.text('B2'), findsOneWidget);
    });

    testWidgets('small size renders without overflow', (tester) async {
      await tester.pumpWidget(
        wrap(const CefrBadge(level: 'A1', size: CefrBadgeSize.small)),
      );
      expect(tester.takeException(), isNull);
    });

    testWidgets('large size renders without overflow', (tester) async {
      await tester.pumpWidget(
        wrap(const CefrBadge(level: 'C2', size: CefrBadgeSize.large)),
      );
      expect(tester.takeException(), isNull);
    });

    for (final brightness in Brightness.values) {
      testWidgets('all badge variants meet 4.5:1 in ${brightness.name}', (
        tester,
      ) async {
        final isDark = brightness == Brightness.dark;
        final theme = ThemeData(
          brightness: brightness,
          scaffoldBackgroundColor: isDark
              ? AppColors.backgroundDark
              : AppColors.backgroundLight,
          colorScheme: ColorScheme.fromSeed(
            seedColor: AppColors.primary,
            brightness: brightness,
            surface: isDark ? AppColors.surfaceDark : AppColors.surfaceLight,
          ),
        );
        for (final variant in ['tinted', 'solid', 'outlined', 'onColored']) {
          final backdrop = variant == 'onColored'
              ? AppColors.cefrC
              : theme.scaffoldBackgroundColor;
          await tester.pumpWidget(
            MaterialApp(
              theme: theme,
              home: Scaffold(
                backgroundColor: backdrop,
                body: Wrap(
                  children: [
                    for (final level in _levels)
                      CefrBadge(
                        key: ValueKey(level),
                        level: level,
                        solid: variant == 'solid',
                        outlined: variant == 'outlined',
                        onColored: variant == 'onColored',
                      ),
                  ],
                ),
              ),
            ),
          );

          for (final level in _levels) {
            final badge = find.byKey(ValueKey(level));
            final container = tester.widget<Container>(
              find.descendant(of: badge, matching: find.byType(Container)),
            );
            final text = tester.widget<Text>(
              find.descendant(of: badge, matching: find.text(level)),
            );
            final decoration = container.decoration as BoxDecoration;
            final fill = Color.alphaBlend(
              decoration.color ?? Colors.transparent,
              backdrop,
            );
            expect(
              _contrast(text.style!.color!, fill),
              greaterThanOrEqualTo(4.5),
              reason: '${brightness.name} $variant $level',
            );
          }
        }
      });
    }
  });
}
