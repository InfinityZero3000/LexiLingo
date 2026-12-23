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
    final dark = Theme.of(context).brightness == Brightness.dark;
    final actions = [
      _QuickActionButton(
        icon: Icons.store,
        label: 'profile.shop'.tr(),
        gradient: AppColors.warmGradient,
        foreground: AppColors.surfaceDarkInk,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const ShopScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.leaderboard,
        label: 'profile.ranks'.tr(),
        gradient: AppColors.successGradient,
        foreground: AppColors.surfaceDarkInk,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const LeaderboardScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.people,
        label: 'profile.friends'.tr(),
        gradient: dark
            ? AppColors.primaryGradientDark
            : AppColors.indigoGradient,
        foreground: dark ? AppColors.surfaceDarkInk : AppColors.onGradient,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const SocialScreen()),
        ),
      ),
      _QuickActionButton(
        icon: Icons.insights_rounded,
        label: 'profile.progress'.tr(),
        gradient: AppColors.purpleGradient,
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => const MyProgressScreen()),
        ),
      ),
    ];
    Widget line(List<Widget> buttons) => IntrinsicHeight(
      child: Row(
        spacing: AppSpacing.sm,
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
                  spacing: AppSpacing.sm,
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
  final List<Color> gradient;
  final Color foreground;
  final VoidCallback onTap;

  const _QuickActionButton({
    required this.icon,
    required this.label,
    required this.gradient,
    this.foreground = AppColors.onGradient,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(AppRadius.md);
    return Expanded(
      child: Material(
        color: Colors.transparent,
        borderRadius: radius,
        elevation: 4,
        shadowColor: gradient.last.withValues(alpha: .5),
        child: Ink(
          decoration: ShapeDecoration(
            shape: RoundedRectangleBorder(borderRadius: radius),
            gradient: LinearGradient(
              colors: gradient,
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
            ),
          ),
          child: InkWell(
            onTap: onTap,
            borderRadius: radius,
            child: Padding(
              padding: const EdgeInsets.symmetric(
                vertical: AppSpacing.md,
                horizontal: 3,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(icon, color: foreground, size: 24),
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    label,
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.labelMedium?.copyWith(
                      color: foreground,
                      fontWeight: FontWeight.w600,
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
}
