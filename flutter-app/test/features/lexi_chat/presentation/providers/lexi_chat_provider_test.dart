import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/lexi_chat/data/datasources/lexi_chat_data_source.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_stream_event.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_messages_page.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/lexi_chat/presentation/providers/lexi_chat_provider.dart';
import 'package:lexilingo_app/features/voice/domain/entities/pronunciation_score.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _SilentClient extends http.BaseClient {
  int sends = 0;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    sends++;
    return Completer<http.StreamedResponse>().future;
  }
}

class _FakeLexiChatRepository implements LexiChatRepository {
  int createSessionCalls = 0;
  int sendCalls = 0;
  int streamCalls = 0;
  String? lastIdempotencyKey;
  String? lastNativeLanguage;
  String? lastStreamNativeLanguage;
  String? lastStreamIdempotencyKey;
  Object? pagedError;
  Object? sendError;
  Object? createError;
  final List<String> pagedSessionIds = [];
  Completer<List<LexiSession>>? sessionsGate;
  Stream<LexiStreamEvent> Function()? streamFactory;
  LexiSuggestedPractice? nextSuggestedPractice;

  @override
  Future<LexiSession> createSession({required String userId}) async {
    createSessionCalls += 1;
    if (createError != null) throw createError!;
    return LexiSession(
      sessionId: 's-1',
      userId: userId,
      createdAt: DateTime.parse('2026-05-30T00:00:00Z'),
      title: 'Lexi Chat',
    );
  }

  @override
  Future<void> deleteSession({required String sessionId}) async {}

  @override
  Future<Map<String, String>> getMemory() async => const {};

  @override
  Future<void> forgetMemory() async {}

  @override
  Future<void> forgetMemoryFact(String key) async {}

  @override
  Future<List<LexiMessage>> getMessages({required String sessionId}) async {
    return const [];
  }

  @override
  Future<LexiMessagesPage> getMessagesPaged({
    required String sessionId,
    int limit = 50,
    String? cursor,
  }) async {
    pagedSessionIds.add(sessionId);
    if (pagedError != null) throw pagedError!;
    return const LexiMessagesPage(
      messages: [],
      hasMore: false,
      nextCursor: null,
      returned: 0,
    );
  }

  @override
  Future<List<LexiSession>> getSessions({required String userId}) async {
    final gate = sessionsGate;
    if (gate != null) return gate.future;
    return const [];
  }

  @override
  Future<void> renameSession({
    required String sessionId,
    required String title,
  }) async {}

  List<LexiCorrection> nextCorrections = const [];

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
    sendCalls += 1;
    if (sendError != null) throw sendError!;
    lastIdempotencyKey = idempotencyKey;
    lastNativeLanguage = nativeLanguage;
    return LexiMessage(
      id: 'assistant-$sendCalls',
      role: 'assistant',
      content: 'ok',
      timestamp: DateTime.parse('2026-05-30T00:00:01Z'),
      suggestedPractice: nextSuggestedPractice,
      corrections: nextCorrections,
    );
  }

  @override
  Stream<LexiStreamEvent> sendMessageStream({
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
  }) {
    streamCalls += 1;
    lastStreamNativeLanguage = nativeLanguage;
    lastStreamIdempotencyKey = idempotencyKey;
    return streamFactory?.call() ??
        Stream<LexiStreamEvent>.fromIterable([
          const LexiStreamChunk('ok'),
          const LexiStreamDone(
            messageId: 'stream-assistant-1',
            sessionId: 's-1',
            corrections: [],
            linkedConcepts: [],
            metadata: {},
          ),
        ]);
  }
}

class _CapturingAiApiClient extends AiApiClient {
  String? path;
  Object? body;
  Future<Map<String, dynamic>> Function()? onPost;

  @override
  Future<Map<String, dynamic>> post(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) {
    this.path = path;
    this.body = body;
    return onPost!();
  }

  @override
  Future<Map<String, dynamic>> postMultipart(
    String path, {
    Map<String, String>? headers,
    Map<String, String>? fields,
    required String fileField,
    required Uint8List fileBytes,
    required String filename,
    Duration? timeout,
  }) async {
    this.path = path;
    return const {'text': 'xin chào'};
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test(
    'failed session creation leaves all send paths retryable without phantom turns',
    () async {
      FlutterSecureStorage.setMockInitialValues({});
      SharedPreferences.setMockInitialValues({});
      final repo = _FakeLexiChatRepository()
        ..createError = Exception('offline');
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: _CapturingAiApiClient(),
      );
      addTearDown(provider.dispose);
      await provider.sendMessageStreaming('Hello');
      await provider.sendMessage('Hello');
      await provider.sendVoiceMessage('AA==');
      expect(repo.createSessionCalls, 3);
      expect(repo.streamCalls, 0);
      expect(repo.sendCalls, 0);
      expect(provider.session, isNull);
      expect(provider.messages, isEmpty);
      expect(provider.isSending, isFalse);
      expect(provider.isLoading, isFalse);
      repo.createError = null;
      await provider.sendMessage('Retry');
      expect(repo.sendCalls, 1);
      expect(provider.session, isNotNull);
    },
  );

  group('LexiChatProvider restoreLatestSession', () {
    final lastViewed = DateTime.parse('2026-11-18T08:00:00Z');

    void seedSavedSession() {
      FlutterSecureStorage.setMockInitialValues({
        'lexi_saved_sessions': jsonEncode([
          {
            'session_id': 'cached',
            'user_id': 'u1',
            'title': 'Lexi Chat',
            'created_at': lastViewed.toIso8601String(),
            'updated_at': lastViewed.toIso8601String(),
            'message_count': 3,
          },
        ]),
      });
    }

    LexiSession remote(String id, DateTime updatedAt) => LexiSession(
      sessionId: id,
      userId: 'u1',
      createdAt: updatedAt,
      updatedAt: updatedAt,
      title: 'Lexi Chat',
      messageCount: 2,
    );

    test(
      'loads the saved session without waiting for the session list',
      () async {
        seedSavedSession();
        final repo = _FakeLexiChatRepository()
          ..sessionsGate = Completer<List<LexiSession>>();
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: _CapturingAiApiClient(),
        );
        addTearDown(provider.dispose);

        final restoring = provider.restoreLatestSession('u1');
        await pumpEventQueue();

        expect(repo.pagedSessionIds, ['cached']);
        expect(repo.sessionsGate!.isCompleted, isFalse);

        repo.sessionsGate!.complete([
          remote('cached', lastViewed.subtract(const Duration(hours: 1))),
        ]);
        await restoring;
        expect(provider.session?.sessionId, 'cached');
        expect(repo.createSessionCalls, 0);
      },
    );

    test('moves to a conversation another device continued since', () async {
      seedSavedSession();
      final repo = _FakeLexiChatRepository()
        ..sessionsGate = Completer<List<LexiSession>>();
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: _CapturingAiApiClient(),
      );
      addTearDown(provider.dispose);

      final restoring = provider.restoreLatestSession('u1');
      await pumpEventQueue();
      repo.sessionsGate!.complete([
        remote('elsewhere', lastViewed.add(const Duration(hours: 2))),
        remote('cached', lastViewed),
      ]);
      await restoring;

      expect(repo.pagedSessionIds, ['cached', 'elsewhere']);
      expect(provider.session?.sessionId, 'elsewhere');
    });

    test(
      'without saved sessions it waits for the list, then opens the newest',
      () async {
        FlutterSecureStorage.setMockInitialValues({});
        final repo = _FakeLexiChatRepository()
          ..sessionsGate = (Completer<List<LexiSession>>()
            ..complete([remote('r1', lastViewed)]));
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: _CapturingAiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.restoreLatestSession('u1');

        expect(repo.pagedSessionIds, ['r1']);
        expect(provider.session?.sessionId, 'r1');
        expect(repo.createSessionCalls, 0);
      },
    );
  });

  group('LexiChatProvider', () {
    test(
      'legacy audio transcription requests language auto-detection',
      () async {
        final aiClient = _CapturingAiApiClient();
        final provider = LexiChatProvider(
          repository: _FakeLexiChatRepository(),
          aiClient: aiClient,
        );
        addTearDown(provider.dispose);

        final transcript = await provider.transcribeAudio(
          Uint8List.fromList([1, 2, 3]),
        );

        expect(aiClient.path, '/stt/transcribe?language=auto');
        expect(transcript, 'xin chào');
      },
    );

    group('visualizeMessage', () {
      const card =
          '```grammar\nformula: [She] + [likes]\nright: She likes tea.\n```';
      final message = LexiMessage(
        id: 'm-1',
        role: 'assistant',
        content: 'She **likes** tea.',
        timestamp: DateTime(2026),
      );
      late _CapturingAiApiClient client;
      late LexiChatProvider provider;

      setUp(() {
        client = _CapturingAiApiClient();
        provider = LexiChatProvider(
          repository: _FakeLexiChatRepository(),
          aiClient: client,
        );
        addTearDown(provider.dispose);
      });

      test('attaches the card without adding a chat message', () async {
        client.onPost = () async => {'card': card};

        final done = provider.visualizeMessage(message);
        expect(provider.isVisualizing('m-1'), isTrue);
        expect(await done, isTrue);

        expect(client.path, '/lexi/visualize');
        expect(provider.visualCardFor('m-1'), card);
        expect(provider.isVisualizing('m-1'), isFalse);
        expect(provider.messages, isEmpty);
      });

      test('a missing card or a failed request can be retried', () async {
        client.onPost = () async => {'card': null};
        expect(await provider.visualizeMessage(message), isFalse);
        client.onPost = () async => throw Exception('offline');
        expect(await provider.visualizeMessage(message), isFalse);
        client.onPost = () async => {'card': card};
        expect(await provider.visualizeMessage(message), isTrue);
      });

      test('a card landing after reset is dropped', () async {
        final reply = Completer<Map<String, dynamic>>();
        client.onPost = () => reply.future;
        final done = provider.visualizeMessage(message);
        provider.reset();
        reply.complete({'card': card});
        await done;
        expect(provider.visualCardFor('m-1'), isNull);
      });
    });

    test('builds web-safe request ids without crypto random', () async {
      final repo = _FakeLexiChatRepository();
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessage('hello', userId: 'user@example.com');

      expect(repo.createSessionCalls, 1);
      expect(repo.sendCalls, 1);
      expect(
        repo.lastIdempotencyKey,
        matches(RegExp(r'^lexi-user_example\.com-s-1-\d+-1$')),
      );
      expect(repo.lastIdempotencyKey, isNot(contains('@')));
      expect(provider.isSending, isFalse);
      expect(provider.messages.where((m) => m.role == 'user').length, 1);
      expect(provider.messages.last.content, 'ok');
    });

    test(
      'the /chat fallback reuses the stream idempotency key so the server can '
      'replay an answer the stream already stored',
      () async {
        final repo = _FakeLexiChatRepository()
          ..streamFactory = () => const Stream<LexiStreamEvent>.empty();
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessageStreaming('hello', userId: 'user-1');

        expect(repo.lastStreamIdempotencyKey, isNotEmpty);
        expect(repo.lastIdempotencyKey, repo.lastStreamIdempotencyKey);
      },
    );

    test(
      'a stream with no response unlocks the composer and is never resent',
      () async {
        final client = _SilentClient();
        final source = LexiChatDataSource(
          apiClient: ApiClient(
            client: client,
            baseUrl: 'https://ai.example.test',
            networkInfo: _Online(),
            streamResponseTimeout: const Duration(milliseconds: 50),
          ),
        );
        final repo = _FakeLexiChatRepository()
          ..streamFactory = () => source.sendMessageStream(
            userId: 'user-1',
            sessionId: 's-1',
            message: 'hello',
          );
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessageStreaming('hello', userId: 'user-1');

        expect(client.sends, 1);
        expect(repo.sendCalls, 0);
        expect(provider.isSending, isFalse);
        expect(provider.error, 'errors.genericRetry');
      },
    );

    test(
      'a 422 from the stream shows "too long" and is neither retried nor queued',
      () async {
        final repo = _FakeLexiChatRepository()
          ..streamFactory = () => Stream<LexiStreamEvent>.error(
            const ServerException(
              'POST stream /lexi/stream failed with status 422: string_too_long',
            ),
          );
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessageStreaming('hello', userId: 'user-1');

        expect(repo.streamCalls, 1);
        expect(repo.sendCalls, 0);
        expect(provider.error, 'errors.messageTooLong');
        expect(provider.isSending, isFalse);
        expect(provider.messages.where((m) => m.role == 'user'), isEmpty);
      },
    );

    test(
      'a 422 from the non-streaming send is not queued for replay',
      () async {
        final repo = _FakeLexiChatRepository()
          ..sendError = const ServerException(
            'Request /lexi/chat failed with status 422',
          );
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessage('hello', userId: 'user-1');

        expect(repo.sendCalls, 1);
        expect(provider.error, 'errors.messageTooLong');
        expect(provider.messages.where((m) => m.role == 'user'), isEmpty);
      },
    );

    test(
      'a Free-cap 429 from the stream is not resent non-stream and offers Premium',
      () async {
        final repo = _FakeLexiChatRepository()
          ..streamFactory = () =>
              Stream<LexiStreamEvent>.error(const FreeChatLimitFailure());
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessageStreaming('hello', userId: 'user-1');

        expect(repo.streamCalls, 1);
        expect(repo.sendCalls, 0);
        expect(provider.sendNoticeText, 'errors.freeChatLimit');
        expect(provider.sendNoticeOffersPremium, isTrue);
        expect(provider.error, isNot('lexiChat.offlineQueued'));
        expect(provider.isSending, isFalse);
        expect(provider.isLexiResponding, isFalse);
        expect(provider.messages.where((m) => m.role == 'user'), isEmpty);
        expect(
          provider.messages.where((m) => m.syncStatus == 'streaming'),
          isEmpty,
        );
      },
    );

    test(
      'any other 429 on the non-stream send says rate limited and is not queued',
      () async {
        final repo = _FakeLexiChatRepository()
          ..sendError = const RateLimitFailure();
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessage('hello', userId: 'user-1');

        expect(repo.sendCalls, 1);
        expect(provider.sendNoticeText, 'errors.rateLimited');
        expect(provider.sendNoticeOffersPremium, isFalse);
        expect(provider.error, 'errors.rateLimited');
        expect(provider.messages.where((m) => m.role == 'user'), isEmpty);

        provider.dismissSendNotice();
        expect(provider.sendNoticeText, isNull);
      },
    );

    test('falls back to non-streaming send when SSE closes empty', () async {
      final repo = _FakeLexiChatRepository()
        ..streamFactory = () => const Stream<LexiStreamEvent>.empty();
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessageStreaming('hello', userId: 'user-1');

      expect(repo.streamCalls, 1);
      expect(repo.sendCalls, 1);
      expect(provider.isSending, isFalse);
      expect(provider.isLexiResponding, isFalse);
      expect(provider.messages.any((m) => m.syncStatus == 'streaming'), false);
      expect(provider.messages.where((m) => m.role == 'user').length, 1);
      expect(provider.messages.last.content, 'ok');
    });

    test(
      'defaults nativeLanguage to vi and forwards setNativeLanguage',
      () async {
        final repo = _FakeLexiChatRepository();
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        expect(provider.nativeLanguage, 'vi');

        await provider.sendMessage('hello', userId: 'user-1');
        expect(repo.lastNativeLanguage, 'vi');

        provider.setNativeLanguage('ja');
        expect(provider.nativeLanguage, 'ja');

        await provider.sendMessage('hello again', userId: 'user-1');
        expect(repo.lastNativeLanguage, 'ja');
      },
    );

    test('forwards nativeLanguage to streaming send', () async {
      final repo = _FakeLexiChatRepository();
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      provider.setNativeLanguage('ko');
      await provider.sendMessageStreaming('hello', userId: 'user-1');

      expect(repo.lastStreamNativeLanguage, 'ko');

      // Let the constructor's fire-and-forget _loadSavedSessions() finish
      // before addTearDown disposes the provider (it calls notifyListeners()
      // on completion, which throws if disposal already happened).
      await Future<void>.delayed(const Duration(milliseconds: 50));
    });

    test(
      'an error after the server accepted the stream is not resent as /chat',
      () async {
        final repo = _FakeLexiChatRepository()
          ..streamFactory = () => Stream<LexiStreamEvent>.fromIterable([
            const LexiStreamAccepted(),
            const LexiStreamThinking(),
            const LexiStreamError('pipeline failed'),
          ]);
        final provider = LexiChatProvider(
          repository: repo,
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessageStreaming('hello', userId: 'user-1');

        expect(repo.streamCalls, 1);
        expect(repo.sendCalls, 0);
        expect(provider.sendNoticeText, 'errors.genericRetry');
        expect(provider.sendNoticeOffersPremium, isFalse);
        expect(provider.isSending, isFalse);
        expect(provider.messages.where((m) => m.role == 'user'), isEmpty);
      },
    );

    test('a connection dropped after the 200 is not resent either', () async {
      final controller = StreamController<LexiStreamEvent>();
      final repo = _FakeLexiChatRepository()
        ..streamFactory = () => controller.stream;
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      final sending = provider.sendMessageStreaming('hello', userId: 'user-1');
      controller
        ..add(const LexiStreamAccepted())
        ..addError(const ServerException('Connection closed'));
      await controller.close();
      await sending;

      expect(repo.sendCalls, 0);
      expect(provider.sendNoticeText, 'errors.genericRetry');
    });

    test('a failure before any response still gets one plain send', () async {
      final repo = _FakeLexiChatRepository()
        ..streamFactory = () => Stream<LexiStreamEvent>.error(
          const ServerException('No network connection'),
        );
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessageStreaming('hello', userId: 'user-1');

      expect(repo.sendCalls, 1);
      expect(provider.sendNoticeText, isNull);
    });

    test('keeps streamed text when SSE has chunks but no done event', () async {
      final repo = _FakeLexiChatRepository()
        ..streamFactory = () => Stream<LexiStreamEvent>.fromIterable([
          const LexiStreamThinking(),
          const LexiStreamChunk('Hi'),
          const LexiStreamChunk(' there'),
        ]);
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessageStreaming('hello', userId: 'user-1');

      expect(repo.streamCalls, 1);
      expect(repo.sendCalls, 0);
      expect(provider.isSending, isFalse);
      expect(provider.isLexiResponding, isFalse);
      expect(provider.messages.any((m) => m.syncStatus == 'streaming'), false);
      expect(provider.messages.last.role, 'assistant');
      expect(provider.messages.last.content, 'Hi there');
      expect(provider.messages.last.syncStatus, 'synced');
    });

    test('an expired login says so, not the raw failure', () async {
      final repo = _FakeLexiChatRepository()
        ..pagedError = Exception('failed with status 401');
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.selectSession(
        LexiSessionSummary(
          sessionId: 'old',
          userId: 'me',
          title: 'Old session',
          createdAt: DateTime.parse('2026-05-30T00:00:00Z'),
          updatedAt: DateTime.parse('2026-05-30T00:00:00Z'),
          messageCount: 1,
        ),
      );

      expect(provider.error, 'errors.sessionExpired');
    });

    test('clears selected session when backend returns forbidden', () async {
      final repo = _FakeLexiChatRepository()
        ..pagedError = Exception(
          'Request /lexi/sessions/old/messages/metadata failed with status 403',
        );
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.selectSession(
        LexiSessionSummary(
          sessionId: 'old',
          userId: 'other-user',
          title: 'Old session',
          createdAt: DateTime.parse('2026-05-30T00:00:00Z'),
          updatedAt: DateTime.parse('2026-05-30T00:00:00Z'),
          messageCount: 1,
        ),
      );

      expect(provider.session, isNull);
      expect(provider.messages, isEmpty);
      expect(provider.error, 'errors.sessionOtherAccount');
    });

    test('assembles one duplex voice turn without duplicate messages', () {
      final provider = LexiChatProvider(
        repository: _FakeLexiChatRepository(),
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 'turn-1',
        'text': 'Hello',
      });
      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 'turn-1',
        'text': 'Hello',
      });
      provider.handleDuplexVoiceEvent({
        'type': 'llm.token',
        'turn_id': 'turn-1',
        'text': 'Hi',
      });
      provider.handleDuplexVoiceEvent({
        'type': 'llm.token',
        'turn_id': 'turn-1',
        'text': ' there',
      });

      expect(provider.messages, hasLength(2));
      expect(provider.messages.first.content, 'Hello');
      expect(provider.messages.last.content, 'Hi there');
      expect(provider.isSending, isTrue);
      expect(provider.messages.last.syncStatus, 'streaming');

      provider.handleDuplexVoiceEvent({
        'type': 'turn.done',
        'turn_id': 'turn-1',
      });
      expect(provider.isSending, isFalse);
      expect(provider.messages.last.syncStatus, 'synced');
      // The id the server stores it under, so a report matches after a reload.
      expect(provider.messages.last.id, 'voice-assistant-turn-1');
    });

    LexiChatProvider voiceProvider() {
      final provider = LexiChatProvider(
        repository: _FakeLexiChatRepository(),
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);
      return provider;
    }

    test('flags a transcript the recogniser was unsure of', () {
      final provider = voiceProvider();
      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 'u1',
        'text': 'I goed there',
        'uncertain': true,
      });
      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 'u2',
        'text': 'I went there',
      });
      final users = provider.messages.where((m) => m.isUser).toList();
      expect(users.map((m) => m.heardUncertain), [true, false]);
    });

    test('ending a voice session mid-turn frees the chat', () {
      final provider = voiceProvider();
      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 't1',
        'text': 'Hello',
      });
      provider.handleDuplexVoiceEvent({
        'type': 'llm.token',
        'turn_id': 't1',
        'text': 'Hi th',
      });
      expect(provider.isSending, isTrue);

      provider.abortVoiceTurn();

      expect(provider.isSending, isFalse);
      expect(provider.messages.last.content, 'Hi th');
      expect(provider.messages.last.syncStatus, 'synced');
    });

    test('aborting with no voice turn in flight changes nothing', () {
      final provider = voiceProvider();
      var notified = 0;
      provider.addListener(() => notified++);

      provider.abortVoiceTurn();

      expect(notified, 0);
    });

    test('a dropped connection frees the chat and removes the empty reply', () {
      final provider = voiceProvider();
      provider.handleDuplexVoiceEvent({
        'type': 'stt.final',
        'turn_id': 't1',
        'text': 'Hello',
      });
      expect(provider.isSending, isTrue);

      provider.handleDuplexVoiceEvent({'type': 'connection.lost'});

      expect(provider.isSending, isFalse);
      expect(provider.messages.where((m) => m.isLexi), isEmpty);
    });

    test(
      'hides only voice replies while captions are off, until revealed',
      () async {
        SharedPreferences.setMockInitialValues({});
        final provider = voiceProvider();
        provider.handleDuplexVoiceEvent({
          'type': 'stt.final',
          'turn_id': 't1',
          'text': 'Hello',
        });
        provider.handleDuplexVoiceEvent({
          'type': 'llm.token',
          'turn_id': 't1',
          'text': 'Hi there',
        });
        final reply = provider.messages.last;
        final typed = LexiMessage(
          id: 'typed',
          role: 'assistant',
          content: 'Typed reply',
          timestamp: DateTime.now(),
        );
        final restored = reply.copyWith(id: 'voice_assistant_t0');

        expect(provider.isCaptionHidden(reply), isFalse);

        await provider.setCaptionsVisible(false);
        expect(provider.isCaptionHidden(reply), isTrue);
        expect(provider.isCaptionHidden(restored), isTrue);
        expect(provider.isCaptionHidden(typed), isFalse);

        provider.revealCaption(reply.id);
        expect(provider.isCaptionHidden(reply), isFalse);
        expect(provider.isCaptionHidden(restored), isTrue);
      },
    );

    test('remembers the captions choice across launches', () async {
      SharedPreferences.setMockInitialValues({});
      await voiceProvider().setCaptionsVisible(false);

      final next = voiceProvider();
      expect(next.captionsVisible, isTrue);
      await next.loadVoicePrefs();
      expect(next.captionsVisible, isFalse);
    });

    test('carries suggestedPractice from the repository through to the '
        'appended message unchanged', () async {
      final repo = _FakeLexiChatRepository()
        ..nextSuggestedPractice = const LexiSuggestedPractice(
          conceptId: 'concept:past_simple',
          conceptTitle: 'Past Simple Tense',
          prompt:
              'Quiz me with one short question on "Past Simple Tense". '
              "Don't give the answer until I reply.",
        );
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessage('I go to school yesterday.');

      final assistantMessage = provider.messages.last;
      expect(assistantMessage.suggestedPractice, isNotNull);
      expect(
        assistantMessage.suggestedPractice!.conceptTitle,
        'Past Simple Tense',
      );
    });

    test('attaches the response corrections onto the user\'s own message, '
        'not only onto Lexi\'s reply', () async {
      final repo = _FakeLexiChatRepository()
        ..nextCorrections = const [
          LexiCorrection(
            errorSpan: 'go',
            correction: 'went',
            errorType: 'verb_tense',
            explanation: 'Past tense required',
          ),
        ];
      final provider = LexiChatProvider(
        repository: repo,
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      await provider.sendMessage('I go to school yesterday.');

      final userMessage = provider.messages.firstWhere((m) => m.isUser);
      expect(userMessage.hasCorrections, isTrue);
      expect(userMessage.corrections.single.errorSpan, 'go');
    });

    test('syncTtsWithGlobalSound follows the app-wide Sound setting until '
        'the user explicitly toggles Lexi TTS themselves', () {
      final provider = LexiChatProvider(
        repository: _FakeLexiChatRepository(),
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      expect(provider.ttsEnabled, isTrue);

      provider.syncTtsWithGlobalSound(false);
      expect(provider.ttsEnabled, isFalse);

      provider.syncTtsWithGlobalSound(true);
      expect(provider.ttsEnabled, isTrue);

      provider.toggleTts();
      expect(provider.ttsEnabled, isFalse);

      // After an explicit user toggle, the global setting no longer wins.
      provider.syncTtsWithGlobalSound(true);
      expect(provider.ttsEnabled, isFalse);
    });

    test(
      'attachPronunciationScore updates only the matching message',
      () async {
        final provider = LexiChatProvider(
          repository: _FakeLexiChatRepository(),
          aiClient: AiApiClient(),
        );
        addTearDown(provider.dispose);

        await provider.sendMessage('hello', userId: 'user-1');
        final userMessage = provider.messages.firstWhere((m) => m.isUser);
        final assistantMessage = provider.messages.firstWhere((m) => m.isLexi);
        const score = PronunciationScore(
          overallScore: 82,
          accuracyScore: 80,
          fluencyScore: 85,
          completenessScore: 90,
          userTranscript: 'hello',
          targetText: 'hello',
        );

        provider.attachPronunciationScore(userMessage.id, score);

        expect(
          provider.messages
              .firstWhere((m) => m.id == userMessage.id)
              .pronunciationScore,
          score,
        );
        expect(
          provider.messages
              .firstWhere((m) => m.id == assistantMessage.id)
              .pronunciationScore,
          isNull,
        );
      },
    );

    test('attachPronunciationScore is a no-op for an unknown message id', () {
      final provider = LexiChatProvider(
        repository: _FakeLexiChatRepository(),
        aiClient: AiApiClient(),
      );
      addTearDown(provider.dispose);

      const score = PronunciationScore(
        overallScore: 82,
        accuracyScore: 80,
        fluencyScore: 85,
        completenessScore: 90,
        userTranscript: 'hello',
        targetText: 'hello',
      );

      expect(
        () => provider.attachPronunciationScore('missing-id', score),
        returnsNormally,
      );
    });
  });
}
