import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Transient messages go through `AppNotifier` so they look, last and announce
/// themselves the same everywhere. A screen that truly needs its own SnackBar
/// (custom content, progress) is listed here with the reason.
const _allowed = <String, String>{
  'lib/core/ui/app_notifier.dart': 'the one implementation',
};

void main() {
  test('no screen shows a SnackBar directly', () {
    final offenders = <String>[];
    final files = Directory('lib')
        .listSync(recursive: true)
        .whereType<File>()
        .where((f) => f.path.endsWith('.dart'));
    final pattern = RegExp(r'\bshowSnackBar\(|(?<![\w])SnackBar\(');
    for (final file in files) {
      final path = file.path.replaceAll('\\', '/');
      if (_allowed.containsKey(path)) continue;
      final source = file.readAsStringSync();
      for (final match in pattern.allMatches(source)) {
        final line =
            '\n'.allMatches(source.substring(0, match.start)).length + 1;
        offenders.add('$path:$line');
      }
    }
    expect(
      offenders,
      isEmpty,
      reason:
          'Use AppNotifier.success/error/info/warning, or list the file '
          'in _allowed with a reason:\n${offenders.join('\n')}',
    );
  });
}
