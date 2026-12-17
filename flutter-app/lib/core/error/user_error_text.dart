import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:lexilingo_app/core/network/response_models.dart';

final _technical = RegExp(
  r'status(?:\s*code)?[\s:=]+\d{3}|Exception\b|Failure:|No network connection|'
  r'Service temporarily unavailable|Failed host lookup|XMLHttpRequest',
);

final _connectivity = RegExp(
  r'No network connection|SocketException|ClientException|Failed host lookup|XMLHttpRequest',
);

/// What a learner may read for [error]: transport and programming errors become
/// a translated sentence, a message written for people is kept.
String userErrorText(Object error) {
  if (error is ApiErrorException) {
    if (error.code == 'SERVICE_UNAVAILABLE') return 'errors.serverRetry'.tr();
    return userErrorText(error.message);
  }
  if (error is Failure) {
    final message = error.message.trim();
    return _technical.hasMatch(message)
        ? userErrorText(message)
        : UiText.failure(error).resolve();
  }
  if (error is Error || error is FormatException) {
    return 'errors.genericRetry'.tr();
  }
  final text = error.toString().trim();
  if (text.isEmpty) return 'errors.genericRetry'.tr();
  if (!_technical.hasMatch(text)) return text;
  if (_connectivity.hasMatch(text)) return 'errors.networkRetry'.tr();
  if (text.contains('TimeoutException')) return 'errors.timeoutRetry'.tr();
  if (text.contains('Service temporarily unavailable')) {
    return 'errors.serverRetry'.tr();
  }
  if (text.contains('RATE_LIMITED')) return 'errors.rateLimited'.tr();
  final status = httpStatusOf(text) ?? 0;
  final key = switch (status) {
    401 => 'errors.sessionExpired',
    403 => 'errors.permissionDenied',
    404 => 'errors.notFoundContent',
    429 => 'errors.rateLimited',
    >= 500 => 'errors.serverRetry',
    _ => 'errors.genericRetry',
  };
  return key.tr();
}
