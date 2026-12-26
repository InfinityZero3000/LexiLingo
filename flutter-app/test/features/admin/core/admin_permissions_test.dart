import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/network/admin_api_error.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';

void main() {
  test('clear prevents an old session restoring privileges', () async {
    final response = Completer<dynamic>();
    final p = AdminPermissions(fetch: () => response.future)
      ..apply({'all': true});
    final request = p.load();
    expect(p.isLoading, isTrue);
    expect(p.can('users:read'), isFalse);
    p.clear();
    response.complete({'all': true});
    await request;
    expect(p.status, AdminPermissionsStatus.idle);
    expect(p.hasAll, isFalse);
    expect(p.can('users:read'), isFalse);
  });

  for (final fails in [false, true]) {
    test(
      'latest load wins over a stale ${fails ? "error" : "success"}',
      () async {
        final old = Completer<dynamic>();
        final current = Completer<dynamic>();
        final requests = [old, current];
        final p = AdminPermissions(fetch: () => requests.removeAt(0).future);
        final first = p.load();
        final second = p.load();
        current.complete({
          'permissions': ['shop:read'],
        });
        await second;
        if (fails) {
          old.completeError(StateError('expired'));
        } else {
          old.complete({'all': true});
        }
        await first;
        expect(p.isReady, isTrue);
        expect(p.error, isNull);
        expect(p.can('shop:read'), isTrue);
        expect(p.can('users:read'), isFalse);
      },
    );
  }

  test('can() matches exact slugs and the resource:manage wildcard', () {
    final p = AdminPermissions()
      ..apply({
        'all': false,
        'permissions': ['users:read', 'courses:manage'],
      });
    expect(p.can('users:read'), isTrue);
    expect(p.can('users:update'), isFalse);
    expect(p.can('courses:delete'), isTrue);
    expect(p.can('content:read'), isFalse);
    expect(p.canAny('users'), isTrue);
    expect(p.canAny('rbac'), isFalse);
  });

  test('all grants everything', () {
    final p = AdminPermissions()..apply({'all': true, 'permissions': []});
    expect(p.can('rbac:manage'), isTrue);
    expect(p.hasAll, isTrue);
  });

  test('reads a {data} envelope', () {
    final p = AdminPermissions()
      ..apply({
        'data': {
          'all': false,
          'permissions': ['ops:read'],
        },
      });
    expect(p.can('ops:read'), isTrue);
  });

  for (final bad in [
    null,
    'oops',
    <String, dynamic>{},
    {'all': false},
    {'permissions': 'users:read'},
  ]) {
    test('an unreadable answer ($bad) is a failure, not no access', () async {
      final p = AdminPermissions(fetch: () async => bad);
      await p.load();
      expect(p.status, AdminPermissionsStatus.failed);
      expect(p.error, isNotNull);
      expect(p.can('users:read'), isFalse);
    });
  }

  test('load() fetches and notifies; a failure fails closed', () async {
    var calls = 0;
    final p = AdminPermissions(
      fetch: () async {
        calls++;
        return {
          'all': false,
          'permissions': ['users:read'],
        };
      },
    );
    var notified = 0;
    p.addListener(() => notified++);
    await p.load();
    expect(calls, 1);
    expect(p.isReady, isTrue);
    expect(p.can('users:read'), isTrue);
    expect(notified, greaterThanOrEqualTo(2));

    final failing = AdminPermissions(fetch: () async => throw StateError('x'));
    await failing.load();
    expect(failing.status, AdminPermissionsStatus.failed);
    expect(failing.error?.kind, AdminErrorKind.unknown);
    expect(failing.can('users:read'), isFalse);
  });

  test('clear() forgets everything', () {
    final p = AdminPermissions()..apply({'all': true, 'permissions': []});
    p.clear();
    expect(p.status, AdminPermissionsStatus.idle);
    expect(p.can('users:read'), isFalse);
  });
}
