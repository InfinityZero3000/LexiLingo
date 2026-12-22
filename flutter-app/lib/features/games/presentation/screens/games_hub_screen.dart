import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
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
      backgroundColor: theme.colorScheme.surfaceContainer,
      appBar: AppBar(
        backgroundColor: theme.colorScheme.surface,
        elevation: 0,
        title: Text(
          'gamesHub.title'.tr(),
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        actions: [
          if (MediaQuery.sizeOf(context).width >= ContentWidth.touchLayoutBelow)
            IconButton(
              onPressed: _refreshing || _claiming ? null : _reload,
              tooltip: 'common.refresh'.tr(),
              icon: const Icon(Icons.refresh_rounded),
            ),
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
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        spacing: AppSpacing.xs,
                        children: [
                          Text(
                            'gamesHub.difficultyLabel'.tr(),
                            style: theme.textTheme.titleMedium?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          Text(
                            'gamesHub.difficultyHint'.tr(),
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: theme.colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                      _difficulty(games),
                      Text(
                        'gamesHub.gamesSectionTitle'.tr(),
                        style: theme.textTheme.titleMedium?.copyWith(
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
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: AppSpacing.sm,
          children: [
            Row(
              spacing: AppSpacing.sm,
              children: [
                const ShimmerContainer(child: SkeletonCircle(size: 36)),
                Expanded(
                  child: Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: AppSpacing.sm,
                    children: [
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          SkeletonLine(width: 72, style: text.bodyLarge),
                          SkeletonLine(width: 96, style: text.bodySmall),
                        ],
                      ),
                      SkeletonLine(width: 80, style: text.bodySmall),
                    ],
                  ),
                ),
              ],
            ),
            const ShimmerContainer(
              child: SkeletonBox(height: 10, borderRadius: 5),
            ),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              spacing: AppSpacing.sm,
              children: [
                SkeletonLine(width: 96, style: text.labelSmall),
                SkeletonLine(width: 56, style: text.labelSmall),
              ],
            ),
            Wrap(
              alignment: WrapAlignment.center,
              children: [SkeletonLine(width: 128, style: text.bodySmall)],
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
    final percent = needed > 0 ? (earned * 100 ~/ needed).clamp(0, 100) : 0;
    final fraction = needed > 0 ? (earned / needed).clamp(0.0, 1.0) : 0.0;
    return Material(
      color: colors.surface,
      elevation: 2,
      shadowColor: theme.shadowColor.withValues(alpha: .12),
      borderRadius: BorderRadius.circular(AppRadius.lg),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: AppSpacing.sm,
          children: [
            Row(
              spacing: AppSpacing.sm,
              children: [
                Container(
                  width: 36,
                  height: 36,
                  alignment: Alignment.center,
                  decoration: const BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: LinearGradient(
                      colors: GamePalette.skySoftGradient,
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                  ),
                  child: ExcludeSemantics(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        '${profile.numericLevel}',
                        style: text.bodyMedium?.copyWith(
                          color: AppColors.textInverted,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                ),
                Expanded(
                  child: Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: AppSpacing.sm,
                    children: [
                      Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'games.levelDisplay'.tr(
                              namedArgs: {'level': '${profile.numericLevel}'},
                            ),
                            style: text.bodyLarge?.copyWith(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          Text(
                            'gamification.totalXp'.tr(
                              namedArgs: {'xp': fmt.format(profile.totalXp)},
                            ),
                            style: text.bodySmall?.copyWith(
                              color: colors.onSurfaceVariant,
                            ),
                          ),
                        ],
                      ),
                      Text(
                        'profile.xpProgress'.tr(
                          namedArgs: {
                            'current': fmt.format(earned),
                            'total': fmt.format(needed),
                          },
                        ),
                        style: text.bodySmall?.copyWith(
                          color: colors.onSurfaceVariant,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            FxProgress(
              value: fraction,
              eventId: fraction,
              builder: (context, progress) => LinearProgressIndicator(
                value: progress,
                minHeight: 10,
                borderRadius: BorderRadius.circular(5),
                backgroundColor: colors.primaryContainer,
                color: colors.primary,
              ),
            ),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              spacing: AppSpacing.sm,
              children: [
                Text(
                  'games.percentToNextLevel'.tr(
                    namedArgs: {'percent': percent.toString()},
                  ),
                  style: text.labelSmall?.copyWith(
                    color: colors.onSurfaceVariant,
                  ),
                ),
                Text(
                  'games.levelNextShort'.tr(
                    namedArgs: {'level': '${profile.numericLevel + 1}'},
                  ),
                  style: text.labelSmall?.copyWith(
                    color: colors.primary,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ],
            ),
            Wrap(
              alignment: WrapAlignment.center,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: AppSpacing.xs,
              children: [
                Icon(
                  Icons.bolt_rounded,
                  size: 16,
                  color: colors.onSurfaceVariant,
                ),
                Text(
                  'games.dailyXpToday'.tr(
                    namedArgs: {'current': fmt.format(profile.dailyXpToday)},
                  ),
                  style: text.bodySmall?.copyWith(
                    color: colors.onSurfaceVariant,
                    fontWeight: FontWeight.w500,
                  ),
                ),
                const XpBoostChip(),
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
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: AppSpacing.sm,
          children: [
            SkeletonLine(width: 160, style: text.titleMedium),
            SkeletonPanel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: AppSpacing.md,
                children: [
                  Row(
                    spacing: AppSpacing.md,
                    children: [
                      const ShimmerContainer(child: SkeletonCircle(size: 52)),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          spacing: AppSpacing.xs,
                          children: [
                            SkeletonLine(width: 200, style: text.bodyLarge),
                            SkeletonLine(width: 48, style: text.bodySmall),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.sm,
                    children: [
                      ShimmerContainer(
                        child: SkeletonBox(width: 64, height: 28),
                      ),
                      ShimmerContainer(
                        child: SkeletonBox(
                          width: 96,
                          height: 36,
                          borderRadius: AppRadius.md,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ],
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
      child: ChoiceChip(
        label: Center(child: Text(level)),
        showCheckmark: false,
        labelPadding: EdgeInsets.zero,
        padding: EdgeInsets.zero,
        selected: selected,
        onSelected: (_) => games.setLevel(level),
        selectedColor: colors.foreground,
        backgroundColor: theme.colorScheme.surface,
        labelStyle: TextStyle(
          fontWeight: FontWeight.bold,
          color: selected ? colors.onSolid : theme.colorScheme.onSurface,
        ),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.sm),
        ),
        side: BorderSide(
          color: selected
              ? colors.foreground
              : theme.colorScheme.outlineVariant,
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
      // Retain the original phone proportions without capping text height.
      final minHeight = count == 2 && box.maxWidth < 480
          ? (box.maxWidth - AppSpacing.md) / 2 / .85
          : 0.0;
      return Column(
        spacing: AppSpacing.md,
        children: [
          for (int i = 0; i < GameType.values.length; i += count)
            ConstrainedBox(
              constraints: BoxConstraints(minHeight: minHeight),
              child: IntrinsicHeight(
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
            ),
        ],
      );
    },
  );

  Widget _board(GamesProvider games) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final text = theme.textTheme;
    final users = games.leaderboard.take(8).toList();
    // A list leaves more room for weekly XP and names at large text sizes.
    final podium = MediaQuery.textScalerOf(context).scale(14) > 20
        ? const <LeaderboardUser>[]
        : users
              .takeWhile((user) => user.rank >= 1 && user.rank <= 3)
              .take(3)
              .toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: AppSpacing.md,
      children: [
        Text(
          'gamesHub.leaderboardSectionTitle'.tr(),
          style: text.titleMedium?.copyWith(fontWeight: FontWeight.bold),
        ),
        Material(
          color: scheme.surface,
          borderRadius: BorderRadius.circular(AppRadius.lg),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 20, 12, 16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 14,
              children: [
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
                if (podium.isNotEmpty)
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    spacing: AppSpacing.sm,
                    children: [
                      for (final rank in const [2, 1, 3])
                        for (final user in podium.where(
                          (entry) => entry.rank == rank,
                        ))
                          Expanded(child: _podiumColumn(user)),
                    ],
                  ),
                if (users.length > podium.length && podium.isNotEmpty)
                  const Divider(height: 1),
                for (final user in users.skip(podium.length))
                  Row(
                    spacing: 10,
                    children: [
                      CircleAvatar(
                        radius: 16,
                        backgroundColor: scheme.surfaceContainerHighest,
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(
                            '${user.rank}',
                            style: text.labelLarge?.copyWith(
                              color: scheme.onSurface,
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
        ),
      ],
    );
  }

  Widget _podiumColumn(LeaderboardUser user) {
    final theme = Theme.of(context);
    final (color, height, delay) = switch (user.rank) {
      1 => (AppColors.gold, 104.0, .15),
      2 => (AppColors.silver, 72.0, 0.0),
      _ => (AppColors.bronze, 56.0, .05),
    };
    final name = user.shownName;
    final reduced = MediaQuery.disableAnimationsOf(context);
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: reduced ? 1.0 : 0.0, end: 1.0),
      duration: reduced ? Duration.zero : const Duration(milliseconds: 900),
      curve: Interval(delay, delay + .85, curve: Curves.easeOutBack),
      builder: (context, value, child) => Opacity(
        opacity: value.clamp(0.0, 1.0),
        child: Transform.translate(
          offset: Offset(0, (1 - value) * 60),
          child: child,
        ),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.workspace_premium_rounded, size: 24, color: color),
          const SizedBox(height: AppSpacing.xs),
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: color.withValues(alpha: .15),
              border: Border.all(color: color, width: 2),
            ),
            alignment: Alignment.center,
            child: ExcludeSemantics(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  name.isEmpty ? '?' : name.characters.first.toUpperCase(),
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            name,
            style: theme.textTheme.labelSmall?.copyWith(
              fontWeight: FontWeight.w700,
            ),
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            maxLines: 1,
          ),
          const SizedBox(height: 2),
          Text(
            'games.weeklyXp'.tr(namedArgs: {'xp': '${user.weeklyXp} XP'}),
            textAlign: TextAlign.center,
            style: theme.textTheme.labelSmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          Container(
            width: double.infinity,
            height: height,
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: [color, color.withValues(alpha: .75)],
              ),
              borderRadius: const BorderRadius.vertical(
                top: Radius.circular(AppRadius.sm),
              ),
            ),
            alignment: Alignment.center,
            child: Text(
              '${user.rank}',
              style: theme.textTheme.bodyLarge?.copyWith(
                fontWeight: FontWeight.bold,
                color: AppColors.textDark,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
