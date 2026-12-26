import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/services/premium_status.dart';
import 'package:lexilingo_app/features/premium/presentation/screens/paywall_screen.dart';

/// Wraps any widget that requires a premium subscription.
/// Shows [child] for premium users, [lockedChild] (or a default lock UI)
/// for free users with a tap to open the paywall.
class PremiumGate extends StatefulWidget {
  final Widget child;
  final Widget? lockedChild;

  /// Corners of the locked scrim; match the wrapped widget's own shape.
  final BorderRadius borderRadius;

  const PremiumGate({
    super.key,
    required this.child,
    this.lockedChild,
    this.borderRadius = BorderRadius.zero,
  });

  @override
  State<PremiumGate> createState() => _PremiumGateState();
}

class _PremiumGateState extends State<PremiumGate> {
  bool? _isPremium;

  @override
  void initState() {
    super.initState();
    _check();
  }

  /// Asks the backend, which reads the row it synced from RevenueCat itself.
  ///
  /// The local RevenueCat SDK is only consulted when the backend cannot be
  /// reached: it lives in the app, so a patched build can claim anything, and
  /// it was the sole source here. This gate is UI only: what it wraps (offline
  /// book download) calls no premium-gated route, so a patched build can still
  /// reach it. Server-side premium checks go through `require_premium` /
  /// `EntitlementService.is_active` in backend-service.
  Future<void> _check() async {
    final value = await resolvePremium();
    if (mounted) setState(() => _isPremium = value);
  }

  @override
  Widget build(BuildContext context) {
    if (_isPremium == null && widget.lockedChild != null) {
      return _buildLockedContent();
    }
    if (_isPremium == null) return const SizedBox.shrink();
    if (_isPremium!) return widget.child;

    return _buildLockedContent();
  }

  Widget _buildLockedContent() {
    return GestureDetector(
      onTap: () async {
        final unlocked = await Navigator.of(
          context,
        ).push<bool>(MaterialPageRoute(builder: (_) => const PaywallScreen()));
        if (unlocked == true) _check();
      },
      child:
          widget.lockedChild ??
          ClipRRect(
            borderRadius: widget.borderRadius,
            child: Stack(
              alignment: Alignment.center,
              children: [
                widget.child,
                // A centred 36 px lock sat on top of the button label, so a
                // phone showed "Tải về ... offline" with the middle hidden.
                // The scrim says "locked"; the badge sits clear of the text.
                Positioned.fill(
                  child: ColoredBox(
                    color: Colors.black.withValues(alpha: 0.35),
                  ),
                ),
                const Positioned(
                  right: 12,
                  child: Icon(
                    Icons.lock_rounded,
                    color: AppColors.textInverted,
                    size: 20,
                  ),
                ),
              ],
            ),
          ),
    );
  }
}
