import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';

class _Repo extends Fake implements LexiChatRepository {
  @override
  Future<LexiSession> createSession({required String userId}) async =>
      LexiSession(
        sessionId: 'new-$userId',
        userId: userId,
        createdAt: DateTime(2026, 1, 1),
        title: 'Lexi Chat',
      );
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

  LexiChatProvider build() =>
      provider = LexiChatProvider(repository: _Repo(), aiClient: AiApiClient());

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
}
