import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/core/services/session_expired_service.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/register_page.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/pages/edit_profile_screen.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/correct_email_dialog.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/profile_header.dart';
import 'package:lexilingo_app/features/user/domain/repositories/user_repository.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

UserEntity _user({required bool isVerified}) => UserEntity(
  id: 'user-1',
  email: 'learner@example.com',
  username: 'learner',
  displayName: 'Learner',
  isVerified: isVerified,
  canCorrectEmail: !isVerified,
  createdAt: DateTime(2026),
);

class _AuthRepositoryStub implements AuthRepository {
  _AuthRepositoryStub(this.currentUser);

  UserEntity currentUser;
  Failure? currentUserFailure;
  bool hasTokens = true;
  int resendVerificationCalls = 0;
  int authenticatedResendCalls = 0;
  int correctionCalls = 0;
  String? correctedEmail;
  String? correctionPassword;
  Failure? resendFailure;
  Failure? correctionFailure;
  Completer<Either<Failure, UserEntity>>? correctionGate;

  @override
  Future<bool> isAuthenticated() async => hasTokens;

  @override
  Future<Either<Failure, UserEntity>> getCurrentUser() async {
    final failure = currentUserFailure;
    return failure == null ? Right(currentUser) : Left(failure);
  }

  @override
  Future<Either<Failure, void>> resendVerificationEmail(String email) async {
    resendVerificationCalls++;
    return const Right(null);
  }

  @override
  Future<Either<Failure, void>> resendCurrentUserVerificationEmail() async {
    authenticatedResendCalls++;
    return resendFailure == null ? const Right(null) : Left(resendFailure!);
  }

  @override
  Future<Either<Failure, UserEntity>> changeUnverifiedEmail({
    required String email,
    required String currentPassword,
  }) async {
    correctionCalls++;
    correctedEmail = email;
    correctionPassword = currentPassword;
    if (correctionGate != null) return correctionGate!.future;
    if (correctionFailure != null) return Left(correctionFailure!);
    currentUser = currentUser.copyWith(email: email, isVerified: false);
    return Right(currentUser);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _GamificationRepositoryStub implements GamificationRepository {
  @override
  Future<List<InventoryItemEntity>> getInventory() async => const [];

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ApiClientStub implements ApiClient {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _UserRepositoryStub implements UserRepository {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _GoogleSignInServiceStub implements GoogleSignInService {
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FacebookSignInServiceStub implements FacebookSignInService {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<AuthProvider> _createAuthProvider(_AuthRepositoryStub repository) async {
  final provider = AuthProvider(
    signInWithGoogleUseCase: SignInWithGoogleUseCase(repository),
    signInWithFacebookUseCase: SignInWithFacebookUseCase(repository),
    signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repository),
    signOutUseCase: SignOutUseCase(repository),
    getCurrentUserUseCase: GetCurrentUserUseCase(repository),
    registerUseCase: RegisterUseCase(repository),
    authRepository: repository,
    googleSignInService: _GoogleSignInServiceStub(),
    facebookSignInService: _FacebookSignInServiceStub(),
  );
  await provider.refreshCurrentUser();
  return provider;
}

ProfileProvider _createProfileProvider() {
  final repository = _UserRepositoryStub();
  return ProfileProvider(
    getUserStatsUseCase: GetUserStatsUseCase(repository),
    getWeeklyActivityUseCase: GetWeeklyActivityUseCase(repository),
  );
}

Future<void> _pumpEditProfile(
  WidgetTester tester,
  AuthProvider authProvider,
  GamificationProvider gamificationProvider,
) async {
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthProvider>.value(value: authProvider),
        ChangeNotifierProvider<GamificationProvider>.value(
          value: gamificationProvider,
        ),
      ],
      child: MaterialApp(
        scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
        home: const EditProfileScreen(),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(initializeDateFormatting);
  setUp(() {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
  });

  testWidgets(
    'email stays readable on the dark hero (token, not a fixed grey)',
    (tester) async {
      final levelProvider = LevelProvider(apiClient: _ApiClientStub());
      final profileProvider = _createProfileProvider();
      final user = _user(isVerified: true);

      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider<LevelProvider>.value(value: levelProvider),
            ChangeNotifierProvider<ProfileProvider>.value(
              value: profileProvider,
            ),
          ],
          child: MaterialApp(
            scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
            theme: ThemeData(brightness: Brightness.dark),
            home: SingleChildScrollView(
              child: ProfileHeader(user: user, onProfileEdited: () {}),
            ),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 700));

      final email = tester.widget<Text>(find.text(user.email));
      expect(email.style?.color, AppColorRoles.textSecondary(true));

      await tester.pumpWidget(const SizedBox.shrink());
      levelProvider.dispose();
    },
  );

  group('ProfileHeader email verification badge', () {
    testWidgets('shows verified icon only for a verified user', (tester) async {
      final levelProvider = LevelProvider(apiClient: _ApiClientStub());
      final profileProvider = _createProfileProvider();

      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider<LevelProvider>.value(value: levelProvider),
            ChangeNotifierProvider<ProfileProvider>.value(
              value: profileProvider,
            ),
          ],
          child: MaterialApp(
            scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
            home: SingleChildScrollView(
              child: ProfileHeader(
                user: _user(isVerified: true),
                onProfileEdited: () {},
              ),
            ),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 700));

      expect(find.byIcon(Icons.verified), findsOneWidget);

      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider<LevelProvider>.value(value: levelProvider),
            ChangeNotifierProvider<ProfileProvider>.value(
              value: profileProvider,
            ),
          ],
          child: MaterialApp(
            scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
            home: SingleChildScrollView(
              child: ProfileHeader(
                user: _user(isVerified: false),
                onProfileEdited: () {},
              ),
            ),
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 700));

      expect(find.byIcon(Icons.verified), findsNothing);

      await tester.pumpWidget(const SizedBox.shrink());
      levelProvider.dispose();
      profileProvider.dispose();
    });
  });

  group('EditProfileScreen email verification controls', () {
    testWidgets('unverified user can resend and refresh verification', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final authProvider = await _createAuthProvider(repository);
      final gamificationProvider = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, authProvider, gamificationProvider);

      expect(find.byIcon(Icons.mark_email_unread_outlined), findsOneWidget);
      expect(find.text('profile.emailNotVerified'), findsOneWidget);
      expect(find.text('auth.emailVerificationResend'), findsOneWidget);
      expect(find.text('profile.checkVerificationStatus'), findsOneWidget);
      expect(find.byIcon(Icons.verified_rounded), findsNothing);

      final resendButton = find.text('auth.emailVerificationResend');
      await tester.ensureVisible(resendButton);
      await tester.tap(resendButton);
      await tester.pumpAndSettle();

      expect(repository.authenticatedResendCalls, 1);
      expect(repository.resendVerificationCalls, 0);
      final resendButtonWidget = find.ancestor(
        of: find.byIcon(Icons.outgoing_mail),
        matching: find.byWidgetPredicate((widget) => widget is FilledButton),
      );
      final cooldownButton = tester.widget<FilledButton>(resendButtonWidget);
      expect(cooldownButton.onPressed, isNull);

      await tester.tap(resendButtonWidget, warnIfMissed: false);
      await tester.pump();
      expect(repository.authenticatedResendCalls, 1);

      await tester.pump(const Duration(seconds: 60));
      final enabledResendButton = tester.widget<FilledButton>(
        resendButtonWidget,
      );
      expect(enabledResendButton.onPressed, isNotNull);

      repository.currentUser = repository.currentUser.copyWith(
        isVerified: true,
      );
      final checkButton = find.text('profile.checkVerificationStatus');
      await tester.ensureVisible(checkButton);
      await tester.tap(checkButton);
      await tester.pumpAndSettle();

      expect(find.byIcon(Icons.verified_rounded), findsOneWidget);
      expect(find.text('profile.emailVerified'), findsWidgets);
      expect(find.text('auth.emailVerificationResend'), findsNothing);
      expect(find.text('profile.checkVerificationStatus'), findsNothing);
      expect(find.text('profile.correctEmail'), findsNothing);

      await tester.pumpWidget(const SizedBox.shrink());
      authProvider.dispose();
      gamificationProvider.dispose();
    });

    testWidgets('shows pending status when email is still unverified', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final authProvider = await _createAuthProvider(repository);
      final gamificationProvider = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, authProvider, gamificationProvider);

      final checkButton = find.text('profile.checkVerificationStatus');
      await tester.ensureVisible(checkButton);
      await tester.tap(checkButton);
      await tester.pumpAndSettle();

      expect(find.text('profile.emailVerificationPending'), findsOneWidget);
      expect(find.text('profile.emailNotVerified'), findsOneWidget);

      await tester.pumpWidget(const SizedBox.shrink());
      authProvider.dispose();
      gamificationProvider.dispose();
    });

    testWidgets('shows refresh error instead of a pending status', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final authProvider = await _createAuthProvider(repository);
      final gamificationProvider = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, authProvider, gamificationProvider);
      repository.currentUserFailure = const NetworkFailure();

      final checkButton = find.text('profile.checkVerificationStatus');
      await tester.ensureVisible(checkButton);
      await tester.tap(checkButton);
      await tester.pumpAndSettle();

      expect(find.text('errors.networkRetry'), findsOneWidget);
      expect(find.text('profile.emailVerificationPending'), findsNothing);

      await tester.pumpWidget(const SizedBox.shrink());
      authProvider.dispose();
      gamificationProvider.dispose();
    });

    testWidgets('verified user has status without resend controls', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(_user(isVerified: true));
      final authProvider = await _createAuthProvider(repository);
      final gamificationProvider = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, authProvider, gamificationProvider);

      expect(find.byIcon(Icons.verified_rounded), findsOneWidget);
      expect(find.text('profile.emailVerified'), findsOneWidget);
      expect(find.text('auth.emailVerificationResend'), findsNothing);
      expect(find.text('profile.checkVerificationStatus'), findsNothing);
      expect(find.text('profile.correctEmail'), findsNothing);

      await tester.pumpWidget(const SizedBox.shrink());
      authProvider.dispose();
      gamificationProvider.dispose();
    });

    testWidgets(
      'unverified account cannot correct email without server permission',
      (tester) async {
        final repository = _AuthRepositoryStub(
          _user(isVerified: false).copyWith(canCorrectEmail: false),
        );
        final auth = await _createAuthProvider(repository);
        final gamification = GamificationProvider(
          repository: _GamificationRepositoryStub(),
        );
        await _pumpEditProfile(tester, auth, gamification);
        expect(find.text('profile.correctEmail'), findsNothing);
        expect(find.text('auth.emailVerificationResend'), findsOneWidget);
        await tester.pumpWidget(const SizedBox.shrink());
        auth.dispose();
        gamification.dispose();
      },
    );

    testWidgets('corrects a mistyped address before sending to the new inbox', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(
        _user(isVerified: false).copyWith(email: 'learner@gmail.con'),
      );
      final auth = await _createAuthProvider(repository);
      final gamification = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, auth, gamification);
      final correction = find.text('profile.correctEmail');
      await tester.ensureVisible(correction);
      await tester.tap(correction);
      await tester.pumpAndSettle();
      final fields = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextFormField),
      );
      await tester.enterText(fields.at(0), 'learner@gmail.com');
      await tester.enterText(fields.at(1), 'Current-password-42!');
      await tester.tap(find.text('profile.saveEmailAndVerify'));
      await tester.pumpAndSettle();

      expect(repository.correctedEmail, 'learner@gmail.com');
      expect(repository.correctionPassword, 'Current-password-42!');
      expect(auth.currentUser?.email, 'learner@gmail.com');
      expect(auth.currentUser?.isVerified, isFalse);
      expect(find.text('learner@gmail.com'), findsOneWidget);
      expect(find.byType(AlertDialog), findsNothing);
      expect(repository.authenticatedResendCalls, 1);
      expect(repository.resendVerificationCalls, 0);
      await tester.pumpWidget(const SizedBox.shrink());
      auth.dispose();
      gamification.dispose();
    });

    testWidgets(
      'wrong current password keeps the original address and dialog',
      (tester) async {
        final repository = _AuthRepositoryStub(_user(isVerified: false))
          ..correctionFailure = const ValidationFailure(
            'Current password is incorrect',
          );
        final auth = await _createAuthProvider(repository);
        final gamification = GamificationProvider(
          repository: _GamificationRepositoryStub(),
        );
        await _pumpEditProfile(tester, auth, gamification);
        final correction = find.text('profile.correctEmail');
        await tester.ensureVisible(correction);
        await tester.tap(correction);
        await tester.pumpAndSettle();
        final fields = find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(TextFormField),
        );
        await tester.enterText(fields.at(0), 'corrected@gmail.com');
        await tester.enterText(fields.at(1), 'Wrong-password-42!');
        await tester.tap(find.text('profile.saveEmailAndVerify'));
        await tester.pumpAndSettle();

        expect(auth.currentUser?.email, 'learner@example.com');
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(
          find.text('profile.emailCorrectionWrongPassword'),
          findsOneWidget,
        );
        expect(repository.authenticatedResendCalls, 0);
        await tester.pumpWidget(const SizedBox.shrink());
        auth.dispose();
        gamification.dispose();
      },
    );

    testWidgets(
      'invalid or unchanged addresses and empty password do not submit',
      (tester) async {
        final repository = _AuthRepositoryStub(_user(isVerified: false));
        final auth = await _createAuthProvider(repository);
        final gamification = GamificationProvider(
          repository: _GamificationRepositoryStub(),
        );
        await _pumpEditProfile(tester, auth, gamification);
        final correction = find.text('profile.correctEmail');
        await tester.ensureVisible(correction);
        await tester.tap(correction);
        await tester.pumpAndSettle();
        await tester.tap(find.text('profile.saveEmailAndVerify'));
        await tester.pumpAndSettle();
        expect(find.text('profile.emailUnchanged'), findsOneWidget);
        expect(find.text('auth.pleaseEnterPassword'), findsOneWidget);
        final fields = find.descendant(
          of: find.byType(AlertDialog),
          matching: find.byType(TextFormField),
        );
        await tester.enterText(fields.at(0), 'not-an-email');
        await tester.enterText(fields.at(1), 'Current-password-42!');
        await tester.tap(find.text('profile.saveEmailAndVerify'));
        await tester.pumpAndSettle();
        expect(find.text('auth.emailFormatError'), findsOneWidget);
        expect(repository.correctionCalls, 0);
        await tester.pumpWidget(const SizedBox.shrink());
        auth.dispose();
        gamification.dispose();
      },
    );

    testWidgets(
      'delivery failure remains retryable without a success cooldown',
      (tester) async {
        final repository = _AuthRepositoryStub(_user(isVerified: false))
          ..resendFailure = const ServerFailure(
            'Unable to send verification email. Please try again later.',
          );
        final auth = await _createAuthProvider(repository);
        final gamification = GamificationProvider(
          repository: _GamificationRepositoryStub(),
        );
        await _pumpEditProfile(tester, auth, gamification);
        final resend = find.text('auth.emailVerificationResend');
        await tester.ensureVisible(resend);
        await tester.tap(resend);
        await tester.pumpAndSettle();

        expect(find.text('profile.verificationDeliveryFailed'), findsOneWidget);
        expect(find.text('auth.emailVerificationResendSuccess'), findsNothing);
        final button = find.ancestor(
          of: find.text('auth.emailVerificationResend'),
          matching: find.byWidgetPredicate((widget) => widget is FilledButton),
        );
        expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(repository.authenticatedResendCalls, 2);
        await tester.pumpWidget(const SizedBox.shrink());
        auth.dispose();
        gamification.dispose();
      },
    );

    testWidgets('delivery failure after correction preserves the new address', (
      tester,
    ) async {
      final repository = _AuthRepositoryStub(_user(isVerified: false))
        ..resendFailure = const ServerFailure(
          'Unable to send verification email. Please try again later.',
        );
      final auth = await _createAuthProvider(repository);
      final gamification = GamificationProvider(
        repository: _GamificationRepositoryStub(),
      );
      await _pumpEditProfile(tester, auth, gamification);
      final correction = find.text('profile.correctEmail');
      await tester.ensureVisible(correction);
      await tester.tap(correction);
      await tester.pumpAndSettle();
      final fields = find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byType(TextFormField),
      );
      await tester.enterText(fields.at(0), 'corrected@gmail.com');
      await tester.enterText(fields.at(1), 'Current-password-42!');
      await tester.tap(find.text('profile.saveEmailAndVerify'));
      await tester.pumpAndSettle();

      expect(auth.currentUser?.email, 'corrected@gmail.com');
      expect(auth.currentUser?.isVerified, isFalse);
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.text('profile.emailSavedVerificationFailed'), findsOneWidget);
      expect(find.text('corrected@gmail.com'), findsOneWidget);
      expect(repository.authenticatedResendCalls, 1);
      await tester.pumpWidget(const SizedBox.shrink());
      auth.dispose();
      gamification.dispose();
    });
  });

  test(
    'resending another address uses the public non-enumerating action',
    () async {
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final auth = await _createAuthProvider(repository);
      expect(await auth.resendVerificationEmail('other@gmail.com'), isTrue);
      expect(repository.resendVerificationCalls, 1);
      expect(repository.authenticatedResendCalls, 0);
      auth.dispose();
    },
  );

  for (final fail in [false, true]) {
    test(
      'late correction ${fail ? 'error' : 'success'} cannot restore a signed-out account',
      () async {
        final repository = _AuthRepositoryStub(_user(isVerified: false))
          ..correctionGate = Completer();
        final auth = await _createAuthProvider(repository);
        await pumpEventQueue();
        final correction = auth.changeUnverifiedEmail(
          email: 'corrected@gmail.com',
          currentPassword: 'Current-password-42!',
        );
        repository.hasTokens = false;
        SessionExpiredService.instance.notifyExpired();
        await pumpEventQueue();
        expect(auth.currentUser, isNull);
        if (fail) {
          repository.correctionGate!.completeError(
            StateError('old account correction failed'),
          );
        } else {
          repository.correctionGate!.complete(
            Right(
              repository.currentUser.copyWith(email: 'corrected@gmail.com'),
            ),
          );
        }
        expect(await correction, isFalse);
        expect(auth.currentUser, isNull);
        expect(auth.errorMessage, isNull);
        auth.dispose();
      },
    );
  }

  testWidgets(
    'registration explains missing @ and mistyped domain while preserving typed email',
    (tester) async {
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final auth = await _createAuthProvider(repository);
      await tester.pumpWidget(
        ChangeNotifierProvider.value(
          value: auth,
          child: const MaterialApp(home: RegisterPage()),
        ),
      );
      await tester.pumpAndSettle();
      final email = find.byType(TextFormField).at(1);
      await tester.enterText(email, 'learnergmail.com');
      await tester.pumpAndSettle();
      expect(find.text('auth.emailFormatError'), findsOneWidget);
      await tester.enterText(email, 'learner@gmail.con');
      await tester.pumpAndSettle();
      expect(find.text('auth.emailDomainTypo'), findsOneWidget);
      expect(
        tester.widget<TextFormField>(email).controller!.text,
        'learner@gmail.con',
      );
      await tester.enterText(email, 'learner@college.edu.vn');
      await tester.pumpAndSettle();
      expect(find.text('auth.emailDomainTypo'), findsNothing);
      expect(find.text('auth.emailFormatError'), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      auth.dispose();
    },
  );

  testWidgets(
    'correction dialog keeps actions reachable on a small keyboard viewport with large text',
    (tester) async {
      await EasyLocalization.ensureInitialized();
      tester.view.physicalSize = const Size(320, 568);
      tester.view.devicePixelRatio = 1;
      tester.view.viewInsets = const FakeViewPadding(bottom: 240);
      addTearDown(tester.view.reset);
      final repository = _AuthRepositoryStub(_user(isVerified: false));
      final auth = await _createAuthProvider(repository);
      await tester.pumpWidget(
        EasyLocalization(
          supportedLocales: const [Locale('vi')],
          startLocale: const Locale('vi'),
          path: 'assets/i18n',
          saveLocale: false,
          assetLoader: const _DiskStrings(),
          child: Builder(
            builder: (context) => ChangeNotifierProvider.value(
              value: auth,
              child: MaterialApp(
                locale: context.locale,
                localizationsDelegates: context.localizationDelegates,
                supportedLocales: context.supportedLocales,
                builder: (context, child) => MediaQuery(
                  data: MediaQuery.of(
                    context,
                  ).copyWith(textScaler: TextScaler.linear(1.5)),
                  child: child!,
                ),
                home: Scaffold(
                  body: Builder(
                    builder: (context) => TextButton(
                      onPressed: () => showDialog<bool>(
                        context: context,
                        builder: (_) => CorrectEmailDialog(
                          initialEmail: repository.currentUser.email,
                        ),
                      ),
                      child: const Text('Open correction'),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Open correction'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(tester.takeException(), isNull);
      final cancel = find.text('Hủy');
      final submit = find.text('Lưu và gửi xác minh');
      await tester.ensureVisible(submit);
      expect(submit.hitTestable(), findsOneWidget);
      await tester.ensureVisible(cancel);
      expect(cancel.hitTestable(), findsOneWidget);
      await tester.tap(cancel);
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      auth.dispose();
    },
  );
}

class _DiskStrings extends AssetLoader {
  const _DiskStrings();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}
