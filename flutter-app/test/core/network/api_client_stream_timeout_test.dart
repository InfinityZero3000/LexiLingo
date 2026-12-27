import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:lexilingo_app/core/di/core_di.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/chat/data/datasources/story_api_data_source.dart';
import 'package:lexilingo_app/features/chat/domain/entities/topic_stream_event.dart';
import 'package:lexilingo_app/features/lexi_chat/data/datasources/lexi_chat_data_source.dart';
import 'package:lexilingo_app/features/lexi_chat/domain/entities/lexi_stream_event.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

/// The topic data source asks for the ai-service client by type.
class _AiApi extends AiApiClient {
  _AiApi(this.inner);

  final ApiClient inner;

  @override
  Stream<List<int>> postStream(
    String path, {
    Map<String, String>? headers,
    Object? body,
  }) => inner.postStream(path, headers: headers, body: body);
}

class _Client extends http.BaseClient {
  _Client(this.answer);

  final Future<http.StreamedResponse> Function() answer;
  int sends = 0;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    sends++;
    return answer();
  }
}

const _short = Duration(milliseconds: 50);
const _tick = Duration(milliseconds: 20);

ApiClient _api(_Client client) => ApiClient(
  client: client,
  baseUrl: 'https://ai.example.test',
  networkInfo: _Online(),
  streamResponseTimeout: _short,
  streamIdleTimeout: const Duration(milliseconds: 100),
);

/// Sends [frames] and then nothing, never closing.
_Client _stallsAfter(List<String> frames, {int status = 200}) => _Client(() {
  final body = StreamController<List<int>>();
  for (final frame in frames) {
    body.add(utf8.encode(frame));
  }
  return Future.value(http.StreamedResponse(body.stream, status));
});

_Client _neverAnswers() =>
    _Client(() => Completer<http.StreamedResponse>().future);

final _timedOut = throwsA(isA<StreamTimeoutException>());

void main() {
  test('no response headers: the stream fails after one send', () async {
    final client = _neverAnswers();
    await expectLater(
      _api(client).postStream('/lexi/stream').drain<void>(),
      _timedOut,
    );
    expect(client.sends, 1);
  });

  test('a body that goes silent fails, keeping what arrived', () async {
    final client = _stallsAfter(['one']);
    final received = <String>[];
    await expectLater(
      _api(client)
          .postStream('/lexi/stream')
          .forEach((bytes) => received.add(utf8.decode(bytes))),
      _timedOut,
    );
    expect(received, ['one']);
    expect(client.sends, 1);
  });

  test('a silent error body fails too', () async {
    await expectLater(
      _api(
        _stallsAfter([], status: 500),
      ).postStream('/lexi/stream').drain<void>(),
      _timedOut,
    );
  });

  test('heartbeats keep a long stream open', () async {
    final client = _Client(
      () async => http.StreamedResponse(
        Stream.periodic(_tick, (_) => utf8.encode('.')).take(10),
        200,
      ),
    );
    expect(
      await _api(client).postStream('/lexi/stream').toList(),
      hasLength(10),
    );
  });

  Stream<LexiStreamEvent> lexi(_Client client) => LexiChatDataSource(
    apiClient: _api(client),
  ).sendMessageStream(userId: 'u', sessionId: 's', message: 'hi');

  test('Lexi reports a silent stream as a server error event', () async {
    for (final client in [
      _neverAnswers(),
      _stallsAfter(['event: thinking\ndata: {}\n\n']),
    ]) {
      final events = await lexi(client).toList();
      expect(events.last, isA<LexiStreamError>());
      expect(client.sends, 1);
    }
  });

  test('Lexi ignores silence after done', () async {
    final events = await lexi(
      _stallsAfter(['event: done\ndata: {"message_id":"m"}\n\n']),
    ).toList();
    expect(events.last, isA<LexiStreamDone>());
  });

  Stream<TopicStreamEvent> topic(_Client client) => StoryApiDataSource(
    apiClient: _AiApi(_api(client)),
  ).sendTopicMessageStream(sessionId: 's', userId: 'u', message: 'hi');

  test('topic chat fails a silent stream, but not after done', () async {
    await expectLater(topic(_neverAnswers()).drain<void>(), _timedOut);

    final events = await topic(
      _stallsAfter([
        'event: done\ndata: {"message_id":"m","session_id":"s",'
            '"ai_response":"ok"}\n\n',
      ]),
    ).toList();
    expect(events.last, isA<TopicStreamDone>());
  });
}
