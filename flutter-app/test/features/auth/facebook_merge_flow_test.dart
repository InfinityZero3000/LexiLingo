import 'dart:convert';
import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/core/services/session_expired_service.dart';
import 'package:lexilingo_app/core/startup/auth_emulator.dart';
import 'package:lexilingo_app/features/auth/domain/entities/email_confirmation.dart';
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

String _fbToken(String email) {
  String part(Map<String, Object> m) =>
      base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  return '${part({'alg': 'none'})}.${part({'email': email})}.sig';
}

UserEntity _user(String email) => UserEntity(
  id: 'id-$email',
  email: email,
  username: 'learner',
  displayName: 'Learner',
  createdAt: DateTime(2026),
);

class _Repo implements AuthRepository {
  /// The account a password sign-in opens.
  String passwordAccount = 'owner@example.com';
  Either<Failure, void> linkResult = const Right(null);
  final linked = <String>[];

  @override
  Future<bool> isAuthenticated() async => false;

  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async =>
      const Left(AuthFailure());

  @override
  Future<Either<Failure, UserEntity>> loginWithFacebook(String token) async =>
      const Left(AccountLinkRequiredFailure(['password']));

  @override
  Future<Either<Failure, UserEntity>> login({
    required String email,
    required String password,
  }) async => Right(_user(passwordAccount));

  @override
  Future<Either<Failure, EmailConfirmation>> confirmEmail(
    String token, {
    required bool signIn,
    String? password,
    String? newPassword,
  }) async => Right(EmailConfirmation.verified(_user(passwordAccount)));

  @override
  Future<Either<Failure, void>> linkFacebook(String token) async {
    linked.add(token);
    return linkResult;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Facebook extends Fake implements FacebookSignInService {
  _Facebook(this.onSignIn);

  final Future<String?> Function() onSignIn;
  var cancelled = 0;

  @override
  Future<String?> signIn() => onSignIn();

  @override
  Future<String?> linkWithGoogle(FacebookLinkRequired request) async =>
      throw const FacebookConfirmRequired();

  @override
  Future<void> cancelLink() async => cancelled++;
}

class _Google extends Fake implements GoogleSignInService {
  _Google([this.onSignIn]);
  final Future<String?> Function()? onSignIn;
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;

  @override
  Future<String?> signIn() async => onSignIn?.call();

  @override
  String? get lastError => null;
}

class _Api extends Fake implements ApiClient {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _Repo repo;
  final token = _fbToken('owner@example.com');

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    repo = _Repo();
    if (!sl.isRegistered<ApiClient>()) {
      sl.registerSingleton<ApiClient>(_Api());
    }
  });

  AuthProvider provider(
    _Facebook facebook, {
    void Function() Function(void Function())? watch,
    _Google? google,
  }) {
    final auth = AuthProvider(
      signInWithGoogleUseCase: SignInWithGoogleUseCase(repo),
      signInWithFacebookUseCase: SignInWithFacebookUseCase(repo),
      signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repo),
      signOutUseCase: SignOutUseCase(repo),
      getCurrentUserUseCase: GetCurrentUserUseCase(repo),
      registerUseCase: RegisterUseCase(repo),
      authRepository: repo,
      googleSignInService: google ?? _Google(),
      facebookSignInService: facebook,
      popupClosureWatcher: watch ?? ((_) => () {}),
    );
    addTearDown(auth.dispose);
    return auth;
  }

  Future<void> settle() =>
      Future<void>.delayed(const Duration(milliseconds: 20));

  test('a refused Facebook sign-in asks to merge and shows no error', () async {
    final auth = provider(_Facebook(() async => token));

    await auth.signInWithFacebook();

    expect(auth.facebookMergeStep, FacebookMergeStep.signInToMerge);
    expect(auth.facebookMergeEmail, 'owner@example.com');
    expect(auth.errorMessage, isNull);
    expect(repo.linked, isEmpty);
  });

  test('signing in to that account merges it, once', () async {
    final auth = provider(_Facebook(() async => token));
    await auth.signInWithFacebook();

    await auth.signInWithEmailPassword('owner@example.com', 'pw');
    await settle();

    expect(repo.linked, [token]);
    expect(auth.takeAccountNotice(), isNotNull);
    expect(auth.takeAccountNotice(), isNull);
    expect(auth.facebookMergeStep, FacebookMergeStep.none);
  });

  test('signing in to a different account merges nothing', () async {
    final auth = provider(_Facebook(() async => token));
    await auth.signInWithFacebook();
    repo.passwordAccount = 'someone-else@example.com';

    await auth.signInWithEmailPassword('someone-else@example.com', 'pw');
    await settle();

    expect(repo.linked, isEmpty);
    expect(auth.facebookMergeStep, FacebookMergeStep.none);
  });

  test('"not now" forgets the Facebook sign-in', () async {
    final auth = provider(_Facebook(() async => token));
    await auth.signInWithFacebook();

    auth.dismissFacebookLink();
    await auth.signInWithEmailPassword('owner@example.com', 'pw');
    await settle();

    expect(repo.linked, isEmpty);
  });

  test('closing the Facebook window shows no error', () async {
    final auth = provider(_Facebook(() async => null));

    await auth.signInWithFacebook();

    expect(auth.errorMessage, isNull);
    expect(auth.facebookMergeStep, FacebookMergeStep.none);
  });

  test('closing the Google window shows no error', () async {
    final auth = provider(_Facebook(() async => null));

    await auth.signInWithGoogle();

    expect(auth.errorMessage, isNull);
  });

  test(
    'closing popup releases loading before Firebase finishes cancellation',
    () async {
      final pending = Completer<String?>();
      late void Function() closed;
      final auth = provider(
        _Facebook(() => pending.future),
        watch: (callback) {
          closed = callback;
          return () {};
        },
      );
      final signingIn = auth.signInWithFacebook();
      expect(auth.isLoading, isTrue);
      closed();
      expect(auth.isLoading, isFalse);
      expect(auth.errorMessage, isNull);
      pending.complete(null);
      await signingIn;
    },
  );

  test(
    'old popup result cannot submit a token or stop the next login',
    () async {
      final first = Completer<String?>();
      final second = Completer<String?>();
      var calls = 0;
      late void Function() closed;
      final auth = provider(
        _Facebook(() => calls++ == 0 ? first.future : second.future),
        watch: (callback) {
          closed = callback;
          return () {};
        },
      );
      final oldLogin = auth.signInWithFacebook();
      closed();
      final newLogin = auth.signInWithFacebook();
      first.complete(token);
      await oldLogin;
      expect(auth.isLoading, isTrue);
      expect(auth.facebookMergeStep, FacebookMergeStep.none);
      second.complete(null);
      await newLogin;
      expect(auth.isLoading, isFalse);
    },
  );

  test('late popup error does not overwrite a password session', () async {
    final pending = Completer<String?>();
    late void Function() closed;
    final auth = provider(
      _Facebook(() => pending.future),
      watch: (callback) {
        closed = callback;
        return () {};
      },
    );
    await settle();
    final oldLogin = auth.signInWithFacebook();
    closed();
    await auth.signInWithEmailPassword('owner@example.com', 'pw');
    pending.completeError(Exception('network-request-failed'));
    await oldLogin;
    expect(auth.user?.email, 'owner@example.com');
    expect(auth.errorMessage, isNull);
    expect(auth.isLoading, isFalse);
  });

  test(
    'a successful result after closure still completes when no new login starts',
    () async {
      final pending = Completer<String?>();
      late void Function() closed;
      final auth = provider(
        _Facebook(() => pending.future),
        watch: (callback) {
          closed = callback;
          return () {};
        },
      );
      final login = auth.signInWithFacebook();
      closed();
      pending.complete(token);
      await login;
      expect(auth.facebookMergeStep, FacebookMergeStep.signInToMerge);
    },
  );

  test(
    'Google closure releases loading and its late token cannot replace password login',
    () async {
      final pending = Completer<String?>();
      late void Function() closed;
      final auth = provider(
        _Facebook(() async => null),
        google: _Google(() => pending.future),
        watch: (callback) {
          closed = callback;
          return () {};
        },
      );
      await settle();
      final oldLogin = auth.signInWithGoogle();
      expect(auth.isLoading, isTrue);
      closed();
      expect(auth.isLoading, isFalse);
      await auth.signInWithEmailPassword('owner@example.com', 'pw');
      pending.complete('late-google-token');
      await oldLogin;
      expect(auth.user?.email, 'owner@example.com');
      expect(auth.errorMessage, isNull);
      expect(auth.isLoading, isFalse);
    },
  );

  test('a taken email walks Google then a second Facebook tap, and giving up '
      'signs Firebase out', () async {
    final facebook = _Facebook(
      () async => throw const FacebookLinkRequired(null, null),
    );
    final auth = provider(facebook);

    await auth.signInWithFacebook();
    expect(auth.facebookMergeStep, FacebookMergeStep.proveWithGoogle);
    expect(auth.errorMessage, isNull);

    await auth.linkFacebookWithGoogle();
    expect(auth.facebookMergeStep, FacebookMergeStep.confirmFacebook);

    auth.dismissFacebookLink();
    expect(auth.facebookMergeStep, FacebookMergeStep.none);
    expect(facebook.cancelled, 1);
  });

  test('a sign-in by email verification link merges too', () async {
    final auth = provider(_Facebook(() async => token));
    await auth.signInWithFacebook();

    await auth.verifyEmailLink('mail-token');
    await settle();

    expect(repo.linked, [token]);
  });

  test('a visitor keeps the merge when a stale session expires', () async {
    final auth = provider(
      _Facebook(() async => throw const FacebookLinkRequired(null, null)),
    );
    await auth.signInWithFacebook();

    SessionExpiredService.instance.notifyExpired();
    await settle();

    expect(auth.facebookMergeStep, FacebookMergeStep.proveWithGoogle);
  });

  test('a blocked popup says how to fix it', () async {
    final auth = provider(
      _Facebook(() async => throw Exception('popup-blocked')),
    );

    await auth.signInWithFacebook();

    expect(auth.errorMessage, 'auth.errPopupBlocked');
  });

  test('the auth emulator is never used in a release or off this machine', () {
    expect(authEmulatorTarget('127.0.0.1:9099', release: false), (
      '127.0.0.1',
      9099,
    ));
    expect(authEmulatorTarget('127.0.0.1:9099', release: true), isNull);
    expect(authEmulatorTarget('auth.example.com:9099', release: false), isNull);
    expect(authEmulatorTarget('', release: false), isNull);
  });
}
