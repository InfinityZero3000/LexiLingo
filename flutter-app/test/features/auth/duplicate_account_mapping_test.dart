import 'package:easy_localization/easy_localization.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/features/auth/data/datasources/auth_backend_datasource.dart';
import 'package:lexilingo_app/features/auth/data/models/user_model.dart';
import 'package:lexilingo_app/features/auth/data/repositories/auth_repository_impl.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Ds implements AuthBackendDataSource {
  _Ds(this.code, this.message);
  final String code;
  final String message;

  @override
  Future<UserModel> register({
    required String email,
    required String username,
    required String password,
    String? displayName,
  }) async => throw ApiErrorException(
    ErrorResponseEnvelope(
      error: ErrorDetail(code: code, message: message),
      meta: const RequestMeta(
        requestId: 'r1',
        timestamp: '2026-01-01T00:00:00Z',
      ),
    ),
  );

  @override
  Future<bool> isAuthenticated() async => false;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Google implements GoogleSignInService {
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Facebook implements FacebookSignInService {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<Failure> _failure(String code, String message) async {
  final repo = AuthRepositoryImpl(backendDataSource: _Ds(code, message));
  final result = await repo.register(
    email: 'a@b.co',
    username: 'a_1234',
    password: 'Passw0rd!',
  );
  return result.fold((f) => f, (_) => throw StateError('expected a failure'));
}

void main() {
  setUp(() {
    EasyLocalization.logger.enableLevels = [];
    SharedPreferences.setMockInitialValues({});
  });

  group('repository', () {
    test('AUTH_EMAIL_TAKEN becomes EmailTakenFailure', () async {
      expect(
        await _failure('AUTH_EMAIL_TAKEN', 'raw backend text'),
        isA<EmailTakenFailure>(),
      );
    });

    test('AUTH_USERNAME_TAKEN becomes UsernameTakenFailure', () async {
      expect(
        await _failure('AUTH_USERNAME_TAKEN', 'raw backend text'),
        isA<UsernameTakenFailure>(),
      );
    });

    test('both are conflicts, so older handlers still treat them so', () async {
      expect(await _failure('AUTH_EMAIL_TAKEN', 'x'), isA<ConflictFailure>());
    });

    for (final text in [
      'Email already registered',
      'Email or username already registered',
    ]) {
      test('the current 400 message "$text" is still recognised', () async {
        expect(
          await _failure('VALIDATION_ERROR', text),
          isA<EmailTakenFailure>(),
        );
      });
    }

    test('"Username already taken" is recognised', () async {
      expect(
        await _failure('VALIDATION_ERROR', 'Username already taken'),
        isA<UsernameTakenFailure>(),
      );
    });

    test('an unrelated validation error is left alone', () async {
      final f = await _failure('VALIDATION_ERROR', 'Password too short');
      expect(f, isA<ValidationFailure>());
      expect(f, isNot(isA<ConflictFailure>()));
    });
  });

  group('provider', () {
    Future<AuthProvider> registerFailing(String code, String message) async {
      final repo = AuthRepositoryImpl(backendDataSource: _Ds(code, message));
      final p = AuthProvider(
        signInWithGoogleUseCase: SignInWithGoogleUseCase(repo),
        signInWithFacebookUseCase: SignInWithFacebookUseCase(repo),
        signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repo),
        signOutUseCase: SignOutUseCase(repo),
        getCurrentUserUseCase: GetCurrentUserUseCase(repo),
        registerUseCase: RegisterUseCase(repo),
        authRepository: repo,
        googleSignInService: _Google(),
        facebookSignInService: _Facebook(),
        loadCachedUser: () async => null,
      );
      await p.register(
        email: 'a@b.co',
        username: 'a_1234',
        password: 'Passw0rd!',
      );
      return p;
    }

    test(
      'a duplicate email shows the friendly key, never the backend text',
      () async {
        final p = await registerFailing('AUTH_EMAIL_TAKEN', 'raw backend text');
        expect(p.errorMessage, 'auth.errEmailTaken');
        expect(p.emailTaken, isTrue);
        p.clearError();
        expect(p.errorMessage, isNull);
        expect(p.emailTaken, isFalse);
      },
    );

    test('the legacy 400 text maps the same way', () async {
      final p = await registerFailing(
        'VALIDATION_ERROR',
        'Email already registered',
      );
      expect(p.errorMessage, 'auth.errEmailTaken');
      expect(p.emailTaken, isTrue);
    });

    test('a duplicate username has its own text and no login action', () async {
      final p = await registerFailing('AUTH_USERNAME_TAKEN', 'raw');
      expect(p.errorMessage, 'auth.errUsernameTaken');
      expect(p.emailTaken, isFalse);
    });
  });
}
