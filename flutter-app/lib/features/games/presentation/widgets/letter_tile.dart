import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// A tactile 3D keycap letter tile for the Word Scramble game.
///
/// Adapts automatically to light/dark themes, respects reduced-motion
/// preferences, and meets the >=44pt minimum touch target.
class LetterTile extends StatefulWidget {
  final String letter;
  final bool isSelected;
  final bool isCorrect;
  final bool isWrong;
  final VoidCallback? onTap;

  const LetterTile({
    super.key,
    required this.letter,
    this.isSelected = false,
    this.isCorrect = false,
    this.isWrong = false,
    this.onTap,
  });

  @override
  State<LetterTile> createState() => _LetterTileState();
}

class _LetterTileState extends State<LetterTile>
    with SingleTickerProviderStateMixin {
  late AnimationController _shakeController;
  late Animation<double> _shakeAnimation;
  bool _pressed = false;

  @override
  void initState() {
    super.initState();
    _shakeController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 400),
    );
    _shakeAnimation = TweenSequence<double>([
      TweenSequenceItem(tween: Tween(begin: 0, end: -6), weight: 1),
      TweenSequenceItem(tween: Tween(begin: -6, end: 6), weight: 2),
      TweenSequenceItem(tween: Tween(begin: 6, end: -4), weight: 2),
      TweenSequenceItem(tween: Tween(begin: -4, end: 4), weight: 2),
      TweenSequenceItem(tween: Tween(begin: 4, end: 0), weight: 1),
    ]).animate(_shakeController);
  }

  @override
  void didUpdateWidget(LetterTile oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.isWrong && widget.isWrong) {
      if (!(MediaQuery.maybeDisableAnimationsOf(context) ?? false)) {
        _shakeController.forward(from: 0);
      }
    }
  }

  @override
  void dispose() {
    _shakeController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;
    final primary = AppColorRoles.primary(isDark);
    final disableAnimations =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;

    final Color tileColor;
    final Color borderColor;
    final Color lipColor;
    final Color textColor;

    if (widget.isCorrect) {
      tileColor = AppColors.greenSuccess;
      borderColor = AppColors.greenSuccess;
      lipColor = AppColors.greenSuccessDark;
      textColor = AppColors.textInverted;
    } else if (widget.isWrong) {
      tileColor = AppColors.errorBright;
      borderColor = AppColors.errorBright;
      lipColor = AppColors.errorDark;
      textColor = AppColors.textInverted;
    } else if (widget.isSelected) {
      tileColor = primary;
      borderColor = primary;
      lipColor = Color.lerp(primary, Colors.black, 0.25) ?? primary;
      textColor = isDark ? AppColors.textDark : AppColors.textInverted;
    } else {
      tileColor = isDark ? scheme.surfaceContainerHigh : scheme.surface;
      borderColor = isDark
          ? scheme.outlineVariant
          : primary.withValues(alpha: 0.28);
      lipColor = isDark
          ? Colors.black.withValues(alpha: 0.45)
          : primary.withValues(alpha: 0.18);
      textColor = scheme.onSurface;
    }

    return AnimatedBuilder(
      animation: _shakeAnimation,
      builder: (context, child) {
        return Transform.translate(
          offset: Offset(_shakeAnimation.value, _pressed ? 2 : 0),
          child: child,
        );
      },
      child: Semantics(
        button: true,
        enabled: widget.onTap != null,
        label: widget.letter.toUpperCase(),
        child: GestureDetector(
          onTapDown: widget.onTap == null
              ? null
              : (_) => setState(() => _pressed = true),
          onTapCancel: () {
            if (_pressed) setState(() => _pressed = false);
          },
          onTapUp: (_) {
            if (_pressed) setState(() => _pressed = false);
          },
          onTap: widget.onTap == null
              ? null
              : () {
                  HapticFeedback.selectionClick();
                  widget.onTap?.call();
                },
          child: AnimatedContainer(
            duration: disableAnimations
                ? Duration.zero
                : const Duration(milliseconds: 160),
            width: 48,
            height: 54,
            margin: const EdgeInsets.all(AppSpacing.xs),
            decoration: BoxDecoration(
              color: tileColor,
              borderRadius: BorderRadius.circular(AppRadius.md),
              border: Border.all(color: borderColor, width: 1.5),
              boxShadow: _pressed
                  ? const []
                  : [
                      BoxShadow(
                        color: lipColor,
                        blurRadius: 0,
                        offset: const Offset(0, 3),
                      ),
                      if (!isDark)
                        BoxShadow(
                          color: scheme.shadow.withValues(alpha: 0.06),
                          blurRadius: 6,
                          offset: const Offset(0, 3),
                        ),
                    ],
            ),
            alignment: Alignment.center,
            child: Text(
              widget.letter.toUpperCase(),
              style: theme.textTheme.titleMedium?.copyWith(
                fontSize: 18,
                fontWeight: FontWeight.w800,
                color: textColor,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
