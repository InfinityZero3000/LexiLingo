import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/stagger_list.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';

void main() {
  group('Small iPhone responsiveness & StaggeredList overlap guard', () {
    for (final size in const [
      Size(320, 568), // iPhone SE (1st gen)
      Size(375, 667), // iPhone 7 / 8 / SE 2 / SE 3
      Size(390, 844), // iPhone 12 / 13 / 14
    ]) {
      testWidgets(
        'StaggeredList siblings never overlap at ${size.width.toInt()}x${size.height.toInt()}',
        (tester) async {
          tester.view.physicalSize = size;
          tester.view.devicePixelRatio = 1.0;
          addTearDown(() {
            tester.view.resetPhysicalSize();
            tester.view.resetDevicePixelRatio();
          });

          const firstKey = Key('first-card');
          const secondKey = Key('second-card');

          await tester.pumpWidget(
            MaterialApp(
              home: MediaQuery(
                data: MediaQueryData(
                  size: size,
                  textScaler: const TextScaler.linear(1.25),
                ),
                child: Scaffold(
                  body: SingleChildScrollView(
                    child: StaggeredList(
                      children: [
                        Container(
                          key: firstKey,
                          height: 120,
                          color: Colors.blue,
                          child: const Text('Từ vựng hôm nay'),
                        ),
                        Container(
                          key: secondKey,
                          height: 220,
                          color: Colors.white,
                          child: const Text('Khám phá · Sách của tuần'),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          );

          // Advance past the capped stagger window.
          await tester.pump(const Duration(milliseconds: 200));
          final firstBox = tester.getRect(find.byKey(firstKey));
          final secondBox = tester.getRect(find.byKey(secondKey));
          expect(firstBox.bottom, lessThanOrEqualTo(secondBox.top + 0.1));

          await tester.pumpAndSettle();
          final settledFirst = tester.getRect(find.byKey(firstKey));
          final settledSecond = tester.getRect(find.byKey(secondKey));
          expect(settledFirst.bottom, lessThanOrEqualTo(settledSecond.top));
        },
      );
    }

    testWidgets(
      'MainScreen.bottomBarClearance clears floating nav bar on iPhone 7/8 and iPhone 12',
      (tester) async {
        late double clearancePhone7;
        late double clearancePhone12;
        late double clearanceTablet;

        await tester.pumpWidget(
          MaterialApp(
            home: Builder(
              builder: (context) => Column(
                children: [
                  MediaQuery(
                    data: const MediaQueryData(
                      size: Size(375, 667),
                      padding: EdgeInsets.only(top: 20, bottom: 0),
                    ),
                    child: Builder(
                      builder: (c) {
                        clearancePhone7 = MainScreen.bottomBarClearance(c);
                        return const SizedBox.shrink();
                      },
                    ),
                  ),
                  MediaQuery(
                    data: const MediaQueryData(
                      size: Size(390, 844),
                      padding: EdgeInsets.only(top: 47, bottom: 34),
                    ),
                    child: Builder(
                      builder: (c) {
                        clearancePhone12 = MainScreen.bottomBarClearance(c);
                        return const SizedBox.shrink();
                      },
                    ),
                  ),
                  MediaQuery(
                    data: const MediaQueryData(
                      size: Size(1024, 768),
                      padding: EdgeInsets.only(top: 24, bottom: 20),
                    ),
                    child: Builder(
                      builder: (c) {
                        clearanceTablet = MainScreen.bottomBarClearance(c);
                        return const SizedBox.shrink();
                      },
                    ),
                  ),
                ],
              ),
            ),
          ),
        );

        expect(clearancePhone7, 88);
        expect(clearancePhone12, 122);
        expect(clearanceTablet, 44);
      },
    );
  });
}
