abstract class Failure {
  final String message;
  const Failure(this.message);

  @override
  String toString() => message;
}

/// Facebook cannot open this account until its owner signs in another way and
/// merges the two. [methods] holds `google` and/or `password`.
class AccountLinkRequiredFailure extends Failure {
  const AccountLinkRequiredFailure(this.methods, [super.message = '']);

  final List<String> methods;
}

class ServerFailure extends Failure {
  const ServerFailure([super.message = 'Server Failure']);
}

class CacheFailure extends Failure {
  const CacheFailure([super.message = 'Cache Failure']);
}

class NetworkFailure extends Failure {
  const NetworkFailure([super.message = 'No Internet Connection']);
}

class AuthFailure extends Failure {
  const AuthFailure([super.message = 'Authentication Failed']);
}

class UnauthorizedFailure extends Failure {
  const UnauthorizedFailure([super.message = 'Unauthorized']);
}

class ValidationFailure extends Failure {
  const ValidationFailure([super.message = 'Validation Failed']);
}

class NotFoundFailure extends Failure {
  const NotFoundFailure([super.message = 'Resource Not Found']);
}

class ConflictFailure extends Failure {
  const ConflictFailure([super.message = 'Resource Already Exists']);
}

/// Sign-up refused because the address already has an account.
class EmailTakenFailure extends ConflictFailure {
  const EmailTakenFailure([super.message = 'Email already registered']);
}

/// Sign-up refused because the username is in use.
class UsernameTakenFailure extends ConflictFailure {
  const UsernameTakenFailure([super.message = 'Username already taken']);
}

class RateLimitFailure extends Failure {
  const RateLimitFailure([super.message = 'Rate Limit Exceeded']);
}

/// A free learner used the day's AI chat; premium has no such cap.
class FreeChatLimitFailure extends RateLimitFailure {
  const FreeChatLimitFailure({
    this.retryAfter,
    String message = 'Free Chat Limit Reached',
  }) : super(message);

  /// How long until the cap resets, when the server said.
  final Duration? retryAfter;
}

class PermissionFailure extends Failure {
  const PermissionFailure([super.message = 'Permission Denied']);
}

class UnexpectedFailure extends Failure {
  const UnexpectedFailure([super.message = 'Unexpected Error']);
}
