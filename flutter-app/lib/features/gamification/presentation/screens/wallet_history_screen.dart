import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/paginated_list_view.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/wallet_transaction_row.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';

/// Every gem transaction still kept (the last 12 months), loaded a page at a
/// time as the learner scrolls.
class WalletHistoryScreen extends StatefulWidget {
  const WalletHistoryScreen({super.key});

  @override
  State<WalletHistoryScreen> createState() => _WalletHistoryScreenState();
}

class _WalletHistoryScreenState extends State<WalletHistoryScreen> {
  late final PaginatedListController<WalletTransactionEntity> _controller;

  @override
  void initState() {
    super.initState();
    final provider = context.read<GamificationProvider>();
    _controller = PaginatedListController(
      fetcher: FunctionPageFetcher(
        (request, _) async => PageResult(
          items: await provider.fetchTransactionsPage(
            limit: request.limit,
            offset: request.offset,
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = AppColorRoles.textMuted(theme.brightness == Brightness.dark);
    return Scaffold(
      appBar: AppBar(title: Text('gamification.allTransactions'.tr())),
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: PaginatedListView<WalletTransactionEntity>(
          controller: _controller,
          padding: const EdgeInsets.only(bottom: AppSpacing.xl),
          emptyTitle: 'gamification.noTransactions'.tr(),
          emptyIcon: PhosphorIconsFill.receipt,
          header: Padding(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.lg,
              AppSpacing.md,
              AppSpacing.lg,
              AppSpacing.sm,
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
          ),
          itemBuilder: (context, item, _) =>
              WalletTransactionRow(transaction: item),
        ),
      ),
    );
  }
}
