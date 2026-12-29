import 'dart:math' as math;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';

/// Page frame of the account recovery screens: one centred, scrolling column.
class AuthPage extends StatelessWidget {
  const AuthPage({
    super.key,
    required this.child,
    this.title,
    this.showBack = true,
  });

  final Widget child;
  final String? title;
  final bool showBack;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Scaffold(
      backgroundColor: isDark
          ? AppColors.accentMintDark
          : AppColors.backgroundLight,
      appBar: AppBar(
        automaticallyImplyLeading: showBack,
        title: title == null ? null : Text(title!),
      ),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.xl,
              vertical: AppSpacing.lg,
            ),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 432),
              child: child,
            ),
          ),
        ),
      ),
    );
  }
}

class AuthHeader extends StatelessWidget {
  const AuthHeader({
    super.key,
    required this.icon,
    required this.title,
    this.message,
    this.color,
  });

  final IconData icon;
  final String title;
  final String? message;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Center(
          child: AppIconTile(
            icon: icon,
            color: color ?? AppColorRoles.authAccent(isDark),
            size: 72,
          ),
        ),
        const SizedBox(height: AppSpacing.xl),
        Text(
          title,
          textAlign: TextAlign.center,
          style: theme.textTheme.headlineSmall?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        if (message != null) ...[
          const SizedBox(height: AppSpacing.sm),
          Text(
            message!,
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
              height: 1.5,
            ),
          ),
        ],
      ],
    );
  }
}

/// The mint call to action. The label takes the button's ink, never a text
/// theme colour: in dark mode that one is near white and vanishes on mint.
class AuthSubmitButton extends StatelessWidget {
  const AuthSubmitButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.loading = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final bool loading;

  @override
  Widget build(BuildContext context) => FilledButton(
    onPressed: loading ? null : onPressed,
    style: FilledButton.styleFrom(
      backgroundColor: AppColors.accentMint,
      foregroundColor: AppColors.accentMintDark,
      minimumSize: const Size.fromHeight(54),
      shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
      elevation: 0,
    ),
    child: loading
        ? const SizedBox.square(
            dimension: 20,
            child: LottieLoadingWidget.tiny(),
          )
        : Text(
            label,
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
              color: AppColors.accentMintDark,
              fontWeight: FontWeight.bold,
            ),
          ),
  );
}

enum AuthNoticeTone { success, warning, error }

class AuthNotice extends StatelessWidget {
  const AuthNotice({super.key, required this.message, required this.tone});

  final String message;
  final AuthNoticeTone tone;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final status = context.status;
    final (icon, fill, ink) = switch (tone) {
      AuthNoticeTone.success => (
        Icons.check_circle_outline,
        status.successContainer,
        status.onSuccessContainer,
      ),
      AuthNoticeTone.warning => (
        Icons.lock_outline,
        status.warningContainer,
        status.onWarningContainer,
      ),
      AuthNoticeTone.error => (
        Icons.error_outline,
        scheme.errorContainer,
        scheme.onErrorContainer,
      ),
    };
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(color: fill, borderRadius: AppRadius.mdAll),
        child: Row(
          children: [
            Icon(icon, color: ink),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(message, style: TextStyle(color: ink)),
            ),
          ],
        ),
      ),
    );
  }
}

/// "Or continue with": equal rules to both edges around a label that wraps.
class AuthOrDivider extends StatelessWidget {
  const AuthOrDivider({
    super.key,
    required this.label,
    required this.lineColor,
    this.style,
  });

  final String label;
  final Color lineColor;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    // Not a LayoutBuilder: the login sliver asks for intrinsic heights.
    final width = math.min(MediaQuery.sizeOf(context).width, 480.0);
    final line = Expanded(child: Divider(color: lineColor));
    return Row(
      children: [
        line,
        ConstrainedBox(
          constraints: BoxConstraints(maxWidth: width * 0.65),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Text(label, textAlign: TextAlign.center, style: style),
          ),
        ),
        line,
      ],
    );
  }
}

InputDecoration authInputDecoration(
  BuildContext context, {
  String? label,
  String? hint,
  String? errorText,
  IconData? icon,
  Widget? suffix,
}) => InputDecoration(
  labelText: label,
  hintText: hint,
  errorText: errorText,
  prefixIcon: icon == null ? null : Icon(icon),
  suffixIcon: suffix,
  filled: true,
  fillColor: Theme.of(context).brightness == Brightness.dark
      ? AppColors.surfaceDarkInput
      : AppColors.surfaceLight,
);

class AuthPasswordField extends StatefulWidget {
  const AuthPasswordField({
    super.key,
    required this.controller,
    required this.label,
    this.icon = Icons.lock_outline,
    this.errorText,
    this.validator,
    this.onSubmitted,
    this.autofocus = false,
    this.readOnly = false,
    this.isNew = true,
  });

  final TextEditingController controller;
  final String label;
  final IconData icon;
  final String? errorText;
  final FormFieldValidator<String>? validator;
  final ValueChanged<String>? onSubmitted;
  final bool autofocus;
  final bool readOnly;
  final bool isNew;

  @override
  State<AuthPasswordField> createState() => _AuthPasswordFieldState();
}

class _AuthPasswordFieldState extends State<AuthPasswordField> {
  bool _visible = false;

  @override
  Widget build(BuildContext context) => TextFormField(
    controller: widget.controller,
    obscureText: !_visible,
    autofocus: widget.autofocus,
    readOnly: widget.readOnly,
    autofillHints: [
      widget.isNew ? AutofillHints.newPassword : AutofillHints.password,
    ],
    decoration: authInputDecoration(
      context,
      label: widget.label,
      errorText: widget.errorText,
      icon: widget.icon,
      suffix: IconButton(
        tooltip: (_visible ? 'auth.hidePassword' : 'auth.showPassword').tr(),
        icon: Icon(
          _visible ? Icons.visibility_outlined : Icons.visibility_off_outlined,
        ),
        onPressed: () => setState(() => _visible = !_visible),
      ),
    ),
    validator: widget.validator,
    onFieldSubmitted: widget.onSubmitted,
  );
}
