import 'package:flutter/scheduler.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/reward_celebration.dart';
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
    if (achievements.isEmpty) {
      onDismiss();
      return Future.value();
    }
    RewardCelebration.warm(context, RewardMoment.badge);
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
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // Screen readers and overlaid routes need time to finish. Start a fresh
    // deadline on return instead of dismissing an unseen badge.
    if (_dismissed ||
        MediaQuery.accessibleNavigationOf(context) ||
        ModalRoute.isCurrentOf(context) == false) {
      _deadline.stop();
    } else if (!_deadline.isActive) {
      _deadline.start();
    }
  }

  void _next() {
    if (_dismissed || ModalRoute.isCurrentOf(context) == false) return;
    _deadline.stop();
    if (_current < widget.achievements.length - 1) {
      setState(() => _current++);
      if (!MediaQuery.accessibleNavigationOf(context)) _deadline.start();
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
    if (widget.achievements.isEmpty) return const SizedBox.shrink();
    final award = widget.achievements[_current];
    final description = award.localizedDescription();
    final eventId = 'achv:${award.id}';
    final accent = switch (award.rarity.toLowerCase()) {
      'legendary' => AchievementPalette.legendary,
      'epic' => const Color(0xffba83ff),
      'rare' => const Color(0xff56bdff),
      _ => AppColors.accentMint,
    };
    final theme = Theme.of(context).textTheme;
    final hasRewards = award.xpReward > 0 || award.gemsReward > 0;
    final action = widget.achievements.length > 1
        ? 'achievements.tapToContinueCount'.tr(
            namedArgs: {
              'current': '${_current + 1}',
              'total': '${widget.achievements.length}',
            },
          )
        : 'achievements.tapToContinue'.tr();
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      excludeFromSemantics: true,
      onTap: _next,
      child: RewardCelebration(
        key: ValueKey(_current),
        moment: RewardMoment.badge,
        eventId: eventId,
        accent: accent,
        heading: 'achievements.achievementUnlocked'.tr(),
        emblem: (side) =>
            AchievementBadge(achievement: award, isUnlocked: true, size: side),
        details: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              award.rarityDisplayName.toUpperCase(),
              textAlign: TextAlign.center,
              style: theme.labelLarge?.copyWith(
                color: Color.lerp(accent, Colors.white, .35),
                fontWeight: FontWeight.w800,
                letterSpacing: 2,
              ),
            ),
            const SizedBox(height: 6),
            Semantics(
              liveRegion: true,
              child: Text(
                award.localizedName(),
                textAlign: TextAlign.center,
                style: theme.headlineMedium?.copyWith(
                  color: Colors.white,
                  height: 1.2,
                  fontWeight: FontWeight.w900,
                ),
              ),
            ),
            if (description.isNotEmpty) ...[
              const SizedBox(height: 10),
              Text(
                description,
                textAlign: TextAlign.center,
                style: theme.bodyLarge?.copyWith(
                  color: const Color(0xffd8e3fa),
                  height: 1.4,
                ),
              ),
            ],
            if (hasRewards) ...[
              const SizedBox(height: 20),
              Wrap(
                alignment: WrapAlignment.center,
                spacing: 12,
                runSpacing: 8,
                children: [
                  if (award.xpReward > 0)
                    _RewardCount(eventId: eventId, amount: award.xpReward),
                  if (award.gemsReward > 0)
                    _RewardCount(
                      eventId: eventId,
                      amount: award.gemsReward,
                      gems: true,
                    ),
                ],
              ),
            ],
          ],
        ),
        action: action,
        onContinue: _next,
      ),
    );
  }
}

class _RewardCount extends StatelessWidget {
  const _RewardCount({
    required this.eventId,
    required this.amount,
    this.gems = false,
  });
  final String eventId;
  final int amount;
  final bool gems;

  String label(int count) => gems
      ? 'achievements.gemsReward'.tr(namedArgs: {'gems': '$count'})
      : '+$count XP';

  @override
  Widget build(BuildContext context) {
    final color = gems ? const Color(0xff8ceeff) : const Color(0xffffdf76);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      decoration: BoxDecoration(
        color: color.withValues(alpha: .1),
        border: Border.all(color: color.withValues(alpha: .3)),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            gems ? Icons.diamond_rounded : Icons.bolt_rounded,
            color: color,
            size: 23,
          ),
          const SizedBox(width: 4),
          Flexible(
            child: FxCount(
              eventId: eventId,
              value: amount,
              animateInitial: true,
              semanticLabel: label(amount),
              builder: (context, count) => Text(
                label(count),
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  color: color,
                  fontWeight: FontWeight.w800,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
