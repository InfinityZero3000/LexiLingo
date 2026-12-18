import 'package:flutter/scheduler.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/achievements/presentation/theme/achievement_palette.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/unlocked_achievement.dart';
import 'package:easy_localization/easy_localization.dart';

/// Full-screen overlay shown when one or more achievements are unlocked.
class AchievementUnlockOverlay extends StatefulWidget {
  final List<UnlockedAchievement> achievements;
  final VoidCallback onDismiss;
  final Duration displayDuration;

  const AchievementUnlockOverlay({
    super.key,
    required this.achievements,
    required this.onDismiss,
    this.displayDuration = const Duration(seconds: 3),
  });

  static Future<void> show(
    BuildContext context, {
    required List<UnlockedAchievement> achievements,
    required VoidCallback onDismiss,
  }) {
    trackProductEvent(
      'achievement_unlock_overlay_shown',
      source: 'achievements',
      properties: {'achievement_count': achievements.length},
    );
    return showGeneralDialog<void>(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'achievements.achievementUnlocked'.tr(),
      barrierColor: Theme.of(context).colorScheme.scrim.withValues(alpha: 0.7),
      transitionDuration: Duration.zero,
      pageBuilder: (ctx, _, __) => AchievementUnlockOverlay(
        achievements: achievements,
        onDismiss: () {},
      ),
    ).whenComplete(() {
      onDismiss();
      trackProductEvent(
        'achievement_unlock_overlay_dismissed',
        source: 'achievements',
        properties: {'achievement_count': achievements.length},
      );
    });
  }

  @override
  State<AchievementUnlockOverlay> createState() =>
      _AchievementUnlockOverlayState();
}

class _AchievementUnlockOverlayState extends State<AchievementUnlockOverlay>
    with SingleTickerProviderStateMixin {
  late final Ticker _deadline;
  int _current = 0;
  bool _dismissed = false;

  @override
  void initState() {
    super.initState();
    _deadline = createTicker((elapsed) {
      if (elapsed >= widget.displayDuration) _next();
    })..start();
  }

  void _next() {
    if (_dismissed || ModalRoute.isCurrentOf(context) == false) return;
    _deadline.stop();
    if (_current < widget.achievements.length - 1) {
      setState(() => _current++);
      _deadline.start();
    } else {
      _dismissed = true;
      widget.onDismiss();
      Navigator.of(context, rootNavigator: true).pop();
    }
  }

  @override
  void dispose() {
    _deadline.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final achievement = widget.achievements[_current];
    final eventId = 'achv:${achievement.id}';
    final rarityColor = _rarityColor(achievement.rarity);

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: _next,
      child: Material(
        color: Colors.transparent,
        child: Center(
          child: SingleChildScrollView(
            child: Container(
              margin: const EdgeInsets.symmetric(horizontal: 40),
              padding: const EdgeInsets.all(28),
              decoration: BoxDecoration(
                color: isDark
                    ? AppColors.surfaceDarkElevated
                    : AppColors.textInverted,
                borderRadius: BorderRadius.circular(AppRadius.xl),
                boxShadow: [
                  BoxShadow(
                    color: rarityColor.withValues(alpha: 0.3),
                    blurRadius: 30,
                    spreadRadius: 4,
                  ),
                ],
                border: Border.all(
                  color: rarityColor.withValues(alpha: 0.4),
                  width: 1.5,
                ),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  // Rarity label
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.md,
                      vertical: AppSpacing.xs,
                    ),
                    decoration: BoxDecoration(
                      color: rarityColor.withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(AppRadius.pill),
                    ),
                    child: Text(
                      achievement.rarity.toUpperCase(),
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: rarityColor,
                        letterSpacing: 1.2,
                      ),
                    ),
                  ),
                  const SizedBox(height: 20),

                  FxCelebrationStage(
                    key: ValueKey(eventId),
                    eventId: eventId,
                    animateInitial: true,
                    priority: FxMilestonePriority.achievement,
                    intensity: FxIntensity.grand,
                    hero: Container(
                      width: 88,
                      height: 88,
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: rarityColor.withValues(alpha: 0.15),
                        border: Border.all(
                          color: rarityColor.withValues(alpha: 0.4),
                          width: 2,
                        ),
                      ),
                      child: Icon(
                        _categoryIcon(achievement.category),
                        color: rarityColor,
                        size: 40,
                      ),
                    ),
                    body: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const SizedBox(height: AppSpacing.lg),

                        // "Achievement Unlocked!" label
                        Text(
                          'achievements.achievementUnlocked'.tr(),
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: AppColorRoles.textMuted(isDark),
                            fontWeight: FontWeight.w500,
                          ),
                        ),
                        const SizedBox(height: AppSpacing.sm),

                        // Achievement name
                        Text(
                          achievement.name,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                            color: AppColorRoles.textPrimary(isDark),
                            height: 1.2,
                          ),
                        ),
                        const SizedBox(height: AppSpacing.sm),

                        // Description
                        Text(
                          achievement.description,
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: AppColorRoles.textMuted(isDark),
                            height: 1.4,
                          ),
                        ),
                        const SizedBox(height: 20),

                        // Rewards row
                        if (achievement.xpReward > 0 || achievement.gemsReward > 0)
                          Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              if (achievement.xpReward > 0) ...[
                                const Icon(
                                  Icons.star_rounded,
                                  color: AppColors.warning,
                                  size: 18,
                                ),
                                const SizedBox(width: AppSpacing.xs),
                                FxCount(
                                  eventId: eventId,
                                  value: achievement.xpReward,
                                  animateInitial: true,
                                  semanticLabel: '+${achievement.xpReward} XP',
                                  builder: (_, count) => Text(
                                    '+$count XP',
                                    style: Theme.of(context).textTheme.bodyMedium
                                        ?.copyWith(
                                          fontWeight: FontWeight.w700,
                                          color: AppColors.warning,
                                        ),
                                  ),
                                ),
                              ],
                              if (achievement.xpReward > 0 &&
                                  achievement.gemsReward > 0)
                                const SizedBox(width: AppSpacing.lg),
                              if (achievement.gemsReward > 0) ...[
                                const Icon(
                                  Icons.diamond_rounded,
                                  color: AppColors.purple,
                                  size: 18,
                                ),
                                const SizedBox(width: AppSpacing.xs),
                                FxCount(
                                  eventId: eventId,
                                  value: achievement.gemsReward,
                                  animateInitial: true,
                                  semanticLabel: 'achievements.gemsReward'.tr(namedArgs: {'gems': '${achievement.gemsReward}'}),
                                  builder: (_, count) => Text(
                                    'achievements.gemsReward'.tr(
                                      namedArgs: {
                                        'gems': '$count',
                                      },
                                    ),
                                    style: Theme.of(context).textTheme.bodyMedium
                                        ?.copyWith(
                                          fontWeight: FontWeight.w700,
                                          color: AppColors.purple,
                                        ),
                                  ),
                                ),
                              ],
                            ],
                          ),
                        const SizedBox(height: 20),

                        // Tap to continue hint
                        Text(
                          widget.achievements.length > 1
                              ? 'achievements.tapToContinueCount'.tr(
                                  namedArgs: {
                                    'current': '${_current + 1}',
                                    'total': '${widget.achievements.length}',
                                  },
                                )
                              : 'achievements.tapToContinue'.tr(),
                          style: Theme.of(context).textTheme.labelSmall?.copyWith(
                            color: AppColorRoles.textMuted(
                              isDark,
                            ).withValues(alpha: 0.6),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Color _rarityColor(String rarity) => switch (rarity.toLowerCase()) {
    'legendary' => AchievementPalette.legendary,
    'epic' => AppColors.purple,
    'rare' => AppColors.cefrB,
    _ => AppColors.cefrA,
  };

  IconData _categoryIcon(String category) => switch (category.toLowerCase()) {
    'streak' => Icons.local_fire_department_rounded,
    'lessons' => Icons.school_rounded,
    'social' => Icons.people_rounded,
    'games' => Icons.sports_esports_rounded,
    'vocabulary' => Icons.menu_book_rounded,
    'learning' => Icons.psychology_rounded,
    _ => Icons.emoji_events_rounded,
  };
}
