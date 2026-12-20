import 'dart:convert';
import 'dart:io';
import 'dart:ui' show CheckedState;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/facebook_sign_in_service.dart';
import 'package:lexilingo_app/core/services/google_sign_in_service.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/get_current_user_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/register_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_email_password_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_facebook_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_in_with_google_usecase.dart';
import 'package:lexilingo_app/features/auth/domain/usecases/sign_out_usecase.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/login_page.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/pre_auth_questions_page.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Strings extends AssetLoader {
  const _Strings();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Repository extends Fake implements AuthRepository {
  @override
  Future<bool> isAuthenticated() async => false;
}

class _Google extends Fake implements GoogleSignInService {
  @override
  Future<String?> consumePendingWebRedirectIdToken() async => null;
}

class _Facebook extends Fake implements FacebookSignInService {}

AuthProvider _auth() {
  final repository = _Repository();
  return AuthProvider(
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
}

Future<void> _show(
  WidgetTester tester, {
  Size size = const Size(390, 844),
  double scale = 1,
  Widget? page,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final auth = _auth();
  addTearDown(auth.dispose);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      startLocale: const Locale('en'),
      path: 'assets/i18n',
      saveLocale: false,
      assetLoader: const _Strings(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: auth,
          child: MaterialApp(
            locale: context.locale,
            localizationsDelegates: context.localizationDelegates,
            supportedLocales: context.supportedLocales,
            theme: ThemeData(useMaterial3: true, fontFamily: 'Roboto'),
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(scale)),
              child: child!,
            ),
            home: page ?? const LoginPage(),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  for (final size in const [Size(390, 844), Size(360, 800)]) {
    testWidgets('signup is visible without scrolling at $size', (tester) async {
      await _show(tester, size: size);
      final signup = find.text('Sign up for free');
      expect(signup, findsOneWidget);
      expect(tester.getBottomRight(signup).dy, lessThanOrEqualTo(size.height));
      expect(signup.hitTestable(), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets(
    'banner uses spare iPhone height and focuses on the people',
    (tester) async {
      await _show(tester);
      tester.view.padding = const FakeViewPadding(top: 47, bottom: 34);
      await tester.pumpAndSettle();

      final banner = find.byWidgetPredicate(
        (widget) =>
            widget is Image &&
            widget.image is ResizeImage &&
            (widget.image as ResizeImage).imageProvider is AssetImage,
      );
      expect(tester.widget<Image>(banner).alignment, const Alignment(0, -0.25));
      expect(tester.getSize(banner).height, greaterThan(100));
      final logo = find.byWidgetPredicate(
        (widget) => widget is Image && widget.image is AssetImage,
      );
      expect(tester.getTopLeft(logo.first).dy, lessThan(70));
      expect(
        tester.getBottomRight(find.text('Sign up for free')).dy,
        lessThanOrEqualTo(844 - 34),
      );
      expect(
        tester.getBottomRight(find.text('Sign up for free')).dy,
        greaterThan(844 - 34 - 40),
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'password toggle and remember control have useful semantic names',
    (tester) async {
      final semantics = tester.ensureSemantics();
      await _show(tester);
      expect(find.byTooltip('Show password'), findsOneWidget);
      final checkbox = tester.getSemantics(find.byType(Checkbox));
      expect(checkbox.label, contains('Remember password'));
      expect(checkbox.flagsCollection.isChecked, CheckedState.isFalse);
      await tester.tap(find.byType(Checkbox));
      await tester.pump();
      expect(
        tester.getSemantics(find.byType(Checkbox)).flagsCollection.isChecked,
        CheckedState.isTrue,
      );
      final password = find.byType(TextFormField).at(1);
      await tester.enterText(password, 'example-password');
      await tester.tap(find.byTooltip('Show password'));
      await tester.pump();
      expect(find.byTooltip('Hide password'), findsOneWidget);
      final editable = tester.widget<EditableText>(
        find.descendant(of: password, matching: find.byType(EditableText)),
      );
      expect(editable.obscureText, isFalse);
      expect(
        tester
            .getSemantics(
              find.descendant(
                of: password,
                matching: find.byType(EditableText),
              ),
            )
            .label,
        contains('Password'),
      );
      expect(tester.takeException(), isNull);
      semantics.dispose();
    },
  );

  testWidgets('large text and keyboard keep signup reachable by scrolling', (
    tester,
  ) async {
    await _show(tester, size: const Size(320, 568), scale: 2);
    tester.view.viewInsets = const FakeViewPadding(bottom: 240);
    await tester.pumpAndSettle();
    final signup = find.text('Sign up for free');
    await tester.ensureVisible(signup);
    await tester.pumpAndSettle();
    expect(signup.hitTestable(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('first onboarding back control is named and calls back', (
    tester,
  ) async {
    var backs = 0;
    await _show(
      tester,
      page: PreAuthQuestionsPage(onComplete: (_) {}, onBack: () => backs++),
    );
    expect(find.byTooltip('Back'), findsOneWidget);
    await tester.tap(find.byTooltip('Back'));
    await tester.pump();
    expect(backs, 1);
    expect(tester.takeException(), isNull);
  });
}
