import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';

/// Types of errors that can be displayed
enum ErrorType { network, server, timeout, unauthorized, notFound, unknown }

/// Reusable error widget with retry functionality
class ErrorDisplayWidget extends StatelessWidget {
  final ErrorType errorType;
  final String? customMessage;
  final VoidCallback? onRetry;
  final bool compact;

  const ErrorDisplayWidget({
    super.key,
    this.errorType = ErrorType.unknown,
    this.customMessage,
    this.onRetry,
    this.compact = false,
  });

  /// Create from exception/failure message
  factory ErrorDisplayWidget.fromMessage({
    required String message,
    VoidCallback? onRetry,
    bool compact = false,
  }) {
    final errorType = _parseErrorType(message);
    return ErrorDisplayWidget(
      errorType: errorType,
      customMessage: userErrorText(message),
      onRetry: onRetry,
      compact: compact,
    );
  }

  /// Create from a [Failure]: its type picks the icon and title, its own
  /// message (when it carries one) the description.
  factory ErrorDisplayWidget.fromFailure(
    Failure failure, {
    VoidCallback? onRetry,
    bool compact = false,
  }) {
    final type = switch (failure) {
      NetworkFailure() => ErrorType.network,
      ServerFailure() => ErrorType.server,
      UnauthorizedFailure() || AuthFailure() => ErrorType.unauthorized,
      NotFoundFailure() => ErrorType.notFound,
      _ => ErrorType.unknown,
    };
    return ErrorDisplayWidget(
      errorType: type,
      customMessage: UiText.failure(failure).resolve(),
      onRetry: onRetry,
      compact: compact,
    );
  }

  static ErrorType _parseErrorType(String message) {
    final lower = message.toLowerCase();
    if (lower.contains('network') ||
        lower.contains('connection') ||
        lower.contains('internet')) {
      return ErrorType.network;
    }
    if (lower.contains('timeout')) {
      return ErrorType.timeout;
    }
    if (lower.contains('unauthorized') || lower.contains('401')) {
      return ErrorType.unauthorized;
    }
    if (lower.contains('not found') || lower.contains('404')) {
      return ErrorType.notFound;
    }
    if (lower.contains('server') || lower.contains('500')) {
      return ErrorType.server;
    }
    return ErrorType.unknown;
  }

  IconData get _icon {
    switch (errorType) {
      case ErrorType.network:
        return Icons.wifi_off_rounded;
      case ErrorType.server:
        return Icons.cloud_off_rounded;
      case ErrorType.timeout:
        return Icons.timer_off_rounded;
      case ErrorType.unauthorized:
        return Icons.lock_outline_rounded;
      case ErrorType.notFound:
        return Icons.search_off_rounded;
      case ErrorType.unknown:
        return Icons.error_outline_rounded;
    }
  }

  Color get _iconColor {
    switch (errorType) {
      case ErrorType.network:
      case ErrorType.timeout:
        return AppColors.orange;
      case ErrorType.server:
      case ErrorType.unknown:
        return AppColors.errorBright;
      case ErrorType.unauthorized:
        return AppColors.warning;
      case ErrorType.notFound:
        return AppColors.textGrey;
    }
  }

  String get _title {
    switch (errorType) {
      case ErrorType.network:
        return 'errors.noInternet'.tr();
      case ErrorType.server:
        return 'errors.serverError'.tr();
      case ErrorType.timeout:
        return 'errors.timeout'.tr();
      case ErrorType.unauthorized:
        return 'errors.unauthorized'.tr();
      case ErrorType.notFound:
        return 'errors.notFound'.tr();
      case ErrorType.unknown:
        return 'errors.somethingWrong'.tr();
    }
  }

  String get _description {
    switch (errorType) {
      case ErrorType.network:
        return 'errors.networkRetry'.tr();
      case ErrorType.server:
        return 'errors.serverRetry'.tr();
      case ErrorType.timeout:
        return 'errors.timeoutRetry'.tr();
      case ErrorType.unauthorized:
        return 'errors.signInAgain'.tr();
      case ErrorType.notFound:
        return 'errors.notFoundContent'.tr();
      case ErrorType.unknown:
        return customMessage ?? 'errors.genericRetry'.tr();
    }
  }

  @override
  Widget build(BuildContext context) {
    if (compact) {
      return _buildCompact(context);
    }
    return _buildFull(context);
  }

  Widget _buildCompact(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(16),
      margin: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: _iconColor.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(color: _iconColor.withValues(alpha: 0.3)),
      ),
      child: Row(
        children: [
          Icon(_icon, color: _iconColor, size: 24),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              _title,
              style: TextStyle(color: _iconColor, fontWeight: FontWeight.w500),
            ),
          ),
          if (onRetry != null)
            IconButton(
              icon: const Icon(Icons.refresh),
              color: _iconColor,
              onPressed: onRetry,
              tooltip: 'common.retry'.tr(),
            ),
        ],
      ),
    );
  }

  Widget _buildFull(BuildContext context) {
    final theme = Theme.of(context);

    return Center(
      child: Padding(
        padding: const EdgeInsets.all(32.0),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: _iconColor.withValues(alpha: 0.1),
                shape: BoxShape.circle,
              ),
              child: Icon(_icon, size: 64, color: _iconColor),
            ),
            const SizedBox(height: 24),
            Text(
              _title,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w600,
              ),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 12),
            Text(
              _description,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
              textAlign: TextAlign.center,
            ),
            if (onRetry != null) ...[
              const SizedBox(height: 24),
              ElevatedButton(
                onPressed: onRetry,
                style: ElevatedButton.styleFrom(
                  backgroundColor: _iconColor,
                  foregroundColor: AppColors.textInverted,
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.xl,
                    vertical: AppSpacing.md,
                  ),
                ),
                child: Text('common.tryAgain'.tr()),
              ),
            ],
            if (errorType == ErrorType.unauthorized) ...[
              const SizedBox(height: 16),
              TextButton(
                onPressed: () {
                  // Navigate to login
                  Navigator.of(
                    context,
                  ).pushNamedAndRemoveUntil('/login', (route) => false);
                },
                child: Text('common.goToLogin'.tr()),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// Offline indicator banner
class OfflineBanner extends StatelessWidget {
  const OfflineBanner({super.key});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.symmetric(
        vertical: AppSpacing.sm,
        horizontal: 16,
      ),
      color: context.status.warning,
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(Icons.wifi_off, color: context.status.onWarning, size: 18),
          const SizedBox(width: AppSpacing.sm),
          Flexible(
            child: Text(
              'common.offline'.tr(),
              style: TextStyle(
                color: context.status.onWarning,
                fontWeight: FontWeight.w500,
              ),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }
}
