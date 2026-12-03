import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';

/// Options a hint struck out, for every [ExerciseOptionCard] below it.
///
/// The ten choice widgets all draw their options with that card, so the hint
/// reaches them here instead of through ten new constructor parameters.
class LessonHintScope extends InheritedWidget {
  const LessonHintScope({
    super.key,
    required this.struck,
    required super.child,
  });

  final Set<String> struck;

  static bool isStruck(BuildContext context, String option) =>
      context
          .dependOnInheritedWidgetOfExactType<LessonHintScope>()
          ?.struck
          .contains(option) ??
      false;

  @override
  bool updateShouldNotify(LessonHintScope oldWidget) =>
      !setEquals(oldWidget.struck, struck);
}

/// 💡 with the hints left in this lesson.
class LessonHintButton extends StatelessWidget {
  const LessonHintButton({
    super.key,
    required this.remaining,
    required this.loading,
    required this.used,
    required this.onPressed,
  });

  final int remaining;
  final bool loading;

  /// This question already has its hint: the button shows it as spent.
  final bool used;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColorRoles.accent(AppColors.orange, isDark);
    return Semantics(
      button: true,
      label: 'lesson.hintsLeft'.tr(namedArgs: {'count': '$remaining'}),
      child: Tooltip(
        message: 'lesson.hintsLeft'.tr(namedArgs: {'count': '$remaining'}),
        child: InkWell(
          onTap: loading || used ? null : onPressed,
          borderRadius: AppRadius.pillAll,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 44, minWidth: 44),
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.md,
                vertical: AppSpacing.sm,
              ),
              decoration: BoxDecoration(
                color: accent.withValues(alpha: used ? 0.28 : 0.14),
                borderRadius: AppRadius.pillAll,
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (loading)
                    SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: accent,
                      ),
                    )
                  else
                    Icon(PhosphorIconsFill.lightbulb, size: 18, color: accent),
                  const SizedBox(width: AppSpacing.xs),
                  Text(
                    '$remaining',
                    style: theme.textTheme.labelLarge?.copyWith(
                      fontWeight: FontWeight.w800,
                      color: accent,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// A text hint (first letter, first word, one pair), slid in above the task.
class LessonHintBanner extends StatelessWidget {
  const LessonHintBanner({super.key, required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final reduceMotion = MediaQuery.disableAnimationsOf(context);
    final card = Container(
      margin: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        0,
        AppSpacing.lg,
        AppSpacing.sm,
      ),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: AppColors.orange.withValues(alpha: 0.12),
        borderRadius: AppRadius.lgAll,
        border: Border.all(color: AppColors.orange.withValues(alpha: 0.35)),
      ),
      child: Row(
        children: [
          const AppIconTile(
            icon: PhosphorIconsFill.lightbulb,
            color: AppColors.orange,
            size: 36,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Text(
              'lesson.exercise.hintLabel'.tr(namedArgs: {'hint': text}),
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w700,
                letterSpacing: 0.5,
              ),
            ),
          ),
        ],
      ),
    );
    if (reduceMotion) return card;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0, end: 1),
      duration: const Duration(milliseconds: 250),
      curve: Curves.easeOut,
      builder: (_, t, child) => Opacity(
        opacity: t,
        child: Transform.translate(
          offset: Offset(0, (1 - t) * -12),
          child: child,
        ),
      ),
      child: card,
    );
  }
}

/// Out of hints: use an owned Hint Pack, or buy one. Resolves to true once
/// hints were added to this lesson.
Future<bool> showOutOfHintsSheet(
  BuildContext context, {
  required int ownedPacks,
  required int? packPrice,
  required int gems,
  required Future<bool> Function() onRefill,
}) async {
  final added = await showModalBottomSheet<bool>(
    context: context,
    showDragHandle: true,
    isScrollControlled: true,
    builder: (_) => _OutOfHintsSheet(
      ownedPacks: ownedPacks,
      packPrice: packPrice,
      gems: gems,
      onRefill: onRefill,
    ),
  );
  return added ?? false;
}

class _OutOfHintsSheet extends StatefulWidget {
  const _OutOfHintsSheet({
    required this.ownedPacks,
    required this.packPrice,
    required this.gems,
    required this.onRefill,
  });

  final int ownedPacks;
  final int? packPrice;
  final int gems;
  final Future<bool> Function() onRefill;

  @override
  State<_OutOfHintsSheet> createState() => _OutOfHintsSheetState();
}

class _OutOfHintsSheetState extends State<_OutOfHintsSheet> {
  bool _busy = false;
  bool _failed = false;

  Future<void> _refill() async {
    setState(() {
      _busy = true;
      _failed = false;
    });
    var ok = false;
    try {
      ok = await widget.onRefill();
    } catch (_) {}
    if (!mounted) return;
    if (ok) {
      Navigator.of(context).pop(true);
    } else {
      setState(() {
        _busy = false;
        _failed = true;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final owned = widget.ownedPacks;
    final price = widget.packPrice;
    final canAct = owned > 0 || (price != null && widget.gems >= price);
    final label = owned > 0
        ? 'lesson.useHintPack'.tr(namedArgs: {'count': '$owned'})
        : price != null
        ? 'lesson.buyHintPack'.tr(namedArgs: {'price': '$price'})
        : null;

    return SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(
          AppSpacing.xl,
          AppSpacing.sm,
          AppSpacing.xl,
          AppSpacing.xl,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Center(
              child: AppIconTile(
                icon: PhosphorIconsFill.lightbulb,
                color: AppColors.orange,
                size: 64,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              'lesson.noHintsTitle'.tr(),
              textAlign: TextAlign.center,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'lesson.noHintsMessage'.tr(),
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: scheme.onSurfaceVariant,
                height: 1.5,
              ),
            ),
            const SizedBox(height: AppSpacing.xl),
            if (label != null)
              FilledButton.icon(
                onPressed: canAct && !_busy ? _refill : null,
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(48),
                ),
                icon: _busy
                    ? SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: scheme.onPrimary,
                        ),
                      )
                    : const Icon(PhosphorIconsFill.lightbulb),
                label: Text(label),
              ),
            if (owned == 0 && price != null && widget.gems < price)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: Text(
                  'lesson.refillNotEnoughGems'.tr(
                    namedArgs: {'price': '$price', 'gems': '${widget.gems}'},
                  ),
                  textAlign: TextAlign.center,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
              ),
            if (_failed)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: Text(
                  'lesson.hintPackFailed'.tr(),
                  textAlign: TextAlign.center,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: scheme.error,
                  ),
                ),
              ),
            const SizedBox(height: AppSpacing.sm),
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: Text('common.close'.tr()),
            ),
          ],
        ),
      ),
    );
  }
}
