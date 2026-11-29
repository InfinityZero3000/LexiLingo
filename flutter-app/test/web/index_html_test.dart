import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('popup observer loads before Flutter starts authentication', () {
    final html = File('web/index.html').readAsStringSync();
    final observer = html.indexOf('<script src="auth_popup_loading.js"></script>');
    final bootstrap = html.indexOf('<script src="flutter_bootstrap.js"');
    expect(observer, greaterThanOrEqualTo(0));
    expect(observer, lessThan(bootstrap));
  });

  test('web shell turns off the browser tap highlight', () {
    final html = File('web/index.html').readAsStringSync();

    expect(
      html,
      matches(
        RegExp(r'html\s*\{\s*-webkit-tap-highlight-color:\s*transparent;'),
      ),
      reason:
          'Without it Chrome paints a blue veil over the full-page flutter-view',
    );
  });
}
