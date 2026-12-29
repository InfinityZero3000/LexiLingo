import 'dart:convert';

import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/auth/presentation/auth_navigation.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:lexilingo_app/core/navigation/clear_email_link_token.dart';
import 'package:provider/provider.dart';

import '../widgets/auth_ui.dart';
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
    final outcome = _outcome;
    final color = switch (outcome) {
      VerifyEmailOutcome.signedIn ||
      VerifyEmailOutcome.verified => context.status.success,
      VerifyEmailOutcome.failed ||
      VerifyEmailOutcome.tryAgain => Theme.of(context).colorScheme.error,
      _ => null,
    };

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

    return AuthPage(
      showBack: !kIsWeb,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AuthHeader(icon: icon, title: title, message: body, color: color),
          const SizedBox(height: AppSpacing.xl),
          if (outcome == null) const Center(child: AppLoader()),
          if (!kIsWeb && outcome == VerifyEmailOutcome.verified)
            AuthSubmitButton(label: 'auth.login'.tr(), onPressed: _toLogin),
          if (outcome == VerifyEmailOutcome.needsPassword ||
              outcome == VerifyEmailOutcome.needsNewPassword) ...[
            AuthPasswordField(
              key: ValueKey(_choosingNew),
              controller: _passwordController,
              label: (_choosingNew ? 'auth.newPassword' : 'auth.password').tr(),
              isNew: _choosingNew,
              autofocus: true,
              readOnly: _confirming,
              errorText: _passwordError,
              onSubmitted: (_) => _confirm(),
            ),
            const SizedBox(height: AppSpacing.lg),
            AuthSubmitButton(
              label: 'auth.verifyEmailConfirm'.tr(),
              loading: _confirming,
              onPressed: _confirm,
            ),
            if (outcome == VerifyEmailOutcome.needsPassword) ...[
              const SizedBox(height: AppSpacing.sm),
              TextButton(
                onPressed: _confirming ? null : () => _chooseNew(!_choosingNew),
                child: Text(
                  (_choosingNew
                          ? 'auth.verifyEmailUseOldPassword'
                          : 'auth.verifyEmailNotMyPassword')
                      .tr(),
                  textAlign: TextAlign.center,
                ),
              ),
            ],
          ],
          if (outcome == VerifyEmailOutcome.tryAgain)
            AuthSubmitButton(label: 'common.retry'.tr(), onPressed: _retry),
          if (outcome == VerifyEmailOutcome.failed) ...[
            TextField(
              controller: _emailController,
              keyboardType: TextInputType.emailAddress,
              autofillHints: const [AutofillHints.email],
              decoration: authInputDecoration(
                context,
                label: 'auth.email'.tr(),
                hint: 'auth.emailHint'.tr(),
                icon: Icons.mail_outline,
              ),
              onSubmitted: (_) => _resend(),
            ),
            const SizedBox(height: AppSpacing.lg),
            if (_resendMessage != null) ...[
              AuthNotice(
                message: _resendMessage!,
                tone: _resendFailed
                    ? AuthNoticeTone.error
                    : AuthNoticeTone.success,
              ),
              const SizedBox(height: AppSpacing.lg),
            ],
            AuthSubmitButton(
              label: 'auth.emailVerificationResend'.tr(),
              loading: _resending,
              onPressed: _resend,
            ),
            const SizedBox(height: AppSpacing.sm),
            TextButton(
              onPressed: _toLogin,
              child: Text('auth.emailVerificationBackToLogin'.tr()),
            ),
          ],
        ],
      ),
    );
  }
}
