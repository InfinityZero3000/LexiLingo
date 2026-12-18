import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/session_complete_screen.dart';
import 'package:provider/provider.dart';

class _Streak extends Fake with ChangeNotifier implements StreakProvider {
  @override
  Future<bool> updateStreak() async => false;

  @override
  bool get milestoneJustReached => false;
}

void main() {
  testWidgets('one vocabulary stage with final results on the first reduced frame', (tester) async {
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
  });
}
