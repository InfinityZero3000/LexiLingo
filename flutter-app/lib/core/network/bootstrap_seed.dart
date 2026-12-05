import '../services/ram_cache.dart';

/// Reads the server already answered inside one bundled request, handed to the first matching GET.
/// Single use, short-lived and capped so it can never grow into a response cache.
class BootstrapSeedStore {
  BootstrapSeedStore({
    DateTime Function()? now,
    this.ttl = const Duration(seconds: 20),
  }) : _cache = RamCache<_Seed>(
         maxEntries: 16,
         maxBytes: 1024 * 1024,
         now: now,
       );

  final Duration ttl;
  final RamCache<_Seed> _cache;

  int get length => _cache.length;

  /// Path below the API base, query parameters sorted so `?a=1&b=2` equals `?b=2&a=1`.
  static String keyFor(String path, Map<String, String> query) {
    final names = query.keys.toList()..sort();
    final q = [for (final n in names) '$n=${query[n]}'].join('&');
    return q.isEmpty ? path : '$path?$q';
  }

  void put(
    String key,
    String body, {
    required int? epoch,
    required int? revision,
  }) {
    _cache.put(
      key,
      _Seed(body, epoch, revision),
      sizeBytes: body.length * 2,
      retention: ttl,
    );
  }

  /// Returns the body once, and only while the account and progress revision it was read under still hold.
  String? take(String key, {required int? epoch, required int? revision}) {
    final seed = _cache.get(key);
    if (seed == null) return null;
    _cache.remove(key);
    if (seed.epoch != epoch || seed.revision != revision) return null;
    return seed.body;
  }

  void clear() => _cache.clear();
}

class _Seed {
  const _Seed(this.body, this.epoch, this.revision);

  final String body;
  final int? epoch;
  final int? revision;
}
