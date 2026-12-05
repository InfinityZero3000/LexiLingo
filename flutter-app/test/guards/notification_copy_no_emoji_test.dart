import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('notification copy carries no emoji in any language', () {
    final emoji = RegExp(
      r'[\u{1F000}-\u{1FFFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]',
      unicode: true,
    );
    final offenders = <String>[];
    for (final file in Directory('assets/i18n').listSync().whereType<File>()) {
      if (!file.path.endsWith('.json')) continue;
      final notifications =
          (jsonDecode(file.readAsStringSync())
                  as Map<String, dynamic>)['notifications']
              as Map<String, dynamic>? ??
          {};
      void walk(String path, Object? node) {
        if (node is Map) {
          node.forEach((k, v) => walk('$path.$k', v));
        } else if (node is String && emoji.hasMatch(node)) {
          offenders.add('${file.path}:$path');
        }
      }

      walk('notifications', notifications);
    }
    expect(offenders, isEmpty);
  });
}
