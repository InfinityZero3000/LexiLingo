import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';
import '../widgets/auth_ui.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

class ForgotPasswordPage extends StatefulWidget {
  const ForgotPasswordPage({super.key, String? initialEmail})
    : _initialEmail = initialEmail;

  final String? _initialEmail;

  @override
  State<ForgotPasswordPage> createState() => _ForgotPasswordPageState();
}

class _ForgotPasswordPageState extends State<ForgotPasswordPage> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _emailController;
  bool _requestSent = false;

  @override
  void initState() {
    super.initState();
    _emailController = TextEditingController(text: widget._initialEmail ?? '');
  }

  @override
  void dispose() {
    _emailController.dispose();
    super.dispose();
  }

  Future<void> _submit(AuthProvider authProvider) async {
    if (authProvider.isLoading) return;
    setState(() => _requestSent = false);
    if (!_formKey.currentState!.validate()) return;
    final success = await authProvider.requestPasswordReset(
      _emailController.text.trim(),
    );
    if (mounted && success) setState(() => _requestSent = true);
  }

  @override
  Widget build(BuildContext context) {
    final authProvider = context.watch<AuthProvider>();

    return AuthPage(
      title: 'auth.forgotPassword'.tr(),
      child: Form(
        key: _formKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AuthHeader(
              icon: Icons.lock_reset,
              title: 'auth.resetYourPassword'.tr(),
              message: 'auth.resetPasswordInstructions'.tr(),
            ),
            const SizedBox(height: AppSpacing.xl),
            TextFormField(
              controller: _emailController,
              enabled: !authProvider.isLoading,
              keyboardType: TextInputType.emailAddress,
              autofillHints: const [AutofillHints.email],
              onChanged: (_) {
                if (_requestSent) setState(() => _requestSent = false);
                if (authProvider.errorMessage != null) {
                  authProvider.clearError();
                }
              },
              onFieldSubmitted: (_) => _submit(authProvider),
              decoration: authInputDecoration(
                context,
                hint: 'auth.emailHint'.tr(),
                icon: Icons.mail_outline,
              ),
              validator: (value) {
                if (value == null || value.isEmpty) {
                  return 'auth.pleaseEnterEmail'.tr();
                }
                if (!RegExp(
                  r'^[^@\s]+@[^@\s]+\.[^@\s]+$',
                ).hasMatch(value.trim())) {
                  return 'auth.invalidEmail'.tr();
                }
                return null;
              },
            ),
            const SizedBox(height: AppSpacing.lg),
            AuthSubmitButton(
              label: 'auth.sendResetInstructions'.tr(),
              loading: authProvider.isLoading,
              onPressed: () => _submit(authProvider),
            ),
            if (_requestSent) ...[
              const SizedBox(height: AppSpacing.lg),
              AuthNotice(
                message: 'auth.resetEmailSent'.tr(),
                tone: AuthNoticeTone.success,
              ),
            ],
            if (authProvider.errorMessage != null) ...[
              const SizedBox(height: AppSpacing.lg),
              AuthNotice(
                message: authProvider.errorMessage!,
                tone: AuthNoticeTone.error,
              ),
            ],
            const SizedBox(height: AppSpacing.lg),
            TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: Text('auth.backToLogin'.tr()),
            ),
          ],
        ),
      ),
    );
  }
}
