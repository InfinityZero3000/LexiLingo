import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import 'package:provider/provider.dart';

/// "XP x2" while a Double XP boost runs, shown where XP is earned (lessons,
/// games), so the learner sees the boost paying out. Nothing otherwise.
class XpBoostChip extends StatefulWidget {
  const XpBoostChip({super.key});

  @override
  State<XpBoostChip> createState() => _XpBoostChipState();
}

class _XpBoostChipState extends State<XpBoostChip> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      try {
        context.read<GamificationProvider>().ensureInventoryLoaded();
      } on ProviderNotFoundException {
        // A screen hosted without the wallet (tests, previews): no chip.
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    num? multiplier;
    try {
      multiplier = context.select<GamificationProvider, num?>(_bestMultiplier);
    } on ProviderNotFoundException {
      return const SizedBox.shrink();
    }
    if (multiplier == null) return const SizedBox.shrink();
    return _chip(context, multiplier);
  }

  static num? _bestMultiplier(GamificationProvider provider) {
    num? best;
    for (final boost in provider.activeBoosts) {
      if (boost.item.effectType != ShopItemEntity.effectDoubleXP) continue;
      final value = boost.item.effects['multiplier'];
      final m = value is num ? value : 2;
      if (best == null || m > best) best = m;
    }
    return best;
  }

  Widget _chip(BuildContext context, num multiplier) {
    final theme = Theme.of(context);
    final accent = AppColorRoles.accent(
      AppColors.orange,
      theme.brightness == Brightness.dark,
    );
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.14),
        borderRadius: AppRadius.pillAll,
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(PhosphorIconsFill.lightning, size: 16, color: accent),
          const SizedBox(width: AppSpacing.xs),
          Text(
            'games.fx.xpMultiplier'.tr(
              namedArgs: {'multiplier': '${multiplier.toInt()}'},
            ),
            style: theme.textTheme.labelLarge?.copyWith(
              color: accent,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      ),
    );
  }
}
