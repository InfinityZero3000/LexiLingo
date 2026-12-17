import 'package:lexilingo_app/core/l10n/ui_text.dart';

/// Form validation for new addresses; legacy addresses can still sign in to be corrected.
class EmailAddressValidator {
  static String? suggestedAddress(String value) {
    final parts = value.trim().split('@');
    if (parts.length != 2) return null;
    final labels = parts.last.toLowerCase().split('.');
    const providers = {
      'gmail',
      'hotmail',
      'outlook',
      'yahoo',
      'icloud',
      'live',
    };
    if (labels.length == 2 &&
        providers.contains(labels.first) &&
        {'con', 'cmo'}.contains(labels.last)) {
      return '${parts.first}@${labels.first}.com';
    }
    return null;
  }

  static UiText? validate(String? value) {
    final email = value?.trim() ?? '';
    if (email.isEmpty) return const UiText.key('auth.pleaseEnterEmail');
    const invalid = UiText.key('auth.emailFormatError');
    final parts = email.split('@');
    if (parts.length != 2 ||
        email.length > 254 ||
        RegExp(r'\s').hasMatch(email)) {
      return invalid;
    }
    final local = parts.first;
    if (local.isEmpty ||
        local.length > 64 ||
        local.startsWith('.') ||
        local.endsWith('.') ||
        local.contains('..') ||
        !RegExp(r'^[^<>(),;:"\\\[\]]+$').hasMatch(local)) {
      return invalid;
    }
    final labels = parts.last.split('.');
    if (labels.length < 2 ||
        labels.last.length < 2 ||
        RegExp(r'^\d+$').hasMatch(labels.last)) {
      return invalid;
    }
    for (final label in labels) {
      if (label.isEmpty ||
          label.length > 63 ||
          label.startsWith('-') ||
          label.endsWith('-') ||
          !RegExp(r'^[a-zA-Z0-9\u00A1-\uFFFF-]+$').hasMatch(label)) {
        return invalid;
      }
    }
    final suggestion = suggestedAddress(email);
    return suggestion == null
        ? null
        : UiText.key('auth.emailDomainTypo', namedArgs: {'email': suggestion});
  }
}
