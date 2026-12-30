import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/chat/domain/entities/story.dart';
import 'package:lexilingo_app/features/chat/domain/entities/topic_session.dart';
import 'package:lexilingo_app/features/chat/domain/entities/topic_stream_event.dart';
import 'package:lexilingo_app/features/chat/domain/repositories/story_repository.dart';
import 'package:lexilingo_app/features/chat/presentation/providers/story_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Repo implements StoryRepository {
  Failure? messagesFailure;
  int starts = 0;
  final streams = <StreamController<TopicStreamEvent>>[];

  @override
  Future<Either<Failure, TopicSession>> startTopicSession({
    required String userId,
    required String storyId,
    String? sessionTitle,
    String preferredLlm = 'tracecag',
  }) async => Right(
    TopicSession(
      sessionId: 'session-${++starts}',
      story: StoryListItem(
        storyId: storyId,
        title: const LocalizedTitle(vi: 'Cafe', en: 'Cafe'),
        difficultyLevel: DifficultyLevel.A1,
        category: 'food',
      ),
      rolePersona: const RolePersona(
        name: 'Ann',
        role: 'barista',
        personality: 'kind',
        speakingStyle: 'casual',
        background: '',
      ),
      openingMessage: 'Hi',
      createdAt: DateTime(2026),
    ),
  );

  @override
  Future<Either<Failure, TopicMessagesPageResult>> getTopicMessagesPaged(
    String sessionId, {
    int limit = 50,
    String? cursor,
  }) async => messagesFailure != null
      ? Left(messagesFailure!)
      : const Right(
          TopicMessagesPageResult(
            messages: [],
            hasMore: false,
            nextCursor: null,
            returned: 0,
          ),
        );

  @override
  Stream<TopicStreamEvent> sendTopicMessageStream({
    required String sessionId,
    required String userId,
    required String message,
  }) {
    final controller = StreamController<TopicStreamEvent>();
    streams.add(controller);
    return controller.stream;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Repo repo;
  late StoryProvider provider;

  setUp(() {
    SharedPreferences.setMockInitialValues({'active_user_id': 'u'});
    repo = _Repo();
    provider = StoryProvider(repository: repo);
  });

  Future<bool> open() async {
    provider.clearActiveSession();
    final opened = await provider.restoreOrStartTopicSession(
      userId: 'u',
      storyId: 's1',
    );
    await pumpEventQueue();
    return opened;
  }

  for (final failure in <Failure>[
    const NetworkFailure('offline'),
    const ServerFailure('GET /topics/x failed with status 503'),
    const ServerFailure('No network connection'),
  ]) {
    test('"${failure.message}" keeps the conversation for later', () async {
      await open();
      repo.messagesFailure = failure;
      expect(await open(), isFalse);
      expect(provider.sessionError, isNotNull);
      expect(provider.isLoading, isFalse);

      repo.messagesFailure = null;
      expect(await open(), isTrue);
      expect(provider.currentSession!.sessionId, 'session-1');
      expect(repo.starts, 1);
    });
  }

  for (final failure in <Failure>[
    const NotFoundFailure('Session not found'),
    const PermissionFailure('Not yours'),
    const ServerFailure('Request /topics/x failed with status 404'),
  ]) {
    test(
      '${failure.runtimeType} "${failure.message}" starts a new one',
      () async {
        await open();
        repo.messagesFailure = failure;
        expect(await open(), isTrue);
        expect(provider.currentSession!.sessionId, 'session-2');
      },
    );
  }

  test('a reply on its way to one topic does not reach the next', () async {
    await provider.startTopicSession(userId: 'u', storyId: 's1');
    final first = provider.sendMessageStreaming(userId: 'u', message: 'one');
    await pumpEventQueue();

    provider.clearActiveSession();
    await provider.startTopicSession(userId: 'u', storyId: 's2');
    expect(provider.isSendingMessage, isFalse);
    final second = provider.sendMessageStreaming(userId: 'u', message: 'two');
    await pumpEventQueue();
    expect(repo.streams, hasLength(2));

    repo.streams.first.add(const TopicStreamChunk('late'));
    await pumpEventQueue();
    expect(repo.streams.first.hasListener, isTrue, reason: 'read to the end');
    repo.streams.first.add(const TopicStreamError('boom'));
    await repo.streams.first.close();
    expect(await first, isFalse);
    expect(provider.sessionError, isNull);
    expect(provider.isSendingMessage, isTrue, reason: 'the second one is');
    expect(provider.messages.map((m) => m.content), ['Hi', 'two', '']);

    repo.streams.last.add(const TopicStreamChunk('hello'));
    await pumpEventQueue();
    expect(provider.messages.last.content, 'hello');
    await repo.streams.last.close();
    await second;
  });
}
