import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/youtube/data/repositories/youtube_repository.dart';
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';

class _Dictionary extends Fake implements YouTubeRepository {
  int calls = 0;
  Completer<String>? pending;

  @override
  Future<WordTranslation> translateWord(
    String word, {
    String lang = 'vi',
    String context = '',
  }) async {
    calls++;
    final answer = pending == null ? lang : await pending!.future;
    return WordTranslation(
      word: word.trim().toLowerCase(),
      translation: answer,
    );
  }
}

void main() {
  late _Dictionary repository;
  late YouTubeProvider provider;

  setUp(() {
    repository = _Dictionary();
    provider = YouTubeProvider(repository: repository);
  });
  tearDown(() => provider.dispose());

  test('lookup eviction never removes words from video history', () async {
    await provider.translateWord('first', videoId: 'video');
    for (var i = 1; i <= 256; i++) {
      await provider.translateWord('term-$i');
    }
    await provider.translateWord('term-1');
    expect(repository.calls, 257);
    expect(provider.translationHistoryFor('video').single.word, 'first');
    await provider.translateWord('first', videoId: 'video');
    expect(repository.calls, 258);
    expect(provider.translationHistoryFor('video'), hasLength(1));
  });

  test('only equivalent pending lookups share a read across videos', () async {
    final gate = repository.pending = Completer<String>();
    Future<WordTranslation> read(String word, String video) => provider
        .translateWord(word, videoId: video, contextSentence: 'A bank.');
    final results = Future.wait([
      read(' Bank ', 'one'),
      read('bank', 'one'),
      read('bank', 'two'),
      provider.translateWord('bank', lang: 'fr', contextSentence: 'A bank.'),
      provider.translateWord('bank', contextSentence: 'River bank.'),
    ]);
    gate.complete('answer');
    await results;
    expect(repository.calls, 3);
    for (final id in ['one', 'two']) {
      expect(
        provider.translationHistoryFor(id).single.contextSentence,
        'A bank.',
      );
    }
  });

  for (final resetAccount in [false, true]) {
    final action = resetAccount ? 'reset' : 'clearAll';
    test(
      '$action isolates both cache and pending reads from late results',
      () async {
        final previous = repository.pending = Completer<String>();
        final oldRead = provider.translateWord('bank', videoId: 'old');
        if (resetAccount) {
          provider.reset();
        } else {
          provider.clearAll();
        }
        final current = repository.pending = Completer<String>();
        final newRead = provider.translateWord('bank', videoId: 'new');
        previous.complete('old meaning');
        await oldRead;
        expect(provider.translationHistoryFor('old'), isEmpty);
        final repeated = provider.translateWord('bank', videoId: 'new');
        current.complete('new meaning');
        expect((await newRead).translation, 'new meaning');
        expect((await repeated).translation, 'new meaning');
        expect(repository.calls, 2);
        expect(
          provider.translationHistoryFor('new').single.translation,
          'new meaning',
        );
      },
    );
  }

  test('empty responses allow retry without duplicating history', () async {
    repository.pending = Completer<String>()..complete('');
    final empty = await provider.translateWord('retry', videoId: 'video');
    expect(empty.hasTranslation, isFalse);
    repository.pending = null;
    final found = await provider.translateWord('retry', videoId: 'video');
    expect(found.hasTranslation, isTrue);
    expect(repository.calls, 2);
    expect(
      provider.translationHistoryFor('video').single.hasTranslation,
      isTrue,
    );
  });

  test('identical taps notify once, a new sentence updates the row', () async {
    var changes = 0;
    provider.addListener(() => changes++);
    await Future.wait(
      List.generate(
        20,
        (_) => provider.translateWord(
          'bank',
          videoId: 'v',
          contextSentence: 'River bank.',
        ),
      ),
    );
    expect(changes, 1);
    await provider.translateWord(
      'bank',
      videoId: 'v',
      contextSentence: 'Another sentence.',
    );
    expect(changes, 2);
    expect(
      provider.translationHistoryFor('v').single.contextSentence,
      'Another sentence.',
    );
  });

  test(
    'an offline miss after eviction preserves the previous history',
    () async {
      await provider.translateWord('bank', videoId: 'v');
      for (var i = 0; i < 256; i++) {
        await provider.translateWord('other-$i');
      }
      repository.pending = Completer<String>()..complete('');
      await provider.translateWord('bank', videoId: 'v');
      expect(provider.translationHistoryFor('v').single.translation, 'vi');
    },
  );

  test('a lookup may finish after the player is disposed', () async {
    final closing = YouTubeProvider(repository: repository);
    final pending = repository.pending = Completer<String>();
    final result = closing.translateWord('bank', videoId: 'old');
    closing.dispose();
    pending.complete('done');
    await result;
    expect(closing.translationHistoryFor('old'), isEmpty);
  });
}
