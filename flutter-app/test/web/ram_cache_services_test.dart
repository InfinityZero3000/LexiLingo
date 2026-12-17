@TestOn('browser')
library;

import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/encrypted_local_cache_service.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';

void main() {
  final public = LocalCacheService.instance;
  final secure = EncryptedLocalCacheService.instance;

  setUp(() {
    public.clearMemory();
    secure.clearMemory();
  });
  tearDown(() {
    public.clearMemory();
    secure.clearMemory();
  });

  test(
    'public API cache evicts least used entries at its count limit',
    () async {
      for (var i = 0; i < 256; i++) {
        await public.put('news:$i', 'news', {'item': i});
      }
      expect(await public.get('news:0'), {'item': 0});
      await public.put('news:256', 'news', {'item': 128});
      expect(await public.getCacheSize(), 256);
      expect(await public.get('news:1'), isNull);
      expect(await public.get('news:0'), {'item': 0});
    },
  );

  test(
    'public memory budget rejects oversized payloads while retaining small values',
    () async {
      await public.put('small', 'book', {'value': 'retained'});
      await public.put('large', 'book', {'value': 'a' * (5 * 1024 * 1024)});
      expect(await public.get('large'), isNull);
      expect(await public.get('small'), {'value': 'retained'});
    },
  );

  test(
    'clearing public cache while a request is in flight prevents its retention',
    () async {
      final response = Completer<Map<String, dynamic>>();
      final request = public.getOrFetch(
        key: 'news:pending',
        type: 'news',
        fetchFn: () => response.future,
      );
      public.clearMemory();
      response.complete({'version': 'old'});
      expect(await request, {'version': 'old'});
      expect(await public.get('news:pending'), isNull);
      expect(
        await public.getOrFetch(
          key: 'news:pending',
          type: 'news',
          fetchFn: () async => {'version': 'new'},
        ),
        {'version': 'new'},
      );
      expect(await public.get('news:pending'), {'version': 'new'});
    },
  );

  test(
    'explicit public key invalidation blocks an older pending list',
    () async {
      final response = Completer<List<dynamic>>();
      final request = public.getOrFetchList(
        key: 'news:pending',
        type: 'news',
        fetchFn: () => response.future,
      );
      await public.invalidate('news:pending');
      response.complete(['old']);
      expect(await request, ['old']);
      expect(await public.get('news:pending'), isNull);
    },
  );

  test(
    'sign-out memory invalidation preserves public content and blocks pending user data',
    () async {
      await public.put('news:public', 'news', {'title': 'Public'});
      await public.put('xp:old', 'game', {'xp': 100});
      final response = Completer<Map<String, dynamic>>();
      final request = public.getOrFetch(
        key: 'proficiency:pending',
        type: 'game',
        fetchFn: () => response.future,
      );
      public.clearUserMemory();
      response.complete({'level': 'old-user'});
      await request;
      expect(await public.get('news:public'), {'title': 'Public'});
      expect(await public.get('xp:old'), isNull);
      expect(await public.get('proficiency:pending'), isNull);
    },
  );

  test(
    'secure RAM cache isolates users and its quota evicts old entries',
    () async {
      for (var i = 0; i < 129; i++) {
        await secure.putJson(
          userScope: 'u1',
          namespace: 'profile',
          key: '$i',
          value: {'item': i},
        );
      }
      expect(
        await secure.getMap(
          userScope: 'u1',
          namespace: 'profile',
          key: '0',
          enforceTtl: true,
        ),
        isNull,
      );
      expect(
        await secure.getMap(
          userScope: 'u1',
          namespace: 'profile',
          key: '128',
          enforceTtl: true,
        ),
        {'item': 128},
      );
      expect(
        await secure.getMap(
          userScope: 'u2',
          namespace: 'profile',
          key: '128',
          enforceTtl: true,
        ),
        isNull,
      );
    },
  );

  test(
    'clearing secure memory cannot be undone by a late user request',
    () async {
      final response = Completer<Map<String, dynamic>>();
      final request = secure.getOrFetchMap(
        userScope: 'old-user',
        namespace: 'profile',
        key: 'pending',
        fetchFn: () => response.future,
      );
      await Future<void>.delayed(Duration.zero);
      secure.clearMemory();
      response.complete({'name': 'Previous user'});
      expect(await request, {'name': 'Previous user'});
      expect(
        await secure.getMap(
          userScope: 'old-user',
          namespace: 'profile',
          key: 'pending',
          enforceTtl: false,
        ),
        isNull,
      );
    },
  );

  test(
    'clearing one secure user keeps other user data and prevents late scoped writes',
    () async {
      await secure.putJson(
        userScope: 'u2',
        namespace: 'progress',
        key: 'saved',
        value: {'page': 5},
      );
      final response = Completer<List<dynamic>>();
      final request = secure.getOrFetchList(
        userScope: 'u1',
        namespace: 'vocab',
        key: 'pending',
        fetchFn: () => response.future,
      );
      await Future<void>.delayed(Duration.zero);
      await secure.clearUserScope('u1');
      response.complete(['old vocabulary']);
      await request;
      expect(
        await secure.getList(
          userScope: 'u1',
          namespace: 'vocab',
          key: 'pending',
          enforceTtl: false,
        ),
        isNull,
      );
      expect(
        await secure.getMap(
          userScope: 'u2',
          namespace: 'progress',
          key: 'saved',
          enforceTtl: true,
        ),
        {'page': 5},
      );
    },
  );

  test(
    'public type invalidation blocks pending data and keeps other content',
    () async {
      await public.put('news:old', 'news', {'version': 'old'});
      await public.put('book:one', 'book', {'title': 'Retained'});
      final response = Completer<Map<String, dynamic>>();
      final request = public.getOrFetch(
        key: 'news:pending',
        type: 'news',
        fetchFn: () => response.future,
      );
      expect(await public.invalidateType('news'), 1);
      response.complete({'version': 'late'});
      await request;
      expect(await public.get('news:old'), isNull);
      expect(await public.get('news:pending'), isNull);
      expect(await public.get('book:one'), {'title': 'Retained'});
    },
  );

  test(
    'secure key invalidation blocks a request started before the entry existed',
    () async {
      final response = Completer<Map<String, dynamic>>();
      final request = secure.getOrFetchMap(
        userScope: 'u1',
        namespace: 'profile',
        key: 'pending',
        fetchFn: () => response.future,
      );
      await Future<void>.delayed(Duration.zero);
      await secure.invalidate(
        userScope: 'u1',
        namespace: 'profile',
        key: 'pending',
      );
      response.complete({'name': 'late'});
      await request;
      expect(
        await secure.getMap(
          userScope: 'u1',
          namespace: 'profile',
          key: 'pending',
          enforceTtl: false,
        ),
        isNull,
      );
    },
  );

  test(
    'secure namespace invalidation preserves adjacent namespaces and users',
    () async {
      for (final scope in ['u1', 'u10']) {
        for (final namespace in ['profile', 'profile_extra']) {
          await secure.putJson(
            userScope: scope,
            namespace: namespace,
            key: 'saved',
            value: {'scope': scope, 'namespace': namespace},
          );
        }
      }
      final response = Completer<List<dynamic>>();
      final request = secure.getOrFetchList(
        userScope: 'u1',
        namespace: 'profile',
        key: 'pending',
        fetchFn: () => response.future,
      );
      await Future<void>.delayed(Duration.zero);
      await secure.invalidateNamespace(userScope: 'u1', namespace: 'profile');
      response.complete(['late']);
      await request;
      expect(
        await secure.getList(
          userScope: 'u1',
          namespace: 'profile',
          key: 'pending',
          enforceTtl: false,
        ),
        isNull,
      );
      for (final scope in ['u1', 'u10']) {
        for (final namespace in ['profile', 'profile_extra']) {
          final value = await secure.getMap(
            userScope: scope,
            namespace: namespace,
            key: 'saved',
            enforceTtl: false,
          );
          expect(
            value,
            scope == 'u1' && namespace == 'profile'
                ? isNull
                : {'scope': scope, 'namespace': namespace},
          );
        }
      }
    },
  );
}
