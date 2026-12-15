import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';

import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

import 'power_up_protocol.dart';

export 'power_up_activation.dart' show PowerUpEffects;

/// Horizontal tray of owned in-game power-ups (Time Freeze, Skip Token,
/// Magnifying Glass, Shield, ...) for a mini-game screen to consume mid-play.
///
/// Only power-ups the player actually owns (quantity > 0) are shown, filtered
/// to [availableTypes] — the subset of the 10 power-up `item_type`s that make
/// sense for that particular game. Tapping consumes one via
/// [GamificationProvider.useItemWithEffects] and, on success, calls [onUse]
/// with the item type and its effects payload so the screen can apply the
/// gameplay effect (e.g. add seconds to a timer).
class GamePowerUpTray extends StatefulWidget {
  final List<String> availableTypes;
  final PowerUpEffects feedback;

  /// True only if the current question actually accepted the effect.
  final FutureOr<bool> Function(String itemType, Map<String, dynamic> effects)
  onUse;
  final bool enabled;
  final String? gameSessionId;

  /// The word or question on screen: hints are worked out on the server,
  /// which holds its answer.
  final String? gameItemId;
  final ValueChanged<bool>? onUsePendingChanged;
  final Set<String> disabledTypes;

  const GamePowerUpTray({
    super.key,
    required this.availableTypes,
    required this.onUse,
    required this.feedback,
    this.enabled = true,
    this.gameSessionId,
    this.gameItemId,
    this.onUsePendingChanged,
    this.disabledTypes = const {},
  });

  @override
  State<GamePowerUpTray> createState() => _GamePowerUpTrayState();
}

class _GamePowerUpTrayState extends State<GamePowerUpTray> {
  bool _using = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<GamificationProvider>().ensureInventoryLoaded();
    });
  }

  bool _beginUse() {
    if (!widget.enabled || _using) return false;
    setState(() => _using = true);
    return true;
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.gameSessionId;
    final item = widget.gameItemId;
    bool current() =>
        mounted && widget.gameSessionId == session && widget.gameItemId == item;
    final onUse = widget.onUse;
    final onUsePendingChanged = widget.onUsePendingChanged;
    return Consumer<GamificationProvider>(
      builder: (context, provider, _) {
        final entries = widget.availableTypes
            .map((type) => (type: type, owned: provider.powerUpsOf(type)))
            .where((entry) => entry.owned.isNotEmpty)
            .toList();
        if (entries.isEmpty) {
          if (provider.isLoadingInventory) {
            return const LinearProgressIndicator(minHeight: 2);
          }
          if (provider.inventoryError != null) {
            return TextButton.icon(
              onPressed: provider.loadInventory,
              icon: const Icon(Icons.refresh),
              label: Text('games.retryPowerUps'.tr()),
            );
          }
          return const SizedBox.shrink();
        }

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    'games.powerUps'.tr(),
                    style: Theme.of(context).textTheme.labelMedium,
                  ),
                ),
                if (provider.inventoryError != null)
                  IconButton(
                    onPressed: provider.loadInventory,
                    tooltip: 'games.retryPowerUps'.tr(),
                    icon: const Icon(Icons.refresh),
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.xs),
            SizedBox(
              height: 52,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                itemCount: entries.length,
                separatorBuilder: (_, __) =>
                    const SizedBox(width: AppSpacing.sm),
                itemBuilder: (context, index) {
                  final entry = entries[index];
                  final quantity = entry.owned.fold<int>(
                    0,
                    (sum, inv) => sum + inv.quantity,
                  );
                  return _PowerUpButton(
                    key: ValueKey(entry.owned.first.id),
                    itemType: entry.type,
                    inventoryId: entry.owned.first.id,
                    itemName: entry.owned.first.item.name,
                    unavailable: widget.disabledTypes.contains(entry.type),
                    quantity: quantity,
                    enabled:
                        widget.enabled &&
                        !_using &&
                        !widget.disabledTypes.contains(entry.type),
                    gameSessionId: widget.gameSessionId,
                    gameItemId: widget.gameItemId,
                    tryBeginUse: _beginUse,
                    onUsed: (type, effects, origin) async {
                      if (!current()) return;
                      if (!validPowerUpData(type, effects)) {
                        AppNotifier.error('games.powerUpFailed'.tr());
                        return;
                      }
                      final applied = await onUse(type, effects);
                      if (!current()) return;
                      if (applied) {
                        widget.feedback.activate(type, effects, origin);
                      } else {
                        AppNotifier.error('games.powerUpFailed'.tr());
                      }
                    },
                    onUsePendingChanged: (pending) {
                      if (mounted && !pending) setState(() => _using = false);
                      onUsePendingChanged?.call(pending);
                    },
                  );
                },
              ),
            ),
          ],
        );
      },
    );
  }
}

class _PowerUpButton extends StatefulWidget {
  final String itemType;
  final String inventoryId;
  final String itemName;
  final bool unavailable;
  final int quantity;
  final bool enabled;
  final String? gameSessionId;
  final String? gameItemId;
  final Future<void> Function(
    String itemType,
    Map<String, dynamic> effects,
    Offset? origin,
  )
  onUsed;
  final ValueChanged<bool>? onUsePendingChanged;
  final bool Function() tryBeginUse;

  const _PowerUpButton({
    super.key,
    required this.itemType,
    required this.inventoryId,
    required this.itemName,
    required this.unavailable,
    required this.quantity,
    required this.enabled,
    required this.gameSessionId,
    required this.gameItemId,
    required this.onUsed,
    required this.onUsePendingChanged,
    required this.tryBeginUse,
  });

  @override
  State<_PowerUpButton> createState() => _PowerUpButtonState();
}

class _PowerUpButtonState extends State<_PowerUpButton> {
  bool _isUsing = false;

  Future<void> _handleTap() async {
    if (_isUsing || !widget.enabled || !widget.tryBeginUse()) return;
    setState(() => _isUsing = true);
    final itemType = widget.itemType;
    final onUsed = widget.onUsed;
    final box = context.findRenderObject();
    final origin = box is RenderBox && box.hasSize
        ? box.localToGlobal(box.size.center(Offset.zero))
        : null;
    final onPendingChanged = widget.onUsePendingChanged;
    onPendingChanged?.call(true);
    try {
      final effects = await context
          .read<GamificationProvider>()
          .useItemWithEffects(
            widget.inventoryId,
            gameSessionId: widget.gameSessionId,
            gameItemId: widget.gameItemId,
          );
      if (effects != null) {
        await onUsed(itemType, effects, origin);
      } else if (mounted) {
        AppNotifier.error('games.powerUpFailed'.tr());
      }
    } finally {
      onPendingChanged?.call(false);
      if (mounted) setState(() => _isUsing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final canUse = widget.enabled && !_isUsing;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = powerUpAccentColor(widget.itemType, isDark: isDark);
    final badgeText = powerUpInk(accent);
    return Opacity(
      opacity: canUse ? 1.0 : 0.5,
      child: Tooltip(
        message: widget.unavailable
            ? '${widget.itemName} · ${'games.powerUpUnavailable'.tr()}'
            : widget.itemName,
        child: GestureDetector(
          onTap: canUse ? _handleTap : null,
          child: Container(
            width: 48,
            height: 48,
            decoration: BoxDecoration(
              color: accent.withValues(alpha: isDark ? 0.18 : 0.12),
              borderRadius: BorderRadius.circular(AppRadius.md),
              border: Border.all(
                color: accent.withValues(alpha: isDark ? 0.45 : 0.35),
              ),
            ),
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                Center(
                  child: _isUsing
                      ? SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: accent,
                          ),
                        )
                      : CustomPaint(
                          size: const Size.square(29),
                          painter: PowerUpGlyph(
                            widget.itemType,
                            Theme.of(context).colorScheme.onSurface,
                          ),
                        ),
                ),
                Positioned(
                  right: -4,
                  top: -4,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.xs,
                      vertical: 1,
                    ),
                    decoration: BoxDecoration(
                      color: accent,
                      borderRadius: BorderRadius.circular(AppRadius.sm),
                    ),
                    child: Text(
                      '${widget.quantity}',
                      style: Theme.of(context).textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.bold,
                        color: badgeText,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Persistent pill shown while an "armed" power-up (one that waits for the
/// next relevant game event rather than applying instantly, e.g. Mistake
/// Shield or Lucky Clover) is still active, so the player knows it's primed.
class ActivePowerUpBadge extends StatelessWidget {
  final String itemType;
  final String label;

  const ActivePowerUpBadge({
    super.key,
    required this.itemType,
    required this.label,
  });

  @override
  Widget build(BuildContext context) {
    final badge = _badge(context);
    if (MediaQuery.disableAnimationsOf(context)) return badge;
    // Pops in once when armed; no endless pulse on a screen kept open.
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0.8, end: 1),
      duration: const Duration(milliseconds: 350),
      curve: Curves.easeOutBack,
      builder: (_, scale, child) => Transform.scale(scale: scale, child: child),
      child: badge,
    );
  }

  Widget _badge(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = powerUpAccentColor(itemType, isDark: isDark);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.18 : 0.12),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: accent.withValues(alpha: isDark ? 0.45 : 0.35),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          CustomPaint(
            size: const Size.square(18),
            painter: PowerUpGlyph(
              itemType,
              Theme.of(context).colorScheme.onSurface,
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Flexible(
            child: Text(
              label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.bold,
                color: Theme.of(context).colorScheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
