part of '../lexi_chat_provider.dart';

/// What happens to a turn that did not finish: refused, cut off, queued or resent.
extension _TurnRecovery on LexiChatProvider {
  Future<void> _enqueuePendingLexiMessage({
    required String userId,
    required String sessionId,
    required String message,
    required String idempotencyKey,
  }) async {
    final userScope = await UserScopeService.getScopeOrDefault();
    if (userScope == 'anonymous' || userScope != userId) {
      return;
    }

    await _syncQueue.enqueue(
      userScope: userScope,
      queueType: 'lexi.chat.send.v1',
      idempotencyKey: idempotencyKey,
      payload: {
        'user_id': userId,
        'session_id': sessionId,
        'message': message,
        'input_type': 'text',
        'enable_tts': _ttsEnabled,
        'learner_level': _learnerLevel,
        'native_language': _nativeLanguage,
      },
    );
  }

  String _buildRequestId(String userId, String sessionId) {
    final timestamp = DateTime.now().microsecondsSinceEpoch;
    final sequence = _nextRequestSequence();
    final userPart = _requestIdPart(userId, fallback: 'user');
    final sessionPart = _requestIdPart(sessionId, fallback: 'session');
    return 'lexi-$userPart-$sessionPart-$timestamp-$sequence';
  }

  int _nextRequestSequence() {
    _requestSequence = (_requestSequence + 1) & 0x3fffffff;
    return _requestSequence;
  }

  String _requestIdPart(String value, {required String fallback}) {
    final normalized = value
        .trim()
        .replaceAll(RegExp(r'[^A-Za-z0-9_.-]+'), '_')
        .replaceAll(RegExp(r'_+'), '_')
        .replaceAll(RegExp(r'^_+|_+$'), '');
    if (normalized.isEmpty) return fallback;
    return normalized.length <= 48 ? normalized : normalized.substring(0, 48);
  }

  Future<void> _handleIncompleteStream({
    required String text,
    required String userId,
    required String sessionId,
    required String requestId,
    required String placeholderId,
    required bool accepted,
  }) async {
    final idx = _messages.indexWhere((m) => m.id == placeholderId);
    final partialContent = idx == -1 ? '' : _messages[idx].content.trim();

    if (partialContent.isEmpty && accepted) {
      _failAcceptedStream(requestId, placeholderId);
      return;
    }
    if (partialContent.isEmpty) {
      // Nothing reached the server's answer (no 200), so one plain send is safe.
      await _retryNonStreamingSend(
        text: text,
        userId: userId,
        requestId: requestId,
        placeholderId: placeholderId,
        reason: 'stream closed before sending a response',
      );
      return;
    }

    if (idx != -1) {
      _messages[idx] = _messages[idx].copyWith(syncStatus: 'synced');
    }

    final userIdx = _messages.indexWhere((m) => m.id == requestId);
    if (userIdx != -1) {
      _messages[userIdx] = _messages[userIdx].copyWith(syncStatus: 'synced');
    }

    _isLexiThinking = false;
    _isLexiTyping = false;
    _isSending = false;
    await _cacheCurrentMessages();
    _touchSession(sessionId, messageDelta: 2);
    logWarn(_tag, 'Lexi stream closed without a done event; kept content');
    notifyListeners();
  }

  Future<void> _retryNonStreamingSend({
    required String text,
    required String userId,
    required String requestId,
    required String placeholderId,
    required String reason,
  }) async {
    logWarn(_tag, 'Retry Lexi message without streaming: $reason');
    _messages.removeWhere((m) => m.id == placeholderId);
    _messages.removeWhere((m) => m.id == requestId);
    _isLexiThinking = false;
    _isLexiTyping = false;
    _isSending = false;

    if (_isUnauthorizedError(reason)) {
      _error = UiText.key('errors.sessionExpired');
      logError(_tag, 'Stream rejected as unauthorized: $reason');
      notifyListeners();
      return;
    }

    if (isMessageTooLongError(reason)) {
      _error = messageTooLongText();
      logWarn(_tag, 'Stream rejected as too long: $reason');
      notifyListeners();
      return;
    }

    notifyListeners();
    await sendMessage(text, userId: userId, retryOfRequestId: requestId);
  }

  // The server accepted (and charged) the turn and then failed: a resend would
  // be a second charged turn, so the learner decides whether to send again.
  void _failAcceptedStream(String requestId, String placeholderId) {
    _messages.removeWhere((m) => m.id == placeholderId || m.id == requestId);
    _isLexiThinking = false;
    _isLexiTyping = false;
    _isSending = false;
    _streamFailure = UiText.key('errors.genericRetry');
    _error = _streamFailure;
    logWarn(_tag, 'Lexi stream failed after the server accepted the turn');
    notifyListeners();
  }

  // A 429 is charged per request: a non-stream retry or a queued resend would
  // be charged again and be refused again, so neither happens.
  void _rejectRateLimited(String requestId, RateLimitFailure failure) {
    _messages.removeWhere((m) => m.id == requestId);
    _sendLimit = failure;
    _error = UiText.failure(failure);
    logWarn(_tag, 'Send refused with 429: ${failure.runtimeType}');
    notifyListeners();
  }

  // The server will refuse this text every time, so it is neither queued nor retried.
  void _rejectTooLongMessage(String requestId, Object cause) {
    _messages.removeWhere((m) => m.id == requestId);
    _error = messageTooLongText();
    logWarn(_tag, 'Send rejected as too long: $cause');
    notifyListeners();
  }

  Future<void> _onQueueItemProcessed(SyncQueueItem item) async {
    if (item.queueType != 'lexi.chat.send.v1') return;

    final sessionId = item.payload['session_id']?.toString();
    if (sessionId == null || sessionId.isEmpty) return;
    if (_session?.sessionId != sessionId) return;

    final idx = _messages.indexWhere(
      (m) => m.clientRequestId == item.idempotencyKey && m.isPendingSync,
    );
    if (idx == -1) return;

    _messages[idx] = _messages[idx].copyWith(syncStatus: 'synced');
    await _cacheCurrentMessages();
    notifyListeners();
  }

  /// A queued message the server refused for good (the Free cap): it is
  /// marked failed, not left pending, and the learner is told why.
  Future<void> _onQueueItemRejected((SyncQueueItem, String) rejection) async {
    final (item, reason) = rejection;
    if (item.queueType != 'lexi.chat.send.v1') return;
    final sessionId = item.payload['session_id']?.toString();
    if (sessionId == null || _session?.sessionId != sessionId) return;
    final idx = _messages.indexWhere(
      (m) => m.clientRequestId == item.idempotencyKey && m.isPendingSync,
    );
    if (idx != -1) {
      _messages[idx] = _messages[idx].copyWith(syncStatus: 'failed');
      await _cacheCurrentMessages();
    }
    if (reason == kFreeChatLimitReason) {
      _sendLimit = const FreeChatLimitFailure();
    }
    notifyListeners();
  }

  void _beginLexiResponseState() {
    _typingStageTimer?.cancel();
    _isLexiThinking = true;
    _isLexiTyping = false;
    _responseStateStartedAt = DateTime.now();

    // Transition to typing state if request takes longer.
    _typingStageTimer = Timer(const Duration(milliseconds: 700), () {
      if (!_isSending) return;
      _isLexiThinking = false;
      _isLexiTyping = true;
      notifyListeners();
    });
  }

  Future<void> _endLexiResponseState() async {
    final startedAt = _responseStateStartedAt;
    if (startedAt != null) {
      final elapsed = DateTime.now().difference(startedAt);
      final remaining =
          LexiChatProvider._minResponseIndicatorDuration - elapsed;
      if (remaining > Duration.zero) {
        await Future<void>.delayed(remaining);
      }
    }

    _typingStageTimer?.cancel();
    _isLexiThinking = false;
    _isLexiTyping = false;
    _responseStateStartedAt = null;
  }
}
