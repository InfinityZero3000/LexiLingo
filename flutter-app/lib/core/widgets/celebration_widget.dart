import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

import '../fx/fx.dart';

/// Celebration overlay widget with Lottie confetti animation
/// Used when user completes a lesson, course, or achievement
class CelebrationOverlay extends StatefulWidget {
  final Widget child;
  final bool show;
  final VoidCallback? onComplete;
  final Duration duration;
  final Widget Function(Animation<double>)? effectBuilder;

  const CelebrationOverlay({
    super.key,
    required this.child,
    this.show = false,
    this.effectBuilder,
    this.onComplete,
    this.duration = const Duration(seconds: 4),
  });

  @override
  State<CelebrationOverlay> createState() => _CelebrationOverlayState();
}

class _CelebrationOverlayState extends State<CelebrationOverlay>
    with TickerProviderStateMixin {
  AnimationController? _controller;
  bool _active = false;
  int _generation = 0;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(CelebrationOverlay oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    final reduced = FxPolicy.reduced(context);
    if (!widget.show) {
      _generation++;
      _active = false;
      _controller?.dispose();
      _controller = null;
      return;
    }
    if (_active && (!reduced || _controller == null)) return;
    _active = true;
    final generation = ++_generation;
    if (reduced || widget.duration <= Duration.zero) {
      _controller?.dispose();
      _controller = null;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && generation == _generation) widget.onComplete?.call();
      });
      return;
    }
    _controller = AnimationController(vsync: this, duration: widget.duration);
    _controller!.forward().then((_) {
      if (!mounted || generation != _generation) return;
      setState(() {
        _controller!.dispose();
        _controller = null;
      });
      widget.onComplete?.call();
    });
  }

  @override
  void dispose() {
    _controller?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Stack(
    children: [
      widget.child,
      if (_controller != null)
        Positioned.fill(
          child: IgnorePointer(
            child:
                widget.effectBuilder?.call(_controller!) ??
                Lottie.asset(
                  'animation/Confetti.json',
                  controller: _controller,
                  fit: BoxFit.cover,
                  repeat: false,
                  frameBuilder: (_, child, loaded) => loaded == null
                      ? MotionPulse(_controller!, color: Colors.amber)
                      : child,
                  errorBuilder: (_, _, _) =>
                      MotionPulse(_controller!, color: Colors.amber),
                ),
          ),
        ),
    ],
  );
}

/// Standalone celebration screen for major achievements
class CelebrationScreen extends StatefulWidget {
  final String title;
  final String? subtitle;
  final String? xpEarned;
  final IconData icon;
  final Color iconColor;
  final VoidCallback onContinue;
  final List<Widget>? extraContent;

  const CelebrationScreen({
    super.key,
    required this.title,
    this.subtitle,
    this.xpEarned,
    this.icon = Icons.emoji_events,
    this.iconColor = AppColors.warning,
    required this.onContinue,
    this.extraContent,
  });

  @override
  State<CelebrationScreen> createState() => _CelebrationScreenState();
}

class _CelebrationScreenState extends State<CelebrationScreen> {
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: Container(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [
              theme.colorScheme.primary.withValues(alpha: 0.1),
              theme.scaffoldBackgroundColor,
            ],
          ),
        ),
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.xl),
            child: Column(
              children: [
                Expanded(
                  child: Center(
                    child: SingleChildScrollView(
                      clipBehavior: Clip.none,
                      child: FxCelebrationStage(
                        eventId: 'celebration',
                        animateInitial: true,
                        hero: Container(
                          padding: const EdgeInsets.all(AppSpacing.xxl),
                          decoration: BoxDecoration(
                            color: widget.iconColor.withValues(alpha: 0.2),
                            shape: BoxShape.circle,
                          ),
                          child: Icon(
                            widget.icon,
                            size: AppSpacing.xxl * 2 + AppSpacing.lg,
                            color: widget.iconColor,
                          ),
                        ),
                        body: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const SizedBox(height: AppSpacing.xxl),
                            Text(
                              widget.title,
                              style: theme.textTheme.headlineMedium?.copyWith(
                                fontWeight: FontWeight.bold,
                              ),
                              textAlign: TextAlign.center,
                            ),
                            if (widget.subtitle != null) ...[
                              const SizedBox(height: AppSpacing.md),
                              Text(
                                widget.subtitle!,
                                style: theme.textTheme.titleMedium?.copyWith(
                                  color: theme.colorScheme.onSurfaceVariant,
                                ),
                                textAlign: TextAlign.center,
                              ),
                            ],
                            if (widget.xpEarned != null) ...[
                              const SizedBox(height: AppSpacing.xl),
                              _buildXpBadge(context),
                            ],
                            if (widget.extraContent != null) ...[
                              const SizedBox(height: AppSpacing.xl),
                              ...widget.extraContent!,
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                SizedBox(
                  width: double.infinity,
                  child: ElevatedButton(
                    onPressed: widget.onContinue,
                    style: ElevatedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(
                        vertical: AppSpacing.lg,
                      ),
                      backgroundColor: theme.colorScheme.primary,
                      foregroundColor: theme.colorScheme.onPrimary,
                      shape: RoundedRectangleBorder(
                        borderRadius: AppRadius.mdAll,
                      ),
                    ),
                    child: Text(
                      'Continue',
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: AppSpacing.xxl),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildXpBadge(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.xl,
        vertical: AppSpacing.md,
      ),
      decoration: BoxDecoration(
        gradient: LinearGradient(colors: AppColors.goldGradient),
        borderRadius: BorderRadius.circular(AppRadius.xl),
        boxShadow: [
          BoxShadow(
            color: AppColors.gold.withValues(alpha: 0.4),
            blurRadius: AppSpacing.lg,
            spreadRadius: AppBorderWidth.regular,
          ),
        ],
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.stars,
            color: Theme.of(context).colorScheme.surface,
            size: AppSpacing.xl + AppSpacing.xs,
          ),
          const SizedBox(width: AppSpacing.sm),
          Text(
            '+${widget.xpEarned} XP',
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.bold,
              color: Theme.of(context).colorScheme.surface,
            ),
          ),
        ],
      ),
    );
  }
}

/// Show celebration dialog/overlay
void showCelebration(
  BuildContext context, {
  required String title,
  String? subtitle,
  String? xpEarned,
  IconData icon = Icons.emoji_events,
  Color iconColor = AppColors.warning,
  VoidCallback? onDismiss,
}) {
  showGeneralDialog(
    context: context,
    barrierDismissible: false,
    barrierColor: Theme.of(context).colorScheme.scrim.withValues(alpha: .54),
    transitionDuration: FxPolicy.reduced(context)
        ? Duration.zero
        : const Duration(milliseconds: 300),
    pageBuilder: (context, animation, secondaryAnimation) {
      return CelebrationScreen(
        title: title,
        subtitle: subtitle,
        xpEarned: xpEarned,
        icon: icon,
        iconColor: iconColor,
        onContinue: () {
          Navigator.of(context).pop();
          onDismiss?.call();
        },
      );
    },
    transitionBuilder: (context, animation, secondaryAnimation, child) {
      return FadeTransition(opacity: animation, child: child);
    },
  );
}
