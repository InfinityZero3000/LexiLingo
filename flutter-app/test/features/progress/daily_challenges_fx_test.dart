import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/daily_challenges_widget.dart';
import 'package:provider/provider.dart';

class _Repository extends Fake implements ProgressRepository {}

class _Level extends Fake with ChangeNotifier implements LevelProvider {
  @override
  int totalXp = 0;

  @override
  void updateLevel(int totalXP) => totalXp = totalXP;

  @override
  Future<void> fetchLevelFull({Duration? maxAge}) async {}
}

class _Quests extends DailyChallengesProvider {
  _Quests() : super(repository: _Repository());

  bool accept = false;
  final claimed = <String>{};

  @override
  bool bonusClaimed = false;

  @override
  List<DailyChallengeEntity> challenges = [];

  void show(Map<String, int> steps) {
    challenges = [
      for (final row in steps.entries)
        DailyChallengeEntity(
          id: row.key,
          title: row.key,
          description: 'Practice',
          icon: '',
          category: 'lesson',
          target: 2,
          current: row.value,
          xpReward: 10,
          isCompleted: row.value == 2,
          expiresAt: DateTime(2030),
        ),
    ];
    notifyListeners();
  }

  @override
  int get completedCount => challenges.where((c) => c.isCompleted).length;
  @override
  int get totalChallenges => challenges.length;
  @override
  bool get allCompleted => completedCount == totalChallenges;
  @override
  int get bonusXp => 30;
  @override
  int get xpEarned => completedCount * 10;
  @override
  double get progress => completedCount / totalChallenges;
  @override
  Future<void> loadChallenges({Duration? maxAge}) async => notifyListeners();
  @override
  bool isRewardClaimed(String challengeId) => claimed.contains(challengeId);

  @override
  Future<bool> claimReward(String challengeId) async {
    if (accept) claimed.add(challengeId);
    notifyListeners();
    return accept;
  }

  @override
  Future<bool> claimBonus() async {
    bonusClaimed = accept;
    notifyListeners();
    return accept;
  }
}

void main() {
  late _Quests quests;
  late _Level level;
  setUp(() {
    EasyLocalization.logger.enableLevels = [];
    quests = _Quests();
    level = _Level();
  });
  tearDown(() => quests.dispose());

  Widget app({bool reduced = false, bool home = false}) => MaterialApp(
    home: MediaQuery(
      data: MediaQueryData(
        size: const Size(800, 600),
        disableAnimations: reduced,
      ),
      child: Scaffold(
        body: ChangeNotifierProvider<LevelProvider>.value(
          value: level,
          child: ChangeNotifierProvider<DailyChallengesProvider>.value(
            value: quests,
            child: home
                ? const DailyChallengesCard()
                : DailyChallengesSheet(provider: quests),
          ),
        ),
      ),
    ),
  );

  Iterable<Object> events(WidgetTester tester) => tester
      .widgetList<FxBurst>(find.byType(FxBurst))
      .map((burst) => burst.eventId)
      .whereType<Object>();

  testWidgets('completion follows the id once and the trophy owns the last burst',
      (tester) async {
    quests.show({'a': 1, 'b': 0});
    await tester.pumpWidget(app());
    quests.show({'b': 0, 'a': 2});
    await tester.pump();
    expect(events(tester), ['quest:a:complete']);
    expect(FxFrameMonitor.instance.activeEffects, 3);
    await tester.pumpAndSettle();
    quests.show({'a': 2, 'b': 0});
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 0);
    quests.show({'a': 2, 'b': 2});
    await tester.pump();
    expect(events(tester), isNot(contains('quest:b:complete')));
    final trophy = tester.widgetList<FxBurst>(find.byType(FxBurst))
        .singleWhere((fx) => fx.kind == FxKind.milestone);
    expect((trophy.child as FxPop).strength, .28);
    expect(trophy.priority, FxMilestonePriority.questBonus);
    expect(trophy.eventId, 'quest:bonus:complete');
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpWidget(const SizedBox());
    expect(FxFrameMonitor.instance.activeEffects, 0);
    await tester.pumpWidget(app());
    expect(events(tester), isEmpty);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('rejection nudges only, confirmed claim pops the check', (tester) async {
    quests.show({'a': 2, 'b': 1});
    await tester.pumpWidget(app());
    await tester.tap(find.byType(FilledButton));
    await tester.pump();
    expect(tester.widget<FxNudge>(find.byType(FxNudge)).eventId, 1);
    expect(events(tester), isEmpty);
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
    quests.accept = true;
    await tester.tap(find.byType(FilledButton));
    await tester.pump();
    expect(events(tester), ['quest:a:claim']);
    expect(find.byIcon(Icons.check_rounded), findsOneWidget);
    expect(level.totalXp, 10);
    await tester.pumpAndSettle();
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('bonus counts awarded XP only after confirmation', (tester) async {
    quests.show({'a': 2});
    await tester.pumpWidget(app());
    expect(events(tester), isEmpty);
    await tester.tap(find.byType(FilledButton).last);
    await tester.pumpAndSettle();
    expect(events(tester), isEmpty);
    quests.accept = true;
    await tester.tap(find.byType(FilledButton).last);
    await tester.pump();
    expect(events(tester), ['quest:bonus:claim']);
    expect(tester.widget<FxCount>(find.byType(FxCount)).value, 30);
    expect(level.totalXp, 30);
    expect(FxFrameMonitor.instance.activeEffects, 2);
    await tester.pumpAndSettle();
  });

  testWidgets('reduced completion is final on the first frame', (tester) async {
    quests.show({'a': 1});
    await tester.pumpWidget(app(reduced: true));
    quests.show({'a': 2});
    await tester.pump();
    expect(find.text('2/2'), findsOneWidget);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('home check, count and fill play only on change', (tester) async {
    quests.show({'a': 1});
    await tester.pumpWidget(app(home: true));
    expect(FxFrameMonitor.instance.activeEffects, 0);
    quests.show({'a': 2});
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 3);
    await tester.pumpAndSettle();
    expect(find.text('+10 XP'), findsOneWidget);
    expect(events(tester), isEmpty);
  });
}
