import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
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

// Short messages first, long ones last: the shape that makes a lazy list
// underestimate how far down the end is.
LexiMessage _message(String id, int i) => LexiMessage(
  id: id,
  role: i.isEven ? 'user' : 'assistant',
  content: i < 30 ? 'Message $id' : 'Message $id ${'long reply ' * 60}',
  timestamp: DateTime(2026),
);

class _Repository extends Fake implements LexiChatRepository {
  _Repository(this.count);

  final int count;
  final cursors = <String?>[];

  @override
  Future<List<LexiSession>> getSessions({required String userId}) async => [
    LexiSession(
      sessionId: 'long-chat',
      userId: userId,
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
      title: 'Long chat',
      messageCount: count,
    ),
  ];

  @override
  Future<LexiMessagesPage> getMessagesPaged({
    required String sessionId,
    int limit = 50,
    String? cursor,
  }) async {
    cursors.add(cursor);
    final older = cursor != null;
    final messages = [
      for (var i = 0; i < (older ? 20 : count); i++)
        _message(older ? 'old-$i' : 'new-$i', i),
    ];
    return LexiMessagesPage(
      messages: messages,
      hasMore: !older && count >= 50,
      nextCursor: older ? null : 'older',
      returned: messages.length,
    );
  }

  @override
  Future<Map<String, String>> getMemory() async => const {};
}

Future<void> _pumpFrames(WidgetTester tester, int count) async {
  for (var i = 0; i < count; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<_Repository> _open(
  WidgetTester tester,
  int count, {
  bool settle = true,
  bool reduceMotion = false,
}) async {
  if (reduceMotion) {
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
  }
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repository = _Repository(count);
  final chat = LexiChatProvider(
    repository: repository,
    aiClient: AiApiClient(),
  );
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
      supportedLocales: const [Locale('en')],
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
            home: const LexiChatPage(isActive: true),
          ),
        ),
      ),
    ),
  );
  if (settle) await _pumpFrames(tester, 25);
  return repository;
}

Future<void> _unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 3));
}

Finder _bubble(String id) =>
    find.textContaining('Message $id', findRichText: true);

final _list = find.byWidgetPredicate(
  (w) => w is ListView && w.scrollDirection == Axis.vertical,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    FlutterSecureStorage.setMockInitialValues({});
    dotenv.loadFromString(
      envString: 'ENVIRONMENT=development\nVOICE_DUPLEX_ENABLED=false',
    );
  });

  testWidgets('a long chat opens on its newest message', (tester) async {
    final repository = await _open(tester, 50);
    final list = tester.getRect(_list);
    final newest = tester.getRect(_bubble('new-49').first);
    expect(newest.bottom, inInclusiveRange(list.top, list.bottom));
    expect(list.bottom - newest.bottom, lessThan(120));
    expect(repository.cursors, isNot(contains('older')));
    await _unmount(tester);
  });

  testWidgets('opening runs from the oldest loaded message to the newest', (
    tester,
  ) async {
    final repository = await _open(tester, 50, settle: false);
    final offsets = <double>[];
    var startedAtOldest = false;
    for (var i = 0; i < 150; i++) {
      await tester.pump(const Duration(milliseconds: 16));
      if (_list.evaluate().isEmpty) continue;
      final shown =
          tester
              .widget<Opacity>(
                find.ancestor(of: _list, matching: find.byType(Opacity)).first,
              )
              .opacity ==
          1;
      if (!shown) continue;
      if (offsets.isEmpty) {
        // Not hitTestable: a list ignores pointers while it animates.
        final oldest = _bubble('new-0');
        startedAtOldest =
            oldest.evaluate().isNotEmpty &&
            tester.getRect(oldest.first).top >= tester.getRect(_list).top;
      }
      offsets.add(tester.widget<ListView>(_list).controller!.position.pixels);
    }
    expect(startedAtOldest, isTrue);
    expect(offsets.first, greaterThan(1000));
    for (var i = 1; i < offsets.length; i++) {
      expect(offsets[i], lessThanOrEqualTo(offsets[i - 1] + 0.01));
    }
    expect(offsets.last, 0);
    expect(repository.cursors, isNot(contains('older')));
    await _unmount(tester);
  });

  testWidgets('touching the chat stops the opening scroll', (tester) async {
    await _open(tester, 50, settle: false);
    for (var i = 0; i < 100; i++) {
      await tester.pump(const Duration(milliseconds: 16));
      if (_list.evaluate().isEmpty) continue;
      final position = tester.widget<ListView>(_list).controller!.position;
      if (position.pixels > 0 &&
          position.pixels < position.maxScrollExtent * 0.7) {
        break;
      }
    }
    final gesture = await tester.startGesture(tester.getCenter(_list));
    await gesture.moveBy(const Offset(0, 40));
    await tester.pump();
    await gesture.up();
    await _pumpFrames(tester, 20);
    expect(
      tester.widget<ListView>(_list).controller!.position.pixels,
      greaterThan(0),
    );
    await _unmount(tester);
  });

  testWidgets('reduced motion opens on the newest message directly', (
    tester,
  ) async {
    await _open(tester, 50, settle: false, reduceMotion: true);
    for (var i = 0; i < 60; i++) {
      await tester.pump(const Duration(milliseconds: 16));
      if (_list.evaluate().isEmpty) continue;
      expect(tester.widget<ListView>(_list).controller!.position.pixels, 0);
    }
    expect(_bubble('new-49').hitTestable(), findsWidgets);
    await _unmount(tester);
  });

  testWidgets('loading older messages keeps the reader in place', (
    tester,
  ) async {
    final repository = await _open(tester, 50);
    for (var i = 0; i < 80 && !repository.cursors.contains('older'); i++) {
      await tester.drag(_list, const Offset(0, 500));
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(repository.cursors, contains('older'));
    await tester.pump(const Duration(seconds: 1));
    await tester.pump(const Duration(seconds: 1));
    expect(_bubble('new-0').hitTestable(), findsWidgets);
    expect(_bubble('new-49'), findsNothing);
    await _unmount(tester);
  });

  testWidgets('a short chat stays at the top of the page', (tester) async {
    await _open(tester, 3);
    expect(tester.getRect(_bubble('new-0').first).top, lessThan(300));
    await _unmount(tester);
  });
}
