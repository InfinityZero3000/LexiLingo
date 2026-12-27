import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/auth/data/auth_repository.dart';
import 'package:lexilingo_app/features/admin/features/auth/presentation/auth_provider.dart';

AdminUser _user({int level = 1}) => AdminUser(
  id: '1',
  email: 'a@b.c',
  displayName: 'A',
  roleSlug: level >= 2 ? 'super_admin' : (level == 1 ? 'admin' : 'user'),
  roleLevel: level,
  isSuperAdmin: level >= 2,
  isAdmin: level >= 1,
  hasUserAccount: true,
);

class _FakeRepo implements AuthRepository {
  AdminUser? me;
  Object? error;
  int calls = 0;
  final pending = <Completer<AdminUser?>>[];

  @override
  Future<AdminUser?> getMe() async {
    calls++;
    if (pending.isNotEmpty) return pending.removeAt(0).future;
    if (error != null) throw error!;
    return me;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  setUpAll(() => dotenv.loadFromString(isOptional: true));

  for (final failed in [true, false]) {
    test(
      'retry drops prior access and ignores a late ${failed ? "error" : "admin"}',
      () async {
        final repo = _FakeRepo()..me = _user(level: 2);
        final auth = AuthProvider(repository: repo);
        await auth.init();
        expect(auth.isSuperAdmin, isTrue);
        final old = Completer<AdminUser?>();
        final current = Completer<AdminUser?>();
        repo.pending.addAll([old, current]);
        final recheck = auth.init();
        expect(auth.user, isNull);
        expect(auth.state, AuthState.unknown);
        expect(auth.isSuperAdmin, isFalse);
        final retry = auth.retry();
        current.complete(_user(level: 0));
        await retry;
        expect(auth.state, AuthState.forbidden);
        if (failed) {
          old.completeError(StateError('expired'));
        } else {
          old.complete(_user(level: 2));
        }
        await recheck;
        expect(auth.state, AuthState.forbidden);
        expect(auth.isSuperAdmin, isFalse);
        expect(auth.errorText, isNull);
      },
    );
  }

  test(
    'disposing the auth provider invalidates the outstanding check',
    () async {
      final response = Completer<AdminUser?>();
      final repo = _FakeRepo()..pending.add(response);
      final auth = AuthProvider(repository: repo);
      final request = auth.init();
      auth.dispose();
      response.complete(_user(level: 2));
      await request;
      expect(auth.user, isNull);
    },
  );

  test('an admin account is let in', () async {
    final auth = AuthProvider(repository: _FakeRepo()..me = _user(level: 2));
    expect(auth.state, AuthState.unknown);
    await auth.init();
    expect(auth.state, AuthState.authenticated);
    expect(auth.isSuperAdmin, isTrue);
  });

  test('a learner without an admin role is forbidden', () async {
    final auth = AuthProvider(repository: _FakeRepo()..me = _user(level: 0));
    await auth.init();
    expect(auth.state, AuthState.forbidden);
    expect(auth.isAuthenticated, isFalse);
  });

  test('no learner session means unauthenticated', () async {
    final auth = AuthProvider(repository: _FakeRepo());
    await auth.init();
    expect(auth.state, AuthState.unauthenticated);
    expect(auth.user, isNull);
  });

  test('a network failure is an error with a retry that can recover', () async {
    final repo = _FakeRepo()
      ..error = DioException(
        requestOptions: RequestOptions(path: '/users/me'),
        type: DioExceptionType.connectionTimeout,
      );
    final auth = AuthProvider(repository: repo);
    await auth.init();
    expect(auth.state, AuthState.failed);
    expect(auth.errorText, isNotNull);

    repo
      ..error = null
      ..me = _user();
    await auth.retry();
    expect(repo.calls, 2);
    expect(auth.state, AuthState.authenticated);
    expect(auth.errorText, isNull);
  });
}
