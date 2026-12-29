import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// web/privacy.html says Meta is involved only when someone signs in with
/// Facebook, but its SDK starts with the app.
void main() {
  test('the Facebook SDK reports nothing on its own', () {
    final manifest = File(
      'android/app/src/main/AndroidManifest.xml',
    ).readAsStringSync();
    final plist = File('ios/Runner/Info.plist').readAsStringSync();
    for (final flag in ['AutoLogAppEvents', 'AdvertiserIDCollection']) {
      expect(
        manifest,
        contains('com.facebook.sdk.${flag}Enabled" android:value="false"'),
      );
      expect(
        plist,
        matches(RegExp('<key>Facebook${flag}Enabled</key>\\s*<false/>')),
      );
    }
  });
}
