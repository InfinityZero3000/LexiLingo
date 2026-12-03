import 'package:lexilingo_app/core/widgets/tap_target.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// Animated Gem Counter Widget
/// Shows gem balance with animation on value change
class GemCounter extends StatefulWidget {
  /// Null while the balance is still loading: shows a dash, never a fake 0.
  final int? gems;
  final double iconSize;
  final double fontSize;
  final bool showBackground;
  final VoidCallback? onTap;

  /// With a null [gems]: the load failed (tap retries) rather than pending.
  final bool failed;

  const GemCounter({
    super.key,
    required this.gems,
    this.iconSize = 20,
    this.fontSize = 16,
    this.showBackground = true,
    this.onTap,
    this.failed = false,
  });

  @override
  State<GemCounter> createState() => _GemCounterState();
}

class _GemCounterState extends State<GemCounter>
    with SingleTickerProviderStateMixin {
  late AnimationController _controller;
  late Animation<double> _scaleAnimation;
  int? _displayedGems;

  @override
  void initState() {
    super.initState();
    _displayedGems = widget.gems;
    _controller = AnimationController(
      duration: const Duration(milliseconds: 300),
      vsync: this,
    );
    _scaleAnimation = Tween<double>(
      begin: 1.0,
      end: 1.2,
    ).animate(CurvedAnimation(parent: _controller, curve: Curves.easeInOut));
  }

  @override
  void didUpdateWidget(GemCounter oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.gems != widget.gems) {
      _animateValueChange();
    }
  }

  void _animateValueChange() {
    _controller.forward().then((_) {
      setState(() {
        _displayedGems = widget.gems;
      });
      _controller.reverse();
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final balance =
        widget.gems?.toString() ??
        (widget.failed ? 'errors.loadFailed' : 'common.loading').tr();
    return Semantics(
      label: '${'gamification.gems'.tr()}, $balance',
      button: widget.onTap != null,
      hint: widget.failed ? 'common.retry'.tr() : null,
      child: TapTarget(
        onTap: widget.onTap,
        child: AnimatedBuilder(
          animation: _scaleAnimation,
          builder: (context, child) {
            return Transform.scale(scale: _scaleAnimation.value, child: child);
          },
          child: Container(
            padding: widget.showBackground
                ? const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md,
                    vertical: AppSpacing.sm,
                  )
                : EdgeInsets.zero,
            decoration: widget.showBackground
                ? BoxDecoration(
                    gradient: LinearGradient(
                      colors: [
                        AppColors.purple.withValues(alpha: 0.15),
                        AppColors.purpleLight.withValues(alpha: 0.1),
                      ],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    borderRadius: BorderRadius.circular(AppRadius.lg),
                    border: Border.all(
                      color: AppColors.purple.withValues(alpha: 0.3),
                      width: 1,
                    ),
                  )
                : null,
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                _buildGemIcon(),
                const SizedBox(width: AppSpacing.sm),
                ExcludeSemantics(
                  child: Text(
                    _formatNumber(_displayedGems),
                    style: TextStyle(
                      fontSize: widget.fontSize,
                      fontWeight: FontWeight.bold,
                      color: AppColors.purple,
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

  Widget _buildGemIcon() {
    return Container(
      width: widget.iconSize,
      height: widget.iconSize,
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [AppColors.purple, AppColors.purpleLight],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(4),
        boxShadow: [
          BoxShadow(
            color: AppColors.purple.withValues(alpha: 0.4),
            blurRadius: 4,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      child: Icon(Icons.diamond, color: AppColors.surfaceLight, size: 14),
    );
  }

  String _formatNumber(int? number) {
    if (number == null) return '—';
    if (number >= 1000000) {
      return '${(number / 1000000).toStringAsFixed(1)}M';
    } else if (number >= 1000) {
      return '${(number / 1000).toStringAsFixed(1)}K';
    }
    return number.toString();
  }
}

/// Gem icon only - for compact displays
class GemIcon extends StatelessWidget {
  final double size;
  final bool withShadow;

  const GemIcon({super.key, this.size = 24, this.withShadow = true});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [AppColors.purple, AppColors.purpleLight],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(size * 0.2),
        boxShadow: withShadow
            ? [
                BoxShadow(
                  color: AppColors.purple.withValues(alpha: 0.4),
                  blurRadius: 6,
                  offset: Offset(0, 3),
                ),
              ]
            : null,
      ),
      child: Icon(
        Icons.diamond,
        color: AppColors.surfaceLight,
        size: size * 0.6,
      ),
    );
  }
}
