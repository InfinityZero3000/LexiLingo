import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/services/apple_sign_in_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:sign_in_with_apple/sign_in_with_apple.dart';

/// Apple's own button (App Review checks it against the HIG), shown only where
/// Sign in with Apple is wired; elsewhere it takes no space.
class AppleSignInButton extends StatelessWidget {
  const AppleSignInButton({
    super.key,
    required this.onPressed,
    required this.enabled,
    this.height = 56,
    this.supported,
  });

  final Future<void> Function() onPressed;
  final bool enabled;
  final double height;

  /// Overrides [AppleSignInService.isSupported]; for tests.
  final bool? supported;

  @override
  Widget build(BuildContext context) {
    if (!(supported ?? AppleSignInService.isSupported)) {
      return const SizedBox.shrink();
    }
    final dark = Theme.of(context).brightness == Brightness.dark;
    return IgnorePointer(
      ignoring: !enabled,
      child: Opacity(
        opacity: enabled ? 1 : 0.5,
        child: SizedBox(
          height: height,
          child: SignInWithAppleButton(
            text: 'auth.continueWithApple'.tr(),
            height: height,
            style: dark
                ? SignInWithAppleButtonStyle.white
                : SignInWithAppleButtonStyle.black,
            borderRadius: AppRadius.mdAll,
            onPressed: onPressed,
          ),
        ),
      ),
    );
  }
}
