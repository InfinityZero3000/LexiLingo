import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/utils/email_address_validator.dart';
import 'package:provider/provider.dart';

import '../../../auth/presentation/providers/auth_provider.dart';

/// An unverified address can contain a typo; the password proves account ownership.
class CorrectEmailDialog extends StatefulWidget {
  const CorrectEmailDialog({super.key, required this.initialEmail});

  final String initialEmail;

  @override
  State<CorrectEmailDialog> createState() => _CorrectEmailDialogState();
}

class _CorrectEmailDialogState extends State<CorrectEmailDialog> {
  final _formKey = GlobalKey<FormState>();
  late final _email = TextEditingController(text: widget.initialEmail);
  final _password = TextEditingController();
  bool _saving = false;
  bool _showPassword = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_saving || !_formKey.currentState!.validate()) return;
    final auth = context.read<AuthProvider>();
    setState(() {
      _saving = true;
      _error = null;
    });
    final saved = await auth.changeUnverifiedEmail(
      email: _email.text.trim(),
      currentPassword: _password.text,
    );
    if (!mounted) return;
    if (saved) {
      Navigator.of(context).pop(true);
    } else {
      setState(() {
        _saving = false;
        _error = auth.errorMessage ?? 'errors.saveFailed'.tr();
      });
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_saving,
    child: AlertDialog(
      scrollable: true,
      title: Text('profile.correctEmail'.tr()),
      content: Form(
        key: _formKey,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('profile.correctEmailHint'.tr()),
            const SizedBox(height: 16),
            TextFormField(
              controller: _email,
              enabled: !_saving,
              keyboardType: TextInputType.emailAddress,
              autovalidateMode: AutovalidateMode.onUserInteraction,
              autofillHints: const [AutofillHints.email],
              autocorrect: false,
              decoration: InputDecoration(
                labelText: 'auth.email'.tr(),
                helperText: 'auth.emailFormatHint'.tr(),
                helperMaxLines: 2,
                errorMaxLines: 3,
              ),
              validator: (value) {
                final email = value?.trim() ?? '';
                final issue = EmailAddressValidator.validate(email);
                if (issue != null) return issue.resolve();
                if (email.toLowerCase() ==
                    widget.initialEmail.trim().toLowerCase()) {
                  return 'profile.emailUnchanged'.tr();
                }
                return null;
              },
            ),
            const SizedBox(height: 16),
            TextFormField(
              controller: _password,
              enabled: !_saving,
              obscureText: !_showPassword,
              autocorrect: false,
              enableSuggestions: false,
              autofillHints: const [AutofillHints.password],
              decoration: InputDecoration(
                labelText: 'profile.confirmCurrentPassword'.tr(),
                suffixIcon: IconButton(
                  tooltip:
                      (_showPassword
                              ? 'auth.hidePassword'
                              : 'auth.showPassword')
                          .tr(),
                  onPressed: _saving
                      ? null
                      : () => setState(() => _showPassword = !_showPassword),
                  icon: Icon(
                    _showPassword
                        ? Icons.visibility_off_outlined
                        : Icons.visibility_outlined,
                  ),
                ),
              ),
              validator: (value) => value == null || value.isEmpty
                  ? 'auth.pleaseEnterPassword'.tr()
                  : null,
              onFieldSubmitted: (_) => _submit(),
            ),
            if (_error != null) ...[
              const SizedBox(height: 16),
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.of(context).pop(false),
          child: Text('common.cancel'.tr()),
        ),
        FilledButton(
          onPressed: _saving ? null : _submit,
          child: _saving
              ? const SizedBox.square(
                  dimension: 20,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text('profile.saveEmailAndVerify'.tr()),
        ),
      ],
    ),
  );
}
