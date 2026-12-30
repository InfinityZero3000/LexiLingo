import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/injection_container.dart' as di;
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/entitlement_service.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/core/utils/constants.dart';
import 'package:lexilingo_app/features/auth/data/datasources/auth_backend_datasource.dart';
import 'package:lexilingo_app/features/auth/data/models/auth_models.dart';
import 'package:lexilingo_app/features/auth/data/models/user_model.dart';
import 'package:lexilingo_app/features/auth/data/repositories/auth_repository_impl.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/onboarding_page.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/auth_wrapper.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Backend implements AuthBackendDataSource {
  UserModel? profile;
  int saves = 0;

  @override
  Future<LoginResponse> login({
    required String email,
    required String password,
  }) async => LoginResponse(
    tokens: AuthTokens(accessToken: 'a', refreshToken: 'r'),
    userId: 'u1',
    username: 'u1',
    email: 'u1@example.com',
  );

  @override
  Future<UserModel> getCurrentUser() async =>
      profile ?? (throw ServerException('GET /users/me failed (502)'));

  @override
  Future<UserModel> updateProfile({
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
    saves++;
    return _profile(level: level ?? 'A1');
  }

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

class _Settings extends ChangeNotifier implements SettingsProvider {
  @override
  Future<void> loadSettings(String userId, [BuildContext? context]) async {}
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Lexi extends ChangeNotifier implements LexiChatProvider {
  final levels = <String>[];
  @override
  void setLearnerLevel(String level) => levels.add(level);
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _Entitlements implements EntitlementService {
  @override
  dynamic noSuchMethod(Invocation invocation) => Future<bool?>.value(true);
}

UserModel _profile({String level = 'B2', bool onboarded = true}) => UserModel(
  id: 'u1',
  email: 'u1@example.com',
  username: 'u1',
  displayName: 'Learner',
  cefrLevel: level,
  isOnboardingCompleted: onboarded,
  createdAt: DateTime(2026),
);

void main() {
  late _Backend backend;
  late AuthProvider auth;
  late _Lexi lexi;

  Future<void> signIn(WidgetTester tester) async {
    final repo = AuthRepositoryImpl(backendDataSource: backend);
    auth = AuthProvider(
      signInWithGoogleUseCase: SignInWithGoogleUseCase(repo),
      signInWithFacebookUseCase: SignInWithFacebookUseCase(repo),
      signInWithEmailPasswordUseCase: SignInWithEmailPasswordUseCase(repo),
      signOutUseCase: SignOutUseCase(repo),
      getCurrentUserUseCase: GetCurrentUserUseCase(repo),
      registerUseCase: RegisterUseCase(repo),
      authRepository: repo,
      googleSignInService: _Google(),
      facebookSignInService: _Facebook(),
    );
    await auth.signInWithEmailPassword('u1@example.com', 'pw');
    lexi = _Lexi();
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<AuthProvider>.value(value: auth),
          ChangeNotifierProvider<SettingsProvider>(create: (_) => _Settings()),
          ChangeNotifierProvider<LexiChatProvider>.value(value: lexi),
        ],
        child: const MaterialApp(home: AuthWrapper(mainScreen: Text('MAIN'))),
      ),
    );
    await settle(tester);
  }

  /// The retry timer lives as long as the provider.
  Future<void> close(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    auth.dispose();
    await tester.pump(const Duration(seconds: 10));
  }

  setUp(() {
    backend = _Backend();
    SharedPreferences.setMockInitialValues({});
    di.sl.registerSingleton<ApiClient>(ApiClient(enableLogging: false));
    di.sl.registerSingleton<EntitlementService>(_Entitlements());
  });
  tearDown(() => di.sl.reset());

  testWidgets('a profile that did not load opens the app, not onboarding', (
    tester,
  ) async {
    await signIn(tester);

    expect(auth.isAuthenticated, isTrue);
    expect(find.text('MAIN'), findsOneWidget);
    expect(find.byType(OnboardingPage), findsNothing);
    expect(lexi.levels, isEmpty);
    expect(backend.saves, 0);
    await close(tester);
  });

  testWidgets(
    'nothing is saved over the account on a device that finished onboarding',
    (tester) async {
      SharedPreferences.setMockInitialValues({
        '${AppConstants.firstTimeUserKey}_completed_u1': true,
      });
      await signIn(tester);
      await tester.pump(const Duration(minutes: 5));
      expect(backend.saves, 0);
      expect(find.text('MAIN'), findsOneWidget);

      backend.profile = _profile();
      await tester.pump(const Duration(minutes: 1));
      await settle(tester);
      expect(auth.user!.cefrLevel, 'B2');
      expect(lexi.levels, ['B2']);
      expect(backend.saves, 0);
      expect(find.text('MAIN'), findsOneWidget);
      expect(find.byType(OnboardingPage), findsNothing);
      await close(tester);
    },
  );

  testWidgets('a new learner gets onboarding once the profile arrives', (
    tester,
  ) async {
    await signIn(tester);
    expect(find.byType(OnboardingPage), findsNothing);

    backend.profile = _profile(level: 'A1', onboarded: false);
    await tester.pump(const Duration(seconds: 2));
    await settle(tester);
    expect(find.byType(OnboardingPage), findsOneWidget);
    await close(tester);
  });

  testWidgets('onboarding answers wait for the real profile', (tester) async {
    await signIn(tester);

    expect(await auth.submitOnboarding({'level': 'A1'}), isFalse);
    expect(backend.saves, 0);
    await close(tester);
  });
}

Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}
