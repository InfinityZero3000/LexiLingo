import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/features/auth/domain/entities/email_confirmation.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/forgot_password_page.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/reset_password_page.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/verify_email_page.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:provider/provider.dart';

class _Repository implements AuthRepository {
  Failure? resetRequestFailure;
  int resetCalls = 0;
  int verifyCalls = 0;
  bool asksPassword = false;
  Failure? failWith;
  bool hasPassword = true;
  String? submittedToken;
  String? submittedPassword;

  @override
  Future<bool> isAuthenticated() async => false;

  @override
  Future<Either<Failure, void>> requestPasswordReset(String email) async =>
      resetRequestFailure == null
      ? const Right(null)
      : Left(resetRequestFailure!);

  @override
  Future<Either<Failure, void>> resetPassword({
    required String token,
    required String newPassword,
  }) async {
    resetCalls++;
    submittedToken = token;
    submittedPassword = newPassword;
    final failure = failWith;
    if (failure != null) return Left(failure);
    return const Right(null);
  }

  @override
  Future<Either<Failure, EmailConfirmation>> confirmEmail(
    String token, {
    required bool signIn,
    String? password,
    String? newPassword,
  }) async {
    verifyCalls++;
    submittedToken = token;
    submittedPassword = newPassword;
    final failure = failWith;
    if (failure != null) return Left(failure);
    final proven = password == 'right-password' || newPassword != null;
    return Right(
      asksPassword && !proven
          ? EmailConfirmation.needsPassword(hasPassword: hasPassword)
          : const EmailConfirmation.verified(),
    );
  }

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

AuthProvider _provider(_Repository repository) => AuthProvider(
  signInWithGoogleUseCase: SignInWithGoogleUseCase(repository),
  signInWithFacebookUseCase: SignInWithFacebookUseCase(repository),
  signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repository),
  signOutUseCase: SignOutUseCase(repository),
  getCurrentUserUseCase: GetCurrentUserUseCase(repository),
  registerUseCase: RegisterUseCase(repository),
  authRepository: repository,
  googleSignInService: _Google(),
  facebookSignInService: _Facebook(),
);

Future<void> _show(WidgetTester tester, AuthProvider auth, Widget page) async {
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: auth,
      child: MaterialApp(home: page),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => EasyLocalization.logger.enableLevels = []);

  testWidgets(
    'unknown email replaces the prior sent confirmation with an error',
    (tester) async {
      final repository = _Repository();
      final auth = _provider(repository);
      addTearDown(auth.dispose);
      await _show(tester, auth, const ForgotPasswordPage());
      await tester.enterText(find.byType(TextFormField), 'known@example.com');
      await tester.tap(find.byType(FilledButton));
      await tester.pumpAndSettle();
      expect(find.text('auth.resetEmailSent'), findsOneWidget);

      await tester.enterText(find.byType(TextFormField), 'unknown@example.com');
      await tester.pump();
      expect(find.text('auth.resetEmailSent'), findsNothing);
      repository.resetRequestFailure = const ServerFailure(
        'Account does not exist',
      );
      await tester.tap(find.byType(FilledButton));
      await tester.pumpAndSettle();
      expect(find.text('auth.resetEmailSent'), findsNothing);
      expect(auth.errorMessage, 'auth.errUserNotFound');
      expect(find.text('auth.errUserNotFound'), findsOneWidget);
    },
  );

  testWidgets(
    'an emailed reset hides its token and completes without resubmission',
    (tester) async {
      final repository = _Repository();
      final auth = _provider(repository);
      addTearDown(auth.dispose);
      await _show(
        tester,
        auth,
        const ResetPasswordPage(initialToken: 'email-token'),
      );
      expect(find.byType(TextFormField), findsNWidgets(2));
      expect(find.text('email-token'), findsNothing);
      await tester.enterText(
        find.byType(TextFormField).at(0),
        'New-password-42!',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'New-password-42!',
      );
      await tester.ensureVisible(find.byType(FilledButton));
      await tester.tap(find.byType(FilledButton));
      await tester.pumpAndSettle();
      expect(repository.resetCalls, 1);
      expect(repository.submittedToken, 'email-token');
      expect(repository.submittedPassword, 'New-password-42!');
      expect(find.byType(TextFormField), findsNothing);
      expect(find.text('auth.updatePassword'), findsNothing);
      expect(find.text('auth.passwordResetDoneTitle'), findsOneWidget);
      // Only a browser has a page to close; the app offers the way to sign in.
      expect(
        find.text(
          kIsWeb ? 'auth.emailActionComplete' : 'auth.verifyEmailDoneMessage',
        ),
        findsOneWidget,
      );
      expect(
        find.text('auth.backToLogin'),
        kIsWeb ? findsNothing : findsOneWidget,
      );
    },
  );

  testWidgets('a browser refresh without a token cannot show the reset form', (
    tester,
  ) async {
    final repository = _Repository();
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const ResetPasswordPage());
    expect(find.text('auth.resetLinkInvalid'), findsOneWidget);
    expect(find.byType(TextFormField), findsNothing);
    expect(find.byType(FilledButton), findsNothing);
    expect(repository.resetCalls, 0);
  }, skip: !kIsWeb);

  testWidgets(
    'browser verification finishes without signing in or opening login',
    (tester) async {
      final repository = _Repository();
      final auth = _provider(repository);
      addTearDown(auth.dispose);
      await _show(
        tester,
        auth,
        const VerifyEmailPage(token: 'verification-token'),
      );
      expect(repository.verifyCalls, 1);
      expect(repository.submittedToken, 'verification-token');
      expect(auth.isAuthenticated, isFalse);
      expect(find.text('auth.emailActionComplete'), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);
    },
    skip: !kIsWeb,
  );

  testWidgets('a link opened elsewhere asks for the registration password', (
    tester,
  ) async {
    final repository = _Repository()..asksPassword = true;
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const VerifyEmailPage(token: 'mail-token'));
    expect(find.text('auth.verifyEmailPasswordMessage'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'wrong-password');
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.text('auth.verifyEmailWrongPassword'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'right-password');
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.text('auth.verifyEmailDoneTitle'), findsOneWidget);
    expect(repository.verifyCalls, 3);
  });

  testWidgets('someone who did not sign up can set their own password', (
    tester,
  ) async {
    final repository = _Repository()..asksPassword = true;
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const VerifyEmailPage(token: 'mail-token'));
    await tester.tap(find.text('auth.verifyEmailNotMyPassword'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField), 'short');
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.text('auth.passwordMinLength'), findsOneWidget);
    expect(repository.verifyCalls, 1);

    await tester.enterText(find.byType(TextField), 'my-own-password');
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(repository.submittedPassword, 'my-own-password');
    expect(find.text('auth.verifyEmailDoneTitle'), findsOneWidget);
  });

  testWidgets('an account without a password goes straight to a new one', (
    tester,
  ) async {
    final repository = _Repository()
      ..asksPassword = true
      ..hasPassword = false;
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const VerifyEmailPage(token: 'mail-token'));
    expect(find.text('auth.verifyEmailNewPasswordMessage'), findsOneWidget);
    expect(find.text('auth.verifyEmailUseOldPassword'), findsNothing);
  });

  testWidgets('a lost connection keeps the password form', (tester) async {
    final repository = _Repository()..asksPassword = true;
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const VerifyEmailPage(token: 'mail-token'));
    repository.failWith = const NetworkFailure();
    await tester.enterText(find.byType(TextField), 'right-password');
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.text('auth.verifyEmailTryAgain'), findsOneWidget);

    repository.failWith = null;
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(find.text('auth.verifyEmailDoneTitle'), findsOneWidget);
  });

  testWidgets('only a refused link is called dead', (tester) async {
    final repository = _Repository()..failWith = const NetworkFailure();
    final auth = _provider(repository);
    addTearDown(auth.dispose);
    await _show(tester, auth, const VerifyEmailPage(token: 'mail-token'));
    expect(find.text('auth.verifyEmailTryAgainTitle'), findsOneWidget);

    repository.failWith = const ServerFailure(
      'Invalid or expired verification token',
    );
    await tester.tap(find.text('common.retry'));
    await tester.pumpAndSettle();
    expect(find.text('auth.verifyEmailFailedTitle'), findsOneWidget);
  });
}
