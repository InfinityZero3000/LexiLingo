import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/session_complete_screen.dart';
import 'package:provider/provider.dart';

class _Streak extends Fake with ChangeNotifier implements StreakProvider {
  @override
  Future<bool> updateStreak() async {
    updates++;
    return false;
  }

  int updates = 0;

  @override
  bool get milestoneJustReached => false;
}

void main() {
  testWidgets(
    'one vocabulary stage with final results on the first reduced frame',
    (tester) async {
      final session = ReviewSessionEntity(
        cards: const [],
        startedAt: DateTime(2026),
        totalCards: 10,
        reviewedCards: 10,
        correctCount: 9,
        totalXpEarned: 50,
      );
      await tester.pumpWidget(
        ChangeNotifierProvider<StreakProvider>.value(
          value: _Streak(),
          child: MaterialApp(
            home: MediaQuery(
              data: const MediaQueryData(disableAnimations: true),
              child: SessionCompleteScreen(session: session, isQuiz: true),
            ),
          ),
        ),
      );
      expect(find.byType(FxCelebrationStage), findsOneWidget);
      expect(find.byType(FxCount), findsNWidgets(3));
      expect(find.text('10'), findsOneWidget);
      expect(find.text('9'), findsOneWidget);
      expect(find.text('+50'), findsOneWidget);
      expect(tester.hasRunningAnimations, isFalse);
    },
  );
  for (final quiz in [false, true]) {
    testWidgets(
      '${quiz ? "quiz" : "flashcard"} completion resizes without replaying progress',
      (tester) async {
        tester.view.devicePixelRatio = 1;
        tester.view.physicalSize = const Size(1320, 880);
        addTearDown(tester.view.reset);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        final streak = _Streak();
        final session = ReviewSessionEntity(
          cards: const [],
          startedAt: DateTime(2026),
          completedAt: DateTime(2026).add(const Duration(seconds: 94)),
          totalCards: 10,
          reviewedCards: quiz ? 8 : 10,
          correctCount: 7,
          totalXpEarned: 50,
        );
        await tester.pumpWidget(
          ChangeNotifierProvider<StreakProvider>.value(
            value: streak,
            child: MaterialApp(
              home: const Scaffold(body: Text('Library')),
              initialRoute: '/summary',
              routes: {
                '/summary': (context) => SessionCompleteScreen(
                  session: session,
                  isQuiz: quiz,
                  completedDeck: true,
                ),
              },
            ),
          ),
        );
        await tester.pumpAndSettle();
        final stage = find.byType(FxCelebrationStage);
        final stats = find.byType(ReviewSessionStats);
        final original = tester.element(stage);
        final counters = tester.elementList(find.byType(FxCount)).toList();
        expect(counters, hasLength(quiz ? 3 : 2));
        expect(
          tester.getTopRight(stage).dx,
          lessThan(tester.getTopLeft(stats).dx),
        );
        expect(
          find.byIcon(Icons.style_rounded),
          quiz ? findsNothing : findsOneWidget,
        );
        expect(
          find.text('flashcard.correctAnswers'),
          quiz ? findsOneWidget : findsNothing,
        );
        expect(
          find.text('flashcard.accuracySubtitle'),
          quiz ? findsOneWidget : findsNothing,
        );
        expect(find.text('7'), quiz ? findsOneWidget : findsNothing);
        expect(find.text('1m 34s'), findsOneWidget);
        for (final size in [const Size(844, 390), const Size(320, 568)]) {
          tester.view.physicalSize = size;
          tester.platformDispatcher.textScaleFactorTestValue = size.width == 320
              ? 2
              : 1;
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          expect(
            tester.getBottomLeft(stage).dy,
            lessThan(tester.getTopLeft(stats).dy),
          );
          expect(tester.element(stage), same(original));
          expect(
            tester.elementList(find.byType(FxCount)),
            orderedEquals(counters),
          );
          expect(find.text(quiz ? '8' : '10'), findsOneWidget);
          expect(find.text('+50'), findsOneWidget);
          expect(streak.updates, 1);
        }
        final done = find.text('common.done');
        await tester.ensureVisible(done);
        await tester.pumpAndSettle();
        await tester.tap(done);
        await tester.pumpAndSettle();
        expect(find.text('Library'), findsOneWidget);
        expect(stage, findsNothing);
      },
    );
  }
}
