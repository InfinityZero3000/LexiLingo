import 'package:lexilingo_app/features/auth/presentation/auth_navigation.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../widgets/auth_ui.dart';
import '../providers/auth_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

class EmailVerificationPendingPage extends StatefulWidget {
  const EmailVerificationPendingPage({super.key, required this.email});

  final String email;

  @override
  State<EmailVerificationPendingPage> createState() =>
      _EmailVerificationPendingPageState();
}

class _EmailVerificationPendingPageState
    extends State<EmailVerificationPendingPage> {
  bool _resendLoading = false;
  String? _message;
  bool _isError = false;

  Future<void> _resend() async {
    setState(() {
      _resendLoading = true;
      _message = null;
    });

    final authProvider = context.read<AuthProvider>();
    final success = await authProvider.resendVerificationEmail(widget.email);

    if (!mounted) return;
    setState(() {
      _resendLoading = false;
      _isError = !success;
      _message = success
          ? 'auth.emailVerificationResendSuccess'.tr()
          : (authProvider.errorMessage ??
                'auth.emailVerificationResendError'.tr());
    });
  }

  @override
  Widget build(BuildContext context) => AuthPage(
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AuthHeader(
          icon: Icons.mark_email_unread_outlined,
          title: 'auth.emailVerificationTitle'.tr(),
          message: 'auth.emailVerificationMessage'.tr(
            namedArgs: {'email': widget.email},
          ),
        ),
        const SizedBox(height: AppSpacing.xl),
        if (_message != null) ...[
          AuthNotice(
            message: _message!,
            tone: _isError ? AuthNoticeTone.error : AuthNoticeTone.success,
          ),
          const SizedBox(height: AppSpacing.lg),
        ],
        AuthSubmitButton(
          label: 'auth.emailVerificationResend'.tr(),
          loading: _resendLoading,
          onPressed: _resend,
        ),
        const SizedBox(height: AppSpacing.lg),
        TextButton(
          onPressed: () => openLogin(Navigator.of(context)),
          child: Text('auth.emailVerificationBackToLogin'.tr()),
        ),
      ],
    ),
  );
}
