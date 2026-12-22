import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/xp_boost_chip.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/streak_indicator.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_card.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/daily_challenge_card.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/daily_challenge_mapper.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_screen_factory.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart'
    as progress;
import 'package:lexilingo_app/features/progress/presentation/providers/daily_challenges_provider.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

class GamesHubScreen extends StatefulWidget {
  const GamesHubScreen({super.key});
  @override
  State<GamesHubScreen> createState() => _GamesHubScreenState();
}

class _GamesHubScreenState extends State<GamesHubScreen> {
  static const _levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
  bool _refreshing = false;
  bool _claiming = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _reload(passive: true);
    });
  }

  Future<void> _reload({bool passive = false}) async {
    if (_refreshing || _claiming) return;
    setState(() => _refreshing = true);
    final games = context.read<GamesProvider>();
    try {
      await Future.wait([
        games.loadXPProfile(),
        games.loadLeaderboard(),
        context.read<DailyChallengesProvider>().loadChallenges(
          maxAge: passive ? kPassiveReloadWindow : null,
        ),
      ]);
    } finally {
      if (mounted) setState(() => _refreshing = false);
    }
  }

  Future<void> _navigateToGame(BuildContext context, GameType gameType) async {
    // Overlap the selected game's first requests with route and question loading.
    final types = gamePowerUpsFor(gameType);
    const skip = ShopItemEntity.effectSkipToken;
    ItemActivation.warm(context, [
      if (types.contains(skip)) skip,
      ...types.where((type) => type != skip).take(2),
    ]);
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => gameScreenFor(gameType)),
    );
    if (mounted) await _reload();
  }

  Future<void> _claim(
    progress.DailyChallengeEntity quest,
    DailyChallengesProvider provider,
  ) async {
    if (_claiming || provider.isLoading || provider.isRewardClaimed(quest.id)) {
      return;
    }
    setState(() => _claiming = true);
    try {
      final ok = await provider.claimReward(quest.id);
      if (!mounted) return;
      if (ok) {
        AppNotifier.success('dailyChallenges.rewardClaimed'.tr());
        final games = context.read<GamesProvider>();
        await Future.wait([
          provider.refresh(),
          games.loadXPProfile(),
          games.loadLeaderboard(),
        ]);
      } else if (provider.errorMessage != null) {
        AppNotifier.error(provider.errorMessage!);
      }
    } finally {
      if (mounted) setState(() => _claiming = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final games = context.watch<GamesProvider>();
    final challenges = context.watch<DailyChallengesProvider>();
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        title: Text(
          'gamesHub.title'.tr(),
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        actions: [
          IconButton(
            tooltip: 'shop.title'.tr(),
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute(builder: (_) => const ShopScreen()),
            ),
            icon: const Icon(Icons.storefront_rounded),
          ),
          Padding(
            padding: const EdgeInsets.only(right: 14),
            child: StreakIndicator(
              streakDays: games.xpProfile?.streakDays,
              compact: true,
            ),
          ),
        ],
      ),
      body: ContentWidth(
        child: SafeArea(
          top: false,
          child: RefreshIndicator(
            onRefresh: _reload,
            child: SingleChildScrollView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 30),
              child: LayoutBuilder(
                builder: (context, box) {
                  final scale = MediaQuery.textScalerOf(context).scale(1);
                  final wide = box.maxWidth >= 865 && scale <= 1.35;
                  final panel = _challenge(challenges);
                  final overview = _xp(games);
                  final board = _board(games);
                  final catalog = Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 12,
                    children: [
                      Text(
                        'gamesHub.difficultyLabel'.tr(),
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      _difficulty(games),
                      if (wide)
                        Text(
                          'gamesHub.gamesSectionTitle'.tr(),
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      _grid(),
                    ],
                  );
                  if (wide) {
                    return Row(
                      spacing: 22,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(
                          flex: 65,
                          child: Column(
                            spacing: 18,
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [overview, catalog],
                          ),
                        ),
                        Expanded(
                          flex: 35,
                          child: Column(
                            spacing: 16,
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [if (panel != null) panel, board],
                          ),
                        ),
                      ],
                    );
                  }
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    spacing: 16,
                    children: [
                      overview,
                      if (panel != null) panel,
                      catalog,
                      board,
                    ],
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _xp(GamesProvider games) {
    final profile = games.xpProfile;
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final text = theme.textTheme;
    if (profile == null) {
      if (games.xpProfileError != null) {
        return _retry('gamesHub.xpLoadError'.tr());
      }
      return SkeletonPanel(
        padding: const EdgeInsets.all(18),
        radius: 20,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            Row(
              spacing: 12,
              children: [
                const ShimmerContainer(
                  child: SkeletonBox(width: 44, height: 44, borderRadius: 12),
                ),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    spacing: 4,
                    children: [
                      SkeletonLine(width: 96, style: text.headlineSmall),
                      SkeletonLine(width: 128, style: text.titleSmall),
                    ],
                  ),
                ),
              ],
            ),
            const ShimmerContainer(child: SkeletonBox(height: 9)),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                SkeletonLine(width: 96, style: text.labelLarge),
                SkeletonLine(width: 88, style: text.labelMedium),
              ],
            ),
          ],
        ),
      );
    }
    final fmt = NumberFormat.decimalPattern(
      Localizations.localeOf(context).languageCode,
    );
    final needed = profile.xpForNextLevel;
    final earned = profile.currentXpInLevel;
    return Material(
      color: colors.surface,
      shape: RoundedRectangleBorder(
        side: BorderSide(color: colors.outlineVariant),
        borderRadius: BorderRadius.circular(20),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            Row(
              spacing: 12,
              children: [
                Icon(
                  Icons.sports_esports_rounded,
                  size: 44,
                  color: colors.primary,
                ),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    spacing: 4,
                    children: [
                      Text(
                        'games.levelDisplay'.tr(
                          namedArgs: {'level': '${profile.numericLevel}'},
                        ),
                        style: text.headlineSmall?.copyWith(
                          color: colors.onSurface,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      Text(
                        'games.dailyXpToday'.tr(
                          namedArgs: {
                            'current': fmt.format(profile.dailyXpToday),
                          },
                        ),
                        style: text.titleSmall?.copyWith(
                          color: colors.onSurfaceVariant,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  onPressed: _refreshing || _claiming ? null : _reload,
                  tooltip: 'common.refresh'.tr(),
                  icon: const Icon(Icons.refresh_rounded),
                ),
              ],
            ),
            LinearProgressIndicator(
              value: needed > 0 ? (earned / needed).clamp(0.0, 1.0) : 0,
              minHeight: 9,
              borderRadius: BorderRadius.circular(8),
              backgroundColor: colors.primaryContainer,
              color: colors.primary,
            ),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              runSpacing: 4,
              children: [
                Text(
                  'profile.xpProgress'.tr(
                    namedArgs: {
                      'current': fmt.format(earned),
                      'total': fmt.format(needed),
                    },
                  ),
                  style: text.labelLarge?.copyWith(color: colors.onSurface),
                ),
                const XpBoostChip(),
                Text(
                  "${'profile.totalXp'.tr()}  ${fmt.format(profile.totalXp)}",
                  style: text.labelMedium?.copyWith(
                    color: colors.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _retry(String message) => Wrap(
    spacing: 10,
    crossAxisAlignment: WrapCrossAlignment.center,
    children: [
      Text(message),
      TextButton(
        onPressed: _refreshing ? null : _reload,
        child: Text('common.retry'.tr()),
      ),
    ],
  );

  Widget? _challenge(DailyChallengesProvider provider) {
    final quests = provider.challenges.where(isGameDailyChallenge).toList();
    if (quests.isEmpty) {
      // Once today's quests are known to hold no game quest, a reload must not
      // open a gap here and close it again.
      if (provider.isLoading && provider.challenges.isEmpty) {
        final text = Theme.of(context).textTheme;
        return SkeletonPanel(
          radius: 20,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 10,
            children: [
              SkeletonLine(width: 160, style: text.titleMedium),
              SkeletonLine(style: text.bodyMedium),
              const ShimmerContainer(child: SkeletonBox(height: 7)),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  SkeletonLine(width: 64, style: text.titleMedium),
                  const ShimmerContainer(
                    child: SkeletonBox(
                      width: 104,
                      height: 40,
                      borderRadius: 20,
                    ),
                  ),
                ],
              ),
            ],
          ),
        );
      }
      if (provider.errorMessage != null) return _retry(provider.errorMessage!);
      return null;
    }
    // A ready reward must not be hidden behind an unfinished drill.
    final quest = quests.firstWhere(
      (q) => q.isCompleted && !provider.isRewardClaimed(q.id),
      orElse: () =>
          quests.firstWhere((q) => !q.isCompleted, orElse: () => quests.first),
    );
    return DailyChallengeCard(
      challenge: quest,
      claimed: provider.isRewardClaimed(quest.id),
      onTap: _claiming || provider.isLoading
          ? null
          : () => quest.isCompleted
                ? _claim(quest, provider)
                : _navigateToGame(context, gameTypeForDailyChallenge(quest)),
    );
  }

  Widget _difficulty(GamesProvider games) {
    final theme = Theme.of(context);
    return LayoutBuilder(
      builder: (context, box) {
        final scale = MediaQuery.textScalerOf(context).scale(1);
        final columns = box.maxWidth >= scale * 270 ? 6 : 3;
        final width = (box.maxWidth - (columns - 1) * 6) / columns;
        return Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final level in _levels)
              _levelButton(games, level, theme, width),
          ],
        );
      },
    );
  }

  Widget _levelButton(
    GamesProvider games,
    String level,
    ThemeData theme,
    double width,
  ) {
    final selected = games.selectedLevel == level;
    final colors = CefrBadge.colorsForLevel(level, theme);

    return SizedBox(
      width: width,
      child: Semantics(
        selected: selected,
        child: FilledButton(
          style: FilledButton.styleFrom(
            minimumSize: const Size(0, 46),
            padding: const EdgeInsets.symmetric(vertical: 10),
            backgroundColor: selected ? colors.foreground : colors.background,
            foregroundColor: selected ? colors.onSolid : colors.foreground,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(14),
            ),
          ),
          onPressed: () => games.setLevel(level),
          child: Text(level),
        ),
      ),
    );
  }

  Widget _grid() => LayoutBuilder(
    builder: (context, box) {
      final sized = box.maxWidth / MediaQuery.textScalerOf(context).scale(1);
      final count = sized >= 570
          ? 3
          : sized >= 280
          ? 2
          : 1;
      return Column(
        spacing: 12,
        children: [
          for (int i = 0; i < GameType.values.length; i += count)
            IntrinsicHeight(
              child: Row(
                spacing: 12,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (final type in GameType.values.skip(i).take(count))
                    Expanded(
                      child: GameCard(
                        gameType: type,
                        onTap: () => _navigateToGame(context, type),
                      ),
                    ),
                ],
              ),
            ),
        ],
      );
    },
  );

  Widget _board(GamesProvider games) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final text = theme.textTheme;
    final users = games.leaderboard.take(8);
    return Material(
      color: scheme.surface,
      borderRadius: BorderRadius.circular(20),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 14,
          children: [
            Row(
              spacing: 10,
              children: [
                const Icon(Icons.emoji_events_rounded, color: Colors.amber),
                Expanded(
                  child: Text(
                    'gamesHub.leaderboardSectionTitle'.tr(),
                    style: text.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ],
            ),
            if (games.leaderboardError != null)
              _retry(games.leaderboardError!)
            else if (users.isEmpty)
              if (_refreshing)
                for (var i = 0; i < 5; i++)
                  const SkeletonRow(
                    leading: 32,
                    round: true,
                    lines: 1,
                    trailing: 56,
                  )
              else
                Text('gamesHub.noLeaderboardData'.tr()),
            for (final user in users)
              Row(
                spacing: 10,
                children: [
                  CircleAvatar(
                    radius: 16,
                    backgroundColor: switch (user.rank) {
                      1 => const Color(0xffffd36b),
                      2 => const Color(0xffdae2ee),
                      3 => const Color(0xffffbc94),
                      _ => scheme.surfaceContainerHighest,
                    },
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        '${user.rank}',
                        style: text.labelLarge?.copyWith(
                          color: user.rank <= 3
                              ? Colors.black87
                              : scheme.onSurface,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
                  Expanded(
                    child: Wrap(
                      spacing: 8,
                      runSpacing: 2,
                      alignment: WrapAlignment.spaceBetween,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          user.shownName,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: text.bodyMedium?.copyWith(
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        Text(
                          'games.weeklyXp'.tr(
                            namedArgs: {'xp': '${user.weeklyXp} XP'},
                          ),
                          style: text.labelMedium?.copyWith(
                            color: scheme.primary,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}
