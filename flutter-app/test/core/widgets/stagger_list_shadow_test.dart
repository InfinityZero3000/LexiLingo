import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/stagger_list.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/quick_actions_grid.dart';

void main() {
  for (final dark in [false, true]) {
    for (final reducedMotion in [false, true]) {
      testWidgets(
        'Home quick access keeps its bottom shadow: dark=$dark, reducedMotion=$reducedMotion',
        (tester) async {
          tester.view.physicalSize = const Size(375, 667);
          tester.view.devicePixelRatio = 1;
          addTearDown(tester.view.reset);
          final previousDisableShadows = debugDisableShadows;
          debugDisableShadows = false;
          try {
            const captureKey = Key('capture');
            final background = dark ? const Color(0xff303030) : Colors.white;

            await tester.pumpWidget(
              MaterialApp(
                theme: ThemeData(
                  brightness: dark ? Brightness.dark : Brightness.light,
                ),
                home: MediaQuery(
                  data: MediaQueryData(disableAnimations: reducedMotion),
                  child: Scaffold(
                    backgroundColor: background,
                    body: RepaintBoundary(
                      key: captureKey,
                      child: ColoredBox(
                        color: background,
                        child: SizedBox.expand(
                          child: Padding(
                            padding: const EdgeInsets.only(top: 40),
                            child: StaggeredList(
                              children: const [
                                QuickActionsGrid(),
                                SizedBox(height: 80),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            );
            await tester.pumpAndSettle();

            final card = find.descendant(
              of: find.byType(QuickActionsGrid),
              matching: find.byWidgetPredicate((widget) {
                if (widget is! Container) return false;
                final decoration = widget.decoration;
                return decoration is BoxDecoration &&
                    (decoration.boxShadow?.isNotEmpty ?? false);
              }),
            );
            final bounds = tester.getRect(card);
            final boundary = tester.renderObject<RenderRepaintBoundary>(
              find.byKey(captureKey),
            );
            final capture = (await tester.runAsync(() async {
              final image = await boundary.toImage();
              try {
                return (
                  pixels: (await image.toByteData(
                    format: ui.ImageByteFormat.rawRgba,
                  ))!,
                  width: image.width,
                );
              } finally {
                image.dispose();
              }
            }))!;
            final pixels = capture.pixels;
            final origin = tester.getTopLeft(find.byKey(captureKey));
            final x = (bounds.center.dx - origin.dx).round();
            final shadowY = (bounds.bottom - origin.dy + 4).round();
            final backgroundY = (bounds.bottom - origin.dy + 40).round();
            final shadowRed = pixels.getUint8(
              (shadowY * capture.width + x) * 4,
            );
            final backgroundRed = pixels.getUint8(
              (backgroundY * capture.width + x) * 4,
            );

            // Sample the actual painted pixels beyond the card's layout bounds.
            // A permanently clipped entrance loses this shadow entirely.
            expect(shadowRed, lessThan(backgroundRed));
            expect(tester.takeException(), isNull);
          } finally {
            debugDisableShadows = previousDisableShadows;
          }
        },
      );
    }
  }
}
