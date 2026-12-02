// Run: dart run tool/benchmark_book_pagination.dart
// Algorithm-only worst case, not app loading time or frame rate.
// Mirrors the original and bounded paragraph-boundary searches.
import 'dart:convert';
import 'dart:io';

int paginate(String text, {required bool bounded}) {
  var offset = 0;
  var checksum = 0;
  while (offset < text.length) {
    var end = (offset + 2000).clamp(0, text.length);
    if (end < text.length) {
      final from = (end - 200).clamp(offset + 1, text.length);
      int next;
      if (bounded) {
        final searchEnd = (end + 202).clamp(from, text.length);
        final relative = text.substring(from, searchEnd).indexOf('\n\n');
        next = relative < 0 ? -1 : from + relative;
      } else {
        next = text.indexOf('\n\n', from);
      }
      if (next != -1 && next <= end + 200) end = next + 2;
    }
    checksum += text.substring(offset, end).trim().length;
    offset = end;
  }
  return checksum;
}

void main() {
  paginate('a' * 20000, bounded: false);
  paginate('a' * 20000, bounded: true);
  for (final length in [2000000]) {
    final text = 'a' * length;
    final result = <String, Object>{'bytes': length};
    for (final bounded in [false, true]) {
      final times = <int>[];
      for (var i = 0; i < 3; i++) {
        final sw = Stopwatch()..start();
        final checksum = paginate(text, bounded: bounded);
        sw.stop();
        if (checksum != length) throw StateError('content mismatch');
        times.add(sw.elapsedMicroseconds);
      }
      times.sort();
      result[bounded ? 'bounded_median_us' : 'original_median_us'] = times[1];
    }
    stdout.writeln(jsonEncode(result));
  }
}
