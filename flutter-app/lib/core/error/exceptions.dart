import 'dart:convert';

class ServerException implements Exception {
  final String message;
  const ServerException([this.message = 'Server Exception']);
  @override
  String toString() => 'ServerException: $message';
}

/// An SSE POST that went silent. The server may have accepted it, so it must
/// never be resent.
class StreamTimeoutException extends ServerException {
  const StreamTimeoutException([super.message = 'Stream timed out']);
}

/// `detail.reason` ai-service sends when a free learner used the day's AI chat.
const kFreeChatLimitReason = 'free_daily_limit';

/// HTTP 429. Its message keeps "status 429" so status readers still see it;
/// [reason] is the server's `detail.reason`, when it sent one.
class RateLimitedException extends ServerException {
  final String? reason;

  /// `detail.retry_after` in seconds, when the server sent it.
  final int? retryAfterSeconds;
  const RateLimitedException(
    super.message, {
    this.reason,
    this.retryAfterSeconds,
  });

  bool get isFreeChatLimit => reason == kFreeChatLimitReason;
}

/// A 429 response as [RateLimitedException], reading `detail.reason` and
/// `detail.retry_after` (or the same keys under `error.details`).
RateLimitedException rateLimitedFrom(String message, String body) {
  Map? detail;
  try {
    final decoded = jsonDecode(body);
    if (decoded is Map) {
      final direct = decoded['detail'];
      final error = decoded['error'];
      final nested = error is Map ? error['details'] : null;
      detail = direct is Map ? direct : (nested is Map ? nested : null);
    }
  } on FormatException {
    detail = null;
  }
  final reason = detail?['reason'];
  final retryAfter = detail?['retry_after'];
  return RateLimitedException(
    message,
    reason: reason is String ? reason : null,
    retryAfterSeconds: retryAfter is num ? retryAfter.toInt() : null,
  );
}

class CacheException implements Exception {
  final String message;
  const CacheException([this.message = 'Cache Exception']);
  @override
  String toString() => 'CacheException: $message';
}

class AuthException implements Exception {
  final String message;
  const AuthException([this.message = 'Auth Exception']);
  @override
  String toString() => 'AuthException: $message';
}

class NetworkException implements Exception {
  final String message;
  const NetworkException([this.message = 'Network Exception']);
  @override
  String toString() => 'NetworkException: $message';
}

class UnauthorizedException implements Exception {
  final String message;
  const UnauthorizedException([this.message = 'Unauthorized']);
  @override
  String toString() => 'UnauthorizedException: $message';
}

class NotFoundException implements Exception {
  final String message;
  const NotFoundException([this.message = 'Not Found']);
  @override
  String toString() => 'NotFoundException: $message';
}

class BadRequestException implements Exception {
  final String message;
  const BadRequestException([this.message = 'Bad Request']);
  @override
  String toString() => 'BadRequestException: $message';
}

/// Thrown when token was successfully refreshed and request should be retried
class TokenRefreshedException implements Exception {
  const TokenRefreshedException();
}
