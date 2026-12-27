import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Permanent deletion, bulk work, roles, money and partner keys are done on the
/// web admin only. This keeps their endpoints out of the phone app.
void main() {
  test('the mobile admin calls none of the web-only endpoints', () {
    final forbidden = {
      'a DELETE request': RegExp(r'([aA]pi|dio)\s*\.delete\('),
      'permanent deletion': RegExp(r'/permanent\b'),
      'bulk account changes': RegExp(r'bulk-action'),
      'wallet adjustment': RegExp(r'wallet/adjust'),
      'granting or revoking Premium': RegExp(r'entitlements/'),
      'role assignment': RegExp(r"(\$id|\$userId|_path\(\w+\)\})/role\b"),
      'role and permission editing': RegExp(
        r"[aA]pi\s*\.(post|put|patch)\(\s*'/admin/rbac",
      ),
      'gem limits': RegExp(r"[aA]pi\s*\.put\(\s*'?[^,;]*gem-?[lL]imits"),
      'issuing or revoking partner keys': RegExp(
        r'/admin/partner-keys[\s\S]*[aA]pi\s*\.(post|put)\(',
      ),
      'gifts other than gems': RegExp(r"'gift_type': (?!'gems')"),
    };
    final found = [
      for (final file
          in Directory('lib/features/admin')
              .listSync(recursive: true)
              .whereType<File>()
              .where((f) => f.path.endsWith('.dart')))
        for (final MapEntry(:key, :value) in forbidden.entries)
          if (value.hasMatch(file.readAsStringSync())) '${file.path}: $key',
    ];
    expect(found, isEmpty);
  });
}
