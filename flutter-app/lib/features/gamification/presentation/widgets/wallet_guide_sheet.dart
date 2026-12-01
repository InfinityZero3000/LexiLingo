import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';

/// The wallet's "?": what gems are, how to earn them, where they are spent
/// and how bought items are used. Every answer mirrors a backend rule.
Future<void> showWalletGuide(BuildContext context) =>
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _WalletGuideSheet(host: context),
    );

class _WalletGuideSheet extends StatelessWidget {
  const _WalletGuideSheet({required this.host});

  /// The wallet's context: the sheet's own is gone once it pops.
  final BuildContext host;

  static const _questions = [
    'what',
    'earn',
    'spend',
    'use',
    'verify',
    'history',
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    return ConstrainedBox(
      constraints: BoxConstraints(
        maxHeight: MediaQuery.sizeOf(context).height * 0.85,
      ),
      child: SafeArea(
        top: false,
        child: ListView(
          shrinkWrap: true,
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg,
            0,
            AppSpacing.lg,
            AppSpacing.lg,
          ),
          children: [
            Row(
              children: [
                const AppIconTile(
                  icon: PhosphorIconsFill.question,
                  color: AppColors.purple,
                  size: 44,
                ),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Text(
                    'gamification.walletGuide'.tr(),
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            for (final key in _questions)
              ExpansionTile(
                initiallyExpanded: key == 'spend',
                tilePadding: EdgeInsets.zero,
                childrenPadding: const EdgeInsets.only(bottom: AppSpacing.md),
                expandedAlignment: Alignment.centerLeft,
                shape: const Border(),
                collapsedShape: const Border(),
                title: Text(
                  'gamification.faq.${key}Q'.tr(),
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                children: [
                  Text(
                    'gamification.faq.${key}A'.tr(),
                    style: theme.textTheme.bodyMedium?.copyWith(
                      height: 1.5,
                      color: AppColorRoles.textMuted(isDark),
                    ),
                  ),
                ],
              ),
            const SizedBox(height: AppSpacing.md),
            FilledButton.icon(
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(48),
              ),
              onPressed: () {
                Navigator.of(context).pop();
                LearnerRoute.push(host, (_) => const ShopScreen());
              },
              icon: const Icon(PhosphorIconsFill.storefront),
              label: Text('gamification.openShop'.tr()),
            ),
          ],
        ),
      ),
    );
  }
}
