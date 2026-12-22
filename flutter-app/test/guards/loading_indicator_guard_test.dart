import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// A bar or ring without a `value` says only "wait", and a bar dropped into a
/// column pushes the page down and back up. Use a skeleton shaped like the
/// content (`core/widgets/skeleton_loading.dart`), or `AppLoader` when there is
/// no layout to preview. Bars and rings that show real progress are fine.
const _allowed = {
  'lib/core/widgets/app_loader.dart': 'shown when the animation cannot load',
  'lib/core/widgets/lottie_animation_widget.dart':
      'shown until an animation has loaded',
};

Iterable<int> _indeterminate(String source) sync* {
  final call = RegExp(
    r'\b(?:Linear|Circular)ProgressIndicator(?:\.adaptive)?\(',
  );
  for (final match in call.allMatches(source)) {
    var depth = 1;
    var end = match.end;
    while (depth > 0 && end < source.length) {
      if (source[end] == '(') depth++;
      if (source[end] == ')') depth--;
      end++;
    }
    if (!RegExp(r'\bvalue:').hasMatch(source.substring(match.end, end))) {
      yield '\n'.allMatches(source.substring(0, match.start)).length + 1;
    }
  }
}

void main() {
  test('no screen shows an endless bar or ring', () {
    final offenders = <String>[
      for (final file
          in Directory('lib')
              .listSync(recursive: true)
              .whereType<File>()
              .where((f) => f.path.endsWith('.dart')))
        if (!_allowed.containsKey(file.path.replaceAll('\\', '/')))
          for (final line in _indeterminate(file.readAsStringSync()))
            '${file.path}:$line',
    ];
    expect(offenders, isEmpty);
  });

  test('every allowed file still needs its exception', () {
    for (final path in _allowed.keys) {
      expect(
        _indeterminate(File(path).readAsStringSync()),
        isNotEmpty,
        reason: path,
      );
    }
  });
}
