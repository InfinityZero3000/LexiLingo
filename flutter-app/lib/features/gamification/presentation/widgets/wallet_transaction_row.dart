import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/relative_time.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';

/// The ledger stores server text (some of it raw keys), so the title comes from
/// the source; details are read out of the description where it has them.
String walletTransactionTitle(WalletTransactionEntity t) {
  const prefix = 'gamification.walletTx';
  final text = t.description.trim();
  String? detail(String pattern) => RegExp(pattern).firstMatch(text)?[1];
  String named(String key, String generic, String arg, String? value) =>
      value == null
      ? '$prefix.$generic'.tr()
      : '$prefix.$key'.tr(namedArgs: {arg: value});
  String? translated(String key, String? name) =>
      name != null && t.subjectKey != null && key.trExists() ? key.tr() : name;
  String fallback() => text.isEmpty || RegExp(r'^\w+:[\w-]+$').hasMatch(text)
      ? '$prefix.other'.tr()
      : text;

  switch (t.referenceType) {
    case 'achievement' || 'achievement_batch':
      return named(
        'achievementNamed',
        'achievement',
        'name',
        translated(
          'achievements.catalog.${t.subjectKey}.name',
          detail(r'^(?:Unlocked|Achievement): (.+)$'),
        ),
      );
    case 'daily_streak_reward':
      return named(
        'streakDay',
        'streak',
        'day',
        detail(r'for day (\d+) of streak$'),
      );
    case 'daily_challenge':
      return named(
        'challengeNamed',
        'challenge',
        'name',
        translated(
          'home.challengeTexts.${t.subjectKey}.title',
          detail(r'^Challenge completed: (.+)$'),
        ),
      );
    case 'level_reward':
      return named(
        'levelNumbered',
        'level',
        'level',
        detail(r'^level_reward:(\d+)$'),
      );
    case 'shop_purchase':
      final bought = RegExp(r'^Purchased (\d+)x (.+)$').firstMatch(text);
      if (bought == null) return '$prefix.purchase'.tr();
      final count = bought[1]!;
      final item = shopItemName(
        ShopItemEntity.fromJson({
          'name': bought[2],
          'item_type': t.subjectKey,
          'effects': t.subjectEffects,
        }),
      );
      return named(
        'purchaseNamed',
        'purchase',
        'name',
        count == '1' ? item : '$count× $item',
      );
    case 'daily_bonus':
      return '$prefix.dailyBonus'.tr();
    case 'unit_complete':
      return '$prefix.unitComplete'.tr();
    case 'unit_scramble':
      return '$prefix.unitScramble'.tr();
    case 'league_week':
      return '$prefix.leagueWeek'.tr();
    case 'referral_bonus':
      return '$prefix.referralBonus'.tr();
    case 'referral_reward':
      return '$prefix.referralReward'.tr();
    case 'new_user_starter_reward' || 'starter_reward':
      return '$prefix.starterGift'.tr();
    case 'lesson_complete':
      return '$prefix.lessonComplete'.tr();
    // admin_gift and admin_adjust carry the admin's own reason.
    default:
      return fallback();
  }
}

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
                  walletTransactionTitle(transaction),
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
    'achievement' ||
    'achievement_batch' => (Icons.emoji_events, AppColors.purple),
    'level_reward' => (Icons.military_tech, AppColors.goldDark),
    'league_week' => (Icons.leaderboard, AppColors.primary),
    'unit_complete' => (Icons.flag, AppColors.teal),
    'unit_scramble' => (Icons.shuffle, AppColors.teal),
    'lesson_complete' => (Icons.menu_book, AppColors.primary),
    'admin_adjust' => (Icons.tune, AppColors.orange),
    'referral_bonus' || 'referral_reward' => (Icons.people, AppColors.primary),
    'admin_gift' ||
    'new_user_starter_reward' ||
    'starter_reward' => (Icons.card_giftcard, AppColors.pink),
    'shop_purchase' => (Icons.storefront, AppColors.orange),
    _ when t.isEarning => (Icons.add_circle, AppColors.greenSuccessBright),
    _ => (Icons.remove_circle, AppColors.orange),
  };
}
