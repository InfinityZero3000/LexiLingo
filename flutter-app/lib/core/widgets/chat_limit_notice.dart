import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/features/premium/presentation/screens/paywall_screen.dart';

/// Why the last chat message was refused (HTTP 429), above a chat input.
/// [offersPremium] is true for the Free daily cap, which Premium lifts.
class ChatLimitNotice extends StatelessWidget {
  const ChatLimitNotice({
    super.key,
    required this.text,
    required this.offersPremium,
    this.onDismiss,
  });

  final String text;
  final bool offersPremium;
  final VoidCallback? onDismiss;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AppSurface(
      fill: theme.colorScheme.secondaryContainer,
      radius: AppRadius.mdAll,
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      child: Row(
        children: [
          Expanded(
            child: Text(
              text,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSecondaryContainer,
              ),
            ),
          ),
          if (offersPremium)
            ValueListenableBuilder<bool>(
              valueListenable: PurchasesService.instance.availability,
              builder: (context, available, _) => available
                  ? TextButton(
                      onPressed: () => Navigator.of(context).push<bool>(
                        MaterialPageRoute(
                          builder: (_) => const PaywallScreen(),
                        ),
                      ),
                      child: Text('premium.title'.tr()),
                    )
                  : const SizedBox.shrink(),
            ),
          if (onDismiss != null)
            IconButton(
              onPressed: onDismiss,
              tooltip: MaterialLocalizations.of(context).closeButtonTooltip,
              icon: const Icon(Icons.close_rounded),
            ),
        ],
      ),
    );
  }
}
