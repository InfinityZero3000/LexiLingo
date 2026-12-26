import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  // scripts/fingerprint_web_fonts.py leaves these fonts out of the web build.
  test('no screen uses a Phosphor style the web build does not ship', () {
    final script = File('scripts/fingerprint_web_fonts.py').readAsStringSync();
    final dropped = RegExp(
      r'phosphor_flutter/Phosphor(\w+)"',
    ).allMatches(script).map((m) => m[1]!).toSet();
    expect(dropped, {'Thin', 'Light', 'Duotone'});

    final styles = dropped.join('|');
    final used = RegExp(
      'PhosphorIcons($styles)\\b'
      '|PhosphorIconsStyle\\.(${styles.toLowerCase()})\\b'
      '|Phosphor($styles)[\'"]',
    );
    final offenders = [
      for (final file in Directory('lib').listSync(recursive: true))
        if (file is File &&
            file.path.endsWith('.dart') &&
            used.hasMatch(file.readAsStringSync()))
          file.path,
    ];
    expect(offenders, isEmpty);
  });
}
