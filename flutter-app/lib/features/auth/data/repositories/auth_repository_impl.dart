import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart';

import 'package:dartz/dartz.dart';
import '../../../../core/error/exceptions.dart';
import '../../../../core/error/failures.dart';
import '../../../../core/network/response_models.dart';
import '../../domain/entities/email_confirmation.dart';
import '../../domain/entities/user_entity.dart';
import '../../domain/repositories/auth_repository.dart';
import '../datasources/auth_backend_datasource.dart';
import '../models/auth_models.dart';

/// Auth repository implementation using backend API
class AuthRepositoryImpl implements AuthRepository {
  final AuthBackendDataSource backendDataSource;

  AuthRepositoryImpl({required this.backendDataSource});

  @override
  Future<Either<Failure, UserEntity>> register({
    required String email,
    required String username,
    required String password,
    String? displayName,
  }) async {
    try {
      final user = await backendDataSource.register(
        email: email,
        username: username,
        password: password,
        displayName: displayName,
      );
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on UnauthorizedException catch (_) {
      return Left(AuthFailure('auth.registerFailed'.tr()));
    } on AuthException catch (_) {
      return Left(AuthFailure('auth.registerFailed'.tr()));
    } catch (e) {
      debugPrint('Registration failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> login({
    required String email,
    required String password,
  }) async {
    try {
      // Login and save tokens (done in datasource)
      final loginResponse = await backendDataSource.login(
        email: email,
        password: password,
      );
      // Fetch full user profile after login
      UserEntity user;
      try {
        user = await backendDataSource.getCurrentUser();
      } on ServerException {
        // Backend profile endpoint can timeout while auth succeeds.
        user = _buildFallbackUser(loginResponse);
      }
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } on UnauthorizedException catch (_) {
      return Left(AuthFailure('auth.errInvalidCredentials'.tr()));
    } on AuthException catch (_) {
      return Left(AuthFailure('auth.errInvalidCredentials'.tr()));
    } catch (e) {
      debugPrint('Login failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> loginWithGoogle(String idToken) async {
    try {
      // Login and save tokens (done in datasource)
      final loginResponse = await backendDataSource.loginWithGoogle(idToken);
      // Fetch full user profile after login
      UserEntity user;
      try {
        user = await backendDataSource.getCurrentUser();
      } on ServerException {
        user = _buildFallbackUser(loginResponse, provider: 'google');
      }
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } on AuthException catch (_) {
      return Left(AuthFailure('auth.googleLoginFailed'.tr()));
    } catch (e) {
      debugPrint('Google login failed: $e');
      return const Left(AuthFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> loginWithApple({
    required String identityToken,
    required String rawNonce,
    String? givenName,
    String? familyName,
  }) async {
    try {
      final loginResponse = await backendDataSource.loginWithApple(
        identityToken: identityToken,
        rawNonce: rawNonce,
        givenName: givenName,
        familyName: familyName,
      );
      UserEntity user;
      try {
        user = await backendDataSource.getCurrentUser();
      } on ServerException {
        user = _buildFallbackUser(loginResponse, provider: 'apple');
      }
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_appleRefusal(e) ?? _mapApiErrorToFailure(e));
    } on AuthException catch (_) {
      return Left(AuthFailure('auth.appleLoginFailed'.tr()));
    } catch (e) {
      debugPrint('Apple login failed: $e');
      return const Left(AuthFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> loginWithFacebook(
    String firebaseIdToken,
  ) async {
    try {
      // Login and save tokens
      final loginResponse = await backendDataSource.loginWithFacebook(
        firebaseIdToken,
      );
      // Fetch full user profile after login
      UserEntity user;
      try {
        user = await backendDataSource.getCurrentUser();
      } on ServerException {
        user = _buildFallbackUser(loginResponse, provider: 'facebook');
      }
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_linkRequired(e) ?? _mapApiErrorToFailure(e));
    } on AuthException catch (_) {
      return Left(AuthFailure('auth.facebookLoginFailed'.tr()));
    } catch (e) {
      debugPrint('Facebook login failed: $e');
      return const Left(AuthFailure());
    }
  }

  @override
  Future<Either<Failure, void>> linkFacebook(String firebaseIdToken) async {
    try {
      await backendDataSource.linkFacebook(firebaseIdToken);
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Linking Facebook failed: $e');
      return const Left(ServerFailure());
    }
  }

  Failure? _appleRefusal(ApiErrorException e) {
    switch (e.details?['reason']) {
      case 'account_exists':
        return ConflictFailure('auth.appleAccountExists'.tr());
      case 'apple_email_missing':
        return AuthFailure('auth.appleEmailMissing'.tr());
      case 'apple_not_configured':
      case 'apple_keys_unavailable':
        return ServerFailure('auth.appleUnavailable'.tr());
      case 'invalid_apple_token':
        return AuthFailure('auth.appleLoginFailed'.tr());
    }
    return null;
  }

  AccountLinkRequiredFailure? _linkRequired(ApiErrorException e) {
    if (e.details?['reason'] != 'account_link_required') return null;
    final methods = e.details?['methods'];
    return AccountLinkRequiredFailure(
      methods is List ? methods.whereType<String>().toList() : const [],
      e.message,
    );
  }

  @override
  Future<Either<Failure, void>> logout() async {
    try {
      await backendDataSource.logout();
      return const Right(null);
    } catch (e) {
      // Even if logout fails, consider it successful locally
      return const Right(null);
    }
  }

  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async {
    try {
      final user = await backendDataSource.getCurrentUser();
      return Right(user);
    } on UnauthorizedException catch (_) {
      // User not logged in - this is expected, not an error
      return Left(AuthFailure('Not authenticated'));
    } on AuthException catch (_) {
      return Left(AuthFailure('Not authenticated'));
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } on ServerException catch (e) {
      return Left(ServerFailure(e.message));
    } catch (e) {
      debugPrint('Failed to get current user: $e');
      return const Left(ServerFailure());
    }
  }

  @override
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
  }) async {
    try {
      final user = await backendDataSource.updateProfile(
        displayName: displayName,
        avatarUrl: avatarUrl,
        nativeLanguage: nativeLanguage,
        lexiReplyLanguage: lexiReplyLanguage,
        profilePublic: profilePublic,
        targetLanguage: targetLanguage,
        level: level,
        goal: goal,
        interest: interest,
        isOnboardingCompleted: isOnboardingCompleted,
        onboardingProfile: onboardingProfile,
      );
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Profile update failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> uploadAvatar({
    required Uint8List bytes,
    required String filename,
  }) async {
    try {
      return Right(
        await backendDataSource.uploadAvatar(bytes: bytes, filename: filename),
      );
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Avatar upload failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<bool> isAuthenticated() async {
    return await backendDataSource.isAuthenticated();
  }

  @override
  Future<Either<Failure, EmailConfirmation>> confirmEmail(
    String token, {
    required bool signIn,
    String? password,
    String? newPassword,
  }) async {
    try {
      final answer = await backendDataSource.verifyEmail(
        token,
        issueSession: signIn,
        password: password,
        newPassword: newPassword,
      );
      if (answer.needsPassword) {
        return Right(
          EmailConfirmation.needsPassword(hasPassword: answer.hasPassword),
        );
      }
      final session = answer.session;
      if (session == null) return const Right(EmailConfirmation.verified());
      try {
        return Right(
          EmailConfirmation.verified(await backendDataSource.getCurrentUser()),
        );
      } on ServerException {
        return Right(EmailConfirmation.verified(_buildFallbackUser(session)));
      }
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Email verification failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, void>> requestPasswordReset(String email) async {
    try {
      await backendDataSource.requestPasswordReset(email);
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Password reset request failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, void>> resendVerificationEmail(String email) async {
    try {
      await backendDataSource.resendVerificationEmail(email);
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Resend verification failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, void>> resendCurrentUserVerificationEmail() async {
    try {
      await backendDataSource.resendCurrentUserVerificationEmail();
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (_) {
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, UserEntity>> changeUnverifiedEmail({
    required String email,
    required String currentPassword,
  }) async {
    try {
      final user = await backendDataSource.changeUnverifiedEmail(
        email: email,
        currentPassword: currentPassword,
      );
      return Right(user);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (_) {
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, void>> resetPassword({
    required String token,
    required String newPassword,
  }) async {
    try {
      await backendDataSource.resetPassword(
        token: token,
        newPassword: newPassword,
      );
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Password reset failed: $e');
      return const Left(ServerFailure());
    }
  }

  @override
  Future<Either<Failure, void>> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    try {
      await backendDataSource.changePassword(
        currentPassword: currentPassword,
        newPassword: newPassword,
      );
      return const Right(null);
    } on ApiErrorException catch (e) {
      return Left(_mapApiErrorToFailure(e));
    } catch (e) {
      debugPrint('Password change failed: $e');
      return const Left(ServerFailure());
    }
  }

  /// Map API error codes to specific failures
  Failure _mapApiErrorToFailure(ApiErrorException e) {
    final taken = _duplicateAccountFailure(e);
    if (taken != null) return taken;
    switch (e.code) {
      case ErrorCodes.authInvalid:
      case ErrorCodes.authExpired:
      case ErrorCodes.authMissing:
      case ErrorCodes.authForbidden:
        return AuthFailure(e.message);

      case ErrorCodes.validationError:
      case ErrorCodes.invalidInput:
      case ErrorCodes.missingField:
        return ValidationFailure(e.message);

      case ErrorCodes.notFound:
        return NotFoundFailure(e.message);

      case ErrorCodes.alreadyExists:
        return ConflictFailure(e.message);

      case ErrorCodes.rateLimited:
        return RateLimitFailure(e.message);

      case ErrorCodes.permissionDenied:
        return PermissionFailure(e.message);

      default:
        return ServerFailure(e.message);
    }
  }

  /// Machine codes first; the string match covers a backend that still answers
  /// a duplicate sign-up with a plain 400 and an English message.
  Failure? _duplicateAccountFailure(ApiErrorException e) {
    if (e.code == ErrorCodes.authEmailTaken) return const EmailTakenFailure();
    if (e.code == ErrorCodes.authUsernameTaken) {
      return const UsernameTakenFailure();
    }
    final message = e.message.toLowerCase();
    if (message.contains('email already registered') ||
        message.contains('email or username already registered')) {
      return const EmailTakenFailure();
    }
    if (message.contains('username already taken')) {
      return const UsernameTakenFailure();
    }
    return null;
  }

  UserEntity _buildFallbackUser(
    LoginResponse response, {
    String provider = 'local',
  }) {
    final now = DateTime.now();
    return UserEntity(
      id: response.userId,
      email: response.email,
      username: response.username,
      displayName: response.username,
      provider: provider,
      createdAt: now,
      updatedAt: now,
      isProvisional: true,
    );
  }
}
