import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Opens a [ListSheet] (or a widget building one) with the learner sheet chrome.
Future<T?> showListSheet<T>(BuildContext context, WidgetBuilder builder) =>
    showModalBottomSheet<T>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: builder,
    );

/// A short set of values (speeds, durations) as chips; resolves to the pick.
Future<T?> showChoiceSheet<T>(
  BuildContext context, {
  required String title,
  required Map<T, String> options,
  String? subtitle,
  T? selected,
}) => showListSheet<T>(context, (sheetContext) {
  final scheme = Theme.of(sheetContext).colorScheme;
  return ListSheet(
    title: title,
    subtitle: subtitle,
    children: [
      Wrap(
        spacing: AppSpacing.sm,
        runSpacing: AppSpacing.sm,
        children: [
          for (final MapEntry(:key, :value) in options.entries)
            ChoiceChip(
              label: Text(value),
              labelPadding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: AppSpacing.xs,
              ),
              selected: key == selected,
              showCheckmark: false,
              selectedColor: scheme.primary,
              labelStyle: TextStyle(
                fontWeight: FontWeight.w700,
                color: key == selected ? scheme.onPrimary : scheme.onSurface,
              ),
              onSelected: (_) => Navigator.of(sheetContext).pop(key),
            ),
        ],
      ),
    ],
  );
});

/// Title and rows of a list sheet: as tall as its content, scrolling past 85%.
class ListSheet extends StatelessWidget {
  const ListSheet({
    super.key,
    required this.title,
    required this.children,
    this.subtitle,
  });

  final String title;
  final String? subtitle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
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
            Text(
              title,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            if (subtitle case final String text) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(
                text,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
            ],
            const SizedBox(height: AppSpacing.lg),
            for (final (index, child) in children.indexed) ...[
              if (index > 0) const SizedBox(height: AppSpacing.sm),
              child,
            ],
          ],
        ),
      ),
    );
  }
}

/// One row of a [ListSheet], drawn as its own card.
class SheetTile extends StatelessWidget {
  const SheetTile({
    super.key,
    required this.leading,
    required this.title,
    this.subtitle,
    this.trailing,
    this.footer,
    this.onTap,
  });

  final Widget leading;
  final String title;
  final String? subtitle;
  final Widget? trailing;

  /// Sits under the text, full width of the card.
  final Widget? footer;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Material(
      color: scheme.surface,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: AppRadius.lgAll,
        side: BorderSide(color: scheme.outlineVariant),
      ),
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  SizedBox.square(dimension: 48, child: Center(child: leading)),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          title,
                          style: theme.textTheme.titleSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                        if (subtitle case final String text) ...[
                          const SizedBox(height: AppSpacing.xs),
                          Text(
                            text,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: scheme.onSurfaceVariant,
                              height: 1.4,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (trailing case final Widget widget) ...[
                    const SizedBox(width: AppSpacing.sm),
                    widget,
                  ],
                ],
              ),
              if (footer case final Widget widget) ...[
                const SizedBox(height: AppSpacing.md),
                widget,
              ],
            ],
          ),
        ),
      ),
    );
  }
}
