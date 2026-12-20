import 'dart:ui';

import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/achievements/data/badge_asset_mapper.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/presentation/screens/achievements_screen.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

class RecentBadgesSection extends StatefulWidget {
  const RecentBadgesSection({super.key});

  @override
  State<RecentBadgesSection> createState() => _RecentBadgesSectionState();
}

class _RecentBadgesSectionState extends State<RecentBadgesSection>
    with SingleTickerProviderStateMixin {
  late final AnimationController _badgeShineController;
  bool _shinePlayed = false;

  @override
  void initState() {
    super.initState();
    _badgeShineController = AnimationController(
      vsync: this,
      // Previously only the first 62% of three seconds painted anything.
      duration: const Duration(milliseconds: 1860),
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context) || FxPolicy.isLite) {
      _badgeShineController.stop();
      _shinePlayed = true;
    }
  }

  @override
  void dispose() {
    _badgeShineController.dispose();
    super.dispose();
  }

  /// One sweep only: a looping shine repaints every badge on every frame for as
  /// long as the tab is alive, which on the web makes the whole page stutter.
  void _playShineOnce() {
    if (_shinePlayed) return;
    _shinePlayed = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !FxPolicy.reduced(context) && !FxPolicy.isLite) {
        _badgeShineController.forward();
      }
    });
  }

  bool _isVisible(UserAchievementEntity badge) =>
      badge.achievement.category.toLowerCase() != 'xp';

  // Generated badges paint their own sweep.
  bool _hasImage(UserAchievementEntity badge) {
    final achievement = badge.achievement;
    return resolveBadgeImage(
          slug: achievement.slug ?? achievement.id,
          badgeIcon: achievement.badgeIcon,
        ).kind !=
        BadgeImageKind.none;
  }

  /// Build empty badges placeholder
  Widget _buildEmptyBadges() {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const Icon(
            Icons.emoji_events_outlined,
            size: 40,
            color: AppColors.grey500,
          ),
          const SizedBox(height: AppSpacing.sm),
          Text(
            'profile.completeLessonsToEarnBadges'.tr(),
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }

  /// Build badge item from UserAchievementEntity
  Widget _buildBadgeItemFromEntity(UserAchievementEntity badge) {
    final achievement = badge.achievement;
    const badgeSize = 64.0;
    final art = AchievementBadge(
      achievement: achievement,
      isUnlocked: true,
      size: badgeSize,
    );

    return Tooltip(
      message: '${achievement.name}\n${badge.unlockedTimeAgo}',
      child: Column(
        children: [
          SizedBox(
            width: badgeSize,
            height: badgeSize,
            child: _hasImage(badge)
                ? _BadgeSweep(controller: _badgeShineController, child: art)
                : art,
          ),
          const SizedBox(height: AppSpacing.sm),
          Text(
            achievement.name,
            style: Theme.of(
              context,
            ).textTheme.labelSmall?.copyWith(fontWeight: FontWeight.w500),
            overflow: TextOverflow.ellipsis,
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Consumer<ProfileProvider>(
      builder: (context, provider, child) {
        final badges = provider.recentBadges;
        final isLoading = provider.isLoadingBadges;
        final visibleBadges = badges.where(_isVisible).toList();
        if (!_shinePlayed && visibleBadges.any(_hasImage)) _playShineOnce();

        return Column(
          children: [
            Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Flexible(
                    child: Text(
                      'profile.recentBadges'.tr(),
                      style: Theme.of(context).textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  TextButton(
                    onPressed: () {
                      Navigator.push(
                        context,
                        MaterialPageRoute(
                          builder: (_) => const AchievementsScreen(),
                        ),
                      );
                    },
                    child: Text('achievements.viewAll'.tr()),
                  ),
                ],
              ),
            ),
            SizedBox(
              height: 116,
              // A reload keeps what is on screen instead of flashing a skeleton.
              child: isLoading && visibleBadges.isEmpty
                  ? ShimmerContainer(
                      child: ListView.separated(
                        scrollDirection: Axis.horizontal,
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                        ),
                        itemCount: 4,
                        separatorBuilder: (_, __) =>
                            const SizedBox(width: AppSpacing.lg),
                        itemBuilder: (context, index) {
                          return const SkeletonCircle(size: 80);
                        },
                      ),
                    )
                  : visibleBadges.isEmpty
                  ? _buildEmptyBadges()
                  : ListView.separated(
                      scrollDirection: Axis.horizontal,
                      // Room above/below so the badge shadow isn't clipped.
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
                      itemCount: visibleBadges.length,
                      separatorBuilder: (_, __) =>
                          const SizedBox(width: AppSpacing.lg),
                      itemBuilder: (context, index) {
                        final badge = visibleBadges[index];
                        return _buildBadgeItemFromEntity(badge);
                      },
                    ),
            ),
          ],
        );
      },
    );
  }
}

class _BadgeSweep extends StatefulWidget {
  const _BadgeSweep({required this.controller, required this.child});

  final AnimationController controller;
  final Widget child;

  @override
  State<_BadgeSweep> createState() => _BadgeSweepState();
}

class _BadgeSweepState extends State<_BadgeSweep> {
  // Keep the image stream mounted while inserting/removing the shader layer.
  final _artKey = GlobalKey();

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: widget.controller,
    child: KeyedSubtree(key: _artKey, child: widget.child),
    builder: (context, child) {
      if (!widget.controller.isAnimating ||
          FxPolicy.reduced(context) ||
          FxPolicy.isLite) {
        return child!;
      }
      final position = lerpDouble(
        -1.6,
        1.6,
        Curves.easeInOut.transform(widget.controller.value),
      )!;
      // Paint onto the badge's own alpha. A second mask image would
      // decode another bitmap (or download a CDN badge again).
      return ShaderMask(
        blendMode: BlendMode.srcATop,
        shaderCallback: (bounds) => LinearGradient(
          begin: Alignment(position - 0.45, -1.0),
          end: Alignment(position + 0.45, 1.0),
          colors: [
            AppColors.surfaceLight.withValues(alpha: 0),
            AppColors.surfaceLight.withValues(alpha: 0.06),
            AppColors.surfaceLight.withValues(alpha: 0.56),
            AppColors.surfaceLight.withValues(alpha: 0.06),
            AppColors.surfaceLight.withValues(alpha: 0),
          ],
          stops: const [0.0, 0.42, 0.5, 0.58, 1.0],
        ).createShader(bounds),
        child: child,
      );
    },
  );
}
