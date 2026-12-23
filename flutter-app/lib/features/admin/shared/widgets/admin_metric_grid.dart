import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Metric cards in equal columns. A row is as tall as its tallest card, so
/// large text never overflows and short cards leave no empty band.
class AdminMetricGrid extends StatelessWidget {
  const AdminMetricGrid({super.key, required this.children});

  final List<Widget> children;

  static int columnsFor(BuildContext context, double width) {
    if (width < 300 || MediaQuery.textScalerOf(context).scale(14) > 18) {
      return 1;
    }
    return width >= 640 ? 4 : 2;
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, c) {
      final columns = columnsFor(context, c.maxWidth);
      return Column(
        children: [
          for (var start = 0; start < children.length; start += columns) ...[
            if (start > 0) const SizedBox(height: AppSpacing.md),
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (var i = start; i < start + columns; i++) ...[
                    if (i > start) const SizedBox(width: AppSpacing.md),
                    Expanded(
                      child: i < children.length
                          ? children[i]
                          : const SizedBox.shrink(),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      );
    },
  );
}
