import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/navigation/app_page_transitions.dart';

const _enter = Duration(milliseconds: 180);
const _exit = Duration(milliseconds: 140);
const _contentKey = ValueKey('destination-content');

class _Destination extends StatelessWidget {
  const _Destination();

  @override
  Widget build(BuildContext context) => const Scaffold(
    body: Center(
      child: SizedBox(
        key: _contentKey,
        width: 120,
        height: 80,
        child: ColoredBox(color: Colors.blue, child: Text('Destination')),
      ),
    ),
  );
}

Future<GlobalKey<NavigatorState>> _mount(
  WidgetTester tester, {
  required PageTransitionsTheme transitions,
  TargetPlatform platform = TargetPlatform.macOS,
  bool reduceMotion = false,
  RouteFactory? onGenerateRoute,
}) async {
  final navigator = GlobalKey<NavigatorState>();
  await tester.pumpWidget(
    MaterialApp(
      navigatorKey: navigator,
      theme: ThemeData(platform: platform, pageTransitionsTheme: transitions),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(disableAnimations: reduceMotion),
        child: child!,
      ),
      onGenerateRoute: onGenerateRoute,
      home: const Scaffold(body: Center(child: Text('Home'))),
    ),
  );
  await tester.pumpAndSettle();
  return navigator;
}

void main() {
  test('web uses short transitions on every host platform', () {
    final web = AppPageTransitions.theme(isWeb: true);
    for (final platform in TargetPlatform.values) {
      final builder = web.builders[platform];
      expect(
        builder,
        isNotNull,
        reason: '$platform must not fall back to native',
      );
      expect(builder!.transitionDuration, _enter, reason: '$platform');
      expect(builder.reverseTransitionDuration, _exit, reason: '$platform');
    }
  });

  test('native preserves the SDK default transitions', () {
    final native = AppPageTransitions.theme(isWeb: false);
    const defaults = PageTransitionsTheme();
    expect(native.builders.keys, unorderedEquals(defaults.builders.keys));
    for (final entry in defaults.builders.entries) {
      expect(native.builders[entry.key].runtimeType, entry.value.runtimeType);
      expect(
        native.builders[entry.key]!.transitionDuration,
        entry.value.transitionDuration,
      );
      expect(
        native.builders[entry.key]!.reverseTransitionDuration,
        entry.value.reverseTransitionDuration,
      );
    }
    for (final platform in [TargetPlatform.iOS, TargetPlatform.macOS]) {
      expect(native.builders[platform], isA<CupertinoPageTransitionsBuilder>());
    }
  });

  for (final platform in TargetPlatform.values) {
    for (final named in [false, true]) {
      testWidgets(
        'web ${platform.name} ${named ? 'named' : 'direct'} route completes push and pop on schedule',
        (tester) async {
          late MaterialPageRoute<String> route;
          final navigator = await _mount(
            tester,
            platform: platform,
            transitions: AppPageTransitions.theme(isWeb: true),
            onGenerateRoute: named
                ? (settings) {
                    route = MaterialPageRoute<String>(
                      settings: settings,
                      builder: (_) => const _Destination(),
                    );
                    return route;
                  }
                : null,
          );
          final Future<String?> result;
          if (named) {
            result = navigator.currentState!.pushNamed<String>('/destination');
          } else {
            route = MaterialPageRoute<String>(
              builder: (_) => const _Destination(),
            );
            result = navigator.currentState!.push<String>(route);
          }
          await tester.pump();
          await tester.pump();
          await tester.pump();
          final animation = route.animation!;
          expect(route.transitionDuration, _enter);
          expect(route.reverseTransitionDuration, _exit);
          expect(animation.status, AnimationStatus.forward);
          final initialRect = tester.getRect(find.byKey(_contentKey));

          await tester.pump(const Duration(milliseconds: 90));

          expect(animation.status, AnimationStatus.forward);
          expect(tester.getRect(find.byKey(_contentKey)), initialRect);
          final fade = find.ancestor(
            of: find.byKey(_contentKey),
            matching: find.byType(FadeTransition),
          );
          expect(fade, findsOneWidget);
          final opacity = tester.widget<FadeTransition>(fade).opacity.value;
          expect(opacity, greaterThan(0));
          expect(opacity, lessThan(1));

          await tester.pump(const Duration(milliseconds: 91));

          expect(
            animation.status,
            AnimationStatus.completed,
            reason:
                'value=${animation.value}; configured=${route.transitionDuration}',
          );
          expect(tester.getRect(find.byKey(_contentKey)), initialRect);
          navigator.currentState!.pop('finished');
          await tester.pump();
          expect(animation.status, AnimationStatus.reverse);
          await tester.pump(const Duration(milliseconds: 139));
          expect(animation.status, AnimationStatus.reverse);
          await tester.pump(const Duration(milliseconds: 2));
          expect(animation.status, AnimationStatus.dismissed);
          expect(await result, 'finished');
          await tester.pumpAndSettle();
          expect(find.text('Home'), findsOneWidget);
          expect(find.byKey(_contentKey), findsNothing);
          expect(tester.takeException(), isNull);
        },
      );
    }
  }

  for (final platform in [TargetPlatform.android, TargetPlatform.macOS]) {
    testWidgets(
      'reduced motion on web ${platform.name} shows stationary opaque content immediately',
      (tester) async {
        final navigator = await _mount(
          tester,
          platform: platform,
          reduceMotion: true,
          transitions: AppPageTransitions.theme(isWeb: true),
        );
        final route = MaterialPageRoute<void>(
          builder: (_) => const _Destination(),
        );
        navigator.currentState!.push(route);
        await tester.pump();
        await tester.pump();
        final rect = tester.getRect(find.byKey(_contentKey));
        expect(
          find.ancestor(
            of: find.byKey(_contentKey),
            matching: find.byType(FadeTransition),
          ),
          findsNothing,
        );
        expect(
          find.ancestor(
            of: find.byKey(_contentKey),
            matching: find.byType(SlideTransition),
          ),
          findsNothing,
        );
        await tester.pump(const Duration(milliseconds: 90));
        expect(tester.getRect(find.byKey(_contentKey)), rect);
        navigator.currentState!.pop();
        await tester.pumpAndSettle();
        expect(find.text('Home'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'fake-clock timing compares existing 500ms Cupertino with 180ms web entry',
    (tester) async {
      // This checks configured animation completion, not rendered FPS or CPU time.
      final completions = <String, Duration>{};
      for (final web in [false, true]) {
        await tester.pumpWidget(const SizedBox());
        final navigator = await _mount(
          tester,
          platform: TargetPlatform.macOS,
          transitions: AppPageTransitions.theme(isWeb: web),
        );
        final route = MaterialPageRoute<void>(
          builder: (_) => const _Destination(),
        );
        navigator.currentState!.push(route);
        await tester.pump();
        await tester.pump();
        await tester.pump();
        await tester.pump();
        final animation = route.animation!;
        await tester.pump(_enter + const Duration(milliseconds: 1));
        if (web) {
          expect(animation.status, AnimationStatus.completed);
          completions['web'] = _enter;
        } else {
          expect(route.transitionDuration, const Duration(milliseconds: 500));
          expect(animation.status, AnimationStatus.forward);
          expect(find.byType(CupertinoPageTransition), findsWidgets);
          await tester.pump(const Duration(milliseconds: 320));
          expect(animation.status, AnimationStatus.completed);
          completions['native default'] = route.transitionDuration;
        }
        navigator.currentState!.pop();
        await tester.pumpAndSettle();
      }
      expect(
        completions['native default']! - completions['web']!,
        const Duration(milliseconds: 320),
      );
    },
  );
}
