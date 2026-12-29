/// Achievements Screen - Display all achievements and user progress
library;

import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/presentation/theme/achievement_palette.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/badge_rarity.dart';
import 'package:share_plus/share_plus.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/recent_badges_section.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/achievements/presentation/providers/achievement_provider.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_unlock_overlay.dart';

class AchievementsScreen extends StatefulWidget {
  const AchievementsScreen({super.key});

  @override
  State<AchievementsScreen> createState() => _AchievementsScreenState();
}

class _AchievementsScreenState extends State<AchievementsScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _loadData();
    });
  }

  Future<void> _loadData() async {
    final provider = context.read<AchievementProvider>();
    await provider.loadAll();
    if (!mounted || provider.error != null) return;
    final newlyUnlocked = await provider.checkAchievements();
    if (newlyUnlocked.isNotEmpty && mounted) {
      await AchievementUnlockOverlay.show(
        context,
        achievements: newlyUnlocked,
        onDismiss: provider.clearRecentlyUnlocked,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Scaffold(
      appBar: AppBar(
        title: FittedBox(
          fit: BoxFit.scaleDown,
          child: Text('achievements.title'.tr(), maxLines: 1),
        ),
        actions: [
          _pinButton(),
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: _loadData,
            tooltip: 'achievements.refresh'.tr(),
          ),
        ],
      ),
      body: ContentWidth(
        child: Consumer<AchievementProvider>(
          builder: (context, provider, child) {
            if (provider.isLoading) {
              return LoadingScreen(
                message: 'achievements.loadingAchievements'.tr(),
              );
            }

            if (provider.error != null) {
              return EmptyStateWidget(
                title: 'notifications.somethingWentWrong'.tr(),
                description: provider.error!,
                actionLabel: 'common.retry'.tr(),
                onAction: _loadData,
              );
            }

            if (provider.allAchievements.isEmpty) {
              return RefreshIndicator(
                onRefresh: _loadData,
                child: LayoutBuilder(
                  builder: (context, constraints) => SingleChildScrollView(
                    physics: const AlwaysScrollableScrollPhysics(),
                    child: ConstrainedBox(
                      constraints: BoxConstraints(
                        minHeight: constraints.maxHeight,
                      ),
                      child: Center(
                        child: EmptyStateWidget(
                          title: 'achievements.emptyTitle'.tr(),
                          description: 'achievements.emptyBody'.tr(),
                          actionLabel: 'achievements.emptyAction'.tr(),
                          onAction: () =>
                              Navigator.of(context).pushNamed('/courses'),
                        ),
                      ),
                    ),
                  ),
                ),
              );
            }

            return RefreshIndicator(
              onRefresh: _loadData,
              child: LayoutBuilder(
                builder: (context, box) => CustomScrollView(
                  slivers: [
                    SliverToBoxAdapter(
                      child: _buildProgressHeader(provider, theme),
                    ),
                    ..._categorySlivers(context, provider, box.maxWidth),
                    SliverPadding(
                      padding: EdgeInsets.only(
                        bottom:
                            AppSpacing.lg +
                            MediaQuery.paddingOf(context).bottom,
                      ),
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _pinButton() {
    final userId = context.read<AuthProvider?>()?.currentUser?.id;
    return Consumer<AchievementProvider>(
      builder: (context, provider, _) {
        if (userId == null || provider.unlockedCount == 0) {
          return const SizedBox.shrink();
        }
        final colors = Theme.of(context).colorScheme;
        return IconButton(
          key: const ValueKey('edit-pins'),
          tooltip: 'profile.pinBadges'.tr(),
          color: colors.primary,
          onPressed: () => _pickPins(userId),
          icon: const Icon(Icons.push_pin_outlined),
        );
      },
    );
  }

  Widget _buildProgressHeader(AchievementProvider provider, ThemeData theme) {
    final colors = theme.colorScheme;
    // Count the same catalog entries as the category headers. The unlock
    // history can include duplicate awards or achievements no longer listed.
    final unlocked = provider.allAchievements
        .where((a) => provider.isUnlocked(a.id))
        .length;
    final total = provider.totalCount;
    final progress = total == 0 ? 0.0 : unlocked / total;

    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
      child: Material(
        color: colors.surface,
        shape: RoundedRectangleBorder(
          side: BorderSide(color: colors.outlineVariant),
          borderRadius: BorderRadius.circular(20),
        ),
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Row(
            children: [
              AnimatedProgressRing(
                progress: progress,
                size: 68,
                strokeWidth: 7,
                backgroundColor: colors.primaryContainer,
                progressColor: colors.primary,
                child: Padding(
                  padding: const EdgeInsets.all(10),
                  child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      '${(progress * 100).round()}%',
                      style: theme.textTheme.bodyLarge?.copyWith(
                        color: colors.onSurface,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.lg),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'achievements.yourProgress'.tr(),
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      'achievements.unlockedCount'.tr(
                        namedArgs: {'unlocked': '$unlocked', 'total': '$total'},
                      ),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _pickPins(String userId) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      backgroundColor: Theme.of(context).colorScheme.surface,
      constraints: const BoxConstraints(maxWidth: 560),
      builder: (_) => SingleChildScrollView(
        child: RecentBadgesSection(userId: userId, picking: true),
      ),
    );
  }

  // Keep short categories side by side on desktop, without nesting
  // scroll views or eagerly building off-screen badges.
  List<Widget> _categorySlivers(
    BuildContext context,
    AchievementProvider provider,
    double width,
  ) {
    final categories = provider.achievementsByCategory;
    final scaler = MediaQuery.textScalerOf(context);
    // Allow two groups only if each can fit a row of three legible cards.
    final textScale = (scaler.scale(12) / 12).clamp(1.0, 2.0);
    final split = categories.length > 1 && width >= 760 * textScale;
    final laneWidth = split ? width / 2 : width;
    // Most groups contain three or six badges. Avoid a lone sixth badge
    // when two categories share a desktop row.
    final minWidth = 100 * textScale;
    final columns = ((laneWidth - 16) / minWidth).floor().clamp(
      2,
      split || laneWidth < 480 ? 3 : 6,
    );
    final lanes = [<Widget>[], if (split) <Widget>[]];
    final rows = [0, 0];
    for (final entry in categories.entries) {
      final lane = split && rows[1] < rows[0] ? 1 : 0;
      lanes[lane].addAll(
        _buildCategorySection(
          context,
          provider,
          entry.key,
          entry.value,
          columns,
        ),
      );
      rows[lane] += (entry.value.length / columns).ceil();
    }
    if (!split) return lanes.first;
    return [
      SliverCrossAxisGroup(
        slivers: [
          for (final lane in lanes)
            SliverCrossAxisExpanded(
              flex: 1,
              sliver: SliverMainAxisGroup(slivers: lane),
            ),
        ],
      ),
    ];
  }

  List<Widget> _buildCategorySection(
    BuildContext context,
    AchievementProvider provider,
    String category,
    List<AchievementEntity> achievements,
    int columns,
  ) {
    final theme = Theme.of(context);
    final categoryName = _getCategoryDisplayName(category);
    final categoryIcon = _getCategoryIcon(category);

    return [
      SliverPadding(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.lg,
          AppSpacing.lg,
          AppSpacing.lg,
          AppSpacing.sm,
        ),
        sliver: SliverToBoxAdapter(
          child: Row(
            children: [
              Icon(categoryIcon, size: 24),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Text(
                  categoryName,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(
                '${achievements.where((a) => provider.isUnlocked(a.id)).length}/${achievements.length}',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
          ),
        ),
      ),
      SliverPadding(
        padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
        sliver: SliverGrid(
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: columns,
            mainAxisExtent: BadgeRarityTile.heightFor(context, artworkSize: 96),
            crossAxisSpacing: 8,
            mainAxisSpacing: 8,
          ),
          delegate: SliverChildBuilderDelegate((context, index) {
            final achievement = achievements[index];
            final isUnlocked = provider.isUnlocked(achievement.id);
            return AchievementCard(
              achievement: achievement,
              isUnlocked: isUnlocked,
              onTap: () =>
                  _showAchievementDetails(context, achievement, isUnlocked),
            );
          }, childCount: achievements.length),
        ),
      ),
    ];
  }

  String _getCategoryDisplayName(String category) {
    if (category.isEmpty) return 'achievements.badges'.tr();
    switch (category.toLowerCase()) {
      case 'lesson':
      case 'lessons':
        return 'achievements.categoryLessons'.tr();
      case 'streak':
        return 'achievements.categoryStreaks'.tr();
      case 'vocabulary':
        return 'achievements.categoryVocabulary'.tr();
      case 'quiz':
        return 'achievements.categoryQuiz'.tr();
      case 'course':
        return 'achievements.categoryCourse'.tr();
      case 'voice':
        return 'achievements.categoryVoice'.tr();
      case 'level':
        return 'achievements.categoryLevel'.tr();
      case 'special':
        return 'achievements.categorySpecial'.tr();
      case 'skill':
        return 'achievements.categorySkill'.tr();
      case 'social':
        return 'achievements.categorySocial'.tr();
      case 'milestone':
        return 'achievements.categoryMilestone'.tr();
      case 'games':
        return 'home.games'.tr();
      case 'news':
        return 'home.news'.tr();
      case 'reading':
        return 'home.books'.tr();
      case 'podcast':
        return 'home.podcast'.tr();
      case 'video':
        return 'Video';
      case 'ielts':
      case 'cefr':
        return category.toUpperCase();
      case 'event':
        return 'achievements.categoryEvent'.tr();
      default:
        return category[0].toUpperCase() + category.substring(1);
    }
  }

  IconData _getCategoryIcon(String category) {
    switch (category.toLowerCase()) {
      case 'lesson':
      case 'lessons':
        return Icons.menu_book;
      case 'streak':
        return Icons.local_fire_department;
      case 'vocabulary':
        return Icons.translate;
      case 'quiz':
        return Icons.quiz;
      case 'course':
        return Icons.school;
      case 'voice':
        return Icons.mic;
      case 'level':
        return Icons.trending_up;
      case 'special':
        return Icons.auto_awesome;
      case 'skill':
        return Icons.psychology;
      case 'social':
        return Icons.people;
      case 'milestone':
        return Icons.flag;
      default:
        return Icons.emoji_events;
    }
  }

  void _showAchievementDetails(
    BuildContext context,
    AchievementEntity achievement,
    bool isUnlocked,
  ) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      showDragHandle: true,
      backgroundColor: colors.surface,
      constraints: const BoxConstraints(maxWidth: 520),
      builder: (context) => SingleChildScrollView(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.xl,
          vertical: AppSpacing.lg,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Stack(
              alignment: Alignment.center,
              children: [
                if (isUnlocked && achievement.rarity == 'legendary')
                  const Positioned.fill(child: LegendaryGlow()),
                SizedBox(
                  width: 148,
                  child: Center(
                    child: AchievementBadge(
                      achievement: achievement,
                      isUnlocked: isUnlocked,
                      size: 112,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              achievement.localizedName(),
              textAlign: TextAlign.center,
              style: theme.textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            BadgeRarityLabel(achievement: achievement, compact: true),
            const SizedBox(height: AppSpacing.md),
            // Description
            Text(
              achievement.localizedDescription(),
              style: theme.textTheme.bodyLarge?.copyWith(
                color: colors.onSurfaceVariant,
              ),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: AppSpacing.lg),
            // Rewards
            Wrap(
              alignment: WrapAlignment.center,
              spacing: AppSpacing.md,
              runSpacing: AppSpacing.sm,
              children: [
                if (achievement.xpReward > 0)
                  _buildRewardBadge(
                    Icons.star,
                    '${achievement.xpReward} XP',
                    AppColors.warning,
                  ),
                if (achievement.gemsReward > 0)
                  _buildRewardBadge(
                    Icons.diamond,
                    'achievements.gemsReward'.tr(
                      namedArgs: {'gems': '${achievement.gemsReward}'},
                    ),
                    AchievementPalette.cyan,
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.xl),
            // Status
            if (!isUnlocked)
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(Icons.lock, size: 16, color: colors.onSurfaceVariant),
                  const SizedBox(width: AppSpacing.xs),
                  Flexible(
                    child: Text(
                      'achievements.completeToUnlock'.tr(),
                      style: TextStyle(
                        color: colors.onSurfaceVariant,
                        fontStyle: FontStyle.italic,
                      ),
                      textAlign: TextAlign.center,
                    ),
                  ),
                ],
              )
            else ...[
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    Icons.check_circle,
                    size: 16,
                    color: context.status.success,
                  ),
                  const SizedBox(width: AppSpacing.xs),
                  Flexible(
                    child: Text(
                      'achievements.achievementUnlocked'.tr(),
                      style: TextStyle(
                        color: context.status.success,
                        fontWeight: FontWeight.bold,
                      ),
                      textAlign: TextAlign.center,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.lg),
              FilledButton.icon(
                icon: const Icon(Icons.share_rounded, size: 18),
                label: Text('achievements.share'.tr()),
                onPressed: () => _shareAchievement(achievement),
              ),
            ],
            const SizedBox(height: AppSpacing.lg),
          ],
        ),
      ),
    );
  }

  void _shareAchievement(AchievementEntity achievement) {
    final text = 'achievements.shareText'.tr(
      namedArgs: {
        'name': achievement.localizedName(),
        'description': achievement.localizedDescription(),
      },
    );
    SharePlus.instance.share(ShareParams(text: text));
  }

  Widget _buildRewardBadge(IconData icon, String text, Color color) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: color.withValues(alpha: 0.5)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 16, color: color),
          const SizedBox(width: AppSpacing.xs),
          Flexible(
            child: Text(
              text,
              style: TextStyle(
                fontWeight: FontWeight.bold,
                color: Theme.of(context).colorScheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
