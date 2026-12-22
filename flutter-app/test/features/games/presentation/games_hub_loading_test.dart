import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/games_hub_screen.dart';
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
  Completer<void>? gate;

  @override
  Future<XPProfile> getXPProfile() async {
    await gate?.future;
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
    await gate?.future;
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
  Completer<void>? gate;

  @override
  Future<Either<Failure, DailyChallengesResponse>> getDailyChallenges() async {
    await gate?.future;
    // Nothing here is a game quest, so the hub shows no quest card.
    return Right(
      DailyChallengesResponse(
        date: '2026-01-01',
        challenges: [
          DailyChallengeEntity(
            id: 'read',
            title: 'Read',
            description: 'Read',
            category: 'read_minutes',
            icon: 'star',
            current: 0,
            target: 10,
            xpReward: 35,
            isCompleted: false,
            isClaimed: false,
            expiresAt: DateTime(2030),
          ),
        ],
        totalCompleted: 0,
        totalChallenges: 1,
        bonusXp: 50,
      ),
    );
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  late _Games games;
  late _Progress progress;

  Future<void> pumpHub(WidgetTester tester) async {
    // Still one column; the wide test font would wrap the XP line on a phone.
    tester.view.physicalSize = const Size(800, 1600);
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
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              home: const GamesHubScreen(),
            ),
          ),
        ),
      ),
    );
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  double difficultyTop(WidgetTester tester) =>
      tester.getTopLeft(find.text('gamesHub.difficultyLabel'.tr())).dy;

  setUp(() {
    games = _Games();
    progress = _Progress();
  });

  testWidgets('the XP placeholder takes the room of the real panel', (
    tester,
  ) async {
    games.gate = Completer();
    await pumpHub(tester);
    expect(find.byType(SkeletonPanel), findsOneWidget);
    expect(find.byType(SkeletonRow), findsNWidgets(5));
    final loading = difficultyTop(tester);

    games.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.byType(SkeletonPanel), findsNothing);
    expect(find.byType(SkeletonRow), findsNothing);
    expect(difficultyTop(tester), closeTo(loading, 4));
  });

  testWidgets('a reload without game quests does not move the page', (
    tester,
  ) async {
    await pumpHub(tester);
    await tester.pumpAndSettle();
    final before = difficultyTop(tester);

    progress.gate = Completer();
    games.gate = Completer();
    await tester.tap(find.byIcon(Icons.refresh_rounded));
    await tester.pump(const Duration(milliseconds: 100));
    expect(difficultyTop(tester), before);
    expect(find.byType(SkeletonPanel), findsNothing);

    progress.gate!.complete();
    games.gate!.complete();
    await tester.pumpAndSettle();
    expect(difficultyTop(tester), before);
  });
}
