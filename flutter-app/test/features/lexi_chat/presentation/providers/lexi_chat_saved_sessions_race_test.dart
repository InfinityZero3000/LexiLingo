import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_messages_page.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';

class _Repo extends Fake implements LexiChatRepository {
  @override
  Future<LexiSession> createSession({required String userId}) async {
    creates++;
    await createGate?.future;
    if (createFails) throw Exception('offline');
    return LexiSession(
      sessionId: 'new-$userId',
      userId: userId,
      createdAt: DateTime(2026, 1, 1),
      title: 'Lexi Chat',
    );
  }

  Completer<void>? createGate;
  Completer<void>? syncGate;
  List<LexiSession> remote = [];
  bool createFails = false;
  int creates = 0;

  final sent = <String>[];
  final pages = <String, Completer<LexiMessagesPage>>{};

  Completer<LexiMessagesPage> pageOf(String sessionId) =>
      pages.putIfAbsent(sessionId, Completer.new);

  @override
  Future<LexiMessagesPage> getMessagesPaged({
    required String sessionId,
    int limit = 50,
    String? cursor,
  }) => pageOf(sessionId).future;

  @override
  Future<List<LexiSession>> getSessions({required String userId}) async {
    await syncGate?.future;
    return remote;
  }

  @override
  Future<LexiMessage> sendMessage({
    required String userId,
    required String sessionId,
    required String message,
    String inputType = 'text',
    String? audioBase64,
    bool enableTts = true,
    String learnerLevel = 'B1',
    String nativeLanguage = 'vi',
    String? storyContext,
    String? idempotencyKey,
  }) async {
    sent.add('$userId|$message');
    throw Exception('Request /x failed with status 404');
  }
}

/// The device store answering as slowly as the test asks.
void main() {
  final messenger =
      TestWidgetsFlutterBinding.ensureInitialized().defaultBinaryMessenger;
  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  const key = 'lexi_saved_sessions';
  final saved = jsonEncode([
    {'session_id': 'a-1', 'user_id': 'user-a', 'title': 'Private title'},
  ]);

  late Map<String, String> store;
  Completer<void>? readGate;
  Completer<void>? writeGate;
  late LexiChatProvider provider;

  setUp(() {
    store = {};
    readGate = writeGate = null;
    messenger.setMockMethodCallHandler(channel, (call) async {
      final args = call.arguments as Map;
      if (args['key'] != key) return null;
      switch (call.method) {
        case 'read':
          final value = store[key];
          await readGate?.future;
          return value;
        case 'write':
          await writeGate?.future;
          store[key] = args['value'] as String;
        case 'delete':
          store.remove(key);
      }
      return null;
    });
  });

  tearDown(() {
    provider.dispose();
    messenger.setMockMethodCallHandler(channel, null);
  });

  LexiChatProvider build([_Repo? repo]) => provider = LexiChatProvider(
    repository: repo ?? _Repo(),
    aiClient: AiApiClient(),
  );

  LexiSessionSummary summary(String id) => LexiSessionSummary(
    sessionId: id,
    userId: 'user-a',
    title: id,
    createdAt: DateTime(2026),
    updatedAt: DateTime(2026),
  );
  LexiMessagesPage page(String text, {bool hasMore = false}) =>
      LexiMessagesPage(
        messages: [
          LexiMessage(
            id: text,
            role: 'user',
            content: text,
            timestamp: DateTime(2026),
          ),
        ],
        hasMore: hasMore,
        nextCursor: hasMore ? 'next' : null,
        returned: 1,
      );

  test('a list read before sign-out does not come back after it', () async {
    store[key] = saved;
    readGate = Completer();
    build();
    await pumpEventQueue();

    provider.reset();
    readGate!.complete();
    await pumpEventQueue();

    expect(provider.sessions, isEmpty);
    expect(provider.isLoadingSessions, isFalse);
  });

  test('a save still running at sign-out does not outlive it', () async {
    build();
    await pumpEventQueue();
    writeGate = Completer();
    unawaited(provider.startSession('user-a'));
    await pumpEventQueue();

    provider.reset();
    await pumpEventQueue();
    writeGate!.complete();
    await pumpEventQueue();

    expect(store, isEmpty);
  });

  test(
    'a turn never waits for storage, so it cannot resume as another learner',
    () async {
      final repo = _Repo();
      build(repo);
      await pumpEventQueue();
      await provider.startSession('user-a');
      writeGate = Completer();

      unawaited(provider.sendMessage('private words', userId: 'user-a'));
      // The reply state stays up for at least 1.2 s before the retry goes out.
      await Future<void>.delayed(const Duration(milliseconds: 1500));
      expect(repo.sent, ['user-a|private words', 'user-a|private words']);
      provider.reset();
      await provider.startSession('user-b');
      writeGate!.complete();
      await pumpEventQueue();

      expect(repo.sent, hasLength(2));
      expect(
        provider.messages.map((m) => m.content),
        isNot(contains('private words')),
      );
    },
  );

  test('a write that never answers leaves the chat usable', () async {
    build();
    await pumpEventQueue();
    writeGate = Completer();
    await provider.startSession('user-a');

    provider.reset();
    await provider.restoreLatestSession('user-b');

    expect(provider.isLoading, isFalse);
    expect(provider.session?.userId, 'user-b');
  });

  test('a failed write does not stop the next one', () async {
    build();
    await pumpEventQueue();
    writeGate = Completer()..future.ignore();
    await provider.startSession('user-a');
    writeGate!.completeError(PlatformException(code: 'full'));
    await pumpEventQueue();
    writeGate = null;
    await provider.startSession('user-b');
    await pumpEventQueue();

    expect(store[key], contains('user-b'));
  });

  test('restoring does not replace a chat opened meanwhile', () async {
    store[key] = saved;
    readGate = Completer();
    final repo = _Repo();
    build(repo);
    final restoring = provider.restoreLatestSession('user-a');
    await provider.startSession('user-a');

    readGate!.complete();
    await restoring;

    expect(provider.session?.sessionId, 'new-user-a');
    expect(provider.messages, isNotEmpty);
    expect(provider.isLoading, isFalse);
    expect(repo.pages, isEmpty);
  });

  test('the answer for a session left behind is dropped', () async {
    final repo = _Repo();
    build(repo);
    await pumpEventQueue();
    final first = provider.selectSession(summary('one'));
    final second = provider.selectSession(summary('two'));
    await pumpEventQueue();
    repo.pageOf('two').complete(page('from two'));
    await second;
    repo.pageOf('one').complete(page('from one'));
    await first;

    expect(provider.session?.sessionId, 'two');
    expect(provider.messages.map((m) => m.content), ['from two']);
    expect(provider.isLoading, isFalse);
  });

  test('a list left by another learner is dropped even then', () async {
    store[key] = saved;
    readGate = Completer();
    build();
    final restoring = provider.restoreLatestSession('user-b');
    await provider.startSession('user-b');

    readGate!.complete();
    await restoring;
    await pumpEventQueue();

    expect(provider.sessions.map((s) => s.userId), ['user-b']);
    expect(store[key], isNot(contains('user-a')));
  });

  test(
    'a new chat that answers late does not replace the chosen one',
    () async {
      final repo = _Repo()..createGate = Completer();
      build(repo);
      await pumpEventQueue();
      final late = provider.startSession('user-a');
      final chosen = provider.selectSession(summary('one'));
      repo.pageOf('one').complete(page('from one'));
      await chosen;
      repo.createGate!.complete();
      await late;

      expect(provider.session?.sessionId, 'one');
      expect(provider.messages.map((m) => m.content), ['from one']);
    },
  );

  test('an older page that answers late stays out of the next chat', () async {
    final repo = _Repo();
    build(repo);
    await pumpEventQueue();
    repo.pageOf('one').complete(page('from one', hasMore: true));
    await provider.selectSession(summary('one'));
    repo.pages.remove('one');
    final older = provider.loadOlderMessages();
    repo.pageOf('two').complete(page('from two'));
    await provider.selectSession(summary('two'));
    repo.pageOf('one').complete(page('older one'));
    await older;

    expect(provider.messages.map((m) => m.content), ['from two']);
    expect(provider.isLoadingMoreMessages, isFalse);
  });

  test(
    'opening the page never cancels the chat the learner asked for',
    () async {
      final repo = _Repo()
        ..syncGate = Completer()
        ..createGate = Completer();
      build(repo);
      final restoring = provider.restoreLatestSession('user-a');
      await pumpEventQueue();
      final asked = provider.startSession('user-a');
      repo.syncGate!.complete();
      await restoring;
      repo.createGate!.complete();
      await asked;

      expect(provider.session?.sessionId, 'new-user-a');
      expect(repo.creates, 1);
      expect(provider.isLoading, isFalse);
    },
  );

  test(
    'a lost session with an older page loading leaves nothing busy',
    () async {
      final repo = _Repo();
      build(repo);
      await pumpEventQueue();
      repo.pageOf('one').complete(page('from one', hasMore: true));
      await provider.selectSession(summary('one'));
      repo.pages.remove('one');
      final older = provider.loadOlderMessages();
      repo.createFails = true;
      await provider.sendMessage('hello', userId: 'user-a');
      repo.pageOf('one').complete(page('older one'));
      await older;

      expect(provider.isLoadingMoreMessages, isFalse);
    },
  );

  test('a newer chat on another device does not undo "new chat"', () async {
    store[key] = saved;
    final repo = _Repo()
      ..syncGate = Completer()
      ..createGate = Completer()
      ..remote = [
        LexiSession(
          sessionId: 'other-device',
          userId: 'user-a',
          createdAt: DateTime(2030),
          updatedAt: DateTime(2030),
        ),
      ];
    build(repo);
    await pumpEventQueue();
    final shown = provider.sessions.first.sessionId;
    repo.pageOf(shown).complete(page('saved words'));
    repo.pageOf('other-device').complete(page('elsewhere'));
    final restoring = provider.restoreLatestSession('user-a');
    await pumpEventQueue();
    expect(provider.session?.sessionId, shown);

    final asked = provider.startSession('user-a');
    repo.syncGate!.complete();
    await restoring;
    repo.createGate!.complete();
    await asked;

    expect(provider.session?.sessionId, 'new-user-a');
  });
}
