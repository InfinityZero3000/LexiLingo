import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/services/podcast_artwork_cache.dart';

void main() {
  late Directory dir;

  setUp(() => dir = Directory.systemTemp.createTempSync('art_cache_test'));
  tearDown(() => dir.deleteSync(recursive: true));

  test(
    'fetches an http cover over https and returns a readable file',
    () async {
      final requested = <Uri>[];
      final client = MockClient((req) async {
        requested.add(req.url);
        return http.Response.bytes([1, 2, 3], 200);
      });

      final uri = await cachePodcastArtwork(
        'http://cdn.example.com/cover.jpg',
        client: client,
        cacheDir: dir,
      );

      expect(requested.single.scheme, 'https');
      expect(uri!.scheme, 'file');
      expect(File.fromUri(uri).readAsBytesSync(), [1, 2, 3]);
    },
  );

  test('serves a repeat from disk without a second request', () async {
    var calls = 0;
    final client = MockClient((_) async {
      calls++;
      return http.Response.bytes([9], 200);
    });

    final first = await cachePodcastArtwork(
      'https://cdn.example.com/a.png',
      client: client,
      cacheDir: dir,
    );
    final second = await cachePodcastArtwork(
      'https://cdn.example.com/a.png',
      client: client,
      cacheDir: dir,
    );

    expect(second, first);
    expect(calls, 1);
  });

  test('returns null and leaves no file when the cover is missing', () async {
    final client = MockClient((_) async => http.Response('nope', 404));

    final uri = await cachePodcastArtwork(
      'https://cdn.example.com/gone.png',
      client: client,
      cacheDir: dir,
    );

    expect(uri, isNull);
    expect(dir.listSync(), isEmpty);
  });

  test('returns null on a network error or an unusable url', () async {
    final failing = MockClient((_) async => throw const SocketException('x'));

    expect(
      await cachePodcastArtwork(
        'https://cdn.example.com/a.png',
        client: failing,
        cacheDir: dir,
      ),
      isNull,
    );
    expect(await cachePodcastArtwork('not a url', cacheDir: dir), isNull);
  });

  test('refuses a page that is not an image', () async {
    final client = MockClient(
      (_) async => http.Response(
        '<html>portal</html>',
        200,
        headers: {'content-type': 'text/html'},
      ),
    );

    final uri = await cachePodcastArtwork(
      'https://cdn.example.com/a.png',
      client: client,
      cacheDir: dir,
    );

    expect(uri, isNull);
    expect(dir.listSync(), isEmpty);
  });

  test('fetches again once the saved cover is a week old', () async {
    var calls = 0;
    final client = MockClient((_) async {
      calls++;
      return http.Response.bytes([calls], 200);
    });
    final first = await cachePodcastArtwork(
      'https://cdn.example.com/a.png',
      client: client,
      cacheDir: dir,
    );
    File.fromUri(
      first!,
    ).setLastModifiedSync(DateTime.now().subtract(const Duration(days: 8)));

    final second = await cachePodcastArtwork(
      'https://cdn.example.com/a.png',
      client: client,
      cacheDir: dir,
    );

    expect(calls, 2);
    expect(File.fromUri(second!).readAsBytesSync(), [2]);
    expect(dir.listSync().where((f) => f.path.endsWith('.part')), isEmpty);
  });
}
