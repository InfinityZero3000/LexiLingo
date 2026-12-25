import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';

import '../error/exceptions.dart';
import '../network/api_client.dart';
import '../utils/app_logger.dart';
import 'background_sync_queue_service.dart';
import 'encrypted_local_cache_service.dart';
import 'user_scope_service.dart';

const _tag = 'SyncQueueLifecycleRunner';

/// Runs pending background sync jobs when app resumes or network reconnects.
class SyncQueueLifecycleRunner {
  SyncQueueLifecycleRunner({
    required ApiClient apiClient,
    Connectivity? connectivity,
    BackgroundSyncQueueService? queueService,
    EncryptedLocalCacheService? encryptedCache,
  }) : _apiClient = apiClient,
       _connectivity = connectivity ?? Connectivity(),
       _queueService = queueService ?? BackgroundSyncQueueService.instance,
       _encryptedCache = encryptedCache ?? EncryptedLocalCacheService.instance;

  final ApiClient _apiClient;
  final Connectivity _connectivity;
  final BackgroundSyncQueueService _queueService;
  final EncryptedLocalCacheService _encryptedCache;

  StreamSubscription<List<ConnectivityResult>>? _connectivitySub;
  bool _started = false;
  bool _isProcessing = false;
  int _generation = 0;
  String? _sessionUserId;

  void _onSessionChanged() {
    final userId = _apiClient.progressCoordinator?.sessionUserId;
    if (userId == _sessionUserId) return;
    _sessionUserId = userId;
    _generation++;
    if (userId != null) unawaited(processPending(reason: 'sign-in'));
  }

  Future<void> start() async {
    if (_started) return;
    _started = true;
    _sessionUserId = _apiClient.progressCoordinator?.sessionUserId;
    _apiClient.progressCoordinator?.addListener(_onSessionChanged);

    _connectivitySub = _connectivity.onConnectivityChanged.listen((results) {
      final online = results.any((r) => r != ConnectivityResult.none);
      if (online) {
        unawaited(processPending(reason: 'connectivity-restored'));
      }
    });

    await processPending(reason: 'runner-start');
  }

  Future<void> stop() async {
    _generation++;
    _started = false;
    _apiClient.progressCoordinator?.removeListener(_onSessionChanged);
    final subscription = _connectivitySub;
    _connectivitySub = null;
    await subscription?.cancel();
  }

  Future<void> onAppResumed() async {
    await processPending(reason: 'app-resumed');
  }

  Future<void> processPending({required String reason}) async {
    final coordinator = _apiClient.progressCoordinator;
    if (_isProcessing || coordinator?.hasSession == false) return;

    _isProcessing = true;
    final generation = _generation;
    try {
      final epoch = coordinator?.sessionEpoch;
      final userScope = await UserScopeService.getActiveUserId();
      if (userScope == null ||
          userScope.isEmpty ||
          userScope == 'anonymous' ||
          (coordinator != null && coordinator.sessionUserId != userScope)) {
        return;
      }

      logDebug(_tag, 'Processing queue for $userScope ($reason)');
      await _queueService.processPending(
        userScope: userScope,
        processor: (item) async {
          if (generation != _generation ||
              epoch != _apiClient.progressCoordinator?.sessionEpoch ||
              item.userScope != userScope) {
            throw const UnauthorizedException('Queue session changed');
          }
          switch (item.queueType) {
            case 'vocab.add_word.v1':
              await _apiClient.postForUser(
                '/vocabulary/collection/quick-save',
                userId: userScope,
                body: {
                  'word': item.payload['word'],
                  'source_type': item.payload['source_type'] ?? 'manual',
                  if (item.payload['definition'] != null)
                    'definition': item.payload['definition'],
                  if (item.payload['context_sentence'] != null)
                    'context_sentence': item.payload['context_sentence'],
                },
                headers: {'X-Idempotency-Key': item.idempotencyKey},
              );
              return;
            case 'lexi.chat.send.v1':
              if (item.payload['user_id'] != userScope) {
                throw StateError('Chat item does not belong to its queue');
              }
              try {
                await _apiClient.postForUser(
                  '/lexi/chat',
                  userId: userScope,
                  body: {
                    'user_id': item.payload['user_id'],
                    'session_id': item.payload['session_id'],
                    'message': item.payload['message'],
                    'input_type': item.payload['input_type'] ?? 'text',
                    'enable_tts': item.payload['enable_tts'] ?? true,
                    'learner_level': item.payload['learner_level'] ?? 'B1',
                    if (item.payload['story_context'] != null)
                      'story_context': item.payload['story_context'],
                  },
                  headers: {'X-Idempotency-Key': item.idempotencyKey},
                );
              } on RateLimitedException catch (e) {
                // The Free chat is used up: resending hours later would answer
                // a conversation the learner has left. Other 429s retry later.
                if (!e.isFreeChatLimit) rethrow;
                logWarn(_tag, 'Dropping queued Lexi message: free chat limit');
                await _setLexiMessageSyncStatus(
                  userScope: userScope,
                  sessionId: item.payload['session_id']?.toString() ?? '',
                  idempotencyKey: item.idempotencyKey,
                  status: 'failed',
                  error: kFreeChatLimitReason,
                );
                throw const SyncItemRejectedException(kFreeChatLimitReason);
              } on ServerException catch (e) {
                // The session is gone on the server; a retry can never succeed.
                if (!e.message.contains('status 404')) rethrow;
                logWarn(
                  _tag,
                  'Dropping queued Lexi message: session '
                  '${item.payload['session_id']} no longer exists',
                );
                return;
              }
              await _setLexiMessageSyncStatus(
                userScope: userScope,
                sessionId: item.payload['session_id']?.toString() ?? '',
                idempotencyKey: item.idempotencyKey,
                status: 'synced',
              );
              return;
            default:
              // Unknown item type: leave queued for later processor support.
              throw UnsupportedError(
                'Unsupported queue type: ${item.queueType}',
              );
          }
        },
      );
    } catch (e) {
      logWarn(_tag, 'Queue processing failed: $e');
    } finally {
      _isProcessing = false;
      // A sign-in may have arrived while the old batch still held the runner.
      if (_started && generation != _generation && _sessionUserId != null) {
        unawaited(processPending(reason: 'session-changed'));
      }
    }
  }

  String _chatFirstPageCacheKey(String sessionId) =>
      'chat:session:$sessionId:page:first';

  Future<void> _setLexiMessageSyncStatus({
    required String userScope,
    required String sessionId,
    required String idempotencyKey,
    required String status,
    String? error,
  }) async {
    if (sessionId.isEmpty || idempotencyKey.isEmpty) return;

    final raw = await _encryptedCache.getMap(
      userScope: userScope,
      namespace: 'chat',
      key: _chatFirstPageCacheKey(sessionId),
      enforceTtl: false,
    );
    if (raw == null) return;

    final rawMessages = raw['messages'];
    if (rawMessages is! List) return;

    var changed = false;
    final updatedMessages = rawMessages.map((entry) {
      if (entry is! Map) return entry;
      final msg = Map<String, dynamic>.from(entry);
      if (msg['client_request_id']?.toString() == idempotencyKey &&
          msg['sync_status']?.toString() == 'pending_sync') {
        changed = true;
        msg['sync_status'] = status;
        if (error != null) msg['sync_error'] = error;
      }
      return msg;
    }).toList();

    if (!changed) return;

    final payload = Map<String, dynamic>.from(raw);
    payload['messages'] = updatedMessages;
    await _encryptedCache.putJson(
      userScope: userScope,
      namespace: 'chat',
      key: _chatFirstPageCacheKey(sessionId),
      value: payload,
    );
  }
}
