import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/core/utils/chat_input_limit.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'dart:convert';

import '../../domain/entities/story.dart';
import '../../domain/entities/topic_session.dart';
import '../../domain/entities/topic_stream_event.dart';
import '../../domain/repositories/story_repository.dart';

/// State management for Story/Topic-based conversation
class StoryProvider extends ChangeNotifier with ResetEpoch {
  final StoryRepository repository;
  static const String _recentTopicsKey = 'recent_topic_ids';
  static const String _topicSessionPrefix = 'topic_session_';

  StoryProvider({required this.repository}) {
    loadRecentlyUsed();
  }

  // Stories state
  List<StoryListItem> _stories = [];
  List<StoryListItem> _recentlyUsed = [];
  List<String> _categories = [];
  Story? _currentStoryDetails;
  bool _isLoading = false;
  bool _isWarming = false;
  String? _error;

  // Filters
  String? _filterCategory;
  DifficultyLevel? _filterDifficulty;

  // Topic session state
  TopicSession? _currentSession;
  List<TopicChatMessage> _messages = [];
  bool _isSendingMessage = false;
  int _openConversation = 0;
  bool _isLoadingMoreMessages = false;
  bool _hasMoreMessages = true;
  String? _nextMessageCursor;
  final int _messagesPageSize = 20;
  UiText? _sessionError;
  RateLimitFailure? _sendLimit;
  int _mistakesSavedThisSession = 0;
  int _wordsSavedThisSession = 0;

  // Getters
  List<StoryListItem> get stories => _stories;
  List<StoryListItem> get recentlyUsed => _recentlyUsed;
  List<String> get categories => _categories;
  Story? get currentStoryDetails => _currentStoryDetails;
  bool get isLoading => _isLoading;
  bool get isWarming => _isWarming;
  String? get error => _error;
  String? get filterCategory => _filterCategory;
  DifficultyLevel? get filterDifficulty => _filterDifficulty;
  TopicSession? get currentSession => _currentSession;
  List<TopicChatMessage> get messages => _messages;
  bool get isSendingMessage => _isSendingMessage;
  bool get isLoadingMoreMessages => _isLoadingMoreMessages;
  bool get hasMoreMessages => _hasMoreMessages;
  String? get sessionError => _sessionError?.resolve();

  /// Set when the last send was refused with a 429; shown above the input.
  String? get sendLimitText =>
      _sendLimit == null ? null : UiText.failure(_sendLimit!).resolve();
  bool get sendLimitOffersPremium => _sendLimit is FreeChatLimitFailure;

  void dismissSendLimit() {
    if (_sendLimit == null) return;
    _sendLimit = null;
    notifyListeners();
  }

  bool get hasActiveSession => _currentSession != null;
  int get mistakesSavedThisSession => _mistakesSavedThisSession;
  int get wordsSavedThisSession => _wordsSavedThisSession;

  /// Called when the learner saves a correction card into the Mistake
  /// Notebook — tracked so the end-of-session summary can show it.
  void recordMistakeSaved() {
    _mistakesSavedThisSession++;
    notifyListeners();
  }

  /// Called when the learner saves a vocabulary hint card as a new word.
  void recordWordSaved() {
    _wordsSavedThisSession++;
    notifyListeners();
  }

  /// Get filtered stories based on current filters
  List<StoryListItem> get filteredStories {
    var result = _stories;

    if (_filterCategory != null) {
      result = result.where((s) => s.category == _filterCategory).toList();
    }

    if (_filterDifficulty != null) {
      result = result
          .where((s) => s.difficultyLevel == _filterDifficulty)
          .toList();
    }

    return result;
  }

  /// Load all stories
  Future<void> loadStories({
    String? category,
    DifficultyLevel? difficultyLevel,
  }) async {
    _isLoading = true;
    _error = null;
    notifyListeners();

    final result = await repository.getStories(
      category: category,
      difficultyLevel: difficultyLevel,
    );

    result.fold(
      (failure) {
        _error = userErrorText(failure);
        _isLoading = false;
        notifyListeners();
      },
      (stories) {
        _stories = stories;
        _isLoading = false;

        // Sync full story data for recently used if needed
        _syncRecentlyUsedWithStories();

        notifyListeners();
      },
    );
  }

  /// Load categories
  Future<void> loadCategories() async {
    final result = await repository.getCategories();
    result.fold(
      (failure) => debugPrint('Failed to load categories: ${failure.message}'),
      (categories) {
        _categories = categories;
        notifyListeners();
      },
    );
  }

  /// Set filter
  void setFilter({String? category, DifficultyLevel? difficultyLevel}) {
    _filterCategory = category;
    _filterDifficulty = difficultyLevel;
    notifyListeners();
  }

  /// Clear filters
  void clearFilters() {
    _filterCategory = null;
    _filterDifficulty = null;
    notifyListeners();
  }

  /// Load story details
  Future<void> loadStoryDetails(String storyId) async {
    _isLoading = true;
    _error = null;
    notifyListeners();

    final result = await repository.getStoryDetails(storyId);

    result.fold(
      (failure) {
        _error = userErrorText(failure);
        _isLoading = false;
        notifyListeners();
      },
      (story) {
        _currentStoryDetails = story;
        _isLoading = false;
        notifyListeners();
      },
    );
  }

  /// Warm topic cache
  Future<bool> warmTopicCache({
    required String storyId,
    required String userId,
  }) async {
    _isWarming = true;
    _error = null;
    notifyListeners();

    final result = await repository.warmTopicCache(
      storyId: storyId,
      userId: userId,
    );

    return result.fold(
      (failure) {
        _error = userErrorText(failure);
        _isWarming = false;
        notifyListeners();
        return false;
      },
      (success) {
        _isWarming = false;
        notifyListeners();
        return true;
      },
    );
  }

  /// Pre-warm top 3 recently used topics
  Future<void> preWarmRecents(String userId) async {
    if (_recentlyUsed.isEmpty) return;

    final toWarm = _recentlyUsed.take(3).toList();
    for (var story in toWarm) {
      // Best effort warming, don't block or show loading
      repository.warmTopicCache(storyId: story.storyId, userId: userId);
    }
  }

  /// Start a new topic session
  Future<bool> startTopicSession({
    required String userId,
    required String storyId,
    String? sessionTitle,
    String preferredLlm = 'tracecag',
  }) async {
    // Clear previous session state
    clearActiveSession();

    final epoch = resetEpoch;
    _isLoading = true;
    _sessionError = null;
    notifyListeners();

    final result = await repository.startTopicSession(
      userId: userId,
      storyId: storyId,
      sessionTitle: sessionTitle,
      preferredLlm: preferredLlm,
    );
    if (isStale(epoch)) return false;

    return result.fold(
      (failure) {
        _sessionError = UiText.failure(failure);
        _isLoading = false;
        notifyListeners();
        return false;
      },
      (session) {
        _currentSession = session;

        // Add to recently used
        final story = _stories.firstWhere(
          (s) => s.storyId == storyId,
          orElse: () => session.story,
        );
        _addToRecentlyUsed(story);

        _messages = [
          // Add opening message as AI message
          TopicChatMessage(
            id: 'opening_${session.sessionId}',
            sessionId: session.sessionId,
            content: session.openingMessage,
            isUser: false,
            timestamp: session.createdAt,
          ),
        ];
        _hasMoreMessages = false;
        _nextMessageCursor = null;
        _isLoadingMoreMessages = false;
        _isLoading = false;
        _saveTopicSession(storyId, session);
        notifyListeners();
        return true;
      },
    );
  }

  /// Restore an existing topic session for [storyId], or start a new one.
  ///
  /// On success the provider state is ready for the chat page.
  Future<bool> restoreOrStartTopicSession({
    required String userId,
    required String storyId,
    String? sessionTitle,
    String preferredLlm = 'tracecag',
  }) async {
    final epoch = resetEpoch;
    final saved = await _loadSavedTopicSession(storyId);
    if (isStale(epoch)) return false;

    if (saved != null) {
      _isLoading = true;
      _sessionError = null;
      notifyListeners();

      final result = await repository.getTopicMessagesPaged(
        saved.sessionId,
        limit: _messagesPageSize,
      );
      if (isStale(epoch)) return false;

      final failure = result.fold((f) => f, (_) => null);
      if (failure != null && !_isSessionGone(failure)) {
        // Offline or a server fault: the conversation is still there.
        _sessionError = UiText.failure(failure);
        _isLoading = false;
        notifyListeners();
        return false;
      }

      final restored = result.fold((_) => false, (page) {
        _leaveConversation();
        _currentSession = saved;
        _messages = page.messages.isNotEmpty
            ? page.messages
            : [
                TopicChatMessage(
                  id: 'opening_${saved.sessionId}',
                  sessionId: saved.sessionId,
                  content: saved.openingMessage,
                  isUser: false,
                  timestamp: saved.createdAt,
                ),
              ];
        _hasMoreMessages = page.hasMore;
        _nextMessageCursor = page.nextCursor;
        _isLoadingMoreMessages = false;
        _isLoading = false;
        _mistakesSavedThisSession = 0;
        _wordsSavedThisSession = 0;
        notifyListeners();
        return true;
      });

      if (restored) return true;

      // The server no longer has it, or it is not ours: discard stale cache
      _isLoading = false;
      _clearSavedTopicSession(storyId);
      notifyListeners();
    }

    return startTopicSession(
      userId: userId,
      storyId: storyId,
      sessionTitle: sessionTitle,
      preferredLlm: preferredLlm,
    );
  }

  /// Sign-out / account switch: the story catalogue stays, everything the
  /// learner did goes. Their recent topics are stored per user and reload.
  void reset() {
    bumpResetEpoch();
    _recentlyUsed = [];
    _currentStoryDetails = null;
    _isLoading = false;
    _isWarming = false;
    _error = null;
    _isSendingMessage = false;
    _wordsSavedThisSession = 0;
    clearActiveSession();
  }

  static bool _isSessionGone(Failure failure) =>
      failure is NotFoundFailure ||
      failure is PermissionFailure ||
      RegExp(r'status 40[34]\b').hasMatch(failure.message);

  /// A reply still on its way belongs to the conversation being left.
  void _leaveConversation() {
    _openConversation++;
    _isSendingMessage = false;
  }

  /// Clear the active topic session
  void clearActiveSession() {
    _leaveConversation();
    _currentSession = null;
    _messages = [];
    _isLoadingMoreMessages = false;
    _hasMoreMessages = true;
    _nextMessageCursor = null;
    _sessionError = null;
    _sendLimit = null;
    _mistakesSavedThisSession = 0;
    _wordsSavedThisSession = 0;
    notifyListeners();
  }

  /// Sends a message and fills the AI bubble from the SSE stream.
  ///
  /// Never re-sends on its own. The server emits `error` before any chunk and
  /// saves the turn only after the last chunk, so a turn that ends without
  /// `done` and without content was not saved: both bubbles are removed and
  /// the learner may send again. Once content arrived it may have been saved,
  /// so it is kept and only the error is shown; a re-send could duplicate it.
  Future<bool> sendMessageStreaming({
    required String userId,
    required String message,
  }) async {
    if (_isSendingMessage) return false;
    if (_currentSession == null) {
      _sessionError = UiText.key('errors.noActiveSession');
      notifyListeners();
      return false;
    }

    final epoch = resetEpoch;
    final conversation = _openConversation;
    bool left() => isStale(epoch) || conversation != _openConversation;
    final sessionId = _currentSession!.sessionId;
    final requestId = 'user_${DateTime.now().millisecondsSinceEpoch}';
    final placeholderId = 'ai_${DateTime.now().millisecondsSinceEpoch}';

    _isSendingMessage = true;
    _sessionError = null;
    _sendLimit = null;
    notifyListeners();

    _messages.add(
      TopicChatMessage(
        id: requestId,
        sessionId: sessionId,
        content: message,
        isUser: true,
        timestamp: DateTime.now(),
      ),
    );
    _messages.add(
      TopicChatMessage(
        id: placeholderId,
        sessionId: sessionId,
        content: '',
        isUser: false,
        timestamp: DateTime.now(),
      ),
    );
    notifyListeners();

    var receivedDone = false;

    try {
      await for (final event in repository.sendTopicMessageStream(
        sessionId: sessionId,
        userId: userId,
        message: message,
      )) {
        if (isStale(epoch)) return false;
        // Read to the end all the same: the server saves the turn after the
        // last chunk, and it is there when the learner comes back.
        if (left()) continue;
        switch (event) {
          case TopicStreamThinking():
            break;

          case TopicStreamChunk(:final text):
            final idx = _messages.indexWhere((m) => m.id == placeholderId);
            if (idx != -1) {
              _messages[idx] = _messages[idx].copyWith(
                content: _messages[idx].content + text,
              );
              notifyListeners();
            }

          case TopicStreamDone(:final response):
            receivedDone = true;
            final idx = _messages.indexWhere((m) => m.id == placeholderId);
            if (idx != -1) {
              _messages[idx] = TopicChatMessage(
                id: response.messageId,
                sessionId: sessionId,
                content: response.response,
                isUser: false,
                timestamp: DateTime.now(),
                hints: response.educationalHints,
                llmMetadata: response.llmMetadata,
              );
            }

          case TopicStreamError(:final error):
            return _failSend(error, requestId, placeholderId);
        }
      }

      if (left()) return false;
      if (!receivedDone) {
        return _failSend(
          'stream closed without done',
          requestId,
          placeholderId,
        );
      }
    } catch (e) {
      if (left()) return false;
      return _failSend(e, requestId, placeholderId);
    }

    _isSendingMessage = false;
    notifyListeners();
    return true;
  }

  bool _isUnauthorizedError(Object error) {
    final normalized = error.toString().toLowerCase();
    return normalized.contains('unauthorized') || normalized.contains('401');
  }

  bool _failSend(Object error, String requestId, String placeholderId) {
    debugPrint('[StoryProvider] send failed: $error');
    final idx = _messages.indexWhere((m) => m.id == placeholderId);
    if (idx == -1 || _messages[idx].content.trim().isEmpty) {
      _messages.removeWhere((m) => m.id == requestId || m.id == placeholderId);
    }
    _sendLimit = error is RateLimitFailure ? error : null;
    _sessionError = _sendErrorText(error);
    _isSendingMessage = false;
    notifyListeners();
    return false;
  }

  UiText _sendErrorText(Object error) {
    if (_isUnauthorizedError(error)) return UiText.key('errors.sessionExpired');
    if (isMessageTooLongError(error)) return messageTooLongText();
    if (error is RateLimitFailure) return UiText.failure(error);
    if (error.toString().contains('429')) {
      return UiText.key('errors.rateLimited');
    }
    return UiText.key('errors.genericRetry');
  }

  /// Load existing session messages
  Future<void> loadSessionMessages(String sessionId) async {
    final epoch = resetEpoch;
    _isLoading = true;
    _sessionError = null;
    notifyListeners();

    final result = await repository.getTopicMessagesPaged(
      sessionId,
      limit: _messagesPageSize,
    );
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        // Fallback to legacy full-history endpoint.
        repository.getTopicMessages(sessionId).then((legacy) {
          if (isStale(epoch)) return;
          legacy.fold(
            (legacyFailure) {
              _sessionError = UiText.raw(legacyFailure.message);
              _isLoading = false;
              notifyListeners();
            },
            (messages) {
              _messages = messages;
              _hasMoreMessages = false;
              _nextMessageCursor = null;
              _isLoading = false;
              notifyListeners();
            },
          );
        });
      },
      (page) {
        _messages = page.messages;
        _hasMoreMessages = page.hasMore;
        _nextMessageCursor = page.nextCursor;
        _isLoading = false;
        notifyListeners();
      },
    );
  }

  Future<void> loadOlderMessages() async {
    if (_currentSession == null ||
        _isLoadingMoreMessages ||
        !_hasMoreMessages) {
      return;
    }

    final epoch = resetEpoch;
    _isLoadingMoreMessages = true;
    notifyListeners();

    final result = await repository.getTopicMessagesPaged(
      _currentSession!.sessionId,
      limit: _messagesPageSize,
      cursor: _nextMessageCursor,
    );
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        _sessionError = UiText.failure(failure);
        _isLoadingMoreMessages = false;
        notifyListeners();
      },
      (page) {
        if (page.messages.isNotEmpty) {
          _messages.insertAll(0, page.messages);
        }
        _hasMoreMessages = page.hasMore;
        _nextMessageCursor = page.nextCursor;
        _isLoadingMoreMessages = false;
        notifyListeners();
      },
    );
  }

  /// End the current session
  void endSession() {
    _leaveConversation();
    _currentSession = null;
    _messages = [];
    _currentStoryDetails = null;
    _sessionError = null;
    _mistakesSavedThisSession = 0;
    _wordsSavedThisSession = 0;
    notifyListeners();
  }

  void _addToRecentlyUsed(StoryListItem story) {
    _recentlyUsed.removeWhere((s) => s.storyId == story.storyId);
    _recentlyUsed.insert(0, story);
    if (_recentlyUsed.length > 5) {
      _recentlyUsed = _recentlyUsed.sublist(0, 5);
    }
    _saveRecentlyUsed();
    notifyListeners();
  }

  /// Check LLM health
  Future<Map<String, dynamic>?> checkLlmHealth() async {
    final result = await repository.checkLlmHealth();
    return result.fold((failure) => null, (health) => health);
  }

  Future<void> _saveTopicSession(String storyId, TopicSession session) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
        await UserScopeService.scopedKey('$_topicSessionPrefix$storyId'),
        jsonEncode(session.toCacheJson()),
      );
    } catch (e) {
      debugPrint('Error saving topic session: $e');
    }
  }

  Future<TopicSession?> _loadSavedTopicSession(String storyId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(
        await UserScopeService.scopedKey('$_topicSessionPrefix$storyId'),
      );
      if (raw == null) return null;
      return TopicSession.fromCacheJson(
        jsonDecode(raw) as Map<String, dynamic>,
      );
    } catch (e) {
      debugPrint('Error loading saved topic session: $e');
      return null;
    }
  }

  Future<void> _clearSavedTopicSession(String storyId) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove(
        await UserScopeService.scopedKey('$_topicSessionPrefix$storyId'),
      );
    } catch (e) {
      debugPrint('Error clearing saved topic session: $e');
    }
  }

  Future<void> _saveRecentlyUsed() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final ids = _recentlyUsed.map((s) => s.storyId).toList();
      await prefs.setStringList(
        await UserScopeService.scopedKey(_recentTopicsKey),
        ids,
      );

      // Also cache full JSON for quick boot
      final jsonList = _recentlyUsed
          .map((s) => jsonEncode(s.toCacheJson()))
          .toList();
      await prefs.setStringList(
        await UserScopeService.scopedKey('${_recentTopicsKey}_data'),
        jsonList,
      );
    } catch (e) {
      debugPrint('Error saving recent topics: $e');
    }
  }

  Future<void> loadRecentlyUsed() async {
    final epoch = resetEpoch;
    try {
      final prefs = await SharedPreferences.getInstance();
      final jsonList = prefs.getStringList(
        await UserScopeService.scopedKey('${_recentTopicsKey}_data'),
      );
      if (isStale(epoch)) return;

      if (jsonList != null) {
        _recentlyUsed = jsonList
            .map(
              (s) => StoryListItem.fromCacheJson(
                jsonDecode(s) as Map<String, dynamic>,
              ),
            )
            .toList();
        notifyListeners();
      }
    } catch (e) {
      debugPrint('Error loading recent topics: $e');
    }
  }

  void _syncRecentlyUsedWithStories() {
    if (_recentlyUsed.isEmpty || _stories.isEmpty) return;

    for (int i = 0; i < _recentlyUsed.length; i++) {
      try {
        final fullStory = _stories.firstWhere(
          (s) => s.storyId == _recentlyUsed[i].storyId,
        );
        _recentlyUsed[i] = fullStory;
      } catch (_) {
        // Keep existing if not found in current list
      }
    }
  }
}
