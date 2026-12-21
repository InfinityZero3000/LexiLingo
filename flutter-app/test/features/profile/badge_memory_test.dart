import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/badge_generator.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/recent_badges_section.dart';
import 'package:provider/provider.dart';

const _badge = AchievementEntity(
  id: 'week_warrior',
  name: 'Week warrior',
  description: '',
  conditionType: 'streak',
  conditionValue: 7,
  category: 'streak',
  xpReward: 0,
  gemsReward: 0,
  rarity: 'common',
);

class _Profile extends ChangeNotifier implements ProfileProvider {
  @override
  bool get isLoadingBadges => false;

  @override
  String? get badgesError => null;

  @override
  final List<UserAchievementEntity> unlockedBadges;

  _Profile(bool includeGenerated)
    : unlockedBadges = [
        UserAchievementEntity(
          achievement: _badge,
          id: 'award',
          unlockedAt: DateTime(2026),
          progress: 7,
        ),
        if (includeGenerated)
          UserAchievementEntity(
            achievement: const AchievementEntity(
              id: 'not_mapped',
              name: 'Generated',
              description: '',
              conditionType: 'quiz',
              conditionValue: 1,
              category: 'quiz',
              xpReward: 0,
              gemsReward: 0,
              rarity: 'common',
            ),
            id: 'generated',
            unlockedAt: DateTime(2026),
            progress: 1,
          ),
      ];

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _host({bool reduced = false, bool includeGenerated = false}) =>
    MaterialApp(
      home: Scaffold(
        body: ChangeNotifierProvider<ProfileProvider>(
          create: (_) => _Profile(includeGenerated),
          child: MediaQuery(
            data: MediaQueryData(
              size: const Size(800, 600),
              devicePixelRatio: 3,
              disableAnimations: reduced,
            ),
            child: const RecentBadgesSection(),
          ),
        ),
      ),
    );

void main() {
  testWidgets(
    'grid and profile thumbnails share a decode but details keep full art',
    (tester) async {
      Future<ImageProvider> image(double size, double dpr) async {
        await tester.pumpWidget(
          MaterialApp(
            home: MediaQuery(
              data: MediaQueryData(devicePixelRatio: dpr),
              child: Center(
                child: AchievementBadge(
                  achievement: _badge,
                  size: size,
                  isUnlocked: true,
                ),
              ),
            ),
          ),
        );
        return tester.widget<Image>(find.byType(Image)).image;
      }

      final grid = await image(50, 3);
      expect((grid as ResizeImage).width, 288);
      expect(await image(72, 3), grid);
      expect(await image(96, 3), grid);
      expect((await image(50, 1.5) as ResizeImage).width, 144);
      expect(
        await image(100, 3),
        const AssetImage('assets/badges/streak7.png'),
      );
      expect(await image(64, 5), isA<AssetImage>());
    },
  );

  testWidgets('one badge image paints the sweep and the shader then leaves', (
    tester,
  ) async {
    await tester.pumpWidget(_host(includeGenerated: true));
    final original = tester.state(find.byType(Image));
    final generated = tester.state(find.byType(GeneratedBadge));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(tester.state(find.byType(Image)), same(original));
    expect(tester.state(find.byType(GeneratedBadge)), same(generated));
    expect(find.byType(Image), findsOneWidget);
    expect(
      tester.widget<ShaderMask>(find.byType(ShaderMask)).blendMode,
      BlendMode.srcATop,
    );
    await tester.pump(const Duration(milliseconds: 1700));
    expect(tester.state(find.byType(Image)), same(original));
    expect(tester.state(find.byType(GeneratedBadge)), same(generated));
    expect(find.byType(ShaderMask), findsNothing);
    expect(find.byType(Image), findsOneWidget);
    expect(tester.binding.transientCallbackCount, 0);
  });

  testWidgets('enabling reduced motion during a sweep stops the ticker', (
    tester,
  ) async {
    await tester.pumpWidget(_host());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.byType(ShaderMask), findsOneWidget);
    await tester.pumpWidget(_host(reduced: true));
    await tester.pump();
    expect(find.byType(ShaderMask), findsNothing);
    expect(find.byType(Image), findsOneWidget);
    expect(tester.binding.transientCallbackCount, 0);
    await tester.pumpWidget(const SizedBox());
    expect(tester.takeException(), isNull);
  });

  testWidgets('the sweep repeats only while the showcase is on screen', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ChangeNotifierProvider<ProfileProvider>(
            create: (_) => _Profile(false),
            child: const SingleChildScrollView(
              child: Column(
                children: [
                  SizedBox(height: 900),
                  RecentBadgesSection(),
                  SizedBox(height: 900),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(ShaderMask), findsNothing);

    Future<void> scrollTo(double offset) async {
      tester
          .state<ScrollableState>(find.byType(Scrollable))
          .position
          .jumpTo(offset);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
    }

    await scrollTo(700);
    expect(find.byType(ShaderMask), findsOneWidget);
    await tester.pumpAndSettle();
    expect(find.byType(ShaderMask), findsNothing);

    // Settled at 1.9 s; the next sweep starts 3 s after the first.
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(milliseconds: 400));
    expect(find.byType(ShaderMask), findsOneWidget);
    await tester.pumpAndSettle();

    await scrollTo(0);
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 7));
    expect(find.byType(ShaderMask), findsNothing);
    expect(tester.binding.transientCallbackCount, 0);
  });
}
