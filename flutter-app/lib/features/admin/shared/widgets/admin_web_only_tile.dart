import 'admin_web_action.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Tells the reader that an action exists but only on the web admin, where
/// bulk and destructive work has the room and the confirmations it needs.
class AdminWebOnlyTile extends StatelessWidget {
  const AdminWebOnlyTile({super.key, this.messageKey, this.route});

  final String? messageKey;

  /// Where the action lives on the web when it is not the current screen.
  final String? route;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Row(
        children: [
          route == null
              ? AdminWebAction.current(context)
              : AdminWebAction(route: route!),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              (messageKey ?? 'admin.content.webOnly').tr(),
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
