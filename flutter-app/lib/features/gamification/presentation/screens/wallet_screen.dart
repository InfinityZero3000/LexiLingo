import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/error_widget.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/wallet_history_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/theme/reward_palette.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/wallet_guide_sheet.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/wallet_transaction_row.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';

/// Gem balance, where to spend it, how to earn it and the latest history.
///
/// Every block sizes to its content (no fixed-height header), so a large
/// text scale grows the page instead of clipping it.
class WalletScreen extends StatefulWidget {
  const WalletScreen({super.key});

  @override
  State<WalletScreen> createState() => _WalletScreenState();
}

class _WalletScreenState extends State<WalletScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() {
    final provider = context.read<GamificationProvider>();
    return Future.wait([provider.loadWallet(), provider.loadTransactions()]);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('gamification.gems'.tr()),
        actions: [
          IconButton(
            tooltip: 'gamification.walletGuide'.tr(),
            icon: const Icon(PhosphorIconsBold.question),
            onPressed: () => showWalletGuide(context),
          ),
        ],
      ),
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: Consumer<GamificationProvider>(
          builder: (context, provider, _) {
            final recent = provider.transactions
                .take(GamificationProvider.recentTransactionLimit)
                .toList();
            return RefreshIndicator(
              onRefresh: _load,
              child: CustomScrollView(
                physics: const AlwaysScrollableScrollPhysics(),
                slivers: [
                  SliverPadding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    sliver: SliverList.list(
                      children: [
                        _BalancePanel(provider: provider),
                        if (provider.walletUnavailable) ...[
                          const SizedBox(height: AppSpacing.md),
                          ErrorDisplayWidget.fromMessage(
                            message: 'errors.loadFailed'.tr(),
                            onRetry: provider.loadWallet,
                            compact: true,
                          ),
                        ],
                        const SizedBox(height: AppSpacing.lg),
                        const _SpendPanel(),
                        const SizedBox(height: AppSpacing.lg),
                        const _EarnPanel(),
                        const SizedBox(height: AppSpacing.xl),
                        _HistoryHeader(showSeeAll: recent.isNotEmpty),
                      ],
                    ),
                  ),
                  if (recent.isEmpty)
                    const SliverToBoxAdapter(child: _EmptyHistory())
                  else
                    SliverList.separated(
                      itemCount: recent.length,
                      itemBuilder: (_, i) =>
                          WalletTransactionRow(transaction: recent[i]),
                      separatorBuilder: (_, __) =>
                          const Divider(height: 1, indent: 72),
                    ),
                  const SliverToBoxAdapter(child: _RetentionNote()),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}

class _BalancePanel extends StatelessWidget {
  const _BalancePanel({required this.provider});

  final GamificationProvider provider;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final onCard = AppColors.surfaceLight;
    final wallet = provider.wallet;
    final balanceStyle = theme.textTheme.displaySmall?.copyWith(
      fontWeight: FontWeight.w800,
      color: onCard,
    );
    return Container(
      padding: const EdgeInsets.all(AppSpacing.xl),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: RewardPalette.walletGradient,
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: AppRadius.xlAll,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(PhosphorIconsFill.diamond, color: onCard, size: 36),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if (wallet == null)
                      Semantics(
                        label:
                            (provider.walletUnavailable
                                    ? 'errors.loadFailed'
                                    : 'common.loading')
                                .tr(),
                        child: Text('—', style: balanceStyle),
                      )
                    else
                      // No begin: the first build shows the balance as is,
                      // later changes tween from the old one.
                      TweenAnimationBuilder<int>(
                        tween: IntTween(end: provider.gems),
                        duration: const Duration(milliseconds: 600),
                        curve: Curves.easeOutCubic,
                        builder: (_, value, __) =>
                            Text('$value', style: balanceStyle),
                      ),
                    Text(
                      'gamification.gems'.tr(),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: onCard.withValues(alpha: 0.85),
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.lg),
          Row(
            children: [
              Expanded(
                child: _BalanceStat(
                  icon: PhosphorIconsBold.arrowUp,
                  label: 'gamification.earned'.tr(),
                  value: wallet?.totalEarned.toString() ?? '—',
                ),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: _BalanceStat(
                  icon: PhosphorIconsBold.arrowDown,
                  label: 'gamification.spent'.tr(),
                  value: wallet?.totalSpent.toString() ?? '—',
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _BalanceStat extends StatelessWidget {
  const _BalanceStat({
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const onCard = AppColors.surfaceLight;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: onCard.withValues(alpha: 0.16),
        borderRadius: AppRadius.mdAll,
      ),
      child: Row(
        children: [
          Icon(icon, size: 16, color: onCard),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  value,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: onCard,
                  ),
                ),
                Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: onCard.withValues(alpha: 0.85),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// The one primary action: gems are only worth something in the Shop.
class _SpendPanel extends StatelessWidget {
  const _SpendPanel();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = AppColorRoles.textMuted(theme.brightness == Brightness.dark);
    return AppSurface(
      padding: const EdgeInsets.all(AppSpacing.lg),
      onTap: () => LearnerRoute.push(context, (_) => const ShopScreen()),
      child: Row(
        children: [
          const AppIconTile(
            icon: PhosphorIconsFill.storefront,
            color: AppColors.purple,
            size: 48,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'gamification.spendTitle'.tr(),
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  'gamification.spendSubtitle'.tr(),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: muted,
                    height: 1.4,
                  ),
                ),
              ],
            ),
          ),
          Icon(PhosphorIconsBold.caretRight, color: muted, size: 18),
        ],
      ),
    );
  }
}

class _EarnPanel extends StatelessWidget {
  const _EarnPanel();

  // Amounts mirror the backend: progress.claim_daily_reward's 7-day cycle,
  // challenges' daily bonus and referral's _REFERRAL_REWARD_GEMS.
  static const _rows = [
    (PhosphorIconsFill.fire, AppColors.orange, 'earnTipDailyReward', '+5–50'),
    (PhosphorIconsFill.target, AppColors.teal, 'earnTipAllChallenges', '+10'),
    (PhosphorIconsFill.trophy, AppColors.purple, 'earnTipAchievements', null),
    (PhosphorIconsFill.users, AppColors.primary, 'earnTipReferral', '+50'),
  ];

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final reward = AppColorRoles.accent(AppColors.purple, isDark);
    return AppSurface(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'gamification.howToEarnGems'.tr(),
            style: theme.textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          ),
          for (final (icon, color, key, amount) in _rows)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.md),
              child: Row(
                children: [
                  AppIconTile(icon: icon, color: color, size: 36),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    flex: 3,
                    child: Text(
                      'gamification.$key'.tr(),
                      style: theme.textTheme.bodyMedium,
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  // "Varies" is a word, not a number: it may wrap at 2x text.
                  Flexible(
                    flex: 2,
                    child: Text(
                      amount ?? 'gamification.earnVaries'.tr(),
                      textAlign: TextAlign.end,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: reward,
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _HistoryHeader extends StatelessWidget {
  const _HistoryHeader({required this.showSeeAll});

  final bool showSeeAll;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'gamification.transactionHistory'.tr(),
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w800,
                ),
              ),
              Text(
                'gamification.recentTransactions'.tr(
                  namedArgs: {
                    'count': '${GamificationProvider.recentTransactionLimit}',
                  },
                ),
                style: theme.textTheme.bodySmall?.copyWith(
                  color: AppColorRoles.textMuted(
                    theme.brightness == Brightness.dark,
                  ),
                ),
              ),
            ],
          ),
        ),
        if (showSeeAll)
          TextButton(
            onPressed: () =>
                LearnerRoute.push(context, (_) => const WalletHistoryScreen()),
            child: Text('common.seeAll'.tr()),
          ),
      ],
    );
  }
}

class _EmptyHistory extends StatelessWidget {
  const _EmptyHistory();

  @override
  Widget build(BuildContext context) {
    final muted = AppColorRoles.textMuted(
      Theme.of(context).brightness == Brightness.dark,
    );
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.xxl),
      child: Column(
        children: [
          Icon(PhosphorIconsFill.receipt, size: 44, color: muted),
          const SizedBox(height: AppSpacing.md),
          Text(
            'gamification.noTransactions'.tr(),
            textAlign: TextAlign.center,
            style: TextStyle(color: muted),
          ),
        ],
      ),
    );
  }
}

class _RetentionNote extends StatelessWidget {
  const _RetentionNote();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = AppColorRoles.textMuted(theme.brightness == Brightness.dark);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.md,
        AppSpacing.lg,
        AppSpacing.xxl,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(PhosphorIconsFill.info, size: 16, color: muted),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              'gamification.retentionNote'.tr(),
              style: theme.textTheme.bodySmall?.copyWith(
                color: muted,
                height: 1.4,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
