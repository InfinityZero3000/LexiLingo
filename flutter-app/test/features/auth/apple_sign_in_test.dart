import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:dartz/dartz.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/apple_sign_in_service.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/apple_sign_in_button.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sign_in_with_apple/sign_in_with_apple.dart';

AuthorizationCredentialAppleID _credential(String? token) =>
    AuthorizationCredentialAppleID(
      userIdentifier: 'apple-user',
      givenName: 'Ada',
      familyName: 'Lovelace',
      authorizationCode: 'code',
      email: null,
      identityToken: token,
      state: null,
    );

class _Repo implements AuthRepository {
  final calls = <Map<String, String?>>[];
  Either<Failure, UserEntity>? result;

  @override
  Future<bool> isAuthenticated() async => false;

  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async =>
      const Left(AuthFailure());

  @override
  Future<Either<Failure, UserEntity>> loginWithApple({
    required String identityToken,
    required String rawNonce,
    String? givenName,
    String? familyName,
  }) async {
    calls.add({
      'token': identityToken,
      'nonce': rawNonce,
      'given': givenName,
      'family': familyName,
    });
    return result!;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Google extends Fake implements GoogleSignInService {
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;
}

class _Facebook extends Fake implements FacebookSignInService {}

class _Api extends Fake implements ApiClient {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    if (!sl.isRegistered<ApiClient>()) {
      sl.registerSingleton<ApiClient>(_Api());
    }
  });

  group('AppleSignInService', () {
    test(
      'sends Apple the sha256 of a fresh raw nonce and returns the raw one',
      () async {
        final sentToApple = <String>[];
        final service = AppleSignInService(
          authorize: ({required nonce}) async {
            sentToApple.add(nonce);
            return _credential('identity-token');
          },
        );

        final first = await service.signIn();
        final second = await service.signIn();

        expect(first!.identityToken, 'identity-token');
        expect(first.rawNonce.length, 32);
        expect(first.givenName, 'Ada');
        expect(
          sentToApple.first,
          sha256.convert(utf8.encode(first.rawNonce)).toString(),
        );
        expect(sentToApple.first, isNot(first.rawNonce));
        expect(second!.rawNonce, isNot(first.rawNonce));
      },
    );

    test('a closed sheet is not an error', () async {
      final service = AppleSignInService(
        authorize: ({required nonce}) async =>
            throw const SignInWithAppleAuthorizationException(
              code: AuthorizationErrorCode.canceled,
              message: 'canceled',
            ),
      );
      expect(await service.signIn(), isNull);
      expect(service.lastError, isNull);
    });

    test('a failure or a missing token is reported', () async {
      final failing = AppleSignInService(
        authorize: ({required nonce}) async =>
            throw const SignInWithAppleAuthorizationException(
              code: AuthorizationErrorCode.failed,
              message: 'boom',
            ),
      );
      expect(await failing.signIn(), isNull);
      expect(failing.lastError, 'boom');

      final empty = AppleSignInService(
        authorize: ({required nonce}) async => _credential(null),
      );
      expect(await empty.signIn(), isNull);
      expect(empty.lastError, isNotNull);
    });

    test('only iOS offers it', () {
      for (final platform in TargetPlatform.values) {
        debugDefaultTargetPlatformOverride = platform;
        expect(
          AppleSignInService.isSupported,
          platform == TargetPlatform.iOS,
          reason: '$platform',
        );
      }
      debugDefaultTargetPlatformOverride = null;
    });
  });

  group('AuthProvider.signInWithApple', () {
    AuthProvider provider(_Repo repo, AppleSignInService apple) {
      final auth = AuthProvider(
        signInWithGoogleUseCase: SignInWithGoogleUseCase(repo),
        signInWithFacebookUseCase: SignInWithFacebookUseCase(repo),
        signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repo),
        signOutUseCase: SignOutUseCase(repo),
        getCurrentUserUseCase: GetCurrentUserUseCase(repo),
        registerUseCase: RegisterUseCase(repo),
        authRepository: repo,
        googleSignInService: _Google(),
        facebookSignInService: _Facebook(),
        appleSignInService: apple,
        popupClosureWatcher: (_) => () {},
      );
      addTearDown(auth.dispose);
      return auth;
    }

    test('passes the raw nonce and the name to the backend', () async {
      final repo = _Repo()
        ..result = Right(
          UserEntity(
            id: 'u1',
            email: 'learner@example.com',
            username: 'learner',
            displayName: 'Ada Lovelace',
            createdAt: DateTime(2026),
          ),
        );
      String? hashed;
      final apple = AppleSignInService(
        authorize: ({required nonce}) async {
          hashed = nonce;
          return _credential('identity-token');
        },
      );
      final auth = provider(repo, apple);
      await Future<void>.delayed(Duration.zero);

      await auth.signInWithApple();

      expect(auth.isAuthenticated, isTrue);
      expect(auth.isLoading, isFalse);
      final call = repo.calls.single;
      expect(call['token'], 'identity-token');
      expect(sha256.convert(utf8.encode(call['nonce']!)).toString(), hashed);
      expect(call['given'], 'Ada');
      expect(call['family'], 'Lovelace');
    });

    test('a refusal leaves the learner signed out with a message', () async {
      final repo = _Repo()
        ..result = const Left(ConflictFailure('An account exists'));
      final auth = provider(
        repo,
        AppleSignInService(
          authorize: ({required nonce}) async => _credential('identity-token'),
        ),
      );
      await Future<void>.delayed(Duration.zero);

      await auth.signInWithApple();

      expect(auth.isAuthenticated, isFalse);
      expect(auth.errorMessage, isNotNull);
      expect(auth.isLoading, isFalse);
    });

    test('a closed sheet calls nothing and shows nothing', () async {
      final repo = _Repo();
      final auth = provider(
        repo,
        AppleSignInService(
          authorize: ({required nonce}) async =>
              throw const SignInWithAppleAuthorizationException(
                code: AuthorizationErrorCode.canceled,
                message: 'canceled',
              ),
        ),
      );
      await Future<void>.delayed(Duration.zero);

      await auth.signInWithApple();

      expect(repo.calls, isEmpty);
      expect(auth.errorMessage, isNull);
      expect(auth.isLoading, isFalse);
    });
  });

  testWidgets('the button takes no space where Apple is not offered', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: AppleSignInButton(
          supported: false,
          enabled: true,
          onPressed: () async {},
        ),
      ),
    );
    expect(find.byType(SignInWithAppleButton), findsNothing);
  });
}
