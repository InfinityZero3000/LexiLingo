import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/register_page.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/user/presentation/pages/legal_page.dart';
import 'package:mockito/mockito.dart';
import 'package:provider/provider.dart';

class _Auth extends Mock with ChangeNotifier implements AuthProvider {
  String? _error;
  bool _taken = false;
  bool failRegister = false;
  int clears = 0;
  int registers = 0;

  @override
  bool get isLoading => false;

  @override
  String? get errorMessage => _error;

  @override
  bool get emailTaken => _taken;

  @override
  bool get isAuthenticated => false;

  @override
  void clearError() {
    clears++;
    _error = null;
    _taken = false;
    notifyListeners();
  }

  @override
  Future<void> register({
    required String email,
    required String username,
    required String password,
    String? displayName,
  }) async {
    registers++;
    if (failRegister) {
      _error = 'This email already has an account.';
      _taken = true;
    }
    notifyListeners();
  }
}

const _sizes = [Size(320, 640), Size(390, 844)];

Future<_Auth> _pump(
  WidgetTester tester, {
  Size size = const Size(390, 844),
  double textScale = 1,
  bool dark = false,
}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = size;
  addTearDown(tester.view.reset);
  final auth = _Auth();
  await tester.pumpWidget(
    ChangeNotifierProvider<AuthProvider>.value(
      value: auth,
      child: MaterialApp(
        scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!,
        ),
        home: Builder(
          builder: (context) => Scaffold(
            body: Center(
              child: TextButton(
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute<void>(builder: (_) => const RegisterPage()),
                ),
                child: const Text('host'),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('host'));
  await tester.pumpAndSettle();
  return auth;
}

Finder get _loginLine => find.byWidgetPredicate(
  (w) =>
      w is RichText &&
      w.text.toPlainText().contains('auth.alreadyHaveAccount') &&
      w.text.toPlainText().contains('auth.login'),
);

Finder get _consent => find.byWidgetPredicate(
  (w) => w is RichText && w.text.toPlainText().contains('auth.termsPrefix'),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() {
    EasyLocalization.logger.enableLevels = [];
    AppNotifier.resetForTest();
  });

  for (final size in _sizes) {
    for (final dark in [false, true]) {
      testWidgets(
        'lays out without overflow at ${size.width.toInt()}px, 2x text, '
        '${dark ? 'dark' : 'light'}',
        (tester) async {
          await _pump(tester, size: size, textScale: 2, dark: dark);
          expect(tester.takeException(), isNull);
          expect(find.byType(RegisterPage), findsOneWidget);
        },
      );
    }
  }

  testWidgets('"Already have an account? Login" is one centred line with a '
      '44px hit area', (tester) async {
    await _pump(tester);
    await tester.scrollUntilVisible(
      _loginLine,
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(_loginLine, findsOneWidget);
    final text = tester.widget<RichText>(_loginLine);
    expect(text.textAlign, TextAlign.center);
    expect(text.text.toPlainText(), contains('auth.alreadyHaveAccount '));

    final row = find.ancestor(
      of: _loginLine,
      matching: find.byType(GestureDetector),
    );
    expect(tester.getSize(row.first).height, greaterThanOrEqualTo(44));
    expect(
      tester.getCenter(_loginLine).dx,
      closeTo(tester.getCenter(row.first).dx, 1),
    );

    await tester.tapAt(tester.getTopLeft(row.first) + const Offset(2, 22));
    await tester.pumpAndSettle();
    expect(find.byType(RegisterPage), findsNothing);
  });

  testWidgets('Terms and Privacy are links that open the legal pages', (
    tester,
  ) async {
    await _pump(tester);
    await tester.scrollUntilVisible(
      _consent,
      200,
      scrollable: find.byType(Scrollable).first,
    );

    final recognizers = <GestureRecognizer>[];
    tester.widget<RichText>(_consent).text.visitChildren((span) {
      if (span is TextSpan && span.recognizer != null) {
        recognizers.add(span.recognizer!);
      }
      return true;
    });
    expect(recognizers, hasLength(2));
    expect(recognizers, everyElement(isA<TapGestureRecognizer>()));
    final plain = tester.widget<RichText>(_consent).text.toPlainText();
    expect(plain, endsWith('auth.termsSuffix'));

    await tester.tapOnText(find.textRange.ofSubstring('auth.termsOfService'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<LegalPage>(find.byType(LegalPage)).type,
      LegalPageType.termsOfService,
    );
    Navigator.of(tester.element(find.byType(LegalPage))).pop();
    await tester.pumpAndSettle();

    await tester.tapOnText(find.textRange.ofSubstring('auth.privacyPolicy'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<LegalPage>(find.byType(LegalPage)).type,
      LegalPageType.privacyPolicy,
    );
  });

  testWidgets('a duplicate email shows a toast with a Log in action, not an '
      'inline box', (tester) async {
    final auth = await _pump(tester)
      ..failRegister = true;
    final fields = find.byType(TextFormField);
    await tester.enterText(fields.at(0), 'Linh Tran');
    await tester.enterText(fields.at(1), 'linh@example.com');
    await tester.enterText(fields.at(2), 'Passw0rd!x');
    await tester.enterText(fields.at(3), 'Passw0rd!x');
    final submit = find.widgetWithText(FilledButton, 'auth.createAccount');
    await tester.scrollUntilVisible(
      find.byType(Checkbox),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(find.byType(Checkbox));
    await tester.pump();
    await tester.ensureVisible(submit);
    await tester.tap(submit);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(auth.registers, 1);
    expect(auth.clears, 1);
    expect(find.byType(SnackBar), findsOneWidget);
    expect(find.text('This email already has an account.'), findsOneWidget);
    expect(find.widgetWithText(SnackBarAction, 'auth.login'), findsOneWidget);
    expect(
      find.byWidgetPredicate(
        (w) =>
            w is DecoratedBox &&
            w.decoration is BoxDecoration &&
            (w.decoration as BoxDecoration).color == const Color(0xFFFFF3F3),
      ),
      findsNothing,
    );

    await tester.tap(find.widgetWithText(SnackBarAction, 'auth.login'));
    await tester.pumpAndSettle();
    expect(find.byType(RegisterPage), findsNothing);
  });
}
