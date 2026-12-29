import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:lexilingo_app/features/auth/data/datasources/token_storage.dart';
import 'package:lexilingo_app/features/auth/data/models/auth_models.dart';
import 'package:lexilingo_app/features/auth/presentation/pages/welcome_page.dart';
import 'package:lexilingo_app/main.dart' as app;

/// The one test with the real plugins: everything under test/ mocks them, so a
/// plugin upgrade that breaks the start-up passes there.
///
/// Needs no account and no server. Run it with
/// `flutter test integration_test/boot_smoke_test.dart -d <device> --dart-define=API_BASE_URL=http://127.0.0.1:9`
void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a fresh install opens on the welcome page', (tester) async {
    final onError = FlutterError.onError;
    app.main();
    for (var i = 0; i < 240 && !tester.any(find.byType(WelcomePage)); i++) {
      await tester.pump(const Duration(milliseconds: 250));
    }
    FlutterError.onError = onError;
    expect(find.byType(WelcomePage), findsOneWidget);

    final storage = TokenStorage();
    await storage.saveTokens(
      AuthTokens(accessToken: 'access', refreshToken: 'refresh'),
    );
    expect((await storage.getTokens())?.refreshToken, 'refresh');
    await storage.clearTokens();
    expect(await storage.getTokens(), isNull);

    if (defaultTargetPlatform == TargetPlatform.iOS) {
      final settings = await FirebaseMessaging.instance
          .getNotificationSettings();
      expect(
        settings.authorizationStatus,
        AuthorizationStatus.notDetermined,
        reason: 'the app must not ask for notifications at launch',
      );
    }
  });
}
