import 'package:lexilingo_app/features/achievements/data/badge_asset_mapper.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Full-screen overlay shown when a streak milestone is reached (7, 14, 30, 60, 100, 365 days).
class StreakMilestoneOverlay extends StatefulWidget {
  final int streakDays;
  final VoidCallback onDismiss;
  final FxMilestoneLease? lease;

  const StreakMilestoneOverlay({
    super.key,
    required this.streakDays,
    required this.onDismiss,
    this.lease,
  });

  static Future<void> show(
    BuildContext context, {
    required int streakDays,
    required VoidCallback onDismiss,
    FxMilestoneScopeState? scope,
  }) async {
    // The dialog route sits outside the originating screen's scope.
    final id = 'streak:$streakDays';
    final bucket = PageStorage.maybeOf(context);
    if (bucket?.readState(context, identifier: id) == true) {
      onDismiss();
      return;
    }
    final parent = scope ?? FxMilestoneScope.maybeOf(context);
    final lease = parent?.tryClaim(FxMilestonePriority.streak);
    if (parent != null && lease == null) return;
    bucket?.writeState(context, true, identifier: id);
    try {
      await showGeneralDialog<void>(
        context: context,
        barrierDismissible: true,
        barrierLabel: 'progress.streakMilestoneMsg.label'.tr(),
        barrierColor: Theme.of(
          context,
        ).colorScheme.shadow.withValues(alpha: 0.75),

        transitionDuration: Duration.zero,
        pageBuilder: (ctx, _, __) => FxMilestoneScope(
          child: StreakMilestoneOverlay(
            streakDays: streakDays,
            onDismiss: () => Navigator.of(ctx).pop(),
            lease: lease,
          ),
        ),
      );
    } finally {
      lease?.release();
      onDismiss();
    }
  }

  @override
  State<StreakMilestoneOverlay> createState() => _StreakMilestoneOverlayState();
}

class _StreakMilestoneOverlayState extends State<StreakMilestoneOverlay>
    with SingleTickerProviderStateMixin {
  AnimationController? _hold;

  void _startHold() {
    if (_dismissed) return;
    _hold = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 3),
      animationBehavior: AnimationBehavior.preserve,
    )..forward().then((_) => _dismiss());
  }

  @override
  void dispose() {
    _hold?.dispose();
    super.dispose();
  }

  bool _dismissed = false;

  void _dismiss() {
    if (_dismissed || ModalRoute.isCurrentOf(context) == false) return;
    _dismissed = true;
    widget.onDismiss();
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    const fireOrange = AppColors.deepOrange;
    final assetPath = _badgeAsset(widget.streakDays);

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: _dismiss,
      child: Material(
        type: MaterialType.transparency,
        child: Center(
          child: SingleChildScrollView(
            child: Container(
              margin: const EdgeInsets.symmetric(horizontal: 40),
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.xxl,
                vertical: 36,
              ),
              decoration: BoxDecoration(
                color: Theme.of(context).colorScheme.surface,
                borderRadius: BorderRadius.circular(AppRadius.xl),
                boxShadow: [
                  BoxShadow(
                    color: fireOrange.withValues(alpha: 0.3),
                    blurRadius: 40,
                    spreadRadius: 8,
                  ),
                ],
                border: Border.all(
                  color: fireOrange.withValues(alpha: 0.35),
                  width: 1.5,
                ),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  // Fire emoji header
                  Text(
                    'progress.streakMilestone'.tr(),
                    style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: fireOrange,
                      letterSpacing: 0.5,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.xl),

                  FxCelebrationStage(
                    eventId: 'streak:${widget.streakDays}',
                    priority: FxMilestonePriority.streak,
                    intensity: FxIntensity.grand,
                    animateInitial: true,
                    onComplete: () {
                      widget.lease?.release();
                      _startHold();
                    },
                    hero: assetPath == null
                        ? _FallbackFireIcon(color: fireOrange)
                        : Image.asset(
                            assetPath,
                            width: AppSpacing.xxl * 3,
                            height: AppSpacing.xxl * 3,
                            fit: BoxFit.contain,
                            errorBuilder: (_, __, ___) =>
                                _FallbackFireIcon(color: fireOrange),
                          ),
                    body: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const SizedBox(height: AppSpacing.lg),
                        Text(
                          '${widget.streakDays}',
                          style: Theme.of(context).textTheme.displayLarge
                              ?.copyWith(
                                fontWeight: FontWeight.w900,
                                color: fireOrange,
                              ),
                        ),
                        Text(
                          'progress.daysInARow'.tr(),
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                color: AppColorRoles.textMuted(isDark),
                                fontWeight: FontWeight.w500,
                              ),
                        ),
                        const SizedBox(height: AppSpacing.lg),

                        // Motivational copy
                        Text(
                          _milestoneMessage(widget.streakDays),
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyLarge
                              ?.copyWith(
                                fontWeight: FontWeight.w600,
                                color: AppColorRoles.textPrimary(isDark),
                                height: 1.4,
                              ),
                        ),
                        const SizedBox(height: AppSpacing.xl),

                        // Tap hint
                        Text(
                          'common.tapAnywhereToContinue'.tr(),
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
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

  // Only show artwork for the exact achievement. Other milestones use fire.
  String? _badgeAsset(int days) => switch (days) {
    7 => BadgeAssetMapper.getBadgeAsset('week_warrior'),
    14 => BadgeAssetMapper.getBadgeAsset('two_weeks_strong'),
    30 => BadgeAssetMapper.getBadgeAsset('month_master'),
    90 => BadgeAssetMapper.getBadgeAsset('quarterly_champion'),
    365 => BadgeAssetMapper.getBadgeAsset('year_legend'),
    _ => null,
  };

  String _milestoneMessage(int days) => switch (days) {
    7 ||
    14 ||
    30 ||
    60 ||
    100 ||
    365 => 'progress.streakMilestoneMsg.d$days'.tr(),
    _ => 'progress.streakMilestoneMsg.other'.tr(namedArgs: {'days': '$days'}),
  };
}

class _FallbackFireIcon extends StatelessWidget {
  final Color color;
  const _FallbackFireIcon({required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 100,
      height: 100,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: color.withValues(alpha: 0.12),
      ),
      child: Icon(Icons.local_fire_department_rounded, size: 60, color: color),
    );
  }
}
