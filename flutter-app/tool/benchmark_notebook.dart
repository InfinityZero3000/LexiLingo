// Run in profile mode on the same device on both revisions.
// flutter run --profile -t tool/benchmark_notebook.dart
// This measures the notebook fixture, not authentication or app startup.
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show FrameTiming;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart';

class _Fixture extends MistakeNotebookRepository {
  final entries = List.generate(
    500,
    (i) => MistakeNotebookEntry(
      id: 'entry-$i',
      sourceType: 'book_quiz',
      sourceId: 'book',
      sourceTitle: 'Reading',
      question: 'Question $i',
      selectedAnswer: 'a',
      correctAnswer: 'b',
      explanation: '',
      skill: 'reading',
      createdAt: DateTime.utc(2026).subtract(Duration(minutes: i)),
    ),
  );

  @override
  Future<List<MistakeNotebookEntry>> getEntries({
    bool localOnly = false,
  }) async => entries;
}

int _p95(List<int> sample) {
  sample.sort();
  return sample[(sample.length * .95).ceil() - 1];
}

Future<void> main() async {
  final startup = Stopwatch()..start();
  final binding = WidgetsFlutterBinding.ensureInitialized();
  EasyLocalization.logger.enableLevels = [];
  final fixture = _Fixture();
  final revision = ValueNotifier(0);
  final timings = <FrameTiming>[];
  void collect(List<FrameTiming> values) => timings.addAll(values);
  binding.addTimingsCallback(collect);
  runApp(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      home: ValueListenableBuilder<int>(
        valueListenable: revision,
        builder: (_, _, _) => MistakeNotebookPage(repository: fixture),
      ),
    ),
  );
  await binding.waitUntilFirstFrameRasterized;
  final firstFrame = startup.elapsedMilliseconds;
  // Exercise rebuilds without recreating the route or fetching online data.
  Future<void> rebuild(int frames) async {
    for (var i = 0; i < frames; i++) {
      revision.value++;
      await binding.endOfFrame;
    }
  }

  await rebuild(20);
  await Future<void>.delayed(const Duration(milliseconds: 1200));
  timings.clear();
  final hz = binding.platformDispatcher.views.first.display.refreshRate;
  final budget = 1000000 / (hz > 0 ? hz : 60);
  final elapsed = Stopwatch()..start();
  for (var round = 0; round < 10; round++) {
    await rebuild(20);
  }
  elapsed.stop();
  // The engine batches timing callbacks in profile builds.
  await Future<void>.delayed(const Duration(milliseconds: 1200));
  binding.removeTimingsCallback(collect);
  if (timings.isEmpty) throw StateError('No engine frame timings');
  final ui = timings.map((f) => f.buildDuration.inMicroseconds).toList();
  final raster = timings.map((f) => f.rasterDuration.inMicroseconds).toList();
  final slow = List.generate(
    timings.length,
    (i) => i,
  ).where((i) => ui[i] > budget || raster[i] > budget).length;
  stdout.writeln(
    jsonEncode({
      'fixture': 'notebook-500',
      'firstRasterMs': firstFrame,
      'frames': timings.length,
      'rebuildsPerSecond': 200e6 / elapsed.elapsedMicroseconds,
      'uiP95us': _p95(ui),
      'rasterP95us': _p95(raster),
      'budgetUs': budget.round(),
      'overBudget': slow,
      'peakRssBytes': ProcessInfo.maxRss,
    }),
  );
  if (Platform.environment['FLUTTER_TESTER_BENCH'] == '1') exit(0);
}
