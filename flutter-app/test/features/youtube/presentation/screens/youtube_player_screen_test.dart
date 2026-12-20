import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/youtube/data/repositories/youtube_repository.dart';
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';
import 'package:lexilingo_app/features/youtube/presentation/screens/youtube_player_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
// Platform backend of youtube_player_iframe, used only to replace the native view.
// ignore: depend_on_referenced_packages
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart';
import 'package:youtube_player_iframe/youtube_player_iframe.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _WebView extends WebViewPlatform {
  @override
  PlatformNavigationDelegate createPlatformNavigationDelegate(
    PlatformNavigationDelegateCreationParams params,
  ) => _Delegate(params);
  @override
  PlatformWebViewController createPlatformWebViewController(
    PlatformWebViewControllerCreationParams params,
  ) => _Controller(params);
  @override
  PlatformWebViewWidget createPlatformWebViewWidget(
    PlatformWebViewWidgetCreationParams params,
  ) => _Frame(params);
}

class _Frame extends PlatformWebViewWidget {
  _Frame(super.params) : super.implementation();
  @override
  Widget build(BuildContext context) => const ColoredBox(color: Colors.black);
}

class _Delegate extends PlatformNavigationDelegate {
  _Delegate(super.params) : super.implementation();
  @override
  Future<void> setOnNavigationRequest(
    NavigationRequestCallback callback,
  ) async {}
  @override
  Future<void> setOnWebResourceError(WebResourceErrorCallback callback) async {}
}

class _Controller extends PlatformWebViewController {
  _Controller(super.params) : super.implementation();
  @override
  Future<void> setPlatformNavigationDelegate(
    PlatformNavigationDelegate delegate,
  ) async {}
  @override
  Future<void> setBackgroundColor(Color color) async {}
  @override
  Future<void> setJavaScriptMode(JavaScriptMode mode) async {}
  @override
  Future<void> setUserAgent(String? userAgent) async {}
  @override
  Future<void> enableZoom(bool enabled) async {}
  @override
  Future<void> addJavaScriptChannel(JavaScriptChannelParams params) async {
    params.onMessageReceived(
      JavaScriptMessage(
        message: jsonEncode({
          'playerId': params.name,
          'Ready': true,
          'StateChange': 2,
        }),
      ),
    );
  }

  @override
  Future<void> removeJavaScriptChannel(String name) async {}
  @override
  Future<void> loadHtmlString(String html, {String? baseUrl}) async {}
  @override
  Future<void> runJavaScript(String script) async {}
  @override
  Future<Object> runJavaScriptReturningResult(String script) async => 1;
}

class _Repo extends YouTubeRepository {
  @override
  Future<CaptionsResult> getCaptions(
    String videoId, {
    String lang = 'en',
  }) async => const CaptionsResult([
    CaptionSegment(
      startMs: 0,
      endMs: 10000,
      text:
          'When you are travelling abroad, how can you ask for directions politely and make sure you have understood the answer?',
    ),
    CaptionSegment(
      startMs: 10000,
      endMs: 15000,
      text: 'Excuse me, could you tell me how to get to the station?',
    ),
    CaptionSegment(
      startMs: 15000,
      endMs: 20000,
      text: 'Of course. Follow this street and take the second left.',
    ),
  ], CaptionsStatus.ready);
}

const _video = YouTubeVideo(
  videoId: 'study-1',
  title:
      'How to ask for directions in English and understand the answer in a busy city',
  channelTitle:
      'Everyday English conversation lessons for intermediate students',
  channelId: 'one',
  description: '',
  publishedAt: '',
  thumbnailUrl: '',
  cefrLevel: 'B1',
);

Future<YouTubeProvider> _open(
  WidgetTester tester, {
  Size size = const Size(1366, 850),
  double scale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final provider = YouTubeProvider(repository: _Repo());
  addTearDown(provider.dispose);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      path: 'assets/i18n',
      startLocale: const Locale('en'),
      useOnlyLangCode: true,
      assetLoader: const _DiskAssetLoader(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: provider,
          child: MaterialApp(
            theme: ThemeData(splashFactory: InkRipple.splashFactory),
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(scale)),
              child: child!,
            ),
            home: const YouTubePlayerScreen(video: _video),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pumpAndSettle();
  return provider;
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    WebViewPlatform.instance = _WebView();
  });
  testWidgets(
    'player identity and vocabulary tab survive mobile and desktop transitions',
    (tester) async {
      final provider = await _open(tester);
      final player = find.byType(YoutubePlayer);
      final tabs = find.byType(TabBar, skipOffstage: false);
      final original = tester.element(player);
      expect(
        tester.getTopLeft(tabs).dx,
        greaterThan(tester.getTopRight(player).dx),
      );
      await tester.ensureVisible(find.text('Save video'));
      await tester.tap(find.text('Save video'));
      await tester.pumpAndSettle();
      expect(provider.isVideoSaved(_video.videoId), isTrue);
      await tester.tap(find.text('Looked-up words', skipOffstage: false));
      await tester.pumpAndSettle();
      for (final size in [
        const Size(390, 844),
        const Size(844, 390),
        const Size(1200, 780),
      ]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(tester.element(player), same(original));
        expect(tester.widget<TabBar>(tabs).controller!.index, 1);
        if (size.width < 900) {
          expect(
            tester.getTopLeft(tabs).dy,
            greaterThan(tester.getBottomLeft(player).dy),
          );
        }
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox());
    },
  );
  testWidgets(
    'long subtitles leave the study tabs reachable at double text size',
    (tester) async {
      final provider = await _open(
        tester,
        size: const Size(320, 568),
        scale: 2,
      );
      expect(provider.captionsStatus, CaptionsStatus.ready);
      expect(
        find.textContaining('travelling', skipOffstage: false),
        findsWidgets,
      );
      await tester.drag(find.byType(CustomScrollView), const Offset(0, -1350));
      await tester.pumpAndSettle();
      expect(find.text('Looked-up words').hitTestable(), findsOneWidget);
      await tester.tap(find.text('Looked-up words'));
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<TabBar>(find.byType(TabBar, skipOffstage: false))
            .controller!
            .index,
        1,
      );
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    },
  );
}
