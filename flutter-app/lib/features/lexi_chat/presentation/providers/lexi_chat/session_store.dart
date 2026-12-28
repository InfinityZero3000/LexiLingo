part of '../lexi_chat_provider.dart';

/// The session list and the first page of messages kept on the device.
extension _SessionStore on LexiChatProvider {
  String _buildSessionTitle() {
    final now = DateTime.now();
    final hh = now.hour.toString().padLeft(2, '0');
    final mm = now.minute.toString().padLeft(2, '0');
    final dd = now.day.toString().padLeft(2, '0');
    final mo = now.month.toString().padLeft(2, '0');
    return 'Lexi $hh:$mm $dd/$mo';
  }

  void _upsertSessionSummary(LexiSessionSummary summary) {
    _sessions.removeWhere((s) => s.sessionId == summary.sessionId);
    _sessions.insert(0, summary);
    _saveSessions();
  }

  void _touchSession(String sessionId, {int messageDelta = 0}) {
    final idx = _sessions.indexWhere((s) => s.sessionId == sessionId);
    if (idx == -1) return;
    final current = _sessions.removeAt(idx);
    final item = current.copyWith(
      updatedAt: DateTime.now(),
      messageCount: (current.messageCount + messageDelta)
          .clamp(0, 1 << 30)
          .toInt(),
    );
    _sessions.insert(0, item);
    _saveSessions();
  }

  void _removeSessionsForOtherUsers(String userId) {
    final before = _sessions.length;
    _sessions.removeWhere((s) => s.userId != userId);
    if (_sessions.length != before) {
      _saveSessions();
      notifyListeners();
    }
  }

  Future<void> _loadSavedSessions() async {
    if (_isDisposed) return;
    final epoch = resetEpoch;
    _isLoadingSessions = true;
    notifyListeners();

    try {
      final rawString = await LexiChatProvider._secureStorage.read(
        key: LexiChatProvider._savedSessionsKey,
      );
      if (isStale(epoch)) return;
      if (rawString == null || rawString.isEmpty) {
        if (_isDisposed) return;
        _isLoadingSessions = false;
        notifyListeners();
        return;
      }
      final raw = (jsonDecode(rawString) as List).cast<dynamic>();
      // Added to, not replaced: a session may have been opened during the read.
      final known = _sessions.map((s) => s.sessionId).toSet();
      _sessions.addAll(
        raw
            .map(
              (e) => LexiSessionSummary.fromJson(Map<String, dynamic>.from(e)),
            )
            .where((s) => !known.contains(s.sessionId)),
      );
    } catch (e) {
      logWarn(_tag, 'Failed to load saved Lexi sessions: $e');
    }

    if (_isDisposed || isStale(epoch)) return;
    _isLoadingSessions = false;
    notifyListeners();
  }

  /// Not awaitable: no step needs the copy on the device, and a wait here is a
  /// gap in which another learner may sign in.
  void _saveSessions() {
    final raw = jsonEncode(_sessions.map((e) => e.toJson()).toList());
    _changeSavedSessions(
      () => LexiChatProvider._secureStorage.write(
        key: LexiChatProvider._savedSessionsKey,
        value: raw,
      ),
    );
  }

  void _deleteSavedSessions() => _changeSavedSessions(
    () => LexiChatProvider._secureStorage.delete(
      key: LexiChatProvider._savedSessionsKey,
    ),
  );

  /// One change at a time, in the order asked: a slow save must not land after
  /// the delete of a sign-out.
  void _changeSavedSessions(Future<void> Function() change) {
    _savedSessionsChange = _savedSessionsChange.then((_) async {
      try {
        await change();
      } catch (e) {
        logWarn(_tag, 'Failed to store Lexi sessions: $e');
      }
    });
  }

  String _chatFirstPageCacheKey(String sessionId) =>
      'chat:session:$sessionId:page:first';

  Future<void> _cacheCurrentMessages() async {
    if (_session == null) return;

    await _cacheFirstPage(
      LexiSessionSummary(
        sessionId: _session!.sessionId,
        userId: _session!.userId,
        title: _session!.title ?? _buildSessionTitle(),
        createdAt: _session!.createdAt,
        updatedAt: _session!.updatedAt ?? DateTime.now(),
        messageCount: _messages.length,
      ),
      messages: _messages,
      hasMore: _hasMoreMessages,
      nextCursor: _nextMessageCursor,
    );
  }

  Future<void> _cacheFirstPage(
    LexiSessionSummary summary, {
    required List<LexiMessage> messages,
    required bool hasMore,
    required String? nextCursor,
  }) async {
    final payload = {
      'messages': messages
          .map(
            (m) => {
              'id': m.id,
              'role': m.role,
              'content': m.content,
              'timestamp': m.timestamp.toIso8601String(),
              'audio_base64': m.audioBase64,
              'native_hint': m.nativeHint,
              'linked_concepts': m.linkedConcepts,
              'concept_labels': m.conceptLabels,
              'suggested_practice': m.suggestedPractice == null
                  ? null
                  : {
                      'concept_id': m.suggestedPractice!.conceptId,
                      'concept_title': m.suggestedPractice!.conceptTitle,
                      'prompt': m.suggestedPractice!.prompt,
                    },
              'suggested_courses': m.suggestedCourses
                  .map((c) => c.toJson())
                  .toList(),
              'scores': m.scores,
              'sync_status': m.syncStatus,
              'client_request_id': m.clientRequestId,
              'corrections': m.corrections
                  .map(
                    (c) => {
                      'error_span': c.errorSpan,
                      'correction': c.correction,
                      'error_type': c.errorType,
                      'explanation': c.explanation,
                    },
                  )
                  .toList(),
            },
          )
          .toList(),
      'has_more': hasMore,
      'next_cursor': nextCursor,
      'message_count': messages.length,
    };

    await _encryptedCache.putJson(
      userScope: summary.userId,
      namespace: LexiChatProvider._chatNamespace,
      key: _chatFirstPageCacheKey(summary.sessionId),
      value: payload,
    );
  }
}

class LexiSessionSummary {
  final String sessionId;
  final String userId;
  final String title;
  final DateTime createdAt;
  final DateTime updatedAt;
  final int messageCount;

  const LexiSessionSummary({
    required this.sessionId,
    required this.userId,
    required this.title,
    required this.createdAt,
    required this.updatedAt,
    this.messageCount = 0,
  });

  LexiSessionSummary copyWith({
    String? title,
    DateTime? updatedAt,
    int? messageCount,
  }) {
    return LexiSessionSummary(
      sessionId: sessionId,
      userId: userId,
      title: title ?? this.title,
      createdAt: createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
      messageCount: messageCount ?? this.messageCount,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'session_id': sessionId,
      'user_id': userId,
      'title': title,
      'created_at': createdAt.toIso8601String(),
      'updated_at': updatedAt.toIso8601String(),
      'message_count': messageCount,
    };
  }

  factory LexiSessionSummary.fromJson(Map<String, dynamic> json) {
    return LexiSessionSummary(
      sessionId: json['session_id'] ?? '',
      userId: json['user_id'] ?? '',
      title: json['title'] ?? 'Lexi Chat',
      createdAt: DateTime.tryParse(json['created_at'] ?? '') ?? DateTime.now(),
      updatedAt: DateTime.tryParse(json['updated_at'] ?? '') ?? DateTime.now(),
      messageCount: (json['message_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class _CachedChatPage {
  final List<LexiMessage> messages;
  final bool hasMore;
  final String? nextCursor;

  const _CachedChatPage({
    required this.messages,
    required this.hasMore,
    required this.nextCursor,
  });

  factory _CachedChatPage.fromJson(Map<String, dynamic> json) {
    final rawMessages = (json['messages'] as List<dynamic>? ?? const []);
    final messages = rawMessages.map((entry) {
      final m = Map<String, dynamic>.from(entry as Map);
      final corrections = (m['corrections'] as List<dynamic>? ?? const [])
          .map(
            (c) => LexiCorrection(
              errorSpan: (c as Map)['error_span']?.toString() ?? '',
              correction: c['correction']?.toString() ?? '',
              errorType: c['error_type']?.toString() ?? '',
              explanation: c['explanation']?.toString() ?? '',
            ),
          )
          .toList();
      return LexiMessage(
        id: m['id']?.toString() ?? '',
        role: m['role']?.toString() ?? 'assistant',
        content: m['content']?.toString() ?? '',
        timestamp:
            DateTime.tryParse(m['timestamp']?.toString() ?? '') ??
            DateTime.now(),
        audioBase64: m['audio_base64']?.toString(),
        corrections: corrections,
        linkedConcepts: (m['linked_concepts'] as List<dynamic>? ?? const [])
            .map((e) => e.toString())
            .toList(),
        conceptLabels: parseConceptLabels(m['concept_labels']),
        suggestedPractice: m['suggested_practice'] is Map
            ? LexiSuggestedPractice(
                conceptId:
                    (m['suggested_practice'] as Map)['concept_id']
                        ?.toString() ??
                    '',
                conceptTitle:
                    (m['suggested_practice'] as Map)['concept_title']
                        ?.toString() ??
                    '',
                prompt:
                    (m['suggested_practice'] as Map)['prompt']?.toString() ??
                    '',
              )
            : null,
        suggestedCourses: (m['suggested_courses'] as List<dynamic>? ?? const [])
            .whereType<Map>()
            .map(
              (c) =>
                  LexiCourseSuggestion.fromJson(Map<String, dynamic>.from(c)),
            )
            .toList(),
        nativeHint: m['native_hint']?.toString(),
        scores: m['scores'] is Map
            ? Map<String, dynamic>.from(m['scores'] as Map)
            : null,
        syncStatus: m['sync_status']?.toString() ?? 'synced',
        clientRequestId: m['client_request_id']?.toString(),
      );
    }).toList();

    return _CachedChatPage(
      messages: messages,
      hasMore: json['has_more'] as bool? ?? false,
      nextCursor: json['next_cursor'] as String?,
    );
  }
}
