import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:easy_localization/easy_localization.dart';
import 'dart:async';
import 'dart:convert';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/utils/app_logger.dart';
import 'package:lexilingo_app/core/utils/constants.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_messages_page.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_stream_event.dart';

const _tag = 'LexiChatDataSource';

class LexiMessagesMetadata {
  final int totalCount;
  final bool hasMessages;
  final String? latestCursor;
  final String? oldestCursor;
  final String? latestTs;
  final String? oldestTs;

  const LexiMessagesMetadata({
    required this.totalCount,
    required this.hasMessages,
    required this.latestCursor,
    required this.oldestCursor,
    required this.latestTs,
    required this.oldestTs,
  });
}

/// Remote data source for Lexi Chat — talks to AI Service at :8001.
class LexiChatDataSource {
  final ApiClient apiClient;

  LexiChatDataSource({required this.apiClient});

  bool _isSessionNotFoundError(Object error) => httpStatusOf(error) == 404;

  bool _isForbiddenError(Object error) => httpStatusOf(error) == 403;

  bool _isSessionAccessError(Object error) {
    return _isSessionNotFoundError(error) || _isForbiddenError(error);
  }

  String _normalizeMarkdownBoldMarkers(String text) {
    if (!text.contains('**')) return text;

    final out = <String>[];
    var inBold = false;
    int? openMarkerIndex;
    var i = 0;

    while (i < text.length) {
      final isDoubleStar =
          i + 1 < text.length && text[i] == '*' && text[i + 1] == '*';
      final isExactPair =
          isDoubleStar &&
          (i == 0 || text[i - 1] != '*') &&
          (i + 2 >= text.length || text[i + 2] != '*');

      if (!isExactPair) {
        out.add(text[i]);
        i += 1;
        continue;
      }

      final prevChar = i > 0 ? text[i - 1] : '';
      final nextChar = i + 2 < text.length ? text[i + 2] : '';
      final canOpen = nextChar.isNotEmpty && nextChar.trim().isNotEmpty;
      final canClose = prevChar.isNotEmpty && prevChar.trim().isNotEmpty;

      if (!inBold) {
        if (canOpen) {
          out.add('**');
          openMarkerIndex = out.length - 1;
          inBold = true;
        }
      } else {
        if (canClose) {
          out.add('**');
          openMarkerIndex = null;
          inBold = false;
        }
      }

      i += 2;
    }

    if (inBold && openMarkerIndex != null && openMarkerIndex < out.length) {
      out.removeAt(openMarkerIndex);
    }

    return out.join();
  }

  String _sanitizeAssistantContent(String input) {
    var text = input;

    // Remove hidden reasoning blocks if the model leaks them.
    text = text.replaceAll(
      RegExp(r'<think\b[^>]*>[\s\S]*?<\/think>', caseSensitive: false),
      '',
    );
    text = text.replaceAll(RegExp(r'<\/?think>', caseSensitive: false), '');

    // Remove leaked internal TRACECAG payloads from assistant content.
    text = text.replaceAll(
      RegExp(
        r'\[JIT_SOFT_GRAPH\]\s*(?:\n|\r\n?)?\s*\{[\s\S]*?\}\s*',
        caseSensitive: false,
      ),
      '',
    );
    text = text.replaceAll(
      RegExp(
        r'^\s*\{(?:\\?"v\\?"|"v")[\s\S]*?(?:\\?"e\\?"|"e")[\s\S]*?\}\s*$',
        caseSensitive: false,
        multiLine: true,
      ),
      '',
    );

    // Preserve markdown markers so the UI can render lists/emphasis correctly.
    // Normalize common model output like "1) item" to markdown ordered list style.
    text = text.replaceAllMapped(RegExp(r'(\d+)\)\s+'), (m) => '${m[1]}. ');
    text = text.replaceAllMapped(
      RegExp(r'(?<!\n)(\d+\.\s+)'),
      (m) => '\n${m[1]}',
    );

    // Unescape markdown punctuation if model returns escaped symbols.
    text = text.replaceAll('\\*', '*');
    text = text.replaceAll('\\_', '_');

    // Remove malformed bold markers while preserving valid markdown emphasis.
    text = _normalizeMarkdownBoldMarkers(text);

    // Normalize excessive blank lines from stripped sections.
    text = text.replaceAll(RegExp(r'\n{3,}'), '\n\n').trim();

    if (text.isEmpty) {
      return 'lexiChat.smallGlitch'.tr();
    }

    return text;
  }

  /// Create a new Lexi session.
  Future<LexiSession> createSession({required String userId}) async {
    try {
      final json = await apiClient.post(
        '/lexi/sessions',
        body: {'user_id': userId},
      );
      logDebug(_tag, 'createSession: $json');

      final data = json['data'] ?? json;
      return LexiSession(
        sessionId: data['session_id'] ?? '',
        userId: userId,
        createdAt:
            DateTime.tryParse(data['created_at'] ?? '') ?? DateTime.now(),
      );
    } catch (e) {
      // No local-id fallback: the server never knows it, so every later send 404s.
      logError(_tag, 'createSession failed: $e');
      rethrow;
    }
  }

  /// Send a message to Lexi and get a structured response.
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
    final payload = {
      'user_id': userId,
      'session_id': sessionId,
      'message': message,
      'input_type': inputType,
      if (audioBase64 != null) 'audio_base64': audioBase64,
      'enable_tts': enableTts,
      'learner_level': learnerLevel,
      'native_language': nativeLanguage,
      if (storyContext != null) 'story_context': storyContext,
    };

    final json = await apiClient.post(
      '/lexi/chat',
      body: payload,
      headers: {
        if (idempotencyKey != null && idempotencyKey.isNotEmpty)
          'X-Idempotency-Key': idempotencyKey,
      },
      timeout: AppConstants.aiOperationTimeout,
    );

    final data = json['data'] ?? json;
    logDebug(_tag, 'sendMessage response keys: ${data.keys}');

    // Parse corrections
    final corrections = <LexiCorrection>[];
    final rawCorrections = data['corrections'] as List?;
    if (rawCorrections != null) {
      for (final c in rawCorrections) {
        corrections.add(
          LexiCorrection(
            errorSpan: c['error_span'] ?? '',
            correction: c['correction'] ?? '',
            errorType: c['error_type'] ?? '',
            explanation: c['explanation'] ?? '',
          ),
        );
      }
    }

    // Parse linked concepts
    final linkedConcepts = <String>[];
    final rawConcepts = data['linked_concepts'] as List?;
    if (rawConcepts != null) {
      linkedConcepts.addAll(rawConcepts.cast<String>());
    }

    // Parse scores
    Map<String, dynamic>? scores;
    if (data['scores'] != null) {
      scores = Map<String, dynamic>.from(data['scores']);
    }

    return LexiMessage(
      id:
          data['message_id'] ??
          DateTime.now().millisecondsSinceEpoch.toString(),
      role: 'assistant',
      content: _sanitizeAssistantContent(
        data['lexi_response'] ??
            data['response'] ??
            'lexiChat.somethingWrong'.tr(),
      ),
      timestamp: DateTime.now(),
      audioBase64: data['audio_base64'],
      corrections: corrections,
      linkedConcepts: linkedConcepts,
      conceptLabels: parseConceptLabels(data['concept_labels']),
      suggestedPractice: _parseSuggestedPractice(data['suggested_practice']),
      suggestedCourses: _parseSuggestedCourses(data['suggested_courses']),
      nativeHint: data['native_hint'],
      scores: scores,
    );
  }

  /// Shared by both the non-streaming and streaming response paths.
  static List<LexiCourseSuggestion> _parseSuggestedCourses(dynamic raw) {
    if (raw is! List) return const [];
    return raw
        .whereType<Map>()
        .map(
          (item) =>
              LexiCourseSuggestion.fromJson(Map<String, dynamic>.from(item)),
        )
        .where(
          (course) => course.courseId.isNotEmpty && course.title.isNotEmpty,
        )
        .toList();
  }

  /// Shared by both the non-streaming and streaming response paths.
  static LexiSuggestedPractice? _parseSuggestedPractice(dynamic raw) {
    if (raw is! Map) return null;
    final conceptId = raw['concept_id']?.toString() ?? '';
    final prompt = raw['prompt']?.toString() ?? '';
    if (conceptId.isEmpty || prompt.isEmpty) return null;
    return LexiSuggestedPractice(
      conceptId: conceptId,
      conceptTitle: raw['concept_title']?.toString() ?? conceptId,
      prompt: prompt,
    );
  }

  /// Get messages for a Lexi session.
  Future<List<LexiMessage>> getMessages({required String sessionId}) async {
    if (sessionId.isEmpty) return [];

    try {
      final json = await apiClient.get('/lexi/sessions/$sessionId/messages');
      final data = json['data'] ?? json;
      final rawMessages = data['messages'] as List? ?? [];

      return rawMessages.map((m) {
        final role = m['role'] ?? 'user';
        final rawContent = m['content'] ?? '';
        return LexiMessage(
          id: m['id'] ?? '',
          role: role,
          content: role == 'assistant'
              ? _sanitizeAssistantContent(rawContent)
              : rawContent,
          timestamp: DateTime.tryParse(m['timestamp'] ?? '') ?? DateTime.now(),
        );
      }).toList();
    } catch (e) {
      if (_isSessionAccessError(e)) rethrow;
      logWarn(_tag, 'getMessages failed, return empty history: $e');
      return [];
    }
  }

  Future<LexiMessagesPage> getMessagesPaged({
    required String sessionId,
    int limit = 50,
    String? cursor,
  }) async {
    if (sessionId.isEmpty) {
      return const LexiMessagesPage(
        messages: [],
        hasMore: false,
        nextCursor: null,
        returned: 0,
      );
    }

    final safeLimit = limit < 1 ? 1 : (limit > 200 ? 200 : limit);

    try {
      final query = StringBuffer('limit=$safeLimit');
      if (cursor != null && cursor.isNotEmpty) {
        query.write('&cursor=${Uri.encodeComponent(cursor)}');
      }

      final json = await apiClient.get(
        '/lexi/sessions/$sessionId/messages/paged?${query.toString()}',
      );
      final data = json['data'] ?? json;
      final rawMessages = data['messages'] as List? ?? [];
      final pagination = Map<String, dynamic>.from(
        (data['pagination'] ?? const <String, dynamic>{}) as Map,
      );

      final messages = rawMessages.map((m) {
        final map = Map<String, dynamic>.from(m as Map);
        final role = map['role'] ?? 'user';
        final rawContent = map['content'] ?? '';
        return LexiMessage(
          id: map['id'] ?? '',
          role: role,
          content: role == 'assistant'
              ? _sanitizeAssistantContent(rawContent)
              : rawContent,
          timestamp:
              DateTime.tryParse(map['timestamp'] ?? '') ?? DateTime.now(),
        );
      }).toList();

      return LexiMessagesPage(
        messages: messages,
        hasMore: pagination['has_more'] == true,
        nextCursor: pagination['next_cursor']?.toString(),
        returned: (pagination['returned'] as num?)?.toInt() ?? messages.length,
      );
    } catch (e) {
      if (_isSessionAccessError(e)) {
        logWarn(_tag, 'getMessagesPaged session unavailable: $e');
        rethrow;
      }
      logWarn(_tag, 'getMessagesPaged fallback to full history: $e');
      final all = await getMessages(sessionId: sessionId);
      final page = all.length <= safeLimit
          ? all
          : all.sublist(all.length - safeLimit);
      return LexiMessagesPage(
        messages: page,
        hasMore: all.length > safeLimit,
        nextCursor: null,
        returned: page.length,
      );
    }
  }

  Future<LexiMessagesMetadata> getMessagesMetadata({
    required String sessionId,
  }) async {
    if (sessionId.isEmpty) {
      return const LexiMessagesMetadata(
        totalCount: 0,
        hasMessages: false,
        latestCursor: null,
        oldestCursor: null,
        latestTs: null,
        oldestTs: null,
      );
    }

    try {
      final json = await apiClient.get(
        '/lexi/sessions/$sessionId/messages/metadata',
      );
      final data = json['data'] ?? json;
      final metadata = Map<String, dynamic>.from(
        (data['metadata'] ?? const <String, dynamic>{}) as Map,
      );
      final totalCount = (metadata['total_count'] as num?)?.toInt() ?? 0;

      return LexiMessagesMetadata(
        totalCount: totalCount,
        hasMessages: metadata['has_messages'] == true,
        latestCursor: metadata['latest_cursor']?.toString(),
        oldestCursor: metadata['oldest_cursor']?.toString(),
        latestTs: metadata['latest_ts']?.toString(),
        oldestTs: metadata['oldest_ts']?.toString(),
      );
    } catch (e) {
      if (_isSessionAccessError(e)) rethrow;
      logWarn(_tag, 'getMessagesMetadata failed, return empty metadata: $e');
      return const LexiMessagesMetadata(
        totalCount: 0,
        hasMessages: false,
        latestCursor: null,
        oldestCursor: null,
        latestTs: null,
        oldestTs: null,
      );
    }
  }

  Future<List<LexiSession>> getSessions({required String userId}) async {
    try {
      final json = await apiClient.get('/lexi/sessions/user/$userId');
      final data = json['data'] ?? json;
      final rawSessions = data['sessions'] as List? ?? [];

      return rawSessions.map((s) {
        return LexiSession(
          sessionId: s['session_id'] ?? '',
          userId: s['user_id'] ?? userId,
          createdAt: DateTime.tryParse(s['created_at'] ?? '') ?? DateTime.now(),
          title: s['title']?.toString(),
          updatedAt: DateTime.tryParse(s['updated_at'] ?? ''),
          messageCount: (s['message_count'] as num?)?.toInt(),
        );
      }).toList();
    } catch (e) {
      logWarn(_tag, 'getSessions failed: $e');
      return [];
    }
  }

  Future<void> renameSession({
    required String sessionId,
    required String title,
  }) async {
    await apiClient.post(
      '/lexi/sessions/$sessionId/rename',
      body: {'title': title},
    );
  }

  Future<void> deleteSession({required String sessionId}) async {
    await apiClient.post('/lexi/sessions/$sessionId/delete', body: {});
  }

  // Unlike getSessions these do not swallow errors: a failed "forget" must not
  // look like it worked, and an empty list must not hide a failed load.
  Future<Map<String, String>> getMemory() async {
    final json = await apiClient.get('/lexi/memory');
    final data = json['data'] ?? json;
    final facts = data['facts'];
    if (facts is! Map) return const {};
    return {
      for (final entry in facts.entries)
        if (entry.value != null) entry.key.toString(): entry.value.toString(),
    };
  }

  Future<void> forgetMemory() async {
    await apiClient.delete('/lexi/memory');
  }

  Future<void> forgetMemoryFact(String key) async {
    await apiClient.delete('/lexi/memory/${Uri.encodeComponent(key)}');
  }

  /// Send a message to Lexi and receive an SSE stream of events.
  ///
  /// Yields [LexiStreamEvent] values in order:
  ///   1. [LexiStreamThinking]   — pipeline started
  ///   2. [LexiStreamChunk]      — one word at a time (typewriter effect)
  ///   3. [LexiStreamDone]       — full message with metadata
  ///   4. [LexiStreamError]      — on pipeline failure (may not follow thinking)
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
  }) async* {
    final payload = {
      'user_id': userId,
      'session_id': sessionId,
      'message': message,
      'input_type': inputType,
      if (audioBase64 != null) 'audio_base64': audioBase64,
      'enable_tts': enableTts,
      'learner_level': learnerLevel,
      'native_language': nativeLanguage,
      if (storyContext != null) 'story_context': storyContext,
    };

    final rawStream = apiClient.postStream(
      '/lexi/stream',
      body: payload,
      // Shared with the /chat fallback, so a stream that already answered is
      // replayed by the server instead of stored as a second turn.
      headers: {
        if (idempotencyKey != null && idempotencyKey.isNotEmpty)
          'X-Idempotency-Key': idempotencyKey,
      },
    );

    // SSE parsing state
    String? currentEvent;
    final buffer = StringBuffer();

    var accepted = false;
    var finished = false;
    try {
      await for (final chunk in rawStream.transform(utf8.decoder)) {
        if (!accepted) {
          // postStream throws on a non-2xx status, so the first bytes mean a 200.
          accepted = true;
          yield const LexiStreamAccepted();
        }
        buffer.write(chunk);
        // Process all complete lines in the buffer
        while (true) {
          final content = buffer.toString();
          final newlineIdx = content.indexOf('\n');
          if (newlineIdx == -1) break;

          final line = content.substring(0, newlineIdx).trimRight();
          buffer.clear();
          if (newlineIdx + 1 < content.length) {
            buffer.write(content.substring(newlineIdx + 1));
          }

          if (line.isEmpty) {
            // Empty line = end of SSE event block; reset event name
            currentEvent = null;
            continue;
          }

          if (line.startsWith('event:')) {
            currentEvent = line.substring(6).trim();
            continue;
          }

          if (line.startsWith('data:')) {
            final dataStr = line.substring(5).trim();
            final event = currentEvent;

            switch (event) {
              case 'thinking':
                yield const LexiStreamThinking();
                break;
              case 'chunk':
                try {
                  final json = jsonDecode(dataStr) as Map<String, dynamic>;
                  final text = json['text'] as String? ?? '';
                  if (text.isNotEmpty) yield LexiStreamChunk(text);
                } catch (_) {}
                break;
              case 'done':
                try {
                  final json = jsonDecode(dataStr) as Map<String, dynamic>;
                  final corrections = <LexiCorrection>[];
                  final rawCorrections = json['corrections'] as List?;
                  if (rawCorrections != null) {
                    for (final c in rawCorrections) {
                      corrections.add(
                        LexiCorrection(
                          errorSpan: c['error_span'] ?? '',
                          correction: c['correction'] ?? '',
                          errorType: c['error_type'] ?? '',
                          explanation: c['explanation'] ?? '',
                        ),
                      );
                    }
                  }
                  final linkedConcepts = <String>[];
                  final rawConcepts = json['linked_concepts'] as List?;
                  if (rawConcepts != null) {
                    linkedConcepts.addAll(rawConcepts.cast<String>());
                  }
                  Map<String, dynamic>? scores;
                  if (json['scores'] != null) {
                    scores = Map<String, dynamic>.from(json['scores'] as Map);
                  }
                  finished = true;
                  yield LexiStreamDone(
                    messageId: json['message_id'] as String? ?? '',
                    sessionId: json['session_id'] as String? ?? sessionId,
                    fullText: json['lexi_response'] as String?,
                    corrections: corrections,
                    linkedConcepts: linkedConcepts,
                    conceptLabels: parseConceptLabels(json['concept_labels']),
                    suggestedPractice: _parseSuggestedPractice(
                      json['suggested_practice'],
                    ),
                    suggestedCourses: _parseSuggestedCourses(
                      json['suggested_courses'],
                    ),
                    nativeHint: json['native_hint'] as String?,
                    scores: scores,
                    audioBase64: json['audio_base64'] as String?,
                    storyContext: json['story_context'] as String?,
                    metadata: json['metadata'] != null
                        ? Map<String, dynamic>.from(json['metadata'] as Map)
                        : const {},
                  );
                } catch (e) {
                  logError(
                    _tag,
                    'sendMessageStream: failed to parse done event: $e',
                  );
                }
                break;
              case 'error':
                try {
                  final json = jsonDecode(dataStr) as Map<String, dynamic>;
                  yield LexiStreamError(
                    json['error'] as String? ?? 'Unknown error',
                  );
                } catch (_) {
                  yield const LexiStreamError('Stream error');
                }
                break;
              default:
                break;
            }
          }
        }
      }
    } on StreamTimeoutException catch (e) {
      // Reported as the server's own error event, which is never resent: it
      // may hold the turn even when not one byte came back.
      if (!finished) yield LexiStreamError(e.message);
    }
  }
}

// LexiStreamEvent types are defined in domain/entities/lexi_stream_event.dart
