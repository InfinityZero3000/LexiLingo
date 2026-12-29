import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/app_splash.dart';
import 'package:lexilingo_app/core/widgets/startup_splash.dart';
import 'package:lottie/lottie.dart';

class _App extends StatefulWidget {
  const _App(this.log);
  final List<String> log;

  @override
  State<_App> createState() => _AppState();
}

class _AppState extends State<_App> {
  @override
  void initState() {
    super.initState();
    widget.log.add('loads');
  }

  @override
  void dispose() {
    widget.log.add('disposed');
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => const MaterialApp(home: Text('home'));
}

final _splash = find.byType(SplashAnimation);

/// The asset is read outside the fake clock.
Future<void> _load(WidgetTester tester) async {
  for (var i = 0; i < 20; i++) {
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 10)),
    );
    await tester.pump();
    if (find.byType(RawLottie).evaluate().isNotEmpty &&
        tester.widget<RawLottie>(find.byType(RawLottie)).composition != null) {
      return;
    }
  }
  fail('the animation never loaded');
}

/// A ticker counts from its first frame, one after the change that started it.
Future<void> _fadeOut(WidgetTester tester) async {
  await tester.pump();
  await tester.pump();
  // An animation is done only past its duration, not at it.
  await tester.pump(StartupSplash.fade + const Duration(milliseconds: 1));
  await tester.pump();
}

void main() {
  setUp(StartupSplash.debugReset);
  tearDown(StartupSplash.debugReset);

  testWidgets('the app loads under the running animation, which is not reset', (
    tester,
  ) async {
    final log = <String>[];
    await tester.pumpWidget(const StartupSplash());
    await _load(tester);
    await tester.pump(const Duration(seconds: 1));
    final running = tester.state(_splash);

    await tester.pumpWidget(
      StartupSplash(app: _App(log), onAppMounted: () => log.add('mounted')),
    );
    expect(log, ['loads', 'mounted']);
    expect(tester.state(_splash), same(running));

    StartupSplash.markAppReady();
    await tester.pump(const Duration(milliseconds: 1600));
    expect(_splash, findsOneWidget, reason: 'the intro is still playing');

    // 2.8 s intro + fade, not the file's 5.8 s.
    await tester.pump(const Duration(milliseconds: 400));
    await _fadeOut(tester);
    expect(_splash, findsNothing);
    expect(log, ['loads', 'mounted'], reason: 'the app is never remounted');
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('idles past the intro until the app is ready', (tester) async {
    await tester.pumpWidget(StartupSplash(app: _App([])));
    await _load(tester);
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    expect(_splash, findsOneWidget);
    expect(StartupSplash.covering.value, isTrue);

    StartupSplash.markAppReady();
    await _fadeOut(tester);
    expect(_splash, findsNothing);
    expect(StartupSplash.covering.value, isFalse);
  });

  testWidgets('never holds the app longer than the cap', (tester) async {
    await tester.pumpWidget(StartupSplash(app: _App([])));
    await _load(tester);
    await tester.pump(StartupSplash.maxCover);
    await _fadeOut(tester);
    expect(_splash, findsNothing);
  });

  testWidgets('on the web the app is covered until it is ready, or the cap', (
    tester,
  ) async {
    StartupSplash.coverOnWeb();
    expect(StartupSplash.covering.value, isTrue);
    StartupSplash.markAppReady();
    expect(StartupSplash.covering.value, isFalse);

    StartupSplash.coverOnWeb();
    await tester.pump(StartupSplash.maxCover);
    expect(StartupSplash.covering.value, isFalse);
  });

  testWidgets('reduced motion does not wait for an intro', (tester) async {
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    await tester.pumpWidget(StartupSplash(app: _App([])));
    StartupSplash.markAppReady();
    await _load(tester);
    await tester.pump();
    await tester.pump();
    expect(_splash, findsNothing);
  });

  testWidgets('the app waiting screen runs no second animation underneath', (
    tester,
  ) async {
    await tester.pumpWidget(
      const StartupSplash(app: MaterialApp(home: AppSplash())),
    );
    expect(_splash, findsOneWidget);
    await _load(tester);
    await tester.pump(StartupSplash.maxCover);
    await _fadeOut(tester);
    expect(
      find.descendant(of: find.byType(AppSplash), matching: _splash),
      findsOneWidget,
    );
    await tester.pumpWidget(const SizedBox());
  });

  for (final screen in const [Size(400, 890), Size(900, 700)]) {
    testWidgets('$screen: covers the screen and crops both sides equally', (
      tester,
    ) async {
      tester.view.physicalSize = screen;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(const StartupSplash());
      await _load(tester);
      final art = tester.getRect(find.byType(RawLottie));
      expect(art.center.dx, closeTo(screen.width / 2, .01));
      expect(art.center.dy, closeTo(screen.height / 2, .01));
      expect(art.width, greaterThanOrEqualTo(screen.width - .01));
      expect(art.height, greaterThanOrEqualTo(screen.height - .01));

      final key = find.byType(StartupSplash);
      await tester.pump(const Duration(milliseconds: 1));
      await tester.pump(const Duration(milliseconds: 2850));
      if (Platform.environment['SPLASH_OUT'] case final out?) {
        await tester.runAsync(() async {
          final image = await captureImage(tester.element(key));
          final png = await image.toByteData(format: ui.ImageByteFormat.png);
          File(
            '$out/screen-${screen.width.toInt()}.png',
          ).writeAsBytesSync(png!.buffer.asUint8List());
        });
      }
      await tester.pumpWidget(const SizedBox());
    });
  }

  for (final path in [
    SplashAnimation.mobileAsset,
    SplashAnimation.desktopAsset,
  ]) {
    testWidgets('$path matches the timeline in code and fills the screen', (
      tester,
    ) async {
      await tester.runAsync(() async {
        final c = await LottieComposition.fromBytes(
          File(path).readAsBytesSync(),
        );
        expect(c.warnings, isEmpty);
        expect(c.duration.inMilliseconds, closeTo(5800, 20));
        expect(c.endFrame, closeTo(SplashAnimation.totalFrames, .1));
        expect(c.getMarker('idle')!.startFrame, SplashAnimation.introFrames);
        final size = path == SplashAnimation.mobileAsset
            ? SplashAnimation.mobileSize
            : SplashAnimation.desktopSize;
        expect(c.bounds.width, size.width);
        expect(c.bounds.height, size.height);
        final recorder = ui.PictureRecorder();
        LottieDrawable(c)
          ..setProgress(
            SplashAnimation.introFrames / SplashAnimation.totalFrames,
          )
          ..draw(Canvas(recorder), Offset.zero & size / 4);
        final image = await recorder.endRecording().toImage(
          size.width ~/ 4,
          size.height ~/ 4,
        );
        final px = (await image.toByteData())!;
        for (var i = 3; i < px.lengthInBytes; i += 4) {
          if (px.getUint8(i) != 255) fail('transparent pixel at ${i ~/ 4}');
        }
        final out = Platform.environment['SPLASH_OUT'];
        if (out != null) {
          final png = await image.toByteData(format: ui.ImageByteFormat.png);
          File(
            '$out/${path.split('/').last}.png',
          ).writeAsBytesSync(png!.buffer.asUint8List());
        }
      });
    });
  }
}
