import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/utils/chat_input_limit.dart';
import 'dart:async';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:just_audio/just_audio.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/core/services/encrypted_local_cache_service.dart';
import 'package:lexilingo_app/core/services/background_sync_queue_service.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/utils/app_logger.dart';
import 'package:lexilingo_app/core/utils/constants.dart';
import 'package:lexilingo_app/features/chat/domain/chat_blocks.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_message.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_stream_event.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_session.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/repositories/lexi_chat_repository.dart';
import 'package:lexilingo_app/features/voice/domain/entities/pronunciation_score.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/services/spoken_audio_session.dart';

const _tag = 'LexiChatProvider';

/// Provider for Lexi Chat state management.
///
/// Manages:
///  - Session lifecycle
///  - Message list with optimistic UI
///  - TTS audio playback
///  - Loading / error states
///  - Typing animation state
class LexiChatProvider extends ChangeNotifier with ResetEpoch {
  final LexiChatRepository repository;
  final AiApiClient _aiClient;
  static const String _savedSessionsKey = 'lexi_saved_sessions';
  static const FlutterSecureStorage _secureStorage = FlutterSecureStorage();
  static const int _messagesPageSize = 50;
  static const String _chatNamespace = 'chat';
  final EncryptedLocalCacheService _encryptedCache =
      EncryptedLocalCacheService.instance;
  final BackgroundSyncQueueService _syncQueue =
      BackgroundSyncQueueService.instance;
  StreamSubscription<SyncQueueItem>? _syncQueueSub;
  StreamSubscription<(SyncQueueItem, String)>? _syncRejectSub;
  bool _isDisposed = false;
  late final Future<void> _savedSessionsLoaded;

  LexiChatProvider({
    required this.repository,
    required AiApiClient aiClient,
    AudioPlayer? ttsPlayer,
  }) : _aiClient = aiClient,
       _ttsPlayer = ttsPlayer ?? AudioPlayer() {
    _savedSessionsLoaded = _loadSavedSessions();
    _syncQueueSub = _syncQueue.onItemProcessed.listen(_onQueueItemProcessed);
    _syncRejectSub = _syncQueue.onItemRejected.listen(_onQueueItemRejected);
  }

  Future<String> transcribeAudio(Uint8List bytes) async {
    final result = await _aiClient.postMultipart(
      '/stt/transcribe?language=auto',
      fileField: 'audio',
      fileBytes: bytes,
      filename: 'voice_${DateTime.now().millisecondsSinceEpoch}.m4a',
      timeout: AppConstants.aiOperationTimeout,
    );
    return (result['text'] as String? ?? '').trim();
  }

  /// Attaches a pronunciation score to a message once assessment finishes —
  /// separate call from sending so a slow/failed assessment never blocks or
  /// breaks message delivery.
  void attachPronunciationScore(String messageId, PronunciationScore score) {
    final idx = _messages.indexWhere((m) => m.id == messageId);
    if (idx == -1) return;
    _messages[idx] = _messages[idx].copyWith(pronunciationScore: score);
    notifyListeners();
  }

  static const _maxVisualizeChars = 1500;

  /// A visual card for [text] (about [focus] when given), or null when none
  /// could be made. Not a chat turn: nothing is sent to Lexi or stored.
  Future<String?> fetchVisualization(String text, {String? focus}) async {
    try {
      final json = await _aiClient.post(
        '/lexi/visualize',
        body: {
          'text': _clip(text, _maxVisualizeChars),
          'level': _learnerLevel,
          if (focus != null) 'focus': _clip(focus, 100),
        },
        timeout: AppConstants.aiOperationTimeout,
      );
      final data = json['data'] ?? json;
      final card = data is Map ? data['card'] : null;
      return card is String && hasVisualChatBlock(card) ? card : null;
    } catch (e) {
      logWarn(_tag, 'Visual card failed: $e');
      return null;
    }
  }

  // Clips by code point so an emoji is never cut into a lone surrogate.
  static String _clip(String text, int max) => text.runes.length <= max
      ? text
      : String.fromCharCodes(text.runes.take(max));

  String? visualCardFor(String messageId) => _visualCards[messageId];
  bool isVisualizing(String messageId) => _visualizing.contains(messageId);

  /// Shows a card under [message]. False only when it could not be made.
  Future<bool> visualizeMessage(LexiMessage message) async {
    final id = message.id;
    if (_visualCards.containsKey(id) || !_visualizing.add(id)) return true;
    final epoch = resetEpoch;
    notifyListeners();
    final card = await fetchVisualization(message.content);
    if (isStale(epoch)) return true;
    _visualizing.remove(id);
    if (card != null) _visualCards[id] = card;
    notifyListeners();
    return card != null;
  }

  // ── State ──────────────────────────────────────────────────────────────────
  LexiSession? _session;
  final List<LexiSessionSummary> _sessions = [];
  final List<LexiMessage> _messages = [];
  bool _isLoading = false;
  bool _isSending = false;
  bool _isLoadingSessions = false;
  bool _isLoadingMoreMessages = false;
  bool _hasMoreMessages = false;
  String? _nextMessageCursor;
  bool _isLexiThinking = false;
  bool _isLexiTyping = false;
  bool _isRestoringSession = false;
  UiText? _error;
  RateLimitFailure? _sendLimit;
  UiText? _streamFailure;
  bool _ttsEnabled = true;
  bool _ttsExplicitlySet = false;
  double _ttsSpeed = 1.0;
  bool _captionsVisible = true;
  bool _voiceTurnActive = false;
  final Set<String> _revealedCaptions = {};
  final Map<String, String> _visualCards = {};
  final Set<String> _visualizing = {};
  static const _captionsKey = 'lexi_voice_captions';
  String _learnerLevel = 'B1';
  String _nativeLanguage = 'vi';
  Timer? _typingStageTimer;
  DateTime? _responseStateStartedAt;
  int _requestSequence = 0;

  static const Duration _minResponseIndicatorDuration = Duration(
    milliseconds: 1200,
  );

  // Audio player for Lexi's voice
  final AudioPlayer _ttsPlayer;

  // ── Getters ────────────────────────────────────────────────────────────────
  LexiSession? get session => _session;
  List<LexiSessionSummary> get sessions => List.unmodifiable(_sessions);
  List<LexiMessage> get messages => List.unmodifiable(_messages);
  bool get isLoading => _isLoading;
  bool get isSending => _isSending;
  bool get isLoadingSessions => _isLoadingSessions;
  bool get isLoadingMoreMessages => _isLoadingMoreMessages;
  bool get hasMoreMessages => _hasMoreMessages;
  bool get isLexiThinking => _isLexiThinking;
  bool get isLexiTyping => _isLexiTyping;
  bool get isLexiResponding => _isLexiThinking || _isLexiTyping;
  String? get error => _error?.resolve();

  /// Why the last send did not get a reply (a 429, or a stream the server
  /// accepted that then failed); shown above the input.
  String? get sendNoticeText {
    final limit = _sendLimit;
    if (limit != null) return UiText.failure(limit).resolve();
    return _streamFailure?.resolve();
  }

  bool get sendNoticeOffersPremium => _sendLimit is FreeChatLimitFailure;

  /// The Free cap refused a voice turn or ticket: same notice as a typed send.
  void showFreeChatLimit({Duration? retryAfter}) {
    _sendLimit = FreeChatLimitFailure(retryAfter: retryAfter);
    notifyListeners();
  }

  void dismissSendNotice() {
    if (_sendLimit == null && _streamFailure == null) return;
    _sendLimit = null;
    _streamFailure = null;
    notifyListeners();
  }

  bool get hasSession => _session != null;
  bool get ttsEnabled => _ttsEnabled;
  double get ttsSpeed => _ttsSpeed;
  bool get captionsVisible => _captionsVisible;

  bool isCaptionHidden(LexiMessage message) =>
      !_captionsVisible &&
      _isVoiceAssistantId(message.id) &&
      message.content.isNotEmpty &&
      !_revealedCaptions.contains(message.id);

  // Live turns use underscores; the server persists the same turn with hyphens.
  static bool _isVoiceAssistantId(String id) =>
      id.startsWith('voice_assistant_') || id.startsWith('voice-assistant-');

  Future<void> loadVoicePrefs() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      _captionsVisible = prefs.getBool(_captionsKey) ?? true;
      notifyListeners();
    } catch (_) {
      // Captions simply stay on when preferences are unavailable.
    }
  }

  Future<void> setCaptionsVisible(bool visible) async {
    _captionsVisible = visible;
    _revealedCaptions.clear();
    notifyListeners();
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setBool(_captionsKey, visible);
    } catch (_) {
      // The choice still applies for this session.
    }
  }

  void revealCaption(String messageId) {
    if (_revealedCaptions.add(messageId)) notifyListeners();
  }

  String get ttsSpeedLabel {
    if (_ttsSpeed == 1.0) return '1.0x';
    if (_ttsSpeed == 1.25) return '1.25x';
    if (_ttsSpeed == 1.5) return '1.5x';
    if (_ttsSpeed == 0.75) return '0.75x';
    return '${_ttsSpeed}x';
  }

  bool _isUnauthorizedError(Object error) => httpStatusOf(error) == 401;

  bool _isForbiddenSessionError(Object error) => httpStatusOf(error) == 403;

  bool _isMissingSessionError(Object error) => httpStatusOf(error) == 404;

  String get learnerLevel => _learnerLevel;
  String get nativeLanguage => _nativeLanguage;

  @override
  void notifyListeners() {
    if (_isDisposed) return;
    super.notifyListeners();
  }

  // ── Session ────────────────────────────────────────────────────────────────
  Future<void> startSession(String userId) async {
    final epoch = resetEpoch;
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      final created = await repository.createSession(userId: userId);
      if (isStale(epoch)) return;
      _session = created;
      _upsertSessionSummary(
        LexiSessionSummary(
          sessionId: _session!.sessionId,
          userId: userId,
          title: _session!.title ?? _buildSessionTitle(),
          createdAt: _session!.createdAt,
          updatedAt: _session!.updatedAt ?? DateTime.now(),
        ),
      );
      _messages.clear();
      _isLoadingMoreMessages = false;
      _hasMoreMessages = false;
      _nextMessageCursor = null;

      // Add Lexi's greeting
      _messages.add(
        LexiMessage(
          id: 'greeting',
          role: 'assistant',
          content: 'lexiChat.greetingMessage'.tr(),
          timestamp: DateTime.now(),
        ),
      );

      _isLoading = false;
      unawaited(syncSessions(userId));
      notifyListeners();
    } catch (e) {
      if (isStale(epoch)) return;
      _error = _isUnauthorizedError(e)
          ? UiText.key('errors.sessionExpired')
          : UiText.key('errors.sessionStartFailed');
      _isLoading = false;
      logError(_tag, 'Failed to start session: $e');
      notifyListeners();
    }
  }

  Future<void> createNewSession(String userId) async {
    await startSession(userId);
  }

  Future<void> restoreLatestSession(String userId) async {
    if (_isRestoringSession) return;
    final current = _session;
    if (current != null) {
      if (current.userId == userId) return;
      _clearConversation();
    }

    final epoch = resetEpoch;
    _isRestoringSession = true;
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      // Saved sessions come from local storage; a remote sync landing before
      // them would otherwise be overwritten by the stale local list.
      await _savedSessionsLoaded;
      if (isStale(epoch)) return;
      await _removeSessionsForOtherUsers(userId);

      // The session list and the shown session's messages are independent
      // requests, so they go out together: on web each one also pays a CORS
      // preflight to a server an ocean away, and doing them in series was most
      // of the time this page took to open.
      final sync = syncSessions(userId);
      if (_sessions.isNotEmpty) {
        final shown = _sessions.first;
        await selectSession(shown);
        await sync;
        if (isStale(epoch)) return;
        await _removeSessionsForOtherUsers(userId);
        final newest = _sessions.isEmpty ? null : _sessions.first;
        // Only jump when another device was active after this one last
        // looked; otherwise reopening an older conversation would be yanked
        // away from the learner a second after it appeared.
        if (newest != null &&
            newest.sessionId != shown.sessionId &&
            newest.updatedAt.isAfter(shown.updatedAt) &&
            _session?.sessionId == shown.sessionId &&
            !_isSending) {
          await selectSession(newest);
        }
      } else {
        await sync;
        if (isStale(epoch)) return;
        await _removeSessionsForOtherUsers(userId);
        if (_sessions.isNotEmpty) {
          await selectSession(_sessions.first);
        } else {
          await startSession(userId);
        }
      }
    } catch (e) {
      _error = UiText.key('errors.sessionStartFailed');
      _isLoading = false;
      logWarn(_tag, 'Failed to restore session: $e');
      notifyListeners();
    } finally {
      if (!isStale(epoch)) _isRestoringSession = false;
    }
  }

  Future<void> selectSession(LexiSessionSummary summary) async {
    final epoch = resetEpoch;
    _isLoading = true;
    _error = null;
    notifyListeners();

    var restoredFromCache = false;

    try {
      _session = LexiSession(
        sessionId: summary.sessionId,
        userId: summary.userId,
        createdAt: summary.createdAt,
        title: summary.title,
        updatedAt: summary.updatedAt,
        messageCount: summary.messageCount,
      );

      final cachedPage = await _getCachedFirstPage(summary);
      if (isStale(epoch)) return;
      if (cachedPage != null && cachedPage.messages.isNotEmpty) {
        _messages
          ..clear()
          ..addAll(cachedPage.messages);
        _hasMoreMessages = cachedPage.hasMore;
        _nextMessageCursor = cachedPage.nextCursor;
        _isLoading = false;
        restoredFromCache = true;
        notifyListeners();
      }

      final page = await repository.getMessagesPaged(
        sessionId: summary.sessionId,
        limit: _messagesPageSize,
      );
      if (isStale(epoch)) return;

      var loaded = page.messages;
      _hasMoreMessages = page.hasMore;
      _nextMessageCursor = page.nextCursor;

      if (loaded.isEmpty && summary.messageCount > 0) {
        // Fallback for older servers that don't support paged contract yet.
        loaded = await repository.getMessages(sessionId: summary.sessionId);
        if (isStale(epoch)) return;
        _hasMoreMessages = false;
        _nextMessageCursor = null;
      }

      _messages
        ..clear()
        ..addAll(loaded);

      await _cacheFirstPage(
        summary,
        messages: loaded,
        hasMore: _hasMoreMessages,
        nextCursor: _nextMessageCursor,
      );
      if (isStale(epoch)) return;

      if (loaded.isEmpty) {
        if (summary.messageCount > 0) {
          _error = UiText.key('lexiChat.historyUnavailable');
        }
        _messages.add(
          LexiMessage(
            id: 'greeting',
            role: 'assistant',
            content: 'lexiChat.greetingMessage'.tr(),
            timestamp: DateTime.now(),
          ),
        );
      }

      _touchSession(summary.sessionId);

      _isLoading = false;
      notifyListeners();
    } catch (e) {
      if (isStale(epoch)) return;
      if (_isMissingSessionError(e)) {
        _sessions.removeWhere((s) => s.sessionId == summary.sessionId);
        await _saveSessions();
        await startSession(summary.userId);
        _error = UiText.key('errors.sessionExpiredOnServer');
        return;
      }

      if (_isForbiddenSessionError(e)) {
        await _dropForbiddenSession(summary.sessionId);
        _isLoading = false;
        notifyListeners();
        return;
      }

      if (restoredFromCache) {
        _isLoading = false;
        notifyListeners();
        return;
      }

      _error = _isUnauthorizedError(e)
          ? UiText.key('errors.sessionExpired')
          : UiText.key('errors.loadFailed');
      logWarn(_tag, 'Failed to load session: $e');
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadOlderMessages() async {
    if (_session == null || _isLoadingMoreMessages || !_hasMoreMessages) return;

    final epoch = resetEpoch;
    final sessionId = _session!.sessionId;
    _isLoadingMoreMessages = true;
    notifyListeners();

    try {
      final page = await repository.getMessagesPaged(
        sessionId: sessionId,
        limit: _messagesPageSize,
        cursor: _nextMessageCursor,
      );
      if (isStale(epoch)) return;

      if (page.messages.isNotEmpty) {
        _messages.insertAll(0, page.messages);
        await _cacheCurrentMessages();
        if (isStale(epoch)) return;
      }
      _hasMoreMessages = page.hasMore;
      _nextMessageCursor = page.nextCursor;
    } catch (e) {
      if (isStale(epoch)) return;
      _error = UiText.key('errors.loadFailed');
      logWarn(_tag, 'Failed to load older messages: $e');
    } finally {
      if (!isStale(epoch)) {
        _isLoadingMoreMessages = false;
        notifyListeners();
      }
    }
  }

  Future<void> renameSession(String sessionId, String title) async {
    final idx = _sessions.indexWhere((s) => s.sessionId == sessionId);
    if (idx == -1) return;
    final epoch = resetEpoch;
    try {
      await repository.renameSession(sessionId: sessionId, title: title.trim());
    } catch (e) {
      if (isStale(epoch)) return;
      await _failSessionAction(sessionId, e, 'rename');
      return;
    }
    if (isStale(epoch)) return;
    final at = _sessions.indexWhere((s) => s.sessionId == sessionId);
    if (at != -1) {
      _sessions[at] = _sessions[at].copyWith(title: title.trim());
    }
    await _saveSessions();
    notifyListeners();
  }

  Future<void> deleteSession(String sessionId) async {
    final epoch = resetEpoch;
    try {
      await repository.deleteSession(sessionId: sessionId);
    } catch (e) {
      if (isStale(epoch)) return;
      // Already gone on the server is what the learner asked for.
      if (!_isMissingSessionError(e)) {
        await _failSessionAction(sessionId, e, 'delete');
        return;
      }
    }
    if (isStale(epoch)) return;
    _sessions.removeWhere((s) => s.sessionId == sessionId);
    if (_session?.sessionId == sessionId) _clearConversation();
    await _saveSessions();
    notifyListeners();
  }

  Future<void> _failSessionAction(
    String sessionId,
    Object error,
    String action,
  ) async {
    logWarn(_tag, 'Failed to $action session $sessionId: $error');
    if (_isForbiddenSessionError(error)) {
      await _dropForbiddenSession(sessionId);
    } else if (_isMissingSessionError(error)) {
      _sessions.removeWhere((s) => s.sessionId == sessionId);
      await _saveSessions();
      if (_session?.sessionId == sessionId) _clearConversation();
      _error = UiText.key('errors.sessionExpiredOnServer');
    } else {
      _error = _isUnauthorizedError(error)
          ? UiText.key('errors.sessionExpired')
          : UiText.key('errors.genericRetry');
    }
    notifyListeners();
  }

  Future<void> _dropForbiddenSession(String sessionId) async {
    _sessions.removeWhere((s) => s.sessionId == sessionId);
    await _saveSessions();
    if (_session?.sessionId == sessionId) _clearConversation();
    _error = UiText.key('errors.sessionOtherAccount');
  }

  void _clearConversation() {
    _session = null;
    _messages.clear();
    _isLoadingMoreMessages = false;
    _hasMoreMessages = false;
    _nextMessageCursor = null;
  }

  /// Drops everything that belongs to the signed-in learner. Called on sign-out
  /// and on an account switch, so the next learner starts from a blank chat.
  void reset() {
    bumpResetEpoch();
    _typingStageTimer?.cancel();
    _typingStageTimer = null;
    unawaited(_ttsPlayer.stop().catchError((_) {}));
    _clearConversation();
    _sessions.clear();
    _revealedCaptions.clear();
    _visualCards.clear();
    _visualizing.clear();
    _isLoading = false;
    _isSending = false;
    _isLoadingSessions = false;
    _isLexiThinking = false;
    _isLexiTyping = false;
    _isRestoringSession = false;
    _voiceTurnActive = false;
    _responseStateStartedAt = null;
    _error = null;
    _sendLimit = null;
    _streamFailure = null;
    _learnerLevel = 'B1';
    _nativeLanguage = 'vi';
    unawaited(_secureStorage.delete(key: _savedSessionsKey).catchError((_) {}));
    notifyListeners();
  }

  // ── Send Message ───────────────────────────────────────────────────────────
  Future<void> sendMessage(
    String text, {
    String? userId,
    bool recoveredSession = false,
    String? retryOfRequestId,
  }) async {
    if (text.trim().isEmpty || _isSending) return;

    final epoch = resetEpoch;
    final uid = userId ?? 'demo_user';
    if (_session == null) {
      await startSession(uid);
      if (isStale(epoch) || _session == null) return;
    }
    final sessionId = _session!.sessionId;
    // A fallback from /stream keeps the stream's id: it is the idempotency key, so
    // the server replays an answer the stream already stored instead of a new turn.
    final requestId = retryOfRequestId ?? _buildRequestId(uid, sessionId);

    // Optimistic: add user message immediately
    final userMsg = LexiMessage(
      id: requestId,
      role: 'user',
      content: text.trim(),
      timestamp: DateTime.now(),
      syncStatus: 'pending_sync',
      clientRequestId: requestId,
    );
    _messages.add(userMsg);
    _isSending = true;
    _beginLexiResponseState();
    _error = null;
    _sendLimit = null;
    _streamFailure = null;
    notifyListeners();

    try {
      final response = await repository.sendMessage(
        userId: uid,
        sessionId: sessionId,
        message: text.trim(),
        enableTts: _ttsEnabled,
        learnerLevel: _learnerLevel,
        nativeLanguage: _nativeLanguage,
        idempotencyKey: requestId,
      );
      if (isStale(epoch)) return;

      final idx = _messages.indexWhere((m) => m.id == requestId);
      if (idx != -1) {
        // The correction data describes what THIS message got wrong, so it
        // belongs on the user's own bubble (highlighted in place) as well as
        // on Lexi's reply — not only on the reply, whose prose may not even
        // repeat the original wrong phrase verbatim.
        _messages[idx] = _messages[idx].copyWith(
          syncStatus: 'synced',
          corrections: response.corrections,
        );
      }

      _messages.add(response);
      await _cacheCurrentMessages();
      if (isStale(epoch)) return;
      _touchSession(sessionId, messageDelta: 2);
      await _endLexiResponseState();
      if (isStale(epoch)) return;
      _isSending = false;
      notifyListeners();

      // Auto-play TTS if available
      if (_ttsEnabled && response.hasAudio) {
        await _playTtsAudio(response.audioBase64!);
      }
    } catch (e) {
      if (isStale(epoch)) return;
      await _endLexiResponseState();
      if (isStale(epoch)) return;
      _isSending = false;
      if (e is RateLimitFailure) {
        _rejectRateLimited(requestId, e);
        return;
      }
      if (_isUnauthorizedError(e)) {
        _error = UiText.key('errors.sessionExpired');
        logError(_tag, 'Send rejected as unauthorized: $e');
        notifyListeners();
        return;
      }
      if (isMessageTooLongError(e)) {
        _rejectTooLongMessage(requestId, e);
        return;
      }
      if (!recoveredSession && _isMissingSessionError(e)) {
        logWarn(
          _tag,
          'Session $sessionId missing on server; starting a new one',
        );
        _messages.removeWhere((m) => m.id == requestId);
        _sessions.removeWhere((s) => s.sessionId == sessionId);
        _session = null;
        await _saveSessions();
        notifyListeners();
        await sendMessage(text, userId: uid, recoveredSession: true);
        return;
      }
      _error = UiText.key('lexiChat.offlineQueued');
      logError(_tag, 'Send failed, message queued: $e');

      await _enqueuePendingLexiMessage(
        userId: uid,
        sessionId: sessionId,
        message: text.trim(),
        idempotencyKey: requestId,
      );
      await _cacheCurrentMessages();
      notifyListeners();
    }
  }

  /// Ends a voice turn that will never report `turn.done` (session ended or
  /// connection lost), so the chat does not stay locked in "sending".
  void abortVoiceTurn() {
    if (!_voiceTurnActive) return;
    _voiceTurnActive = false;
    _isSending = false;
    _messages.removeWhere(
      (message) => _isVoiceAssistantId(message.id) && message.content.isEmpty,
    );
    final last = _messages.lastOrNull;
    if (last != null && _isVoiceAssistantId(last.id)) {
      _finishVoiceReply(last.id);
    }
    notifyListeners();
  }

  void handleDuplexVoiceEvent(Map<String, dynamic> event) {
    final type = event['type'];
    final turnId = event['turn_id']?.toString();
    if (turnId == null) {
      if (type == 'voice.error' || type == 'connection.lost') {
        abortVoiceTurn();
      }
      return;
    }
    final userId = 'voice_user_$turnId';
    // The id the server stores the turn under, so a reload keeps it.
    final assistantId = 'voice-assistant-$turnId';
    if (type == 'stt.final') {
      final text = event['text']?.toString().trim() ?? '';
      if (text.isEmpty || _messages.any((message) => message.id == userId)) {
        return;
      }
      _messages.addAll([
        LexiMessage(
          id: userId,
          role: 'user',
          content: text,
          timestamp: DateTime.now(),
          heardUncertain: event['uncertain'] == true,
        ),
        LexiMessage(
          id: assistantId,
          role: 'assistant',
          content: '',
          timestamp: DateTime.now(),
          syncStatus: 'streaming',
        ),
      ]);
      _isSending = true;
      _voiceTurnActive = true;
      notifyListeners();
    } else if (type == 'llm.token') {
      final index = _messages.indexWhere(
        (message) => message.id == assistantId,
      );
      if (index >= 0) {
        _messages[index] = _messages[index].copyWith(
          content: '${_messages[index].content}${event['text'] ?? ''}',
        );
        notifyListeners();
      }
    } else if (type == 'turn.done') {
      _isSending = false;
      _voiceTurnActive = false;
      _finishVoiceReply(assistantId);
      if (_session != null) _touchSession(_session!.sessionId, messageDelta: 2);
      unawaited(_cacheCurrentMessages());
      notifyListeners();
    } else if (type == 'voice.error' || type == 'turn.cancelled') {
      _isSending = false;
      _voiceTurnActive = false;
      _messages.removeWhere(
        (message) => message.id == assistantId && message.content.isEmpty,
      );
      _finishVoiceReply(assistantId);
      _error = type == 'voice.error'
          ? const UiText.raw('Voice service is temporarily unavailable.')
          : null;
      notifyListeners();
    }
  }

  void _finishVoiceReply(String id) {
    final index = _messages.indexWhere((message) => message.id == id);
    if (index < 0) return;
    _messages[index] = _messages[index].copyWith(syncStatus: 'synced');
  }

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

  // ── Send Message (streaming / typewriter effect) ───────────────────────────

  /// Sends a message and shows the AI response word-by-word (typewriter effect).
  ///
  /// Works by:
  ///   1. Adding an optimistic user message.
  ///   2. Inserting a placeholder assistant message with [syncStatus] = 'streaming'.
  ///   3. Appending each [LexiStreamChunk] word to the placeholder's content.
  ///   4. Replacing the placeholder with the final [LexiMessage] on [LexiStreamDone].
  ///   5. Falling back to the regular [sendMessage] on streaming errors.
  Future<void> sendMessageStreaming(String text, {String? userId}) async {
    if (text.trim().isEmpty || _isSending) return;

    final epoch = resetEpoch;
    final uid = userId ?? 'demo_user';
    if (_session == null) {
      await startSession(uid);
      if (isStale(epoch) || _session == null) return;
    }
    final sessionId = _session!.sessionId;
    final requestId = _buildRequestId(uid, sessionId);
    final placeholderId = 'stream_$requestId';

    // Optimistic: user message
    final userMsg = LexiMessage(
      id: requestId,
      role: 'user',
      content: text.trim(),
      timestamp: DateTime.now(),
      syncStatus: 'pending_sync',
      clientRequestId: requestId,
    );
    _messages.add(userMsg);

    // Streaming placeholder for the assistant response
    _messages.add(
      LexiMessage(
        id: placeholderId,
        role: 'assistant',
        content: '',
        timestamp: DateTime.now(),
        syncStatus: 'streaming',
      ),
    );

    _isSending = true;
    _isLexiThinking = true;
    _isLexiTyping = false;
    _error = null;
    _sendLimit = null;
    _streamFailure = null;
    notifyListeners();

    var receivedDone = false;
    var accepted = false;

    try {
      await for (final event in repository.sendMessageStream(
        userId: uid,
        sessionId: sessionId,
        message: text.trim(),
        enableTts: _ttsEnabled,
        learnerLevel: _learnerLevel,
        nativeLanguage: _nativeLanguage,
        idempotencyKey: requestId,
      )) {
        // A reset ends the turn: leaving the loop cancels the stream, so
        // nothing more is appended and no reply audio is played.
        if (isStale(epoch)) return;
        switch (event) {
          case LexiStreamAccepted():
            accepted = true;

          case LexiStreamThinking():
            _isLexiThinking = true;
            _isLexiTyping = false;
            notifyListeners();

          case LexiStreamChunk(:final text):
            _isLexiThinking = false;
            _isLexiTyping = true;
            final idx = _messages.indexWhere((m) => m.id == placeholderId);
            if (idx != -1) {
              _messages[idx] = _messages[idx].copyWith(
                content: _messages[idx].content + text,
              );
              notifyListeners();
            }

          case LexiStreamDone(
            :final messageId,
            :final fullText,
            :final corrections,
            :final linkedConcepts,
            :final conceptLabels,
            :final suggestedPractice,
            :final suggestedCourses,
            :final nativeHint,
            :final scores,
            :final audioBase64,
          ):
            receivedDone = true;
            final idx = _messages.indexWhere((m) => m.id == placeholderId);
            if (idx != -1) {
              final accumulated = _messages[idx].content.trim();
              final serverText = fullText?.trim() ?? '';
              // Prefer server-sanitized text (strips <think> blocks, properly formatted).
              // Fall back to raw accumulated chunks only when server text is absent.
              final finalContent = serverText.isNotEmpty
                  ? serverText
                  : (accumulated.isNotEmpty
                        ? accumulated
                        : 'lexiChat.wentQuiet'.tr());
              _messages[idx] = LexiMessage(
                id: messageId.isNotEmpty ? messageId : placeholderId,
                role: 'assistant',
                content: finalContent,
                timestamp: DateTime.now(),
                audioBase64: audioBase64,
                corrections: corrections,
                linkedConcepts: linkedConcepts,
                conceptLabels: conceptLabels,
                suggestedPractice: suggestedPractice,
                suggestedCourses: suggestedCourses,
                nativeHint: nativeHint,
                scores: scores,
                syncStatus: 'synced',
              );
            }

            // Mark user message as synced, and carry corrections onto it too
            // (see the non-streaming path for why: they describe what THIS
            // message got wrong, so they belong on the user's own bubble).
            final userIdx = _messages.indexWhere((m) => m.id == requestId);
            if (userIdx != -1) {
              _messages[userIdx] = _messages[userIdx].copyWith(
                syncStatus: 'synced',
                corrections: corrections,
              );
            }

            await _cacheCurrentMessages();
            if (isStale(epoch)) return;
            _touchSession(sessionId, messageDelta: 2);
            _isLexiThinking = false;
            _isLexiTyping = false;
            _isSending = false;
            notifyListeners();

            if (_ttsEnabled && audioBase64 != null && audioBase64.isNotEmpty) {
              await _playTtsAudio(audioBase64);
            }
          // storyContext is returned by the server for context continuity; no local storage needed.
          case LexiStreamError(:final error):
            // The server answered 200 and charged the turn: never resend it.
            logError(_tag, 'sendMessageStreaming error event: $error');
            await _handleIncompleteStream(
              text: text,
              userId: uid,
              sessionId: sessionId,
              requestId: requestId,
              placeholderId: placeholderId,
              accepted: true,
            );
            return;
        }
      }

      if (isStale(epoch)) return;
      if (!receivedDone) {
        await _handleIncompleteStream(
          text: text,
          userId: uid,
          sessionId: sessionId,
          requestId: requestId,
          placeholderId: placeholderId,
          accepted: accepted,
        );
      }
    } catch (e) {
      if (isStale(epoch)) return;
      if (e is RateLimitFailure) {
        _messages.removeWhere((m) => m.id == placeholderId);
        _isLexiThinking = false;
        _isLexiTyping = false;
        _isSending = false;
        _rejectRateLimited(requestId, e);
        return;
      }
      logError(_tag, 'sendMessageStreaming exception: $e');
      if (accepted) {
        await _handleIncompleteStream(
          text: text,
          userId: uid,
          sessionId: sessionId,
          requestId: requestId,
          placeholderId: placeholderId,
          accepted: true,
        );
        return;
      }
      await _retryNonStreamingSend(
        text: text,
        userId: uid,
        requestId: requestId,
        placeholderId: placeholderId,
        reason: e.toString(),
      );
    }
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

  Future<void> sendVoiceMessage(String audioBase64, {String? userId}) async {
    if (_isSending) return;

    final epoch = resetEpoch;
    final uid = userId ?? 'demo_user';
    if (_session == null) {
      await startSession(uid);
      if (isStale(epoch) || _session == null) return;
    }
    final sessionId = _session!.sessionId;

    _isSending = true;
    _beginLexiResponseState();
    _error = null;

    // Show recording indicator
    _messages.add(
      LexiMessage(
        id: 'voice_${DateTime.now().millisecondsSinceEpoch}',
        role: 'user',
        content: 'lexiChat.voiceMessagePlaceholder'.tr(),
        timestamp: DateTime.now(),
      ),
    );
    notifyListeners();

    try {
      final response = await repository.sendMessage(
        userId: uid,
        sessionId: sessionId,
        message: 'voice_input',
        inputType: 'voice',
        audioBase64: audioBase64,
        enableTts: _ttsEnabled,
        learnerLevel: _learnerLevel,
        nativeLanguage: _nativeLanguage,
      );
      if (isStale(epoch)) return;

      _messages.add(response);
      await _cacheCurrentMessages();
      if (isStale(epoch)) return;
      _touchSession(sessionId, messageDelta: 2);
      await _endLexiResponseState();
      if (isStale(epoch)) return;
      _isSending = false;
      notifyListeners();

      if (_ttsEnabled && response.hasAudio) {
        await _playTtsAudio(response.audioBase64!);
      }
    } catch (e) {
      if (isStale(epoch)) return;
      await _endLexiResponseState();
      if (isStale(epoch)) return;
      _isSending = false;
      if (e is RateLimitFailure) _sendLimit = e;
      _error = e is RateLimitFailure
          ? UiText.failure(e)
          : _isUnauthorizedError(e)
          ? UiText.key('errors.sessionExpired')
          : UiText.key('lexiChat.voiceProcessingFailed');
      logError(_tag, 'Voice processing failed: $e');
      notifyListeners();
    }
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
      final remaining = _minResponseIndicatorDuration - elapsed;
      if (remaining > Duration.zero) {
        await Future<void>.delayed(remaining);
      }
    }

    _typingStageTimer?.cancel();
    _isLexiThinking = false;
    _isLexiTyping = false;
    _responseStateStartedAt = null;
  }

  // ── TTS Playback ──────────────────────────────────────────────────────────
  Future<void> _playTtsAudio(String base64Audio) async {
    if (_audioMuted) return;
    final epoch = resetEpoch;
    Directory? audioDirectory;
    try {
      final bytes = base64Decode(base64Audio);
      if (kIsWeb) {
        final uri = Uri.dataFromBytes(bytes, mimeType: 'audio/mpeg');
        await _ttsPlayer.setUrl(uri.toString());
      } else {
        // Native decoders need a file URL; AVPlayer cannot open data URLs.
        final temporaryDirectory = await getTemporaryDirectory();
        audioDirectory = await temporaryDirectory.createTemp('lexi_tts_');
        final audioFile = File('${audioDirectory.path}/reply.mp3');
        await audioFile.writeAsBytes(bytes, flush: true);
        if (_audioMuted || isStale(epoch) || _isDisposed) return;
        await _ttsPlayer.setFilePath(audioFile.path);
      }
      await _ttsPlayer.setSpeed(_ttsSpeed);
      if (_audioMuted || isStale(epoch)) return;
      PodcastAudioHandler.pauseBackgroundPlayback();
      await prepareSpokenAudioSession();
      if (_audioMuted || isStale(epoch)) return;
      await _ttsPlayer.play();
    } catch (e) {
      logWarn(_tag, 'TTS playback failed: $e');
    } finally {
      // play() completes on finish or stop, so the decoder is done with it.
      if (audioDirectory != null) {
        try {
          await audioDirectory.delete(recursive: true);
        } catch (e) {
          logWarn(_tag, 'TTS temporary audio cleanup failed: $e');
        }
      }
    }
  }

  bool _audioMuted = false;

  @visibleForTesting
  bool get audioMuted => _audioMuted;

  /// Silences Lexi without touching the TTS on/off preference, and drops any
  /// reply audio that arrives later — the learner has left the chat.
  Future<void> stopSpeaking() {
    _audioMuted = true;
    return _ttsPlayer.stop();
  }

  /// Lets replies speak again once the chat is back on screen.
  void resumeSpeaking() => _audioMuted = false;

  /// Replay audio of a specific message.
  Future<void> replayAudio(LexiMessage message) async {
    if (message.hasAudio) {
      await _playTtsAudio(message.audioBase64!);
    }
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

  // ── Settings ──────────────────────────────────────────────────────────────
  void toggleTts() {
    _ttsExplicitlySet = true;
    _ttsEnabled = !_ttsEnabled;
    if (!_ttsEnabled) {
      _ttsPlayer.stop();
    }
    notifyListeners();
  }

  /// Defaults Lexi's TTS to the app-wide Sound setting so a user who muted
  /// sound globally isn't surprised by Lexi speaking anyway. Only applies
  /// before the user has explicitly toggled Lexi's own TTS button — once
  /// they have, their in-chat choice always wins.
  void syncTtsWithGlobalSound(bool soundEnabled) {
    if (_ttsExplicitlySet || _ttsEnabled == soundEnabled) return;
    _ttsEnabled = soundEnabled;
    if (!_ttsEnabled) {
      _ttsPlayer.stop();
    }
    notifyListeners();
  }

  Future<void> cycleTtsSpeed() async {
    if (_ttsSpeed == 1.0) {
      _ttsSpeed = 1.25;
    } else if (_ttsSpeed == 1.25) {
      _ttsSpeed = 1.5;
    } else if (_ttsSpeed == 1.5) {
      _ttsSpeed = 0.75;
    } else {
      _ttsSpeed = 1.0;
    }
    await _ttsPlayer.setSpeed(_ttsSpeed);
    notifyListeners();
  }

  void setLearnerLevel(String level) {
    _learnerLevel = level;
    notifyListeners();
  }

  void setNativeLanguage(String language) {
    if (language.isEmpty || language == _nativeLanguage) return;
    _nativeLanguage = language;
    notifyListeners();
  }

  // ── Cleanup ───────────────────────────────────────────────────────────────
  void clearError() {
    _error = null;
    notifyListeners();
  }

  @override
  void dispose() {
    _isDisposed = true;
    _syncQueueSub?.cancel();
    _syncRejectSub?.cancel();
    _typingStageTimer?.cancel();
    _ttsPlayer.dispose();
    super.dispose();
  }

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
    unawaited(_saveSessions());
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
    unawaited(_saveSessions());
  }

  Future<void> syncSessions(String userId) async {
    final epoch = resetEpoch;
    try {
      final remote = await repository.getSessions(userId: userId);
      if (remote.isEmpty || isStale(epoch)) return;

      _sessions
        ..clear()
        ..addAll(
          remote.map(
            (s) => LexiSessionSummary(
              sessionId: s.sessionId,
              userId: s.userId,
              title: s.title ?? 'Lexi Chat',
              createdAt: s.createdAt,
              updatedAt: s.updatedAt ?? s.createdAt,
              messageCount: s.messageCount ?? 0,
            ),
          ),
        );
      await _saveSessions();
      notifyListeners();
    } catch (e) {
      logWarn(_tag, 'syncSessions failed: $e');
    }
  }

  Future<void> _removeSessionsForOtherUsers(String userId) async {
    final before = _sessions.length;
    _sessions.removeWhere((s) => s.userId != userId);
    if (_sessions.length != before) {
      await _saveSessions();
      notifyListeners();
    }
  }

  Future<void> _loadSavedSessions() async {
    if (_isDisposed) return;
    _isLoadingSessions = true;
    notifyListeners();

    try {
      final rawString = await _secureStorage.read(key: _savedSessionsKey);
      if (rawString == null || rawString.isEmpty) {
        if (_isDisposed) return;
        _isLoadingSessions = false;
        notifyListeners();
        return;
      }
      final raw = (jsonDecode(rawString) as List).cast<dynamic>();
      _sessions
        ..clear()
        ..addAll(
          raw
              .map(
                (e) =>
                    LexiSessionSummary.fromJson(Map<String, dynamic>.from(e)),
              )
              .toList(),
        );
    } catch (e) {
      logWarn(_tag, 'Failed to load saved Lexi sessions: $e');
    }

    if (_isDisposed) return;
    _isLoadingSessions = false;
    notifyListeners();
  }

  Future<void> _saveSessions() async {
    try {
      final raw = jsonEncode(_sessions.map((e) => e.toJson()).toList());
      await _secureStorage.write(key: _savedSessionsKey, value: raw);
    } catch (e) {
      logWarn(_tag, 'Failed to save Lexi sessions: $e');
    }
  }

  String _chatFirstPageCacheKey(String sessionId) =>
      'chat:session:$sessionId:page:first';

  Future<_CachedChatPage?> _getCachedFirstPage(
    LexiSessionSummary summary,
  ) async {
    final raw = await _encryptedCache.getMap(
      userScope: summary.userId,
      namespace: _chatNamespace,
      key: _chatFirstPageCacheKey(summary.sessionId),
      enforceTtl: true,
    );
    if (raw == null) return null;
    return _CachedChatPage.fromJson(raw);
  }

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
      namespace: _chatNamespace,
      key: _chatFirstPageCacheKey(summary.sessionId),
      value: payload,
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
