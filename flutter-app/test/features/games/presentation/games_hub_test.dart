import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/games_hub_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/daily_challenge_card.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_card.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Strings extends AssetLoader {
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Games extends Fake implements GamesRepository {
  int profiles = 0;
  Completer<XPProfile>? pending;
  int boards = 0;

  @override
  Future<XPProfile> getXPProfile() async {
    profiles++;
    if (pending != null) return pending!.future;
    return const XPProfile(
      userId: 'u1',
      totalXp: 1450,
      numericLevel: 4,
      xpForNextLevel: 800,
      currentXpInLevel: 549,
      streakDays: 42,
    );
  }

  @override
  Future<Map<String, dynamic>> getLeaderboard({int limit = 20}) async {
    boards++;
    return {
      'entries': [
        {
          'rank': 1,
          'username': 'Long leaderboard username',
          'weekly_xp': 12345,
        },
      ],
    };
  }
}

class _Progress extends Fake implements ProgressRepository {
  List<DailyChallengeEntity> quests = [];
  final claims = <String>[];
  late final claimed = Completer<void>();

  @override
  Future<Either<Failure, DailyChallengesResponse>> getDailyChallenges() async =>
      Right(
        DailyChallengesResponse(
          date: '2026-01-01',
          challenges: quests,
          totalCompleted: quests.where((q) => q.isCompleted).length,
          totalChallenges: quests.length,
          bonusXp: 50,
        ),
      );

  @override
  Future<Either<Failure, Map<String, dynamic>>> claimChallengeReward(
    String challengeId,
  ) async {
    claims.add(challengeId);
    await claimed.future;
    return const Right({});
  }
}

DailyChallengeEntity _quest(
  String id, {
  bool ready = false,
  bool claimed = false,
}) => DailyChallengeEntity(
  id: id,
  title: id,
  description: id,
  category: 'skill',
  icon: 'star',
  current: ready ? 10 : 4,
  target: 10,
  xpReward: 35,
  isCompleted: ready,
  isClaimed: claimed,
  expiresAt: DateTime(2030),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  late _Games games;
  late _Progress progress;
  setUp(() {
    games = _Games();
    progress = _Progress();
  });

  Future<void> pumpHub(
    WidgetTester tester, {
    double width = 1440,
    double scale = 1,
    ThemeData? theme,
  }) async {
    tester.view.physicalSize = Size(width, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      EasyLocalization(
        path: 'assets/i18n',
        assetLoader: _Strings(),
        supportedLocales: const [Locale('en')],
        startLocale: const Locale('en'),
        child: Builder(
          builder: (context) => MultiProvider(
            providers: [
              ChangeNotifierProvider(
                create: (_) => GamesProvider(repository: games),
              ),
              ChangeNotifierProvider(
                create: (_) => DailyChallengesProvider(repository: progress),
              ),
            ],
            child: MaterialApp(
              theme: theme,
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(
                  context,
                ).copyWith(textScaler: TextScaler.linear(scale)),
                child: child!,
              ),
              home: const GamesHubScreen(),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  for (final brightness in Brightness.values) {
    testWidgets('XP panel follows $brightness and keeps level progress', (
      tester,
    ) async {
      final theme = ThemeData(
        brightness: brightness,
        colorSchemeSeed: Colors.teal,
      );
      await pumpHub(tester, theme: theme);
      final panel = find
          .ancestor(
            of: find.byIcon(Icons.sports_esports_rounded),
            matching: find.byType(Material),
          )
          .first;
      expect(tester.widget<Material>(panel).color, theme.colorScheme.surface);
      final bar = tester.widget<LinearProgressIndicator>(
        find.descendant(
          of: panel,
          matching: find.byType(LinearProgressIndicator),
        ),
      );
      expect(bar.value, 549 / 800);
      expect(bar.color, theme.colorScheme.primary);
      expect(bar.backgroundColor, theme.colorScheme.primaryContainer);
    });
  }

  testWidgets('320px at 200% text stacks all games and keeps CEFR selectable', (
    tester,
  ) async {
    progress.quests = [_quest('grammar_drill')];
    await pumpHub(tester, width: 320, scale: 2);
    final cards = find.byType(GameCard);
    expect(cards, findsNWidgets(GameType.values.length));
    expect(
      tester.getTopLeft(cards.at(1)).dy,
      greaterThan(tester.getBottomLeft(cards.first).dy),
    );
    expect(find.text('4/10'), findsOneWidget);
    await tester.ensureVisible(find.text('C2'));
    await tester.tap(find.text('C2'));
    await tester.pumpAndSettle();
    expect(
      tester.element(cards.first).read<GamesProvider>().selectedLevel,
      'C2',
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('empty challenges never advertise an unearned daily bonus', (
    tester,
  ) async {
    await pumpHub(tester);
    expect(find.byType(DailyChallengeCard), findsNothing);
    expect(find.text('+50 XP'), findsNothing);
    expect(
      tester
          .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
          .value,
      549 / 800,
    );
  });

  testWidgets(
    'desktop prioritizes an unclaimed reward and accepts one tap while pending',
    (tester) async {
      final drill = _quest('grammar_drill');
      progress.quests = [
        drill,
        _quest('listening_drill', ready: true, claimed: true),
        _quest('earn_xp', ready: true),
      ];
      await pumpHub(tester);
      final panel = find.byType(DailyChallengeCard);
      expect(
        tester.getTopLeft(panel).dx,
        greaterThan(tester.getTopRight(find.text('C2')).dx),
      );
      final claim = find.byIcon(Icons.redeem_rounded);
      await tester.tap(claim);
      await tester.tap(claim);
      await tester.pump();
      expect(progress.claims, ['earn_xp']);
      progress.quests = [drill];
      progress.claimed.complete();
      await tester.pumpAndSettle();
      expect(tester.widget<DailyChallengeCard>(panel).challenge.id, drill.id);
      expect(games.profiles, 2);
      expect(games.boards, 2);
      expect(tester.takeException(), isNull);
    },
  );

  test(
    'a late XP refresh cannot replace gameplay with a loading error',
    () async {
      final state = GamesProvider(repository: games);
      games.pending = Completer<XPProfile>();
      final request = state.loadXPProfile();
      expect(state.isLoading, isFalse);
      games.pending!.completeError(TimeoutException('offline'));
      await request;
      expect(state.error, isNull);
      expect(state.xpProfileError, isNotNull);
      state.reset();
      expect(state.xpProfileError, isNull);
      state.dispose();
    },
  );
}
