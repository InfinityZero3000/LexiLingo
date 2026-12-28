import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/relative_time.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';

/// One gem ledger entry, shared by the wallet and its full history.
class WalletTransactionRow extends StatelessWidget {
  const WalletTransactionRow({super.key, required this.transaction});

  final WalletTransactionEntity transaction;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isEarning = transaction.isEarning;
    final amountColor = isEarning
        ? context.status.success
        : theme.colorScheme.onSurface;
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
                  maxLines:
                      transaction.referenceType?.startsWith('admin_') ?? false
                      ? 10
                      : 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 2),
                Text(
                  relativeTime(transaction.createdAt),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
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
              color: amountColor,
            ),
          ),
          const SizedBox(width: AppSpacing.xs),
          Icon(Icons.diamond, size: 14, color: amountColor),
        ],
      ),
    );
  }

  static (IconData, Color) _iconFor(
    WalletTransactionEntity t,
  ) => switch (t.referenceType) {
    'daily_streak_reward' => (Icons.local_fire_department, AppColors.orange),
    'daily_challenge' || 'daily_bonus' => (Icons.track_changes, AppColors.teal),
    'achievement' => (Icons.emoji_events, AppColors.purple),
    'referral_bonus' || 'referral_reward' => (Icons.people, AppColors.primary),
    'admin_gift' ||
    'new_user_starter_reward' ||
    'starter_reward' => (Icons.card_giftcard, AppColors.pink),
    'shop_purchase' => (Icons.storefront, AppColors.orange),
    _ when t.isEarning => (Icons.add_circle, AppColors.greenSuccessBright),
    _ => (Icons.remove_circle, AppColors.orange),
  };
}
