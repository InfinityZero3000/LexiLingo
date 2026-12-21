import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Review Quality Buttons Widget
/// Clean Code: Single responsibility - quality rating input
class ReviewQualityButtons extends StatelessWidget {
  final Function(ReviewQuality) onQualitySelected;
  final bool isLoading;
  final ReviewQuality? selected;

  const ReviewQualityButtons({
    super.key,
    required this.onQualitySelected,
    this.isLoading = false,
    this.selected,
  });

  @override
  Widget build(BuildContext context) {
    Widget feedback(ReviewQuality quality, Widget child) => FxPop(
      eventId: selected == quality ? quality : null,
      strength: .075,
      child: Material(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        color: selected == quality
            ? Theme.of(context).colorScheme.primary.withValues(alpha: .15)
            : Colors.transparent,
        child: child,
      ),
    );

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: Theme.of(context).brightness == Brightness.dark
            ? AppColors.surfaceDarkMuted
            : Colors.white,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.05),
            blurRadius: 10,
            offset: const Offset(0, -5),
          ),
        ],
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            'flashcard.howWellDidYouKnow'.tr(),
            style: Theme.of(
              context,
            ).textTheme.bodyMedium!.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: AppSpacing.sm),

          LayoutBuilder(
            builder: (context, box) {
              final choices = <Widget>[
                feedback(
                  ReviewQuality.hard,
                  _QualityButton(
                    label: 'flashcard.again'.tr(),
                    subLabel: 'flashcard.hardDifficulty'.tr(),
                    color: Theme.of(context).colorScheme.error,
                    quality: ReviewQuality.hard,
                    onPressed: isLoading ? null : onQualitySelected,
                  ),
                ),

                feedback(
                  ReviewQuality.good,
                  _QualityButton(
                    label: 'flashcard.goodDifficulty'.tr(),
                    subLabel: 'flashcard.mediumDifficulty'.tr(),
                    color: AppColors.orange,
                    quality: ReviewQuality.good,
                    onPressed: isLoading ? null : onQualitySelected,
                  ),
                ),

                feedback(
                  ReviewQuality.easy,
                  _QualityButton(
                    label: 'flashcard.easyDifficulty'.tr(),
                    subLabel: 'flashcard.perfectDifficulty'.tr(),
                    color: context.status.success,
                    quality: ReviewQuality.easy,
                    onPressed: isLoading ? null : onQualitySelected,
                  ),
                ),
              ];
              if (MediaQuery.textScalerOf(context).scale(16) > 21 ||
                  box.maxWidth < 300) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final choice in choices)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: choice,
                      ),
                  ],
                );
              }
              return Row(
                children: [
                  for (final (i, choice) in choices.indexed) ...[
                    if (i > 0) const SizedBox(width: 10),
                    Expanded(child: choice),
                  ],
                ],
              );
            },
          ),
          const SizedBox(height: AppSpacing.xs),
          // Advanced options (collapsible)
          Wrap(
            alignment: WrapAlignment.center,
            children: [
              feedback(
                ReviewQuality.blackout,
                TextButton(
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, kMinTapTarget),
                  ),
                  onPressed: isLoading
                      ? null
                      : () => onQualitySelected(ReviewQuality.blackout),
                  child: Text(
                    'flashcard.blackout'.tr(),
                    style: Theme.of(context).textTheme.bodySmall!.copyWith(
                      color: Theme.of(
                        context,
                      ).colorScheme.onSurfaceVariant.withValues(alpha: 0.7),
                    ),
                  ),
                ),
              ),
              feedback(
                ReviewQuality.perfect,
                TextButton(
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, kMinTapTarget),
                  ),
                  onPressed: isLoading
                      ? null
                      : () => onQualitySelected(ReviewQuality.perfect),
                  child: Text(
                    'flashcard.perfectFive'.tr(),
                    style: Theme.of(context).textTheme.bodySmall!.copyWith(
                      color: Theme.of(
                        context,
                      ).colorScheme.onSurfaceVariant.withValues(alpha: 0.7),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _QualityButton extends StatelessWidget {
  final String label;
  final String subLabel;
  final Color color;
  final ReviewQuality quality;
  final Function(ReviewQuality)? onPressed;

  const _QualityButton({
    required this.label,
    required this.subLabel,
    required this.color,
    required this.quality,
    this.onPressed,
  });

  @override
  Widget build(BuildContext context) {
    final isEnabled = onPressed != null;

    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: isEnabled ? () => onPressed!(quality) : null,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        child: Container(
          padding: const EdgeInsets.symmetric(
            vertical: AppSpacing.sm,
            horizontal: AppSpacing.xs,
          ),
          decoration: BoxDecoration(
            color: color.withValues(alpha: 0.1),
            borderRadius: BorderRadius.circular(AppRadius.lg),
            border: Border.all(color: color.withValues(alpha: 0.3), width: 2),
          ),
          child: Column(
            children: [
              Text(
                label,
                textAlign: TextAlign.center,
                style: TextStyle(
                  color: color,
                  fontSize: 18,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 2),
              Text(
                subLabel,
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodySmall!.copyWith(
                  color: color.withValues(alpha: 0.7),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
