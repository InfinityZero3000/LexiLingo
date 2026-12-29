import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/navigation/deferred_library.dart';
import 'package:lexilingo_app/core/navigation/deferred_page.dart';
import 'package:lexilingo_app/core/navigation/deferred_prefetch.dart';

void main() {
  Widget host(DeferredLibraryLoader load) => MaterialApp(
    home: DeferredPage(
      retryDelay: Duration.zero,
      loadLibrary: load,
      builder: (_) => const Scaffold(body: Text('loaded page')),
    ),
  );

  testWidgets('shows a loading state, then the page', (tester) async {
    final gate = Completer<void>();
    await tester.pumpWidget(host(() => gate.future));

    expect(find.text('loaded page'), findsNothing);

    gate.complete();
    await tester.pumpAndSettle();

    expect(find.text('loaded page'), findsOneWidget);
  });

  testWidgets('a library that has loaded is built in the same frame', (
    tester,
  ) async {
    final library = DeferredLibrary(() async {});
    var settled = 0;
    Widget page() => MaterialApp(
      home: DeferredPage(
        key: UniqueKey(),
        library: library,
        placeholder: const Text('splash'),
        onSettled: () => settled++,
        builder: (_) => const Text('loaded page'),
      ),
    );

    await tester.pumpWidget(page());
    expect(find.text('splash'), findsOneWidget);
    expect(settled, 0);
    await tester.pumpAndSettle();
    expect(find.text('loaded page'), findsOneWidget);
    expect(settled, 1);

    await tester.pumpWidget(page());
    expect(find.text('loaded page'), findsOneWidget);
    expect(settled, 2);
  });

  testWidgets('a library that cannot load also settles, with the error page', (
    tester,
  ) async {
    var settled = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: DeferredPage(
          retryDelay: Duration.zero,
          library: DeferredLibrary(() async => throw Exception('offline')),
          placeholder: const Text('splash'),
          onSettled: () => settled++,
          builder: (_) => const Text('loaded page'),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(settled, 1);
    expect(find.text('splash'), findsNothing);
    expect(find.text('common.tryAgain'), findsOneWidget);
    expect(find.byType(AppBar), findsNothing, reason: 'nothing to go back to');
  });

  testWidgets('a first failure is retried once on its own', (tester) async {
    var calls = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: DeferredPage(
          retryDelay: Duration.zero,
          loadLibrary: () async {
            calls++;
            if (calls == 1) throw Exception('chunk fetch failed');
          },
          builder: (_) => const Scaffold(body: Text('loaded page')),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(calls, 2);
    expect(find.text('loaded page'), findsOneWidget);
  });

  testWidgets(
    'off the web a persistent failure is a network error with retry',
    (tester) async {
      var calls = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: DeferredPage(
            retryDelay: Duration.zero,
            offerReload: false,
            loadLibrary: () async {
              calls++;
              if (calls <= 2) throw Exception('socket closed');
            },
            builder: (_) => const Scaffold(body: Text('loaded page')),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(calls, 2);
      expect(find.text('errors.networkRetry'), findsOneWidget);
      expect(find.text('errors.appUpdatedReload'), findsNothing);
      expect(find.text('home.reload'), findsNothing);

      await tester.tap(find.text('common.tryAgain'));
      await tester.pumpAndSettle();

      expect(calls, 3);
      expect(find.text('loaded page'), findsOneWidget);
    },
  );

  testWidgets('on the web a persistent failure says the app was updated', (
    tester,
  ) async {
    var calls = 0;
    var reloads = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: DeferredPage(
          retryDelay: Duration.zero,
          loadLibrary: () async {
            calls++;
            throw Exception('hash mismatch');
          },
          builder: (_) => const Text('loaded page'),
          offerReload: true,
          onReload: () => reloads++,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(calls, 2, reason: 'one automatic retry, then the message');
    expect(find.text('errors.appUpdatedReload'), findsOneWidget);
    expect(find.text('errors.networkRetry'), findsNothing);

    await tester.tap(find.text('home.reload'));
    expect(reloads, 1);

    await tester.tap(find.text('common.tryAgain'));
    await tester.pumpAndSettle();
    expect(calls, 3);
  });

  test('classifies chunk and network failures', () {
    expect(
      classifyDeferredFailure(
        Exception('Loading deferred library x failed'),
        isWeb: false,
      ),
      DeferredFailure.chunk,
    );
    expect(
      classifyDeferredFailure(Exception('anything'), isWeb: true),
      DeferredFailure.chunk,
    );
    expect(
      classifyDeferredFailure(Exception('anything'), isWeb: false),
      DeferredFailure.network,
    );
  });

  testWidgets(
    'prefetch waits for animations, stops at sign-out, and ignores failed chunks',
    (tester) async {
      final loaded = <String>[];
      final animation = AnimationController(
        vsync: tester,
        duration: const Duration(milliseconds: 500),
      );
      addTearDown(animation.dispose);

      await tester.runAsync(() async {
        prefetchDeferredFeatures(
          isSignedIn: () => false,
          delay: Duration.zero,
          loaders: [() async => loaded.add('signed-out')],
        );
        await Future<void>.delayed(const Duration(milliseconds: 20));
        expect(loaded, isEmpty);

        animation.repeat();
        var signedIn = true;
        prefetchDeferredFeatures(
          isSignedIn: () => signedIn,
          delay: Duration.zero,
          loaders: [() async => loaded.add('signed-out-while-queued')],
        );
        await Future<void>.delayed(const Duration(milliseconds: 20));
        expect(loaded, isEmpty);
        signedIn = false;
        animation.stop();
        await Future<void>.delayed(const Duration(milliseconds: 20));
        expect(
          loaded,
          isEmpty,
          reason: 'sign-out cancels an already queued load',
        );

        animation.repeat();
        signedIn = true;
        final firstLoaded = Completer<void>();
        prefetchDeferredFeatures(
          isSignedIn: () => signedIn,
          delay: Duration.zero,
          loaders: [
            () async {
              loaded.add('first');
              signedIn = false;
              firstLoaded.complete();
            },
            () async => loaded.add('after-sign-out'),
          ],
        );
        await Future<void>.delayed(const Duration(milliseconds: 20));
        expect(animation.isAnimating, isTrue);
        expect(loaded, isEmpty, reason: 'speculative chunks wait for idle');

        animation.stop();
        await firstLoaded.future.timeout(const Duration(seconds: 2));
        await Future<void>.delayed(Duration.zero);
        expect(loaded, [
          'first',
        ], reason: 'sign-out skips the remaining chunks');

        final finished = Completer<void>();
        prefetchDeferredFeatures(
          isSignedIn: () => true,
          delay: Duration.zero,
          loaders: [
            () async => throw Exception('offline'),
            () async {
              loaded.add('after-failure');
              finished.complete();
            },
          ],
        );
        await finished.future.timeout(const Duration(seconds: 2));
        expect(loaded, ['first', 'after-failure']);
      });
    },
  );
}
