import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';

class _NetworkRepository extends BookRepository {
  _NetworkRepository(http.Client client, {super.now}) : super(client: client);

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
}

class _LocalRepository extends BookRepository {
  _LocalRepository(this.paths);
  final Map<String, String> paths;

  @override
  Future<String?> getDownloadedPath(String bookId) async => paths[bookId];
}

Book _book(String id) =>
    Book(id: id, title: id, downloadUrl: 'https://example.org/$id.txt');

void main() {
  test(
    'concurrent and repeated opens reuse the same UTF-8 text request',
    () async {
      final response = Completer<http.Response>();
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient((request) {
          requests++;
          return response.future;
        }),
      );
      final first = repo.fetchBookText(_book('aesop'));
      final second = repo.fetchBookText(_book('aesop'));
      response.complete(
        http.Response.bytes(utf8.encode('Æsop — naïve café'), 200),
      );
      expect(await first, 'Æsop — naïve café');
      expect(await second, 'Æsop — naïve café');
      expect(await repo.fetchBookText(_book('aesop')), 'Æsop — naïve café');
      expect(requests, 1);
    },
  );

  test('offline books without source URLs keep distinct cached text', () async {
    final directory = await Directory.systemTemp.createTemp('book-text-test');
    addTearDown(() => directory.delete(recursive: true));
    final first = await File(
      '${directory.path}/a.txt',
    ).writeAsString('First local volume');
    final second = await File(
      '${directory.path}/b.txt',
    ).writeAsString('Second local volume');
    final repo = _LocalRepository({'a': first.path, 'b': second.path});
    expect(
      await repo.fetchBookText(const Book(id: 'a', title: 'First')),
      'First local volume',
    );
    expect(
      await repo.fetchBookText(const Book(id: 'b', title: 'Second')),
      'Second local volume',
    );
    repo.clearTextCache();
    expect(
      await repo.fetchBookText(const Book(id: 'a', title: 'First')),
      'First local volume',
    );
    expect(await first.exists(), isTrue);
    expect(await second.exists(), isTrue);
  });

  test(
    'clearing memory releases cached text and fetches a fresh copy',
    () async {
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient((request) async {
          return http.Response('Book version ${++requests}', 200);
        }),
      );
      expect(await repo.fetchBookText(_book('a')), 'Book version 1');
      repo.clearTextCache();
      expect(await repo.fetchBookText(_book('a')), 'Book version 2');
      expect(requests, 2);
    },
  );

  test(
    'an old in-flight fetch cannot repopulate cleared memory or remove a new request',
    () async {
      final oldResponse = Completer<http.Response>();
      final newResponse = Completer<http.Response>();
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient((request) {
          return ++requests == 1 ? oldResponse.future : newResponse.future;
        }),
      );
      final oldFetch = repo.fetchBookText(_book('a'));
      await Future<void>.delayed(Duration.zero);
      repo.clearTextCache();
      final newFetch = repo.fetchBookText(_book('a'));
      await Future<void>.delayed(Duration.zero);
      oldResponse.complete(http.Response('Old content', 200));
      expect(await oldFetch, 'Old content');
      final coalesced = repo.fetchBookText(_book('a'));
      await Future<void>.delayed(Duration.zero);
      expect(requests, 2);
      newResponse.complete(http.Response('Fresh content', 200));
      expect(await newFetch, 'Fresh content');
      expect(await coalesced, 'Fresh content');
      expect(await repo.fetchBookText(_book('a')), 'Fresh content');
      expect(requests, 2);
    },
  );

  test(
    'late old text does not overwrite a fresh response after clear',
    () async {
      final oldResponse = Completer<http.Response>();
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient((request) {
          requests++;
          return requests == 1
              ? oldResponse.future
              : Future.value(http.Response('Fresh content', 200));
        }),
      );
      final oldFetch = repo.fetchBookText(_book('a'));
      await Future<void>.delayed(Duration.zero);
      repo.clearTextCache();
      expect(await repo.fetchBookText(_book('a')), 'Fresh content');
      oldResponse.complete(http.Response('Old content', 200));
      await oldFetch;
      expect(await repo.fetchBookText(_book('a')), 'Fresh content');
      expect(requests, 2);
    },
  );

  test(
    'book text expires after thirty minutes even when recently read',
    () async {
      var now = DateTime.utc(2026, 11, 29);
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient(
          (request) async => http.Response('Version ${++requests}', 200),
        ),
        now: () => now,
      );
      expect(await repo.fetchBookText(_book('a')), 'Version 1');
      now = now.add(const Duration(minutes: 29));
      expect(await repo.fetchBookText(_book('a')), 'Version 1');
      now = now.add(const Duration(minutes: 1));
      expect(await repo.fetchBookText(_book('a')), 'Version 2');
      expect(requests, 2);
    },
  );

  test(
    'pruning releases old books while keeping newer volumes reusable',
    () async {
      var now = DateTime.utc(2026, 11, 29);
      final requests = <String>[];
      final repo = _NetworkRepository(
        MockClient((request) async {
          requests.add(request.url.path);
          return http.Response('Book ${request.url.path}', 200);
        }),
        now: () => now,
      );
      await repo.fetchBookText(_book('a'));
      now = now.add(const Duration(minutes: 10));
      await repo.fetchBookText(_book('b'));
      now = now.add(const Duration(minutes: 20));
      repo.pruneTextCache();
      await repo.fetchBookText(_book('b'));
      await repo.fetchBookText(_book('a'));
      expect(requests, ['/a.txt', '/b.txt', '/a.txt']);
    },
  );

  test('aggregate text bytes evict the least recently read volume', () async {
    final requests = <String>[];
    final payload = 'a' * (1100 * 1024);
    final repo = _NetworkRepository(
      MockClient((request) async {
        requests.add(request.url.path);
        return http.Response(payload, 200);
      }),
    );
    await repo.fetchBookText(_book('a'));
    await repo.fetchBookText(_book('b'));
    await repo.fetchBookText(_book('a'));
    expect(requests, ['/a.txt', '/b.txt', '/a.txt']);
  });

  test(
    'a volume larger than the RAM budget is returned without being retained',
    () async {
      final requests = <String>[];
      final payload = 'a' * (2200 * 1024);
      final repo = _NetworkRepository(
        MockClient((request) async {
          requests.add(request.url.path);
          return http.Response(
            request.url.path == '/small.txt' ? 'Small book' : payload,
            200,
          );
        }),
      );
      await repo.fetchBookText(_book('small'));
      expect((await repo.fetchBookText(_book('large'))).length, payload.length);
      await repo.fetchBookText(_book('small'));
      await repo.fetchBookText(_book('large'));
      expect(requests, ['/small.txt', '/large.txt', '/large.txt']);
    },
  );

  test('text cache evicts the least recently read volume', () async {
    final requests = <String>[];
    final repo = _NetworkRepository(
      MockClient((request) async {
        requests.add(request.url.path);
        return http.Response('Text for ${request.url.path}', 200);
      }),
    );
    for (final id in ['a', 'b', 'c', 'a', 'd', 'b']) {
      await repo.fetchBookText(_book(id));
    }
    expect(requests, ['/a.txt', '/b.txt', '/c.txt', '/d.txt', '/b.txt']);
  });

  for (final body in [
    '\uFEFF <!doctype html><html>Unavailable</html>',
    '',
    '   ',
  ]) {
    test(
      'invalid text is rejected and retry performs a fresh request: $body',
      () async {
        var requests = 0;
        final repo = _NetworkRepository(
          MockClient((request) async {
            requests++;
            return http.Response.bytes(
              utf8.encode(requests == 1 ? body : 'Recovered text'),
              200,
            );
          }),
        );
        await expectLater(repo.fetchBookText(_book('a')), throwsException);
        expect(await repo.fetchBookText(_book('a')), 'Recovered text');
        expect(requests, 2);
      },
    );
  }

  test('a non-success response is not cached', () async {
    var requests = 0;
    final repo = _NetworkRepository(
      MockClient((request) async {
        requests++;
        return http.Response(
          requests == 1 ? 'upstream error' : 'Book text',
          requests == 1 ? 504 : 200,
        );
      }),
    );
    await expectLater(repo.fetchBookText(_book('a')), throwsException);
    expect(await repo.fetchBookText(_book('a')), 'Book text');
  });

  test(
    'malformed UTF-8 is rejected instead of showing replacement characters',
    () async {
      final repo = _NetworkRepository(
        MockClient((request) async => http.Response.bytes([0xc3, 0x28], 200)),
      );
      await expectLater(repo.fetchBookText(_book('a')), throwsFormatException);
    },
  );

  testWidgets('a stalled fetch times out and can be retried', (tester) async {
    var requests = 0;
    final repo = _NetworkRepository(
      MockClient((request) {
        requests++;
        return requests == 1
            ? Completer<http.Response>().future
            : Future.value(http.Response('Recovered', 200));
      }),
    );
    final failure = expectLater(
      repo.fetchBookText(_book('a')),
      throwsA(isA<TimeoutException>()),
    );
    await tester.pump();
    await tester.pump(
      BookRepository.textFetchTimeout + const Duration(seconds: 1),
    );
    await failure;
    expect(await repo.fetchBookText(_book('a')), 'Recovered');
  });

  testWidgets(
    'a late timed-out HTTP response cannot overwrite a successful retry',
    (tester) async {
      final oldResponse = Completer<http.Response>();
      var requests = 0;
      final repo = _NetworkRepository(
        MockClient((_) {
          requests++;
          return requests == 1
              ? oldResponse.future
              : Future.value(http.Response('Fresh retry text', 200));
        }),
      );
      final timeout = expectLater(
        repo.fetchBookText(_book('a')),
        throwsA(isA<TimeoutException>()),
      );
      await tester.pump();
      await tester.pump(
        BookRepository.textFetchTimeout + const Duration(seconds: 1),
      );
      await timeout;
      expect(await repo.fetchBookText(_book('a')), 'Fresh retry text');
      oldResponse.complete(http.Response('Late obsolete text', 200));
      await tester.pump();
      expect(await repo.fetchBookText(_book('a')), 'Fresh retry text');
      expect(requests, 2);
    },
  );
}
