import 'user_entity.dart';

/// What the backend said to an email verification link.
class EmailConfirmation {
  const EmailConfirmation.verified([this.user])
    : needsPassword = false,
      hasPassword = false;

  /// Not verified yet: whoever opened the link has to show they made the
  /// account ([hasPassword]), or choose a new password for it.
  const EmailConfirmation.needsPassword({required this.hasPassword})
    : needsPassword = true,
      user = null;

  /// Set when the link also signed the learner in.
  final UserEntity? user;
  final bool needsPassword;
  final bool hasPassword;
}
