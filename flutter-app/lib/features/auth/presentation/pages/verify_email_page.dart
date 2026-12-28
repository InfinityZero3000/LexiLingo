import 'dart:convert';

import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/auth/presentation/auth_navigation.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:lexilingo_app/core/navigation/clear_email_link_token.dart';
import 'package:provider/provider.dart';

import 'package:lexilingo_app/core/theme/app_theme.dart';
import '../providers/auth_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Browser links complete verification and let the learner return to the app.
class VerifyEmailPage extends StatefulWidget {
  final String? token;

  /// Defaults to [AuthProvider.verifyEmailLink]; tests pass their own.
  final Future<VerifyEmailOutcome> Function(
    String token, {
    String? password,
    String? newPassword,
  })?
  verify;

  const VerifyEmailPage({super.key, required this.token, this.verify});

  @override
  State<VerifyEmailPage> createState() => _VerifyEmailPageState();
}

class _VerifyEmailPageState extends State<VerifyEmailPage> {
  VerifyEmailOutcome? _outcome;
  final _emailController = TextEditingController();
  bool _resending = false;
  String? _resendMessage;
  bool _resendFailed = false;
  final _passwordController = TextEditingController();
  bool _choosingNew = false;
  bool _confirming = false;
  String? _passwordError;

  @override
  void initState() {
    super.initState();
    clearEmailLinkToken();
    WidgetsBinding.instance.addPostFrameCallback((_) => _verify());
  }

  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    final token = widget.token;
    if (token == null || token.isEmpty) {
      setState(() => _outcome = VerifyEmailOutcome.failed);
      return;
    }
    final verify =
        widget.verify ?? context.read<AuthProvider>().verifyEmailLink;
    _show(await verify(token));
  }

  Future<void> _confirm() async {
    final typed = _passwordController.text;
    if (_choosingNew && typed.length < 8) {
      setState(() => _passwordError = 'auth.passwordMinLength'.tr());
      return;
    }
    // bcrypt reads 72 bytes, so the server refuses more.
    if (_choosingNew && utf8.encode(typed).length > 72) {
      setState(() => _passwordError = 'auth.passwordTooLong'.tr());
      return;
    }
    if (typed.isEmpty) return;
    setState(() {
      _confirming = true;
      _passwordError = null;
    });
    final verify =
        widget.verify ?? context.read<AuthProvider>().verifyEmailLink;
    final outcome = await verify(
      widget.token!,
      password: _choosingNew ? null : typed,
      newPassword: _choosingNew ? typed : null,
    );
    if (!mounted) return;
    setState(() => _confirming = false);
    if (outcome == VerifyEmailOutcome.needsPassword) {
      setState(() => _passwordError = 'auth.verifyEmailWrongPassword'.tr());
      return;
    }
    if (outcome == VerifyEmailOutcome.tryAgain) {
      setState(() => _passwordError = 'auth.verifyEmailTryAgain'.tr());
      return;
    }
    _show(outcome);
  }

  void _retry() {
    setState(() => _outcome = null);
    _verify();
  }

  void _chooseNew(bool value) => setState(() {
    _choosingNew = value;
    _passwordError = null;
    _passwordController.clear();
  });

  void _show(VerifyEmailOutcome outcome) {
    if (!mounted) return;
    if (!kIsWeb && outcome == VerifyEmailOutcome.signedIn) {
      // The root route is AuthWrapper, which shows onboarding to a fresh account.
      Navigator.of(context).pushNamedAndRemoveUntil('/', (_) => false);
      return;
    }
    setState(() {
      _outcome = outcome;
      if (outcome == VerifyEmailOutcome.needsNewPassword) _choosingNew = true;
    });
  }

  Future<void> _resend() async {
    final email = _emailController.text.trim();
    if (email.isEmpty) return;
    setState(() => _resending = true);
    final ok = await context.read<AuthProvider>().resendVerificationEmail(
      email,
    );
    if (!mounted) return;
    setState(() {
      _resending = false;
      _resendFailed = !ok;
      _resendMessage = ok
          ? 'auth.emailVerificationResendSuccess'.tr()
          : 'auth.emailVerificationResendError'.tr();
    });
  }

  void _toLogin() {
    openLogin(Navigator.of(context));
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final outcome = _outcome;

    final (IconData icon, String title, String? body) = switch (outcome) {
      null => (
        Icons.mark_email_read_outlined,
        'auth.verifyEmailChecking'.tr(),
        null,
      ),
      VerifyEmailOutcome.signedIn || VerifyEmailOutcome.verified => (
        Icons.verified_outlined,
        'auth.verifyEmailDoneTitle'.tr(),
        (kIsWeb ? 'auth.emailActionComplete' : 'auth.verifyEmailDoneMessage')
            .tr(),
      ),
      VerifyEmailOutcome.needsPassword ||
      VerifyEmailOutcome.needsNewPassword => (
        Icons.lock_outline_rounded,
        'auth.verifyEmailPasswordTitle'.tr(),
        (_choosingNew
                ? 'auth.verifyEmailNewPasswordMessage'
                : 'auth.verifyEmailPasswordMessage')
            .tr(),
      ),
      VerifyEmailOutcome.tryAgain => (
        Icons.cloud_off_rounded,
        'auth.verifyEmailTryAgainTitle'.tr(),
        'auth.verifyEmailTryAgain'.tr(),
      ),
      VerifyEmailOutcome.failed => (
        Icons.link_off_rounded,
        'auth.verifyEmailFailedTitle'.tr(),
        'auth.verifyEmailFailedMessage'.tr(),
      ),
    };

    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: !kIsWeb,
        title: Text('auth.emailVerificationTitle'.tr()),
        centerTitle: true,
        backgroundColor: Colors.transparent,
        elevation: 0,
      ),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.xl,
                  vertical: AppSpacing.xxl,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Icon(icon, size: 72, color: scheme.primary),
                    const SizedBox(height: AppSpacing.xl),
                    Text(
                      title,
                      textAlign: TextAlign.center,
                      style: theme.textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    if (body != null) ...[
                      const SizedBox(height: AppSpacing.md),
                      Text(
                        body,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                    const SizedBox(height: AppSpacing.xxl),
                    if (outcome == null) const Center(child: AppLoader()),
                    if (!kIsWeb && outcome == VerifyEmailOutcome.verified)
                      FilledButton(
                        onPressed: _toLogin,
                        style: FilledButton.styleFrom(
                          backgroundColor: AppColors.accentMint,
                          foregroundColor: const Color(0xFF0B132B),
                          minimumSize: const Size.fromHeight(48),
                        ),
                        child: Text('auth.login'.tr()),
                      ),
                    if (outcome == VerifyEmailOutcome.needsPassword ||
                        outcome == VerifyEmailOutcome.needsNewPassword) ...[
                      TextField(
                        key: ValueKey(_choosingNew),
                        controller: _passwordController,
                        obscureText: true,
                        autofocus: true,
                        readOnly: _confirming,
                        autofillHints: [
                          _choosingNew
                              ? AutofillHints.newPassword
                              : AutofillHints.password,
                        ],
                        decoration: InputDecoration(
                          labelText:
                              (_choosingNew
                                      ? 'auth.newPassword'
                                      : 'auth.password')
                                  .tr(),
                          errorText: _passwordError,
                        ),
                        onSubmitted: (_) => _confirm(),
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      FilledButton(
                        onPressed: _confirming ? null : _confirm,
                        style: FilledButton.styleFrom(
                          minimumSize: const Size.fromHeight(48),
                        ),
                        child: _confirming
                            ? const SizedBox.square(
                                dimension: 20,
                                child: AppLoader(),
                              )
                            : Text('auth.verifyEmailConfirm'.tr()),
                      ),
                      if (outcome == VerifyEmailOutcome.needsPassword) ...[
                        const SizedBox(height: AppSpacing.sm),
                        TextButton(
                          onPressed: _confirming
                              ? null
                              : () => _chooseNew(!_choosingNew),
                          child: Text(
                            (_choosingNew
                                    ? 'auth.verifyEmailUseOldPassword'
                                    : 'auth.verifyEmailNotMyPassword')
                                .tr(),
                          ),
                        ),
                      ],
                    ],
                    if (outcome == VerifyEmailOutcome.tryAgain)
                      FilledButton(
                        onPressed: _retry,
                        style: FilledButton.styleFrom(
                          minimumSize: const Size.fromHeight(48),
                        ),
                        child: Text('common.retry'.tr()),
                      ),
                    if (outcome == VerifyEmailOutcome.failed) ...[
                      TextField(
                        controller: _emailController,
                        keyboardType: TextInputType.emailAddress,
                        autofillHints: const [AutofillHints.email],
                        decoration: InputDecoration(
                          labelText: 'auth.email'.tr(),
                          hintText: 'auth.emailHint'.tr(),
                        ),
                        onSubmitted: (_) => _resend(),
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      if (_resendMessage != null)
                        Padding(
                          padding: const EdgeInsets.only(bottom: AppSpacing.md),
                          child: Text(
                            _resendMessage!,
                            textAlign: TextAlign.center,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: _resendFailed
                                  ? scheme.error
                                  : scheme.primary,
                            ),
                          ),
                        ),
                      FilledButton(
                        onPressed: _resending ? null : _resend,
                        style: FilledButton.styleFrom(
                          backgroundColor: AppColors.accentMint,
                          foregroundColor: const Color(0xFF0B132B),
                          minimumSize: const Size.fromHeight(48),
                        ),
                        child: _resending
                            ? const SizedBox.square(
                                dimension: 20,
                                child: AppLoader(),
                              )
                            : Text('auth.emailVerificationResend'.tr()),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      TextButton(
                        onPressed: _toLogin,
                        child: Text('auth.emailVerificationBackToLogin'.tr()),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
