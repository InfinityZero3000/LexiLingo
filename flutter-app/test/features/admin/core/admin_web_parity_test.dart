import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/navigation/admin_nav.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_web_action.dart';

void main() {
  test('every admin web menu entry has the same mobile access rule', () {
    final source = File('../admin-service/src/App.tsx').readAsStringSync();
    final menu = RegExp(
      r'to: "(/(?:admin|super)[^"]*)",(?: permission: "([^"]+)",)?',
    ).allMatches(source);
    final paths = <String>{};
    for (final entry in menu) {
      final path = entry[1]!;
      paths.add(path);
      final items = adminNavItems.where(
        (item) => adminWebPaths[item.route] == path,
      );
      expect(items, isNotEmpty, reason: path);
      for (final item in items) {
        expect(item.permission, entry[2], reason: path);
        expect(item.superOnly, path.startsWith('/super'), reason: path);
      }
    }
    expect(paths, adminWebPaths.values.toSet());
    expect(paths, hasLength(30));
  });
  test(
    'browser handoff accepts only known destinations and trusted environments',
    () {
      const api = 'https://api.lexilingo.me/api/v1';
      expect(
        adminBrowserUri('/users', api).toString(),
        '$adminWebUrl/admin/users',
      );
      expect(adminBrowserUri('/admin/settings', api)?.path, '/admin/settings');
      for (final route in [
        '/users/123',
        '/users?token=secret',
        '//host',
        'https://example.com',
        '/admin/../super',
      ]) {
        expect(adminBrowserUri(route, api), isNull);
      }
      for (final invalid in [
        'https://staging.invalid',
        'https://api.lexilingo.me.bad',
        'http://api.lexilingo.me',
      ]) {
        expect(adminBrowserUri('/users', invalid), isNull);
      }
      expect(
        adminBrowserUri('/users', api, origin: 'https://user:password@host'),
        isNull,
      );
      expect(adminBrowserUri('/users', api, origin: 'http://host'), isNull);
      expect(
        adminBrowserUri(
          '/shop',
          'http://dev',
          origin: 'https://admin.example.com',
        ).toString(),
        'https://admin.example.com/admin/shop',
      );
    },
  );
}
