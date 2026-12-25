import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/deep_link_service.dart';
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
import 'package:shared_preferences/shared_preferences.dart';

UserEntity _user({required bool verified}) => UserEntity(
  id: 'user-1',
  email: 'learner@example.com',
  username: 'learner',
  displayName: 'Learner',
  isVerified: verified,
  createdAt: DateTime(2026),
);

class _Repo implements AuthRepository {
  _Repo(this.user);

  UserEntity user;

  @override
  Future<bool> isAuthenticated() async => true;

  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async => Right(user);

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

ApiErrorException _unverified() => ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {
      'code': ErrorCodes.authForbidden,
      'message': 'Verify your email to use this.',
      'details': {'reason': 'email_unverified'},
    },
    'meta': {'request_id': 'r1', 'timestamp': '2026-12-25T00:00:00Z'},
  }),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await DeepLinkService.instance.forgetReferralCode();
  });

  test('the claim is retried when the email becomes verified', () async {
    await DeepLinkService.instance.rememberReferralCode('VERIFY12');
    final repo = _Repo(_user(verified: false));
    final claims = <String>[];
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
      claimReferral: (code) async {
        claims.add(code);
        if (!repo.user.isVerified) throw _unverified();
      },
    );
    addTearDown(auth.dispose);

    await auth.refreshCurrentUser();
    await pumpEventQueue();
    expect(await DeepLinkService.instance.pendingReferralCode(), 'VERIFY12');
    final before = claims.length;

    repo.user = _user(verified: true);
    auth.invalidateFreshness();
    await auth.refreshCurrentUser();
    await pumpEventQueue();

    expect(claims.length, before + 1);
    expect(claims.last, 'VERIFY12');
    expect(await DeepLinkService.instance.pendingReferralCode(), isNull);
  });

  test('a refresh that was already verified sends nothing', () async {
    await DeepLinkService.instance.rememberReferralCode('NOFLIP12');
    final repo = _Repo(_user(verified: true));
    final claims = <String>[];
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
      claimReferral: (code) async => claims.add(code),
    );
    addTearDown(auth.dispose);

    await auth.refreshCurrentUser();
    await pumpEventQueue();
    final before = claims.length;
    auth.invalidateFreshness();
    await auth.refreshCurrentUser();
    await pumpEventQueue();

    expect(claims.length, before);
  });
}
