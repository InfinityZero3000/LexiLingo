import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lottie/lottie.dart';

// The old SuccessCheck.json parsed fine and drew only a green circle: a file
// that loads is not a file that draws what it should.
const _knownWarnings = {
  // Third-party art with a 3D layer and a layer effect; both are skipped and
  // the confetti still draws.
  'Confetti.json': 2,
};

Future<ui.Image> _frame(LottieComposition composition, double progress) async {
  final recorder = ui.PictureRecorder();
  LottieDrawable(composition)
    ..setProgress(progress)
    ..draw(Canvas(recorder), const Rect.fromLTWH(0, 0, 128, 128));
  return recorder.endRecording().toImage(128, 128);
}

Future<List<int>> _pixels(ui.Image image, {int minAlpha = 200}) async {
  final bytes = (await image.toByteData(format: ui.ImageByteFormat.rawRgba))!;
  return [
    for (var i = 0; i < bytes.lengthInBytes; i += 4)
      if (bytes.getUint8(i + 3) > minAlpha) bytes.getUint32(i),
  ];
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  final files =
      Directory('animation')
          .listSync()
          .whereType<File>()
          .where((f) => f.path.endsWith('.json'))
          .toList()
        ..sort((a, b) => a.path.compareTo(b.path));

  testWidgets('every bundled animation parses cleanly and draws', (
    tester,
  ) async {
    final problems = <String>[];
    await tester.runAsync(() async {
      for (final file in files) {
        final name = file.uri.pathSegments.last;
        final composition = await LottieComposition.fromBytes(
          file.readAsBytesSync(),
        );
        final warnings = composition.warnings.length;
        if (warnings != (_knownWarnings[name] ?? 0)) {
          problems.add('$name: $warnings warnings ${composition.warnings}');
        }
        var painted = 0;
        for (final t in const [.1, .3, .5, .7, .9]) {
          final n = (await _pixels(
            await _frame(composition, t),
            minAlpha: 8,
          )).length;
          if (n > painted) painted = n;
        }
        if (painted < 300) problems.add('$name: at most $painted px drawn');
      }
    });
    expect(problems, isEmpty);
  });

  testWidgets('the success check ends with a check mark, not a bare disc', (
    tester,
  ) async {
    late Set<int> colours;
    await tester.runAsync(() async {
      final composition = await LottieComposition.fromBytes(
        File('animation/SuccessCheck.json').readAsBytesSync(),
      );
      final pixels = await _pixels(await _frame(composition, .95));
      final counts = <int, int>{};
      for (final p in pixels) {
        counts[p] = (counts[p] ?? 0) + 1;
      }
      colours = {
        for (final e in counts.entries)
          if (e.value > 150) e.key,
      };
    });
    // Disc fill, outline and the check stroke.
    expect(colours.length, greaterThanOrEqualTo(3));
  });
}
