import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:lexilingo_app/core/navigation/clear_email_link_token.dart';
import 'package:provider/provider.dart';

import '../providers/auth_provider.dart';
import '../widgets/auth_ui.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

class ResetPasswordPage extends StatefulWidget {
  const ResetPasswordPage({super.key, this.initialToken});

  final String? initialToken;

  @override
  State<ResetPasswordPage> createState() => _ResetPasswordPageState();
}

class _ResetPasswordPageState extends State<ResetPasswordPage> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _tokenController;
  final _newPasswordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();
  bool _isResetDone = false;

  @override
  void initState() {
    super.initState();
    _tokenController = TextEditingController(text: widget.initialToken ?? '');
    clearEmailLinkToken();
  }

  @override
  void dispose() {
    _tokenController.dispose();
    _newPasswordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  Future<void> _submit(AuthProvider authProvider) async {
    if (authProvider.isLoading || !_formKey.currentState!.validate()) return;
    final success = await authProvider.resetPassword(
      token: _tokenController.text.trim(),
      newPassword: _newPasswordController.text,
    );
    if (!mounted || !success) return;
    _tokenController.clear();
    _newPasswordController.clear();
    _confirmPasswordController.clear();
    setState(() => _isResetDone = true);
  }

  @override
  Widget build(BuildContext context) {
    final authProvider = context.watch<AuthProvider>();
    final hasToken = widget.initialToken?.isNotEmpty == true;

    return AuthPage(
      title: 'auth.createNewPassword'.tr(),
      showBack: !kIsWeb && !_isResetDone,
      child: _isResetDone
          ? _buildDone(context)
          : kIsWeb && !hasToken
          ? AuthHeader(
              icon: Icons.link_off_rounded,
              color: Theme.of(context).colorScheme.error,
              title: 'auth.verifyEmailFailedTitle'.tr(),
              message: 'auth.resetLinkInvalid'.tr(),
            )
          : _buildForm(context, authProvider, hasToken),
    );
  }

  Widget _buildDone(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      AuthHeader(
        icon: Icons.check_circle_outline,
        color: context.status.success,
        title: 'auth.passwordResetDoneTitle'.tr(),
        // On a phone there is no web page to close: the next step is signing in.
        message:
            (kIsWeb
                    ? 'auth.emailActionComplete'
                    : 'auth.verifyEmailDoneMessage')
                .tr(),
      ),
      if (!kIsWeb) ...[
        const SizedBox(height: AppSpacing.xl),
        AuthSubmitButton(
          label: 'auth.backToLogin'.tr(),
          onPressed: () =>
              Navigator.of(context).popUntil((route) => route.isFirst),
        ),
      ],
    ],
  );

  Widget _buildForm(
    BuildContext context,
    AuthProvider authProvider,
    bool hasToken,
  ) => Form(
    key: _formKey,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        AuthHeader(
          icon: Icons.lock_reset,
          title: 'auth.setNewPassword'.tr(),
          message: (hasToken ? 'auth.chooseNewPassword' : 'auth.useResetToken')
              .tr(),
        ),
        const SizedBox(height: AppSpacing.xl),
        if (!hasToken) ...[
          TextFormField(
            controller: _tokenController,
            decoration: authInputDecoration(
              context,
              label: 'auth.resetToken'.tr(),
              icon: Icons.vpn_key_outlined,
            ),
            validator: (value) => value == null || value.trim().isEmpty
                ? 'auth.pleaseEnterResetToken'.tr()
                : null,
          ),
          const SizedBox(height: AppSpacing.lg),
        ],
        AuthPasswordField(
          controller: _newPasswordController,
          label: 'auth.newPassword'.tr(),
          validator: (value) {
            if (value == null || value.isEmpty) {
              return 'auth.pleaseEnterNewPassword'.tr();
            }
            return value.length < 8 ? 'auth.passwordMinLength'.tr() : null;
          },
        ),
        const SizedBox(height: AppSpacing.lg),
        AuthPasswordField(
          controller: _confirmPasswordController,
          label: 'auth.confirmNewPassword'.tr(),
          onSubmitted: (_) => _submit(authProvider),
          validator: (value) {
            if (value == null || value.isEmpty) {
              return 'auth.pleaseConfirmNewPassword'.tr();
            }
            return value != _newPasswordController.text
                ? 'auth.passwordMismatch'.tr()
                : null;
          },
        ),
        const SizedBox(height: AppSpacing.xl),
        AuthSubmitButton(
          label: 'auth.updatePassword'.tr(),
          loading: authProvider.isLoading,
          onPressed: () => _submit(authProvider),
        ),
        if (authProvider.errorMessage != null) ...[
          const SizedBox(height: AppSpacing.lg),
          AuthNotice(
            message: authProvider.errorMessage!,
            tone: AuthNoticeTone.error,
          ),
        ],
      ],
    ),
  );
}
