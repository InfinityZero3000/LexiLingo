import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// iOS opens a universal link only for an app id the AASA lists.
void main() {
  test('the AASA lists the app id Xcode builds', () {
    final project = File(
      'ios/Runner.xcodeproj/project.pbxproj',
    ).readAsStringSync();
    final teams = RegExp(
      r'DEVELOPMENT_TEAM = (\w+);',
    ).allMatches(project).map((m) => m.group(1)!).toSet();
    final bundles = RegExp(r'PRODUCT_BUNDLE_IDENTIFIER = ([\w.]+);')
        .allMatches(project)
        .map((m) => m.group(1)!)
        .where((id) => !id.endsWith('.RunnerTests'))
        .toSet();
    expect(teams, isNotEmpty);
    expect(bundles, isNotEmpty);

    final aasa =
        jsonDecode(
              File(
                'web/.well-known/apple-app-site-association',
              ).readAsStringSync(),
            )
            as Map<String, dynamic>;
    final details =
        ((aasa['applinks'] as Map<String, dynamic>)['details'] as List)
            .cast<Map<String, dynamic>>();
    final appIds = details.map((entry) => entry['appID']).toSet();

    for (final team in teams) {
      for (final bundle in bundles) {
        expect(appIds, contains('$team.$bundle'));
      }
    }
    for (final entry in details) {
      expect(entry['paths'], details.first['paths']);
    }
  });
}
