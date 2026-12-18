import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_option_fx.dart';

void main() {
  testWidgets('correct option glows only after the verdict is revealed', (
    tester,
  ) async {
    Widget host(Object? id) => MaterialApp(
      home: Scaffold(
        body: AnswerOptionFx(
          eventId: id,
          isCorrect: true,
          child: const Text('my'),
        ),
      ),
    );
    BoxDecoration decoration() => tester
        .widgetList<AnimatedContainer>(find.byType(AnimatedContainer))
        .first
        .decoration! as BoxDecoration;

    await tester.pumpWidget(host(null));
    expect(decoration().boxShadow, isEmpty);
    await tester.pumpWidget(host('q:1'));
    await tester.pumpAndSettle();
    expect(decoration().boxShadow, isNotEmpty);
    expect(find.text('my'), findsOneWidget);
  });

  testWidgets('verdict sound waits half a second and respects staleness', (
    tester,
  ) async {
    SoundService.instance.lastRequested = null;
    var stale = false;
    final done = beatBeforeReveal(correct: true, stillCurrent: () => !stale);
    await tester.pump(const Duration(milliseconds: 400));
    expect(SoundService.instance.lastRequested, isNull);
    await tester.pump(const Duration(milliseconds: 150));
    expect(await done, isTrue);
    expect(SoundService.instance.lastRequested, endsWith('correct.wav'));

    SoundService.instance.lastRequested = null;
    stale = true;
    final dropped = beatBeforeReveal(correct: false, stillCurrent: () => !stale);
    await tester.pump(kAnswerRevealDelay);
    expect(await dropped, isFalse);
    expect(SoundService.instance.lastRequested, isNull);
  });
}
