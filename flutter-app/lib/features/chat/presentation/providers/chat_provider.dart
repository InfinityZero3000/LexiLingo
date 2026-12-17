import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import '../../domain/entities/chat_message.dart';
import '../../domain/entities/chat_session.dart';
import '../../domain/repositories/chat_repository.dart';
import '../../domain/usecases/create_session_usecase.dart';
import '../../domain/usecases/get_chat_history_usecase.dart';
import '../../domain/usecases/get_paged_chat_history_usecase.dart';
import '../../domain/usecases/get_sessions_usecase.dart';
import '../../domain/usecases/send_message_usecase.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';

/// State management for chat feature using Provider
class ChatProvider extends ChangeNotifier {
  final CreateSessionUseCase createSessionUseCase;
  final GetSessionsUseCase getSessionsUseCase;
  final GetChatHistoryUseCase getChatHistoryUseCase;
  final GetPagedChatHistoryUseCase getPagedChatHistoryUseCase;
  final SendMessageUseCase sendMessageUseCase;

  ChatProvider({
    required this.createSessionUseCase,
    required this.getSessionsUseCase,
    required this.getChatHistoryUseCase,
    required this.getPagedChatHistoryUseCase,
    required this.sendMessageUseCase,
  });

  ChatSession? _currentSession;
  List<ChatSession> _sessions = [];
  List<ChatMessage> _messages = [];
  bool _isLoading = false;
  bool _isSending = false;
  UiText? _error;
  AIModel _selectedModel = AIModel.gemini;

  // Pagination for messages
  bool _hasMoreMessages = true;
  bool _isLoadingMoreMessages = false;
  final int _messagesPageSize = 20;
  String? _nextMessageCursor;

  // Pagination for sessions
  bool _hasMoreSessions = true;
  bool _isLoadingMoreSessions = false;
  final int _sessionsPageSize = 10;

  ChatSession? get currentSession => _currentSession;
  List<ChatSession> get sessions => _sessions;
  List<ChatMessage> get messages => _messages;
  bool get isLoading => _isLoading;
  bool get isSending => _isSending;
  String? get error => _error?.resolve();
  AIModel get selectedModel => _selectedModel;
  bool get hasCurrentSession => _currentSession != null;
  bool get hasMoreMessages => _hasMoreMessages;
  bool get isLoadingMoreMessages => _isLoadingMoreMessages;
  bool get hasMoreSessions => _hasMoreSessions;
  bool get isLoadingMoreSessions => _isLoadingMoreSessions;

  Future<void> createNewSession(String userId) async {
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      final result = await createSessionUseCase(userId);
      result.fold(
        (failure) {
          _error = UiText.failure(failure);
        },
        (session) {
          _currentSession = session;
          _messages = [];
          _sessions.insert(0, session);
        },
      );
    } catch (e) {
      _error = UiText.raw(userErrorText(e));
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadSessions(String userId) async {
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      final result = await getSessionsUseCase(userId);
      result.fold(
        (failure) {
          _error = UiText.failure(failure);
        },
        (sessions) {
          _sessions = sessions.take(_sessionsPageSize).toList();
          _hasMoreSessions = sessions.length > _sessionsPageSize;
        },
      );
    } catch (e) {
      _error = UiText.raw(userErrorText(e));
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadMoreSessions(String userId) async {
    if (_isLoadingMoreSessions || !_hasMoreSessions) return;

    _isLoadingMoreSessions = true;
    notifyListeners();

    try {
      final result = await getSessionsUseCase(userId);
      result.fold(
        (failure) {
          _error = UiText.failure(failure);
        },
        (sessions) {
          final startIndex = _sessions.length;
          final endIndex = startIndex + _sessionsPageSize;
          final newSessions = sessions
              .skip(startIndex)
              .take(_sessionsPageSize)
              .toList();
          _sessions.addAll(newSessions);
          _hasMoreSessions = sessions.length > endIndex;
        },
      );
    } catch (e) {
      _error = UiText.raw(userErrorText(e));
    } finally {
      _isLoadingMoreSessions = false;
      notifyListeners();
    }
  }

  Future<void> selectSession(ChatSession session) async {
    _currentSession = session;
    _error = null;
    _messages = []; // Clear messages when switching session
    _hasMoreMessages = true; // Reset pagination
    _nextMessageCursor = null;
    notifyListeners();
    await loadChatHistory(session.id);
  }

  Future<void> loadChatHistory(String sessionId) async {
    _isLoading = true;
    notifyListeners();

    try {
      final pagedResult = await getPagedChatHistoryUseCase(
        GetPagedChatHistoryParams(
          sessionId: sessionId,
          limit: _messagesPageSize,
        ),
      );

      final pagedSuccess = pagedResult.fold((_) => false, (page) {
        _messages = page.messages;
        _hasMoreMessages = page.hasMore;
        _nextMessageCursor = page.nextCursor;
        return true;
      });

      if (pagedSuccess) {
        return;
      }

      final result = await getChatHistoryUseCase(sessionId);
      result.fold(
        (failure) {
          _error = UiText.failure(failure);
        },
        (messages) {
          // Load only the last N messages initially (most recent)
          final recentMessages = messages.length > _messagesPageSize
              ? messages.skip(messages.length - _messagesPageSize).toList()
              : messages;
          _messages = recentMessages;
          _hasMoreMessages = messages.length > _messagesPageSize;
          _nextMessageCursor = null;
        },
      );
    } catch (e) {
      _error = UiText.raw(userErrorText(e));
    } finally {
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> loadMoreMessages() async {
    if (_currentSession == null ||
        _isLoadingMoreMessages ||
        !_hasMoreMessages) {
      return;
    }

    _isLoadingMoreMessages = true;
    notifyListeners();

    try {
      final pagedResult = await getPagedChatHistoryUseCase(
        GetPagedChatHistoryParams(
          sessionId: _currentSession!.id,
          limit: _messagesPageSize,
          cursor: _nextMessageCursor,
        ),
      );

      final pagedSuccess = pagedResult.fold((_) => false, (page) {
        if (page.messages.isNotEmpty) {
          _messages.insertAll(0, page.messages);
        }
        _hasMoreMessages = page.hasMore;
        _nextMessageCursor = page.nextCursor;
        return true;
      });

      if (pagedSuccess) {
        return;
      }

      final result = await getChatHistoryUseCase(_currentSession!.id);
      result.fold(
        (failure) {
          _error = UiText.failure(failure);
        },
        (allMessages) {
          // Calculate how many messages to load
          final currentCount = _messages.length;
          final totalCount = allMessages.length;

          if (currentCount >= totalCount) {
            _hasMoreMessages = false;
            return;
          }

          // Load older messages (from the beginning)
          final startIndex = totalCount - currentCount - _messagesPageSize;
          final endIndex = totalCount - currentCount;

          if (startIndex < 0) {
            // Load all remaining messages
            final olderMessages = allMessages.take(endIndex).toList();
            _messages.insertAll(0, olderMessages);
            _hasMoreMessages = false;
          } else {
            // Load next batch
            final olderMessages = allMessages
                .skip(startIndex)
                .take(_messagesPageSize)
                .toList();
            _messages.insertAll(0, olderMessages);
            _hasMoreMessages = startIndex > 0;
          }
        },
      );
    } catch (e) {
      _error = UiText.raw(userErrorText(e));
    } finally {
      _isLoadingMoreMessages = false;
      notifyListeners();
    }
  }

  Future<void> sendMessage(String content, {required String userId}) async {
    if (_currentSession == null) {
      _error = UiText.key('errors.noActiveSession');
      notifyListeners();
      return;
    }

    if (content.trim().isEmpty) return;

    _isSending = true;
    _error = null;

    final tempUserMessage = ChatMessage(
      id: 'temp_${DateTime.now().millisecondsSinceEpoch}',
      sessionId: _currentSession!.id,
      content: content.trim(),
      role: MessageRole.user,
      timestamp: DateTime.now(),
      status: MessageStatus.sending,
    );

    _messages.add(tempUserMessage);
    notifyListeners();

    final params = SendMessageParams(
      sessionId: _currentSession!.id,
      userId: userId,
      message: content.trim(),
      model: _selectedModel,
      conversationHistory: _messages
          .where((m) => m.status == MessageStatus.sent)
          .toList(),
    );

    try {
      final result = await sendMessageUseCase(params);
      result.fold(
        (failure) {
          final index = _messages.indexWhere((m) => m.id == tempUserMessage.id);
          if (index != -1) {
            _messages[index] = tempUserMessage.copyWith(
              status: MessageStatus.error,
              error: failure.message,
            );
          }
          _error = UiText.failure(failure);
          _isSending = false;
          notifyListeners();
        },
        (aiMessage) {
          _messages.removeWhere((m) => m.id.startsWith('temp_'));
          loadChatHistory(_currentSession!.id);
          _isSending = false;
        },
      );
    } catch (e) {
      final index = _messages.indexWhere((m) => m.id == tempUserMessage.id);
      if (index != -1) {
        _messages[index] = tempUserMessage.copyWith(
          status: MessageStatus.error,
          error: userErrorText(e),
        );
      }
      _error = UiText.raw(userErrorText(e));
      _isSending = false;
      notifyListeners();
    }
  }

  void switchModel(AIModel model) {
    _selectedModel = model;
    notifyListeners();
  }

  void clearError() {
    _error = null;
    notifyListeners();
  }

  void reset() {
    _currentSession = null;
    _sessions = [];
    _messages = [];
    _isLoading = false;
    _isSending = false;
    _error = null;
    _selectedModel = AIModel.gemini;
    _hasMoreMessages = true;
    _isLoadingMoreMessages = false;
    _nextMessageCursor = null;
    _hasMoreSessions = true;
    _isLoadingMoreSessions = false;
    notifyListeners();
  }
}
