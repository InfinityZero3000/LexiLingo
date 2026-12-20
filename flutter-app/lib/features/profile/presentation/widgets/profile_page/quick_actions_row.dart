import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/gamification/gamification.dart';
import 'package:lexilingo_app/features/progress/presentation/screens/my_progress_screen.dart';
import 'package:lexilingo_app/features/social/social.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Quick Actions Grid - Navigate to new gamification/social features
class QuickActionsRow extends StatelessWidget {
  const QuickActionsRow({super.key});

  @override
  Widget build(BuildContext context) {
    final actions = [
      _QuickActionButton(
        icon: Icons.store,
        label: 'profile.shop'.tr(),
        color: AppColors.orange,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const ShopScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.leaderboard,
        label: 'profile.ranks'.tr(),
        color: context.status.success,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const LeaderboardScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.people,
        label: 'profile.friends'.tr(),
        color: AppColorRoles.primary(
          Theme.of(context).brightness == Brightness.dark,
        ),
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const SocialScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.insights_rounded,
        label: 'profile.progress'.tr(),
        color: AppColors.purple,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const MyProgressScreen()),
        ),
      ),
    ];
    Widget line(List<Widget> buttons) => IntrinsicHeight(
      child: Row(
        spacing: 6,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: buttons,
      ),
    );
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      child: LayoutBuilder(
        builder: (context, bounds) {
          final compact =
              bounds.maxWidth < 320 * MediaQuery.textScalerOf(context).scale(1);
          return compact
              ? Column(
                  spacing: 6,
                  children: [
                    line(actions.sublist(0, 2)),
                    line(actions.sublist(2)),
                  ],
                )
              : line(actions);
        },
      ),
    );
  }
}

class _QuickActionButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;

  final VoidCallback onTap;

  const _QuickActionButton({
    required this.icon,
    required this.label,
    required this.color,

    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Expanded(
      child: Material(
        color: theme.colorScheme.surface,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(16),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 3),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                CircleAvatar(
                  radius: 19,
                  backgroundColor: color.withValues(alpha: .13),
                  child: Icon(icon, color: color, size: 22),
                ),
                const SizedBox(height: 6),
                Text(
                  label,
                  textAlign: TextAlign.center,
                  style: theme.textTheme.labelMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
