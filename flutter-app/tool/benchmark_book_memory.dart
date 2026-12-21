// Run on a native debug target with the Dart VM service enabled:
//   flutter run --debug -t tool/benchmark_book_memory.dart
// Compare fresh processes. Only the provider holds the book, no reader UI.
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';
import 'dart:isolate';

import 'package:flutter/widgets.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

class _Books extends BookRepository {
  @override
  Future<UserBook?> getProgress(String bookId) async => null;
  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => const [];
  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
  @override
  Future<String> fetchBookText(Book book) async =>
      book.id == 'warm' ? 'short text' : 'readerĀ ' * 500000;
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final service = (await developer.Service.getInfo()).serverUri;
  final isolate = developer.Service.getIsolateId(Isolate.current);
  if (service == null || isolate == null) {
    throw StateError('A debug VM service is required');
  }

  final client = HttpClient();
  final provider = BookProvider(repository: _Books());
  // Ask this process's VM for a full collection before reading live heap.
  Future<int> heapBytes() async {
    final url = service
        .resolve('getAllocationProfile')
        .replace(queryParameters: {'isolateId': isolate, 'gc': 'true'});
    final request = await client.getUrl(url);
    final response = await request.close();
    final data = jsonDecode(await response.transform(utf8.decoder).join());
    return data['result']['memoryUsage']['heapUsage'] as int;
  }

  try {
    await provider.openBook(const Book(id: 'warm', title: 'Warm'));
    await provider.loadBookText();
    await heapBytes();
    await heapBytes();
    final before = await heapBytes();
    final watch = Stopwatch()..start();
    await provider.openBook(const Book(id: 'fixture', title: 'Novel'));
    await provider.loadBookText();
    watch.stop();
    final after = await heapBytes();
    final pages = provider.pages;
    if (pages.length != 2000 ||
        pages[999].length != 1999 ||
        pages.last.length != 1999) {
      throw StateError('Unexpected pagination');
    }
    stdout.writeln(
      jsonEncode({
        'fixture': 'book-4m-utf16',
        'pages': pages.length,
        'loadUs': watch.elapsedMicroseconds,
        'heapBeforeBytes': before,
        'heapAfterBytes': after,
        'heapDeltaBytes': after - before,
        'rssBytes': ProcessInfo.currentRss,
      }),
    );
  } finally {
    provider.dispose();
    client.close(force: true);
  }
  if (Platform.environment['FLUTTER_TESTER_BENCH'] == '1') exit(0);
}
