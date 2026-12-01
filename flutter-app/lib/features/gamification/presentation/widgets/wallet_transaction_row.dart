import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/relative_time.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';

/// One gem ledger entry, shared by the wallet and its full history.
class WalletTransactionRow extends StatelessWidget {
  const WalletTransactionRow({super.key, required this.transaction});

  final WalletTransactionEntity transaction;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final isEarning = transaction.isEarning;
    final amountColor = isEarning
        ? AppColors.greenSuccessBright
        : AppColors.orange;
    final (icon, tint) = _iconFor(transaction);

    return Padding(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.md,
      ),
      child: Row(
        children: [
          AppIconTile(icon: icon, color: tint, size: 44),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  transaction.description,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 2),
                Text(
                  relativeTime(transaction.createdAt),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColorRoles.textMuted(isDark),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Text(
            '${isEarning ? '+' : '−'}${transaction.amount.abs()}',
            style: theme.textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.w800,
              color: AppColorRoles.accent(amountColor, isDark),
            ),
          ),
          const SizedBox(width: AppSpacing.xs),
          Icon(
            PhosphorIconsFill.diamond,
            size: 14,
            color: AppColorRoles.accent(amountColor, isDark),
          ),
        ],
      ),
    );
  }

  static (IconData, Color) _iconFor(WalletTransactionEntity t) =>
      switch (t.referenceType) {
        'daily_streak_reward' => (PhosphorIconsFill.fire, AppColors.orange),
        'daily_challenge' ||
        'daily_bonus' => (PhosphorIconsFill.target, AppColors.teal),
        'achievement' => (PhosphorIconsFill.trophy, AppColors.purple),
        'referral_bonus' ||
        'referral_reward' => (PhosphorIconsFill.users, AppColors.primary),
        'new_user_starter_reward' ||
        'starter_reward' => (PhosphorIconsFill.gift, AppColors.pink),
        'shop_purchase' => (PhosphorIconsFill.storefront, AppColors.orange),
        _ when t.isEarning => (
          PhosphorIconsFill.plusCircle,
          AppColors.greenSuccessBright,
        ),
        _ => (PhosphorIconsFill.minusCircle, AppColors.orange),
      };
}
