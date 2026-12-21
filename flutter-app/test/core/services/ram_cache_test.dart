import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/ram_cache.dart';

void main() {
  final start = DateTime.utc(2026, 11, 29);
  late DateTime now;
  late RamCache<String> cache;

  setUp(() {
    now = start;
    cache = RamCache<String>(maxEntries: 3, maxBytes: 10, now: () => now);
  });

  void put(
    String key, {
    int bytes = 2,
    Duration ttl = const Duration(minutes: 30),
  }) {
    cache.put(key, key, sizeBytes: bytes, retention: ttl);
  }

  test(
    'successful reads retain the most recently used entries at the count limit',
    () {
      for (final key in ['a', 'b', 'c']) {
        put(key);
      }
      expect(cache.get('a'), 'a');
      put('d');
      expect(cache.keys.toSet(), {'a', 'c', 'd'});
      expect(cache.get('b'), isNull);
      expect(cache.length, 3);
      expect(cache.sizeBytes, 6);
    },
  );

  test('byte budget evicts old entries even below the entry count limit', () {
    put('a', bytes: 5);
    put('b', bytes: 4);
    put('c', bytes: 3);
    expect(cache.keys.toSet(), {'b', 'c'});
    expect(cache.sizeBytes, 7);
  });

  test('replacing a value accounts only for its new size', () {
    put('a', bytes: 7);
    put('b', bytes: 2);
    cache.put(
      'a',
      'replacement',
      sizeBytes: 3,
      retention: const Duration(minutes: 30),
    );
    expect(cache.get('a'), 'replacement');
    expect(cache.get('b'), 'b');
    expect(cache.length, 2);
    expect(cache.sizeBytes, 5);
  });

  test(
    'oversized and zero-retention results do not displace unrelated values',
    () {
      put('a');
      expect(
        cache.put(
          'huge',
          'huge',
          sizeBytes: 11,
          retention: const Duration(minutes: 30),
        ),
        isFalse,
      );
      expect(
        cache.put('expired', 'expired', sizeBytes: 1, retention: Duration.zero),
        isFalse,
      );
      expect(cache.keys.toList(), ['a']);
      expect(cache.sizeBytes, 2);
    },
  );

  test('expiration is absolute and reads do not extend retention', () {
    put('a');
    now = start.add(const Duration(minutes: 29));
    expect(cache.get('a'), 'a');
    now = start.add(const Duration(minutes: 30));
    expect(cache.get('a'), isNull);
    expect(cache.sizeBytes, 0);
    expect(cache.length, 0);
  });

  test('replacement and eviction keep the next surviving deadline', () {
    put('a', ttl: const Duration(minutes: 1));
    put('b', bytes: 3, ttl: const Duration(minutes: 2));
    put('a', bytes: 4, ttl: const Duration(minutes: 5));
    put('c', bytes: 3, ttl: const Duration(minutes: 3));
    put('d', bytes: 2, ttl: const Duration(minutes: 4)); // evicts b
    expect(cache.sizeBytes, 9);
    now = start.add(const Duration(minutes: 2));
    expect(cache.prune(), 0);
    expect(cache.keys, ['a', 'c', 'd']);
    now = start.add(const Duration(minutes: 3));
    expect(cache.get('c'), isNull);
    expect(cache.sizeBytes, 6);
    now = start.add(const Duration(minutes: 5));
    expect(cache.prune(), 2);
    expect(cache.sizeBytes, 0);
  });

  test('new shorter TTLs expire together even after a previous scan', () {
    put('a', bytes: 5);
    put('b', ttl: const Duration(seconds: 1));
    now = start.add(const Duration(seconds: 1));
    expect(cache.prune(), 1);
    for (final key in ['b', 'c']) {
      put(key, ttl: const Duration(seconds: 2));
    }
    now = start.add(const Duration(seconds: 3));
    expect(cache.get('a'), 'a');
    expect(cache.keys, ['a']);
    expect(cache.sizeBytes, 5);
  });

  test(
    'pruning reclaims expired entries without a read and retains fresh data',
    () {
      put('a', bytes: 3, ttl: const Duration(minutes: 1));
      put('b', bytes: 4, ttl: const Duration(minutes: 10));
      now = start.add(const Duration(minutes: 1));
      expect(cache.prune(), 1);
      expect(cache.keys.toList(), ['b']);
      expect(cache.sizeBytes, 4);
      expect(cache.prune(), 0);
    },
  );

  test(
    'explicit invalidation changes generation even when no entry is present',
    () {
      final initial = cache.generation;
      cache.clear();
      expect(cache.generation, greaterThan(initial));
      final cleared = cache.generation;
      cache.remove('missing');
      expect(cache.generation, greaterThan(cleared));
      final removed = cache.generation;
      expect(cache.removeWhere((key, value) => true), 0);
      expect(cache.generation, greaterThan(removed));
    },
  );

  test(
    'selective invalidation and clearing release the exact accounted bytes',
    () {
      put('private:a', bytes: 4);
      put('public:b', bytes: 3);
      put('private:c', bytes: 2);
      expect(cache.removeWhere((key, value) => key.startsWith('private:')), 2);
      expect(cache.keys.toList(), ['public:b']);
      expect(cache.sizeBytes, 3);
      cache.clear();
      expect(cache.keys, isEmpty);
      expect(cache.values, isEmpty);
      expect(cache.sizeBytes, 0);
      expect(cache.length, 0);
    },
  );
}
