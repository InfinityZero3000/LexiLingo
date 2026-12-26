import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/stat_card.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';

const _disclaimerKey = 'lesson.feedback.disclaimer';

StatusTone _tone(FeedbackBand band) => switch (band) {
  FeedbackBand.strong => StatusTone.success,
  FeedbackBand.partly => StatusTone.warning,
  FeedbackBand.focus => StatusTone.info,
};

/// Lexi's notes on the writing and read-aloud answers of one lesson. It shows
/// bands and the learner's own words, never a score: the grade behind it does
/// not count towards a skill score or a level.
class ProductiveFeedbackNotes extends StatelessWidget {
  const ProductiveFeedbackNotes({super.key, required this.items});

  final List<ProductiveFeedbackItem> items;

  @override
  Widget build(BuildContext context) {
    final groups = [
      for (final kind in FeedbackKind.values)
        (kind, items.where((i) => i.kind == kind).toList()),
    ].where((g) => g.$2.isNotEmpty);
    if (groups.isEmpty) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (kind, entries) in groups) ...[
          _FeedbackGroup(kind: kind, items: entries),
          const SizedBox(height: AppSpacing.md),
        ],
      ],
    );
  }
}

class _FeedbackGroup extends StatelessWidget {
  const _FeedbackGroup({required this.kind, required this.items});

  final FeedbackKind kind;
  final List<ProductiveFeedbackItem> items;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final title = kind == FeedbackKind.writing
        ? 'lesson.feedback.titleWriting'
        : 'lesson.feedback.titleReadAloud';
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.lg),
        child: Semantics(
          liveRegion: true,
          container: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title.tr(), style: theme.textTheme.titleMedium),
              const SizedBox(height: AppSpacing.xs),
              Text(
                _disclaimerKey.tr(),
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              for (var i = 0; i < items.length; i++) ...[
                if (i > 0) const Divider(height: AppSpacing.xl),
                if (i == 0) const SizedBox(height: AppSpacing.md),
                _FeedbackEntry(item: items[i]),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _FeedbackEntry extends StatelessWidget {
  const _FeedbackEntry({required this.item});

  final ProductiveFeedbackItem item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodyMedium?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
    );
    switch (item.status) {
      case FeedbackStatus.pending:
        return Row(
          children: [
            const AppLoader(size: AppSpacing.xl),
            const SizedBox(width: AppSpacing.sm),
            Expanded(child: Text('lesson.feedback.pending'.tr(), style: muted)),
          ],
        );
      case FeedbackStatus.ownWords:
        return Text('lesson.feedback.ownWords'.tr(), style: muted);
      case FeedbackStatus.unavailable:
        return Text('lesson.feedback.unavailable'.tr(), style: muted);
      case FeedbackStatus.ready:
        break;
    }
    if (item.kind == FeedbackKind.readAloud) return _ReadAloudNote(item: item);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var i = 0; i < item.criteria.length; i++) ...[
          if (i > 0) const SizedBox(height: AppSpacing.lg),
          _CriterionNote(criterion: item.criteria[i]),
        ],
      ],
    );
  }
}

class _CriterionNote extends StatelessWidget {
  const _CriterionNote({required this.criterion});

  final FeedbackCriterion criterion;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final name = criterion.criterion;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: AppSpacing.sm,
          runSpacing: AppSpacing.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              'lesson.feedback.criterion.$name'.tr(),
              style: theme.textTheme.labelLarge,
            ),
            StatusPill(
              label: 'lesson.feedback.band.${criterion.band.name}'.tr(),
              tone: _tone(criterion.band),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.xs),
        _Quote(text: criterion.quote),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'lesson.feedback.tip.$name.${criterion.band.name}'.tr(),
          style: theme.textTheme.bodyMedium,
        ),
      ],
    );
  }
}

class _ReadAloudNote extends StatelessWidget {
  const _ReadAloudNote({required this.item});

  final ProductiveFeedbackItem item;

  @override
  Widget build(BuildContext context) {
    final band = item.band ?? FeedbackBand.focus;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        StatusPill(
          label: 'lesson.feedback.band.${band.name}'.tr(),
          tone: _tone(band),
        ),
        const SizedBox(height: AppSpacing.sm),
        _Quote(
          text: 'lesson.feedback.heard'.tr(
            namedArgs: {'text': item.heard ?? ''},
          ),
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'lesson.feedback.readAloudTip.${band.name}'.tr(),
          style: Theme.of(context).textTheme.bodyMedium,
        ),
      ],
    );
  }
}

class _Quote extends StatelessWidget {
  const _Quote({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(left: AppSpacing.sm),
      child: Text(
        text,
        style: theme.textTheme.bodyMedium?.copyWith(
          fontStyle: FontStyle.italic,
          color: theme.colorScheme.onSurfaceVariant,
        ),
      ),
    );
  }
}
