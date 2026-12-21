// Run from flutter-app after flutter pub get:
//   dart tool/benchmark_runtime.dart
// The same cases run under flutter test in CI. Only work counts determine
// pass/fail. Compare timing samples from equivalent hosts and SDKs.
import 'dart:convert';
import 'dart:io';

Future<void> main() async {
  const test = 'test/performance/runtime_budget_test.dart';
  const marker = 'runtime-metric ';
  const runs = 3;
  final samples = <String, List<int>>{};
  for (var run = 0; run < runs; run++) {
    final result = await Process.run('flutter', [
      '--no-version-check',
      'test',
      '--no-pub',
      '-r',
      'expanded',
      test,
    ], runInShell: Platform.isWindows);
    if (result.exitCode != 0) {
      stderr.write(result.stdout);
      stderr.write(result.stderr);
      exitCode = result.exitCode;
      return;
    }
    for (final line in const LineSplitter().convert(result.stdout as String)) {
      if (!line.startsWith(marker)) continue;
      final values =
          jsonDecode(line.substring(marker.length)) as Map<String, dynamic>;
      for (final entry in values.entries) {
        (samples[entry.key] ??= []).add(entry.value as int);
      }
    }
  }

  if (samples.isEmpty || samples.values.any((v) => v.length != runs)) {
    throw StateError('Incomplete runtime measurements');
  }
  final medians = {
    for (final entry in samples.entries)
      entry.key: (entry.value.toList()..sort())[runs ~/ 2],
  };
  stdout.writeln(jsonEncode({'samples': samples, 'median': medians}));
}
