import 'dart:typed_data';

import 'package:dartz/dartz.dart';
import '../../../../core/error/failures.dart';
import '../entities/email_confirmation.dart';
import '../entities/user_entity.dart';

/// Auth repository interface
/// Using Either for error handling (functional approach)
abstract class AuthRepository {
  /// Register new user
  Future<Either<Failure, UserEntity>> register({
    required String email,
    required String username,
    required String password,
    String? displayName,
  });

  /// Login with email and password
  Future<Either<Failure, UserEntity>> login({
    required String email,
    required String password,
  });

  /// Login with Google OAuth
  Future<Either<Failure, UserEntity>> loginWithGoogle(String idToken);

  /// Login with a Sign in with Apple identity token and the raw nonce whose
  /// sha256 was sent to Apple.
  Future<Either<Failure, UserEntity>> loginWithApple({
    required String identityToken,
    required String rawNonce,
    String? givenName,
    String? familyName,
  });

  /// Login with Facebook OAuth (via Firebase)
  Future<Either<Failure, UserEntity>> loginWithFacebook(String firebaseIdToken);

  /// Merges the Facebook sign-in behind [firebaseIdToken] into the signed-in
  /// account.
  Future<Either<Failure, void>> linkFacebook(String firebaseIdToken);

  /// Logout current user
  Future<Either<Failure, void>> logout();

  /// Get current authenticated user
  Future<Either<Failure, UserEntity>> getCurrentUser();

  /// Update user profile
  Future<Either<Failure, UserEntity>> updateProfile({
    String? displayName,
    String? avatarUrl,
    String? nativeLanguage,
    String? lexiReplyLanguage,
    bool? profilePublic,
    String? targetLanguage,
    String? level,
    String? goal,
    String? interest,
    bool? isOnboardingCompleted,
    Map<String, dynamic>? onboardingProfile,
  });

  /// Upload a picked image as the avatar; returns the updated user
  Future<Either<Failure, UserEntity>> uploadAvatar({
    required Uint8List bytes,
    required String filename,
  });

  /// Check if user is authenticated
  Future<bool> isAuthenticated();

  /// Verify email from the mailed link. With [signIn], the first verification also signs the
  /// learner in. Send [password] or [newPassword] when the answer asks for one.
  Future<Either<Failure, EmailConfirmation>> confirmEmail(
    String token, {
    required bool signIn,
    String? password,
    String? newPassword,
  });

  /// Resend verification email
  Future<Either<Failure, void>> resendVerificationEmail(String email);

  /// Resend to the signed-in account and report actual SMTP acceptance.
  Future<Either<Failure, void>> resendCurrentUserVerificationEmail();

  /// Correct an unverified local email after proving the current password.
  Future<Either<Failure, UserEntity>> changeUnverifiedEmail({
    required String email,
    required String currentPassword,
  });

  /// Request password reset
  Future<Either<Failure, void>> requestPasswordReset(String email);

  /// Reset password with token
  Future<Either<Failure, void>> resetPassword({
    required String token,
    required String newPassword,
  });

  /// Change password (authenticated user)
  Future<Either<Failure, void>> changePassword({
    required String currentPassword,
    required String newPassword,
  });
}
