import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';

import '../../domain/entities/lesson_review_item.dart';

class LessonReviewList extends StatefulWidget {
  const LessonReviewList({super.key, required this.items});

  final List<LessonReviewItem> items;

  @override
  State<LessonReviewList> createState() => _LessonReviewListState();
}

class _LessonReviewListState extends State<LessonReviewList> {
  LessonReviewStatus? _filter;

  @override
  Widget build(BuildContext context) {
    final items = widget.items;
    if (items.isEmpty) return const SizedBox.shrink();
    final wrong = items.where((i) => i.status == LessonReviewStatus.wrong);
    final skipped = items.where((i) => i.status == LessonReviewStatus.skipped);
    final perfect = wrong.isEmpty && skipped.isEmpty;
    final visible = switch (perfect ? null : _filter) {
      LessonReviewStatus.wrong => wrong.toList(),
      LessonReviewStatus.skipped => skipped.toList(),
      _ => items,
    };
    final rows = visible.isEmpty
        ? Text(LocaleKeys.lesson_review_empty.tr())
        : ConstrainedBox(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(context).height * 0.5,
            ),
            child: ListView.separated(
              key: ValueKey(_filter),
              primary: false,
              shrinkWrap: true,
              padding: EdgeInsets.zero,
              itemCount: visible.length,
              separatorBuilder: (_, _) => const Divider(),
              itemBuilder: (_, index) => _ReviewRow(item: visible[index]),
            ),
          );

    if (perfect) {
      return ExpansionTile(
        tilePadding: EdgeInsets.zero,
        minTileHeight: kMinTapTarget,
        title: Text(LocaleKeys.lesson_review_showAnswers.tr()),
        children: [rows],
      );
    }

    String counted(String key, int count) =>
        key.tr(namedArgs: {'count': '$count'});

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          LocaleKeys.lesson_review_title.tr(),
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: AppSpacing.sm),
        FilterChipBar<LessonReviewStatus?>(
          padding: EdgeInsets.zero,
          selected: _filter,
          onSelected: (value) => setState(() => _filter = value),
          options: [
            FilterOption(
              value: null,
              label: counted(LocaleKeys.lesson_review_all, items.length),
            ),
            FilterOption(
              value: LessonReviewStatus.wrong,
              label: counted(LocaleKeys.lesson_review_wrong, wrong.length),
            ),
            FilterOption(
              value: LessonReviewStatus.skipped,
              label: counted(LocaleKeys.lesson_review_skipped, skipped.length),
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        rows,
      ],
    );
  }
}

class _ReviewRow extends StatelessWidget {
  const _ReviewRow({required this.item});

  final LessonReviewItem item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final (icon, color) = switch (item.status) {
      LessonReviewStatus.correct => (Icons.check_circle, context.status.success),
      LessonReviewStatus.wrong => (Icons.cancel, theme.colorScheme.error),
      LessonReviewStatus.skipped => (
        Icons.remove_circle_outline,
        context.status.warning,
      ),
    };
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            icon,
            color: color,
            semanticLabel: switch (item.status) {
              LessonReviewStatus.correct => LocaleKeys.lesson_correct.tr(),
              LessonReviewStatus.wrong => LocaleKeys.lesson_incorrect.tr(),
              LessonReviewStatus.skipped => null,
            },
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.question,
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall,
                ),
                const SizedBox(height: AppSpacing.xs),
                if (item.status == LessonReviewStatus.skipped)
                  Text(LocaleKeys.lesson_review_skippedLabel.tr())
                else ...[
                  Text(
                    LocaleKeys.lesson_review_yourAnswer.tr(
                      namedArgs: {'answer': item.userAnswer},
                    ),
                  ),
                  if (item.status == LessonReviewStatus.wrong &&
                      (item.correctAnswer?.isNotEmpty ?? false))
                    Text(
                      LocaleKeys.lesson_review_correctAnswer.tr(
                        namedArgs: {'answer': item.correctAnswer!},
                      ),
                    ),
                  if (item.explanation?.isNotEmpty ?? false)
                    Text(item.explanation!, style: theme.textTheme.bodySmall),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
