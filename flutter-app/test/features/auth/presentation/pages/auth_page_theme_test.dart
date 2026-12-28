import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/register_page.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/welcome_page.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/auth/presentation/widgets/auth_ui.dart';
import 'package:mockito/mockito.dart';
import 'package:provider/provider.dart';

class _Auth extends Mock with ChangeNotifier implements AuthProvider {
  @override
  bool get isLoading => false;

  @override
  String? get errorMessage => null;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => EasyLocalization.logger.enableLevels = []);

  Future<void> pump(
    WidgetTester tester,
    Brightness brightness,
    Widget page,
  ) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(1400, 2400);
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ChangeNotifierProvider<AuthProvider>.value(
        value: _Auth(),
        child: MaterialApp(
          theme: ThemeData(brightness: brightness),
          home: page,
        ),
      ),
    );
    await tester.pump(const Duration(seconds: 1));
  }

  Color? background(WidgetTester tester) =>
      tester.widget<Scaffold>(find.byType(Scaffold)).backgroundColor;

  for (final brightness in Brightness.values) {
    testWidgets('register shares the auth page background in $brightness', (
      tester,
    ) async {
      await pump(tester, brightness, const AuthPage(child: SizedBox()));
      final shared = background(tester);
      await pump(tester, brightness, const RegisterPage());

      expect(background(tester), shared);
    });

    testWidgets('the welcome wordmark is readable in $brightness', (
      tester,
    ) async {
      await pump(
        tester,
        brightness,
        WelcomePage(onGetStarted: () {}, onSkip: () {}),
      );
      final logo = tester.widget<Image>(
        find.byWidgetPredicate(
          (widget) =>
              widget is Image &&
              widget.image is AssetImage &&
              (widget.image as AssetImage).assetName.endsWith(
                'lexilingo-text.png',
              ),
        ),
      );

      expect(
        logo.color,
        brightness == Brightness.dark ? AppColors.onGradient : isNull,
      );
    });
  }
}
