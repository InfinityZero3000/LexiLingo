import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/widgets/view_state.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/recommendation_navigation.dart';
import 'package:provider/provider.dart';

typedef RecommendationOpener =
    void Function(BuildContext context, RecommendationItem item);

class RecommendedForYouSection extends StatelessWidget {
  const RecommendedForYouSection({super.key, this.onOpen = openRecommendation});

  final RecommendationOpener onOpen;

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<RecommendationsProvider>();
    final hasData = provider.items.isNotEmpty;
    if (!hasData && !provider.isLoading) {
      return const SizedBox.shrink();
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'home.recommendations'.tr(),
          style: Theme.of(
            context,
          ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: AppSpacing.sm),
        ViewStateBody(
          isLoading: provider.isLoading,
          hasData: hasData,
          loading: const _RowsSkeleton(),
          builder: (context) => Column(
            children: [
              for (final item in provider.items)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: _RecommendationRow(
                    item: item,
                    onTap: () => onOpen(context, item),
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

class _RowsSkeleton extends StatelessWidget {
  const _RowsSkeleton();

  @override
  Widget build(BuildContext context) =>
      const Column(children: [ListRowSkeleton(), ListRowSkeleton()]);
}

class _RecommendationRow extends StatelessWidget {
  const _RecommendationRow({required this.item, required this.onTap});

  final RecommendationItem item;
  final VoidCallback onTap;

  static IconData _icon(RecommendationKind kind) => switch (kind) {
    RecommendationKind.lesson => Icons.school_rounded,
    RecommendationKind.course => Icons.collections_bookmark_rounded,
  };

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final scheme = theme.colorScheme;
    final muted = AppColorRoles.textMuted(isDark);

    return Material(
      color: scheme.surface.withValues(alpha: isDark ? 0.36 : 0.92),
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        side: BorderSide(color: scheme.outlineVariant.withValues(alpha: 0.55)),
      ),
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Row(
            children: [
              AppIconTile(
                icon: _icon(item.kind),
                color: AppColorRoles.primary(isDark),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      item.title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      recommendationReasonText(item),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(color: muted),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Icon(Icons.arrow_forward_ios_rounded, color: muted, size: 14),
            ],
          ),
        ),
      ),
    );
  }
}
