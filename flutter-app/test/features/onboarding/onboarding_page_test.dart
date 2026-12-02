import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/onboarding_page.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => EasyLocalization.logger.enableLevels = []);

  Future<void> pump(
    WidgetTester tester, {
    required Future<void> Function(OnboardingAnswers) onComplete,
    Future<String?> Function()? placement,
    int stepsBefore = 2,
    Size size = const Size(390, 844),
    double textScale = 1,
    Brightness brightness = Brightness.light,
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(brightness: brightness),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!,
        ),
        home: OnboardingPage(
          stepsBefore: stepsBefore,
          onComplete: onComplete,
          onTakePlacementTest: placement,
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  Future<void> tapText(WidgetTester tester, String text) async {
    if (find.text(text).evaluate().isEmpty) {
      await tester.scrollUntilVisible(
        find.text(text),
        100,
        scrollable: find.byType(Scrollable).first,
      );
    }
    final finder = find.text(text).first;
    final screen = tester.view.physicalSize;
    // A tall option can sit half under the pinned footer: scroll until its
    // centre is on screen above it.
    for (var i = 0; i < 20; i++) {
      final center = tester.getCenter(finder);
      final footer = find.byType(FilledButton).evaluate().isEmpty
          ? screen.height
          : tester.getTopLeft(find.byType(FilledButton).last).dy;
      final isFooter = find
          .ancestor(of: finder, matching: find.byType(FilledButton))
          .evaluate()
          .isNotEmpty;
      if (isFooter || center.dy < footer - 8) break;
      await tester.drag(find.byType(Scrollable).first, const Offset(0, -80));
      await tester.pump();
    }
    await tester.tap(finder);
    await tester.pumpAndSettle();
  }

  Future<void> goToChoice(WidgetTester tester) async {
    await tapText(tester, 'onboarding.goalCareer');
    for (var i = 0; i < 5; i++) {
      await tapText(tester, 'onboarding.continueBtn');
    }
  }

  testWidgets('counts from the steps already answered, 3/7 to 7/7', (
    tester,
  ) async {
    await pump(tester, onComplete: (_) async {});

    expect(find.text('3/7'), findsOneWidget);
    await tapText(tester, 'onboarding.goalCareer');
    await tapText(tester, 'onboarding.continueBtn');
    expect(find.text('4/7'), findsOneWidget);
  });

  testWidgets('Continue is disabled until a goal is picked', (tester) async {
    await pump(tester, onComplete: (_) async {});

    final button = find.widgetWithText(FilledButton, 'onboarding.continueBtn');
    expect(tester.widget<FilledButton>(button).onPressed, isNull);
    await tapText(tester, 'onboardingSurvey.goalStudyAbroad');
    expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
  });

  testWidgets('back returns to the previous step and keeps the answer', (
    tester,
  ) async {
    await pump(tester, onComplete: (_) async {});

    expect(find.byTooltip('common.back'), findsNothing);
    await tapText(tester, 'onboarding.goalTravel');
    await tapText(tester, 'onboarding.continueBtn');
    expect(find.text('4/7'), findsOneWidget);

    await tester.tap(find.byTooltip('common.back'));
    await tester.pumpAndSettle();

    expect(find.text('3/7'), findsOneWidget);
    final button = find.widgetWithText(FilledButton, 'onboarding.continueBtn');
    expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
  });

  testWidgets('skippable steps skip and send nothing for them', (tester) async {
    OnboardingAnswers? answers;
    await pump(tester, onComplete: (a) async => answers = a);

    await tapText(tester, 'onboarding.goalCareer');
    await tapText(tester, 'onboarding.continueBtn');
    for (var i = 0; i < 4; i++) {
      await tapText(tester, 'common.skip');
    }
    expect(find.text('onboardingSurvey.pathTitle'), findsOneWidget);
    await tapText(tester, 'onboardingSurvey.pathSelf');
    await tapText(tester, 'onboardingSurvey.pathStartAt');

    final json = answers!.toJson();
    expect(json['goal'], 'career');
    expect(json.containsKey('interest'), isFalse);
    expect(json['level'], 'A1');
    final profile = json['onboarding_profile'] as Map<String, dynamic>;
    expect(profile.containsKey('daily_minutes'), isFalse);
    expect(profile['priority_skills'], isEmpty);
  });

  testWidgets('every answer reaches the payload', (tester) async {
    OnboardingAnswers? answers;
    await pump(tester, onComplete: (a) async => answers = a);

    await tapText(tester, 'onboardingSurvey.goalStudyAbroad');
    await tapText(tester, 'onboarding.continueBtn');

    await tapText(tester, 'onboardingSurvey.topicMusic');
    await tapText(tester, 'onboardingSurvey.topicFood');
    await tapText(tester, 'onboarding.continueBtn');

    await tapText(tester, 'onboardingSurvey.minutesPerDay');
    await tapText(tester, 'onboardingSurvey.reminderEvening');
    await tapText(tester, 'onboarding.continueBtn');

    await tapText(tester, 'onboardingSurvey.skillSpeaking');
    await tapText(tester, 'onboardingSurvey.skillWriting');
    await tapText(tester, 'onboarding.continueBtn');

    await tapText(tester, 'onboardingSurvey.expSome');
    await tapText(tester, 'onboardingSurvey.explainNative');
    await tapText(tester, 'onboarding.continueBtn');

    await tapText(tester, 'onboardingSurvey.pathSelf');
    expect(find.text('onboardingSurvey.pathStartAt'), findsOneWidget);
    await tapText(tester, 'onboardingSurvey.pathStartAt');

    expect(answers, isNotNull);
    expect(answers!.toJson(), {
      'goal': 'study_abroad',
      'interest': 'music',
      'lexi_reply_language': 'native',
      'onboarding_profile': {
        'version': 1,
        'interests': ['music', 'food'],
        'daily_minutes': 5,
        'reminder_time': '19:00',
        'priority_skills': ['speaking', 'writing'],
        'experience': 'some',
      },
      'level': 'B1',
    });
  });

  testWidgets('at most five interests can be picked', (tester) async {
    OnboardingAnswers? answers;
    await pump(tester, onComplete: (a) async => answers = a);
    await tapText(tester, 'onboarding.goalCareer');
    await tapText(tester, 'onboarding.continueBtn');

    for (final topic in [
      'Music',
      'Movies',
      'Technology',
      'Sports',
      'Food',
      'Gaming',
    ]) {
      await tapText(tester, 'onboardingSurvey.topic$topic');
    }
    await tapText(tester, 'onboarding.continueBtn');
    for (var i = 0; i < 3; i++) {
      await tapText(tester, 'common.skip');
    }
    await tapText(tester, 'onboardingSurvey.pathSelf');
    await tapText(tester, 'onboardingSurvey.pathStartAt');

    final profile = answers!.toJson()['onboarding_profile'] as Map;
    expect(profile['interests'], [
      'music',
      'movies',
      'technology',
      'sports',
      'food',
    ]);
  });

  testWidgets('the survey ends on a choice and starts nothing by itself', (
    tester,
  ) async {
    var completed = 0;
    await pump(
      tester,
      onComplete: (_) async => completed++,
      placement: () async => null,
    );

    await goToChoice(tester);

    expect(find.text('onboardingSurvey.pathPlacement'), findsOneWidget);
    expect(find.text('onboardingSurvey.pathSelf'), findsOneWidget);
    expect(find.text('onboarding.startLesson'), findsNothing);
    expect(completed, 0);
  });

  testWidgets('a placement test that is not finished completes nothing', (
    tester,
  ) async {
    var completed = 0;
    var opened = 0;
    await pump(
      tester,
      onComplete: (_) async => completed++,
      placement: () async {
        opened++;
        return null;
      },
    );
    await goToChoice(tester);

    await tapText(tester, 'onboardingSurvey.pathPlacement');

    expect(opened, 1);
    expect(completed, 0);
    expect(find.text('onboardingSurvey.pathPlacement'), findsOneWidget);
  });

  testWidgets('a finished placement test completes without sending a level', (
    tester,
  ) async {
    OnboardingAnswers? answers;
    await pump(
      tester,
      onComplete: (a) async => answers = a,
      placement: () async => 'B1',
    );
    await goToChoice(tester);

    await tapText(tester, 'onboardingSurvey.pathPlacement');

    expect(answers, isNotNull);
    expect(answers!.toJson().containsKey('level'), isFalse);
    expect(answers!.goal, 'career');
  });

  for (final dark in [false, true]) {
    testWidgets(
      '320px at 200% text, ${dark ? 'dark' : 'light'}: every step lays out',
      (tester) async {
        await pump(
          tester,
          onComplete: (_) async {},
          placement: () async => null,
          size: const Size(320, 640),
          textScale: 2,
          brightness: dark ? Brightness.dark : Brightness.light,
        );

        await tapText(tester, 'onboarding.goalCareer');
        expect(tester.takeException(), isNull);
        for (var i = 0; i < 5; i++) {
          await tapText(tester, 'onboarding.continueBtn');
          expect(tester.takeException(), isNull);
        }
        expect(find.text('onboardingSurvey.pathPlacement'), findsOneWidget);
        await tapText(tester, 'onboardingSurvey.pathSelf');
        expect(tester.takeException(), isNull);
        expect(find.text('onboardingSurvey.pathStartAt'), findsOneWidget);
      },
    );
  }

  testWidgets('tap targets are at least 44 tall', (tester) async {
    await pump(tester, onComplete: (_) async {});

    for (final label in ['onboarding.goalCareer', 'onboarding.continueBtn']) {
      final size = tester.getSize(
        find
            .ancestor(of: find.text(label), matching: find.byType(InkWell))
            .first,
      );
      expect(size.height, greaterThanOrEqualTo(44), reason: label);
    }
    await tapText(tester, 'onboarding.goalCareer');
    await tapText(tester, 'onboarding.continueBtn');
    expect(
      tester.getSize(find.byType(FilterChip).first).height,
      greaterThanOrEqualTo(44),
    );
  });
}
