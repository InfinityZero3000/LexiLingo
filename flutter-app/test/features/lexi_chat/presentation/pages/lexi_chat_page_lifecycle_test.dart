import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/theme_preference_store.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_messages_page.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/pages/lexi_chat_page.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/features/user/domain/repositories/settings_repository.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _SettingsRepository extends Fake implements SettingsRepository {}

class _Notifications extends Fake implements NotificationService {}

class _Repository extends Fake implements LexiChatRepository {
  int sessionRequests = 0;
  List<LexiSession> history = [];

  @override
  Future<LexiSession> createSession({required String userId}) async =>
      LexiSession(
        sessionId: 'lifecycle-session',
        userId: userId,
        title: 'Lexi Chat',
        createdAt: DateTime(2026),
      );

  @override
  Future<List<LexiSession>> getSessions({required String userId}) async {
    sessionRequests++;
    return history;
  }

  @override
  Future<LexiMessagesPage> getMessagesPaged({
    required String sessionId,
    int limit = 50,
    String? cursor,
  }) async => const LexiMessagesPage(
    messages: [],
    hasMore: false,
    nextCursor: null,
    returned: 0,
  );

  @override
  Future<List<LexiMessage>> getMessages({required String sessionId}) async =>
      const [];

  @override
  Future<Map<String, String>> getMemory() async => const {};
}

class _PageHost extends StatefulWidget {
  const _PageHost({super.key});

  @override
  State<_PageHost> createState() => _PageHostState();
}

class _PageHostState extends State<_PageHost> {
  bool visible = false;

  void show(bool value) => setState(() => visible = value);

  @override
  Widget build(BuildContext context) =>
      visible ? const LexiChatPage(isActive: true) : const SizedBox.expand();
}

Future<(_Repository, LexiChatProvider)> _mount(
  WidgetTester tester,
  GlobalKey<_PageHostState> host,
) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repository = _Repository();
  final chat = LexiChatProvider(
    repository: repository,
    aiClient: AiApiClient(),
  );
  // Leave the provider at its actual default ('vi'), unlike older page tests.
  expect(chat.nativeLanguage, 'vi');
  final settings = SettingsProvider(
    repository: _SettingsRepository(),
    notificationService: _Notifications(),
    themePreferenceStore: ThemePreferenceStore(
      await SharedPreferences.getInstance(),
    ),
    apiClient: ApiClient(),
  );
  addTearDown(chat.dispose);
  addTearDown(settings.dispose);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en'), Locale('vi')],
      startLocale: const Locale('en'),
      fallbackLocale: const Locale('en'),
      saveLocale: false,
      useOnlyLangCode: true,
      path: 'assets/i18n',
      assetLoader: const _DiskAssetLoader(),
      child: Builder(
        builder: (context) => MultiProvider(
          providers: [
            ChangeNotifierProvider<LexiChatProvider>.value(value: chat),
            ChangeNotifierProvider<SettingsProvider>.value(value: settings),
          ],
          child: MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            routes: {'/chat': (_) => const LexiChatPage()},
            home: Consumer<LexiChatProvider>(
              // This ancestor subscribes before the chat page is inserted.
              builder: (context, value, child) => Stack(
                children: [
                  child!,
                  Offstage(
                    child: Text(
                      value.nativeLanguage,
                      key: const ValueKey('subscribed-language'),
                    ),
                  ),
                ],
              ),
              child: _PageHost(key: host),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 300));
  return (repository, chat);
}

Future<void> _unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 3));
}

Future<LexiChatProvider> _openChat(WidgetTester tester) async {
  FlutterSecureStorage.setMockInitialValues({});
  final host = GlobalKey<_PageHostState>();
  final (repository, chat) = await _mount(tester, host);
  repository.history = [
    for (final (i, title) in [
      'At the airport',
      'Ordering a coffee',
      'Daily conversation',
    ].indexed)
      LexiSession(
        sessionId: 'travel-$i',
        userId: 'demo_user_001',
        createdAt: DateTime(2026, 1, 5 - i),
        updatedAt: DateTime(2026, 1, 5 - i),
        title: title,
        messageCount: 2,
      ),
  ];
  tester.view.physicalSize = const Size(1366, 850);
  Navigator.of(host.currentContext!).pushNamed('/chat');
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
  return chat;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    dotenv.loadFromString(
      envString: 'ENVIRONMENT=development\nVOICE_DUPLEX_ENABLED=false',
    );
  });

  testWidgets(
    'desktop history opens and creates sessions without popping chat',
    (tester) async {
      final chat = await _openChat(tester);
      expect(find.byIcon(Icons.menu_rounded), findsNothing);
      expect(chat.session?.sessionId, 'travel-0');
      await tester.tap(find.text('Ordering a coffee'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(chat.session?.sessionId, 'travel-1');
      expect(find.byType(LexiChatPage), findsOneWidget);
      await tester.tap(find.byTooltip('New session'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(chat.session?.sessionId, 'lifecycle-session');
      expect(chat.messages.single.id, 'greeting');
      expect(find.text('lexiChat.quickReply1'.tr()), findsOneWidget);
      expect(find.byType(LexiChatPage), findsOneWidget);
      await _unmount(tester);
    },
  );

  testWidgets('resizing with an open drawer leaves only one history panel', (
    tester,
  ) async {
    await _openChat(tester);
    tester.view.physicalSize = const Size(390, 844);
    await tester.pump();
    await tester.tap(find.byIcon(Icons.menu_rounded));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Ordering a coffee'), findsOneWidget);
    tester.view.physicalSize = const Size(1366, 850);
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pump();
    expect(find.text('Ordering a coffee'), findsOneWidget);
    expect(find.byType(Drawer), findsNothing);
    await tester.binding.handlePopRoute();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pump();
    expect(find.byType(LexiChatPage), findsNothing);
    await _unmount(tester);
  });

  testWidgets(
    'resizing a focused composer preserves the draft and hides the rail on phones',
    (tester) async {
      final chat = await _openChat(tester);
      final composer = find.byType(TextField);
      await tester.enterText(composer, 'Can we practise speaking?');
      for (final size in [const Size(844, 390), const Size(320, 568)]) {
        tester.view.physicalSize = size;
        tester.view.viewInsets = const FakeViewPadding(bottom: 200);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 500));
        expect(find.text('At the airport'), findsNothing);
        expect(find.byIcon(Icons.menu_rounded), findsOneWidget);
        expect(tester.widget<TextField>(composer).focusNode!.hasFocus, isTrue);
        expect(
          tester.getBottomLeft(composer).dy,
          lessThanOrEqualTo(size.height - 200),
        );
        expect(tester.takeException(), isNull);
      }
      tester.view.resetViewInsets();
      tester.view.physicalSize = const Size(1200, 780);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 500));
      expect(find.text('Ordering a coffee'), findsOneWidget);
      expect(chat.session?.sessionId, 'travel-0');
      expect(
        tester.widget<TextField>(composer).controller!.text,
        'Can we practise speaking?',
      );
      await _unmount(tester);
    },
  );

  testWidgets(
    'first mount synchronizes language after build with subscribed ancestors',
    (tester) async {
      final host = GlobalKey<_PageHostState>();
      final (_, chat) = await _mount(tester, host);
      final languagePhases = <SchedulerPhase>[];
      var previous = chat.nativeLanguage;
      chat.addListener(() {
        if (chat.nativeLanguage != previous) {
          languagePhases.add(SchedulerBinding.instance.schedulerPhase);
          previous = chat.nativeLanguage;
        }
      });

      host.currentState!.show(true);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(tester.takeException(), isNull);
      expect(chat.nativeLanguage, 'en');
      expect(languagePhases, [SchedulerPhase.postFrameCallbacks]);
      expect(
        tester
            .widget<Text>(
              find.byKey(
                const ValueKey('subscribed-language'),
                skipOffstage: false,
              ),
            )
            .data,
        'en',
      );
      expect(find.byType(TextField), findsOneWidget);
      await _unmount(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'locale changes update the existing page without notifying during build',
    (tester) async {
      final host = GlobalKey<_PageHostState>();
      final (_, chat) = await _mount(tester, host);
      host.currentState!.show(true);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      final state = tester.state(find.byType(LexiChatPage));
      expect(chat.nativeLanguage, 'en');

      await tester
          .element(find.byType(LexiChatPage))
          .setLocale(const Locale('vi'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(tester.takeException(), isNull);
      expect(tester.state(find.byType(LexiChatPage)), same(state));
      expect(chat.nativeLanguage, 'vi');
      expect(
        tester
            .widget<Text>(
              find.byKey(
                const ValueKey('subscribed-language'),
                skipOffstage: false,
              ),
            )
            .data,
        'vi',
      );
      await _unmount(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'disposing before the first frame skips language sync and restoration',
    (tester) async {
      final host = GlobalKey<_PageHostState>();
      final (repository, chat) = await _mount(tester, host);

      // Build and dispose without drawing a frame, leaving post-frame callbacks
      // pending. This models a route removed before its initial frame completes.
      final owner = tester.binding.buildOwner!;
      host.currentState!.show(true);
      owner.buildScope(tester.binding.rootElement!);
      expect(find.byType(LexiChatPage), findsOneWidget);
      expect(chat.nativeLanguage, 'vi');
      host.currentState!.show(false);
      owner.buildScope(tester.binding.rootElement!);
      owner.finalizeTree();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(tester.takeException(), isNull);
      expect(find.byType(LexiChatPage), findsNothing);
      expect(chat.nativeLanguage, 'vi');
      expect(repository.sessionRequests, 0);
      expect(chat.session, isNull);
      await _unmount(tester);
      expect(tester.takeException(), isNull);
    },
  );
}
