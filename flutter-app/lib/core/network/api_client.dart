import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../error/exceptions.dart';
import '../services/progress_refresh_coordinator.dart';
import '../services/user_scope_service.dart';
import 'api_config.dart';
import 'bootstrap_seed.dart';
import 'interceptors/api_interceptor.dart';
import 'interceptors/logging_interceptor.dart';
import 'models.dart';
import 'network_info.dart';
import 'response_models.dart';
import 'token_subject.dart';

/// HTTP client with basic interceptors, connectivity check, and error mapping.
class ApiClient {
  final http.Client _client;
  final ProgressRefreshCoordinator? progressCoordinator;
  final String _baseUrl;
  final List<ApiInterceptor> _interceptors;
  final NetworkInfo _networkInfo;
  final Future<Map<String, String>> Function()? _authHeaderProvider;
  final Future<bool> Function()? _onUnauthorized;
  final DateTime Function() _now;
  final Map<String, Future<ApiResponse>> _pendingReads = {};
  final Map<String, ({DateTime until, String body})> _readCooldowns = {};
  late final BootstrapSeedStore _seeds = BootstrapSeedStore(now: _now);
  ({int? epoch, int? revision, DateTime at})? _lastPrime;
  static const _primeEvery = Duration(seconds: 20);
  Future<void>? _priming;

  /// What `/users/me/bootstrap` carries (backend `routes/bootstrap.py`): a read of one of these
  /// waits for a bundle already on its way instead of asking for the same thing beside it.
  static const _bundledPaths = {
    '/users/me',
    '/users/me/level-full',
    '/progress/streak',
    '/progress/weekly',
    '/courses/enrolled',
    '/challenges/daily',
    '/gamification/wallet',
    '/xp/profile',
    '/proficiency/profile',
  };
  static const _bundleWait = Duration(seconds: 3);

  /// A chat stream answers with headers at once; quota and session checks
  /// ahead of them are capped at about 20 s by ai-service.
  final Duration _streamResponseTimeout;

  /// ai-service heartbeats every 2.5 s, but not while the reply is being
  /// generated: up to three 30 s Groq attempts plus a 25 s fallback.
  final Duration _streamIdleTimeout;
  static final _random = Random();
  int _writes = 0;

  ApiClient({
    this.progressCoordinator,
    http.Client? client,
    String? baseUrl,
    List<ApiInterceptor>? interceptors,
    NetworkInfo? networkInfo,
    bool enableLogging = false,
    Future<Map<String, String>> Function()? authHeaderProvider,
    Future<bool> Function()? onUnauthorized,
    DateTime Function()? now,
    Duration streamResponseTimeout = const Duration(seconds: 60),
    Duration streamIdleTimeout = const Duration(seconds: 135),
  }) : _streamResponseTimeout = streamResponseTimeout,
       _streamIdleTimeout = streamIdleTimeout,
       _client = client ?? http.Client(),
       _baseUrl = (baseUrl ?? ApiConfig.baseUrl).replaceAll(RegExp(r'/+$'), ''),
       _interceptors = [
         if (enableLogging) LoggingInterceptor(),
         ...?interceptors,
       ],
       _networkInfo = networkInfo ?? NetworkInfoImpl(),
       _authHeaderProvider = authHeaderProvider,
       _onUnauthorized = onUnauthorized,
       _now = now ?? DateTime.now;

  Future<Map<String, String>> _buildHeaders(
    Map<String, String>? headers,
  ) async {
    final built = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };

    if (_authHeaderProvider != null) {
      try {
        built.addAll(await _authHeaderProvider.call());
      } catch (_) {
        // If token fetch fails, continue without auth header.
      }
    }

    if (headers != null) {
      built.addAll(headers);
    }

    return built;
  }

  Uri _resolve(String path) {
    if (path.startsWith('http')) return Uri.parse(path);
    final normalizedPath = path.startsWith('/') ? path : '/$path';
    return Uri.parse('$_baseUrl$normalizedPath');
  }

  String _apiPath(Uri uri) {
    final basePath = Uri.parse(_baseUrl).path;
    return uri.path.startsWith(basePath)
        ? uri.path.substring(basePath.length)
        : uri.path;
  }

  String _seedKey(Uri uri) =>
      BootstrapSeedStore.keyFor(_apiPath(uri), uri.queryParameters);

  /// One request for the reads Home and Profile make separately; later GETs of those paths are
  /// served from it once. Fails open: an older server (404) or any error just means no seeds.
  Future<void> primeBootstrap() {
    final inFlight = _priming;
    if (inFlight != null) return inFlight;
    final run = _primeBootstrap();
    _priming = run;
    return run.whenComplete(() {
      if (identical(_priming, run)) _priming = null;
    });
  }

  Future<void> _primeBootstrap() async {
    final coordinator = progressCoordinator;
    final last = _lastPrime;
    if (last != null &&
        last.epoch == coordinator?.sessionEpoch &&
        last.revision == coordinator?.revision &&
        _now().difference(last.at) < _primeEvery) {
      return;
    }
    _lastPrime = (
      epoch: coordinator?.sessionEpoch,
      revision: coordinator?.revision,
      at: _now(),
    );
    final writesAtStart = _writes;
    try {
      final response = await _sendRaw(
        'GET',
        _resolve('/users/me/bootstrap'),
        timeout: const Duration(seconds: 8),
      );
      if (response.statusCode != 200 || _writes != writesAtStart) {
        _lastPrime = null;
        return;
      }
      final sections =
          (jsonDecode(response.body) as Map)['data']['sections'] as Map;
      for (final section in sections.values) {
        if (section is! Map ||
            section['status'] != 200 ||
            section['body'] == null) {
          continue;
        }
        final target = Uri.parse(
          _resolve(section['path'] as String).toString(),
        );
        _seeds.put(
          _seedKey(target),
          jsonEncode(section['body']),
          epoch: coordinator?.sessionEpoch,
          revision: coordinator?.revision,
        );
      }
    } catch (_) {
      _lastPrime = null;
    }
  }

  /// GET request returning unwrapped data
  Future<Map<String, dynamic>> get(
    String path, {
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    final uri = _resolve(path);
    return _send('GET', uri, headers: headers, timeout: timeout);
  }

  /// GET returning the raw body, e.g. audio the server synthesises.
  Future<Uint8List> getBytes(String path, {Duration? timeout}) async {
    final response = await _client
        .get(_resolve(path), headers: await _buildHeaders({'Accept': '*/*'}))
        .timeout(timeout ?? const Duration(seconds: 30));
    if (response.statusCode != 200) {
      throw ServerException('GET $path failed (${response.statusCode})');
    }
    return response.bodyBytes;
  }

  /// POST request returning unwrapped data
  Future<Map<String, dynamic>> post(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async {
    final uri = _resolve(path);
    return _send('POST', uri, headers: headers, body: body, timeout: timeout);
  }

  /// Bind persisted writes to their owner, including token-refresh retries.
  Future<Map<String, dynamic>> postForUser(
    String path, {
    required String userId,
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) => _send(
    'POST',
    _resolve(path),
    headers: headers,
    body: body,
    expectedUserId: userId,
    timeout: timeout,
  );

  /// PUT request returning unwrapped data
  Future<Map<String, dynamic>> put(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async {
    final uri = _resolve(path);
    return _send('PUT', uri, headers: headers, body: body, timeout: timeout);
  }

  /// PATCH request returning unwrapped data
  Future<Map<String, dynamic>> patch(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async {
    final uri = _resolve(path);
    return _send('PATCH', uri, headers: headers, body: body, timeout: timeout);
  }

  /// DELETE request returning unwrapped data
  Future<Map<String, dynamic>> delete(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async {
    final uri = _resolve(path);
    return _send('DELETE', uri, headers: headers, body: body, timeout: timeout);
  }

  /// POST multipart request returning unwrapped data.
  Future<Map<String, dynamic>> postMultipart(
    String path, {
    Map<String, String>? headers,
    Map<String, String>? fields,
    required String fileField,
    required Uint8List fileBytes,
    required String filename,
    Duration? timeout,
  }) async {
    final requestEpoch = progressCoordinator?.sessionEpoch;
    if (!await _networkInfo.isConnected) {
      throw ServerException('No network connection');
    }

    final uri = _resolve(path);

    Future<Map<String, dynamic>> sendOnce() async {
      _requireSessionEpoch(requestEpoch);
      final resolvedHeaders = await _buildHeaders(headers);
      _requireSessionEpoch(requestEpoch);
      resolvedHeaders.removeWhere(
        (key, _) => key.toLowerCase() == 'content-type',
      );

      final request = http.MultipartRequest('POST', uri);
      request.headers.addAll(resolvedHeaders);
      request.fields.addAll(fields ?? <String, String>{});
      request.files.add(
        http.MultipartFile.fromBytes(fileField, fileBytes, filename: filename),
      );

      _requireSessionEpoch(requestEpoch);
      final streamed = await request.send().timeout(
        timeout ?? ApiConfig.receiveTimeout,
      );
      final response = await http.Response.fromStream(streamed);
      final apiResponse = ApiResponse(
        statusCode: response.statusCode,
        uri: uri,
        body: response.body,
      );

      _requireSessionEpoch(requestEpoch);
      await _notifyResponse(apiResponse);
      return await _handleResponse(apiResponse);
    }

    try {
      return await sendOnce();
    } on TokenRefreshedException {
      return await sendOnce();
    } catch (e) {
      await _notifyError(
        ApiError(method: 'POST', uri: uri, cause: e, message: e.toString()),
      );
      if (e is ServerException) rethrow;
      throw ServerException('POST multipart ${uri.path} failed: $e');
    }
  }

  /// GET request returning full ApiResponseEnvelope
  Future<ApiResponseEnvelope<T>> getEnvelope<T>(
    String path, {
    Map<String, String>? headers,
    required T Function(dynamic) fromJson,
  }) async {
    final uri = _resolve(path);
    final requestEpoch = progressCoordinator?.sessionEpoch;
    try {
      final response = await _sendRaw(
        'GET',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
      );
      return await _parseResponseEnvelope<T>(response, fromJson);
    } on TokenRefreshedException {
      final retryResponse = await _sendRaw(
        'GET',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
      );
      return await _parseResponseEnvelope<T>(retryResponse, fromJson);
    }
  }

  /// POST request returning full ApiResponseEnvelope
  Future<ApiResponseEnvelope<T>> postEnvelope<T>(
    String path, {
    Map<String, String>? headers,
    Object? body,
    required T Function(dynamic) fromJson,
  }) async {
    final uri = _resolve(path);
    final requestEpoch = progressCoordinator?.sessionEpoch;
    try {
      final response = await _sendRaw(
        'POST',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
        body: body,
      );
      return await _parseResponseEnvelope<T>(response, fromJson);
    } on TokenRefreshedException {
      final retryResponse = await _sendRaw(
        'POST',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
        body: body,
      );
      return await _parseResponseEnvelope<T>(retryResponse, fromJson);
    }
  }

  /// PUT request returning full ApiResponseEnvelope
  Future<ApiResponseEnvelope<T>> putEnvelope<T>(
    String path, {
    Map<String, String>? headers,
    Object? body,
    required T Function(dynamic) fromJson,
  }) async {
    final uri = _resolve(path);
    final requestEpoch = progressCoordinator?.sessionEpoch;
    try {
      final response = await _sendRaw(
        'PUT',
        uri,
        headers: headers,
        body: body,
        expectedSessionEpoch: requestEpoch,
      );
      return await _parseResponseEnvelope<T>(response, fromJson);
    } on TokenRefreshedException {
      final retryResponse = await _sendRaw(
        'PUT',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
        body: body,
      );
      return await _parseResponseEnvelope<T>(retryResponse, fromJson);
    }
  }

  /// GET request returning PaginatedResponseEnvelope
  Future<PaginatedResponseEnvelope<T>> getPaginated<T>(
    String path, {
    Map<String, String>? headers,
    required T Function(Map<String, dynamic>) fromJson,
  }) async {
    final uri = _resolve(path);
    final requestEpoch = progressCoordinator?.sessionEpoch;
    try {
      final response = await _sendRaw(
        'GET',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
      );
      return await _parsePaginatedResponse<T>(response, fromJson);
    } on TokenRefreshedException {
      final retryResponse = await _sendRaw(
        'GET',
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
      );
      return await _parsePaginatedResponse<T>(retryResponse, fromJson);
    }
  }

  /// Internal method: sends request and returns unwrapped data
  Future<Map<String, dynamic>> _send(
    String method,
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
    String? expectedUserId,
  }) async {
    final requestEpoch = progressCoordinator?.sessionEpoch;
    try {
      final response = await _sendRaw(
        method,
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
        expectedUserId: expectedUserId,
        body: body,
        timeout: timeout,
      );
      return await _handleResponse(response);
    } on TokenRefreshedException {
      final retryResponse = await _sendRaw(
        method,
        uri,
        headers: headers,
        expectedSessionEpoch: requestEpoch,
        expectedUserId: expectedUserId,
        body: body,
        timeout: timeout,
      );
      return await _handleResponse(retryResponse);
    }
  }

  // Maximum number of additional attempts after the first one.
  static const int _maxRetries = 1;

  static final _topicMessagePost = RegExp(r'/topic-sessions/[^/]+/messages$');

  /// POSTs a resend would charge twice: buying or using an item, and a chat
  /// turn (each one is a paid LLM call and a slot of the Free cap, and the
  /// server may have answered before the response was lost).
  static bool isNonRepeatablePost(String path) =>
      path.endsWith('/gamification/shop/purchase') ||
      path.endsWith('/gamification/inventory/use') ||
      path.endsWith('/chat/messages') ||
      path.endsWith('/lexi/chat') ||
      _topicMessagePost.hasMatch(path);

  // A deploy swaps the backend container and the gateway answers 502 meanwhile;
  // reads are safe to repeat for long enough to outlast it.
  static const int _maxGatewayRetries = 3;
  static const Set<int> _gatewayStatuses = {502, 503, 504};

  /// Internal method: sends request and returns raw ApiResponse.
  ///
  /// Automatically retries up to [_maxRetries] times on 5xx responses and
  /// transient network/timeout errors; a GET answered 502/503/504 gets up to
  /// [_maxGatewayRetries], waiting up to 1 s, 2 s, then 3 s.
  /// 4xx client errors (except 401, which is handled by TokenRefreshInterceptor)
  /// are NOT retried.
  Future<ApiResponse> _sendRaw(
    String method,
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
    int progressRetries = 0,
    int? expectedSessionEpoch,
    String? expectedUserId,
  }) async {
    if (method != 'GET' && !uri.path.endsWith('/entitlements/sync')) {
      // Any write may change what a seeded read would say (a profile edit is not a progress mutation).
      _writes++;
      _seeds.clear();
    }
    if (method == 'GET' && body == null) {
      final priming = _priming;
      if (priming != null && _bundledPaths.contains(_apiPath(uri))) {
        expectedSessionEpoch ??= progressCoordinator?.sessionEpoch;
        await priming.timeout(_bundleWait, onTimeout: () {});
        _requireSessionEpoch(expectedSessionEpoch);
      }
      final seeded = _seeds.take(
        _seedKey(uri),
        epoch: expectedSessionEpoch ?? progressCoordinator?.sessionEpoch,
        revision: progressCoordinator?.revision,
      );
      if (seeded != null) {
        return ApiResponse(statusCode: 200, uri: uri, body: seeded);
      }
    }
    // Custom request hooks may mutate identity/headers after this boundary.
    // Preserve their per-request behavior instead of sharing an unsafe key.
    if (method != 'GET' ||
        body != null ||
        _interceptors.any((hook) => hook is! LoggingInterceptor)) {
      return _sendRawUnshared(
        method,
        uri,
        headers: headers,
        body: body,
        timeout: timeout,
        progressRetries: progressRetries,
        expectedSessionEpoch: expectedSessionEpoch,
        expectedUserId: expectedUserId,
      );
    }
    final epoch = expectedSessionEpoch ?? progressCoordinator?.sessionEpoch;
    _requireSessionEpoch(epoch);
    final resolved = await _buildHeaders(headers);
    _requireSessionEpoch(epoch);
    final names = resolved.keys.toList()..sort();
    // Only concurrent identical reads share a response. Identity, language and
    // progress revision remain boundaries; completed reads are never cached.
    final key = jsonEncode([
      uri.toString(),
      epoch,
      progressCoordinator?.revision,
      timeout?.inMicroseconds,
      progressRetries,
      [
        for (final name in names) [name, resolved[name]],
      ],
    ]);
    final pending = _pendingReads[key];
    if (pending != null) return pending;
    final run = _sendRawUnshared(
      method,
      uri,
      headers: headers,
      timeout: timeout,
      progressRetries: progressRetries,
      expectedSessionEpoch: epoch,
      resolvedHeaders: resolved,
    );
    _pendingReads[key] = run;
    return run.whenComplete(() {
      if (identical(_pendingReads[key], run)) _pendingReads.remove(key);
    });
  }

  Future<ApiResponse> _sendRawUnshared(
    String method,
    Uri uri, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
    int progressRetries = 0,
    int? expectedSessionEpoch,
    String? expectedUserId,
    Map<String, String>? resolvedHeaders,
  }) async {
    final requestEpoch =
        expectedSessionEpoch ?? progressCoordinator?.sessionEpoch;
    final readRevision = progressCoordinator?.revision;
    _requireSessionEpoch(requestEpoch);
    // The backend's global per-IP limit covers all reads. Honor its cooldown
    // locally so repeated retry taps and tab changes do not prolong a burst.
    // Writes (including login) keep their own server-side protection.
    final origin = uri.origin;
    final cooldown = _readCooldowns[origin];
    if (method == 'GET' && cooldown != null) {
      if (_now().isBefore(cooldown.until)) {
        return ApiResponse(statusCode: 429, uri: uri, body: cooldown.body);
      }
      _readCooldowns.remove(origin);
    }
    if (!await _networkInfo.isConnected) {
      throw ServerException('No network connection');
    }

    _requireSessionEpoch(requestEpoch);
    final requestHeaders = resolvedHeaders ?? await _buildHeaders(headers);
    _requireSessionEpoch(requestEpoch);

    final req = ApiRequest(
      method: method,
      uri: uri,
      headers: requestHeaders,
      body: body,
    );

    await _notifyRequest(req);

    var maxRetries = method == 'POST' && isNonRepeatablePost(uri.path)
        ? 0
        : _maxRetries;
    for (int attempt = 0; attempt <= maxRetries; attempt++) {
      if (attempt > 0) {
        // Linear back-off, spread out so clients that failed together do not all return together.
        await Future.delayed(
          Duration(milliseconds: attempt * (500 + _random.nextInt(500))),
        );
      }

      if (expectedUserId != null) {
        // Stored credentials can rotate before the session coordinator hears
        // about a switch. Inspect the actual outgoing JWT after interceptors.
        final active = await UserScopeService.getActiveUserId();
        final auth = req.headers.entries
            .where((entry) => entry.key.toLowerCase() == 'authorization')
            .singleOrNull
            ?.value;
        if (active != expectedUserId ||
            auth == null ||
            !auth.startsWith('Bearer ') ||
            tokenSubject(auth.substring(7)) != expectedUserId) {
          throw const UnauthorizedException('Queued request owner changed');
        }
      }
      try {
        _requireSessionEpoch(requestEpoch);
        final response = await _dispatch(
          method,
          uri,
          req.headers,
          body,
        ).timeout(timeout ?? ApiConfig.receiveTimeout);
        _requireSessionEpoch(requestEpoch);

        final apiResponse = ApiResponse(
          statusCode: response.statusCode,
          uri: uri,
          body: response.body,
        );
        if (method == 'GET' && response.statusCode == 429) {
          // Our API sends Retry-After as delta-seconds. If an upstream omits
          // it, retain the backend's documented 60-second default.
          int? retryAfter = int.tryParse(response.headers['retry-after'] ?? '');
          if (retryAfter == null) {
            try {
              final payload = jsonDecode(response.body);
              final seconds =
                  payload['error']?['details']?['retry_after_seconds'];
              if (seconds is num) retryAfter = seconds.toInt();
            } catch (_) {
              // Non-JSON upstream errors retain the conservative default.
            }
          }
          final seconds = (retryAfter ?? 60).clamp(1, 3600);
          final until = _now().add(Duration(seconds: seconds));
          final previous = _readCooldowns[origin];
          if (previous == null || until.isAfter(previous.until)) {
            _readCooldowns[origin] = (until: until, body: response.body);
          }
        }

        if (method == 'GET' && _gatewayStatuses.contains(response.statusCode)) {
          maxRetries = _maxGatewayRetries;
        }

        // Retry on 5xx server errors (except 501 Not Implemented) while
        // attempts remain. On the final attempt, return the response as-is
        // so that _handleResponse can produce the right exception upstream.
        if (response.statusCode >= 500 &&
            response.statusCode != 501 &&
            attempt < maxRetries) {
          continue;
        }

        _requireSessionEpoch(requestEpoch);
        await _notifyResponse(apiResponse);
        final coordinator = progressCoordinator;
        if (coordinator != null) {
          if (requestEpoch != coordinator.sessionEpoch) {
            throw UnauthorizedException('Session changed while loading data');
          }
          if (method == 'GET' && readRevision != coordinator.revision) {
            // Do not deliver a pre-mutation snapshot to a provider which may
            // otherwise retain it until the next tab switch.
            if (progressRetries >= 3) {
              throw ServerException(
                'Progress changed while loading; retry required',
              );
            }
            return _sendRaw(
              method,
              uri,
              headers: headers,
              timeout: timeout,
              progressRetries: progressRetries + 1,
              expectedSessionEpoch: requestEpoch,
            );
          }
          if (apiResponse.statusCode >= 200 &&
              apiResponse.statusCode < 300 &&
              isProgressMutation(method, uri.path)) {
            coordinator.mutationCommitted(
              sessionEpoch: requestEpoch!,
              review: uri.path.contains('/vocabulary/review/'),
            );
          }
        }
        return apiResponse;
      } catch (e) {
        // Non-retriable exceptions — propagate immediately without retry.
        if (e is ApiErrorException ||
            e is UnauthorizedException ||
            e is TokenRefreshedException) {
          await _notifyError(
            ApiError(method: method, uri: uri, cause: e, message: e.toString()),
          );
          rethrow;
        }

        // Retriable error (timeout, network failure, etc.) — try again if
        // attempts remain.
        if (attempt < maxRetries) continue;

        // Final attempt: notify observers and propagate the error.
        await _notifyError(
          ApiError(method: method, uri: uri, cause: e, message: e.toString()),
        );
        if (e is ServerException) rethrow;
        throw ServerException('$method ${uri.path} failed: $e');
      }
    }

    // Unreachable — the loop always returns or throws on the last iteration.
    throw AssertionError('_sendRaw: unexpected exit from retry loop');
  }

  void _requireSessionEpoch(int? epoch) {
    if (epoch != progressCoordinator?.sessionEpoch) {
      throw UnauthorizedException('Session changed while loading data');
    }
  }

  /// Mutations which can change progress, rewards or learner counters.
  /// Uses route segments so gateway prefixes do not change the contract.
  static bool isProgressMutation(String method, String path) {
    if (method == 'GET') return false;
    return path.endsWith('/xp/award') ||
        RegExp(
          r'/(learning/attempts|games/sessions)/[^/]+/complete$',
        ).hasMatch(path) ||
        RegExp(r'/courses/[^/]+/enroll$').hasMatch(path) ||
        path.contains('/vocabulary/review/') ||
        path.contains('/vocabulary/collection') ||
        path.contains('/challenges/daily/') && path.endsWith('/claim') ||
        path.contains('/progress/streak/') ||
        path.contains('/gamification/shop/') ||
        path.contains('/gamification/inventory/') ||
        path.endsWith('/gamification/achievements/check') ||
        RegExp(r'/gamification/level-rewards/[^/]+/claim$').hasMatch(path) ||
        path.contains('/referral/claim/') ||
        path.endsWith('/content-quiz/complete') ||
        path.endsWith('/users/me/start-learning') ||
        path.endsWith('/proficiency/record-exercises') ||
        path.endsWith('/proficiency/level') ||
        RegExp(
          r'/proficiency/(placement-test|level-exam)/.*submit$',
        ).hasMatch(path);
  }

  Future<http.Response> _dispatch(
    String method,
    Uri uri,
    Map<String, String> headers,
    Object? body,
  ) {
    switch (method) {
      case 'GET':
        return _client.get(uri, headers: headers);
      case 'POST':
        return _client.post(
          uri,
          headers: headers,
          body: jsonEncode(body ?? {}),
        );
      case 'PUT':
        return _client.put(uri, headers: headers, body: jsonEncode(body ?? {}));
      case 'PATCH':
        return _client.patch(
          uri,
          headers: headers,
          body: jsonEncode(body ?? {}),
        );
      case 'DELETE':
        return _client.delete(
          uri,
          headers: headers,
          body: jsonEncode(body ?? {}),
        );
      default:
        throw ServerException('Unsupported method $method');
    }
  }

  Future<Map<String, dynamic>> _handleResponse(ApiResponse response) async {
    final statusCode = response.statusCode;

    // Check for error status codes
    if (statusCode < 200 || statusCode >= 300) {
      await _handleErrorResponse(response);
    }

    if (response.body.isEmpty) return <String, dynamic>{};

    final decoded = jsonDecode(response.body);
    if (decoded is Map<String, dynamic>) {
      // If it's an envelope, unwrap the data
      if (decoded.containsKey('data')) {
        final data = decoded['data'];
        // Handle both Map and List data
        if (data is Map<String, dynamic>) {
          return data;
        } else if (data is List) {
          // Return the full envelope if data is a list
          return decoded;
        }
        return decoded;
      }
      return decoded;
    }
    return {'data': decoded};
  }

  /// Parse error response and throw ApiErrorException
  Future<void> _handleErrorResponse(ApiResponse response) async {
    // Give an existing session one chance to refresh. If refresh is not
    // possible, keep parsing the response so callers receive the backend's
    // actual auth error instead of a generic "Unauthorized".
    if (response.statusCode == 401) {
      if (_onUnauthorized != null) {
        final refreshed = await _onUnauthorized();
        if (refreshed) {
          throw TokenRefreshedException();
        }
      }
    }

    if (response.body.isEmpty) {
      throw ServerException(
        'Request ${response.uri.path} failed with status ${response.statusCode}',
      );
    }

    try {
      final decoded = jsonDecode(response.body);
      if (decoded is Map<String, dynamic> && decoded.containsKey('error')) {
        final errorEnvelope = ErrorResponseEnvelope.fromJson(decoded);
        throw ApiErrorException(errorEnvelope);
      }
    } catch (e) {
      if (e is ApiErrorException) rethrow;
      if (e is UnauthorizedException) rethrow;
      if (e is TokenRefreshedException) rethrow;
      // If parsing fails, throw generic error
    }

    if (response.statusCode == 429) {
      throw rateLimitedFrom(
        'Request ${response.uri.path} failed with status 429',
        response.body,
      );
    }

    if (response.statusCode == 401) {
      throw UnauthorizedException('Unauthorized');
    }

    throw ServerException(
      'Request ${response.uri.path} failed with status ${response.statusCode}',
    );
  }

  /// Parse ApiResponseEnvelope from response
  Future<ApiResponseEnvelope<T>> _parseResponseEnvelope<T>(
    ApiResponse response,
    T Function(dynamic) fromJson,
  ) async {
    final statusCode = response.statusCode;

    if (statusCode < 200 || statusCode >= 300) {
      await _handleErrorResponse(response);
    }

    if (response.body.isEmpty) {
      throw ServerException('Empty response body');
    }

    final decoded = jsonDecode(response.body) as Map<String, dynamic>;
    return ApiResponseEnvelope.fromJson(decoded, fromJson);
  }

  /// Parse PaginatedResponseEnvelope from response
  Future<PaginatedResponseEnvelope<T>> _parsePaginatedResponse<T>(
    ApiResponse response,
    T Function(Map<String, dynamic>) fromJson,
  ) async {
    final statusCode = response.statusCode;

    if (statusCode < 200 || statusCode >= 300) {
      await _handleErrorResponse(response);
    }

    if (response.body.isEmpty) {
      throw ServerException('Empty response body');
    }

    final decoded = jsonDecode(response.body) as Map<String, dynamic>;
    return PaginatedResponseEnvelope.fromJson(decoded, fromJson);
  }

  Future<void> _notifyRequest(ApiRequest request) async {
    for (final i in _interceptors) {
      await i.onRequest(request);
    }
  }

  Future<void> _notifyResponse(ApiResponse response) async {
    for (final i in _interceptors) {
      await i.onResponse(response);
    }
  }

  Future<void> _notifyError(ApiError error) async {
    for (final i in _interceptors) {
      await i.onError(error);
    }
  }

  void close() {
    _client.close();
  }

  /// POST request returning a raw byte stream (for SSE / chunked responses).
  ///
  /// The caller is responsible for parsing the stream.  No retry logic is
  /// applied — SSE connections are long-lived and retrying mid-stream is not
  /// meaningful.
  Stream<List<int>> postStream(
    String path, {
    Map<String, String>? headers,
    Object? body,
  }) async* {
    final requestEpoch = progressCoordinator?.sessionEpoch;
    if (!await _networkInfo.isConnected) {
      throw ServerException('No network connection');
    }

    final uri = _resolve(path);
    _requireSessionEpoch(requestEpoch);
    final resolvedHeaders = await _buildHeaders(headers);
    _requireSessionEpoch(requestEpoch);
    // Tell the server we accept SSE
    resolvedHeaders['Accept'] = 'text/event-stream';

    final request = http.Request('POST', uri);
    request.headers.addAll(resolvedHeaders);
    if (body != null) {
      request.body = jsonEncode(body);
    }

    _requireSessionEpoch(requestEpoch);
    final streamedResponse = await _sendStream(request);
    _requireSessionEpoch(requestEpoch);

    if (streamedResponse.statusCode < 200 ||
        streamedResponse.statusCode >= 300) {
      final rawBody = await _bodyOf(streamedResponse);

      if (streamedResponse.statusCode == 401 && _onUnauthorized != null) {
        final refreshed = await _onUnauthorized();
        if (refreshed) {
          // Token refreshed — retry the stream once with the new token.
          _requireSessionEpoch(requestEpoch);
          final retryHeaders = await _buildHeaders(headers);
          _requireSessionEpoch(requestEpoch);
          retryHeaders['Accept'] = 'text/event-stream';
          final retryRequest = http.Request('POST', uri);
          retryRequest.headers.addAll(retryHeaders);
          if (body != null) retryRequest.body = jsonEncode(body);
          _requireSessionEpoch(requestEpoch);
          final retryResponse = await _sendStream(retryRequest);
          _requireSessionEpoch(requestEpoch);
          if (retryResponse.statusCode >= 200 &&
              retryResponse.statusCode < 300) {
            yield* _untilSilent(retryResponse.stream);
            return;
          }
          final retryBody = await _bodyOf(retryResponse);
          throw ServerException(
            'POST stream ${uri.path} failed with status '
            '${retryResponse.statusCode}: $retryBody',
          );
        }
        throw UnauthorizedException('Unauthorized');
      }

      if (streamedResponse.statusCode == 429) {
        throw rateLimitedFrom(
          'POST stream ${uri.path} failed with status 429',
          rawBody,
        );
      }
      throw ServerException(
        'POST stream ${uri.path} failed with status '
        '${streamedResponse.statusCode}: $rawBody',
      );
    }

    yield* _untilSilent(streamedResponse.stream);
  }

  Future<http.StreamedResponse> _sendStream(http.BaseRequest request) {
    final response = _client.send(request);
    return response.timeout(
      _streamResponseTimeout,
      onTimeout: () {
        // Close the connection if the answer turns up after all.
        unawaited(
          response.then<void>(
            (late) => late.stream.listen(null).cancel(),
            onError: (Object _) {},
          ),
        );
        throw const StreamTimeoutException('No response to the stream');
      },
    );
  }

  Stream<List<int>> _untilSilent(Stream<List<int>> bytes) => bytes.timeout(
    _streamIdleTimeout,
    onTimeout: (sink) {
      sink.addError(const StreamTimeoutException('Stream went silent'));
      sink.close();
    },
  );

  Future<String> _bodyOf(http.StreamedResponse response) =>
      http.ByteStream(_untilSilent(response.stream)).bytesToString();
}
