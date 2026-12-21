/// A bounded, in-process cache. Successful reads refresh eviction order,
/// while expiration is measured from insertion.
class RamCache<T> {
  RamCache({
    required this.maxEntries,
    required this.maxBytes,
    DateTime Function()? now,
  }) : assert(maxEntries > 0),
       assert(maxBytes > 0),
       _now = now ?? DateTime.now;

  final int maxEntries;
  final int maxBytes;
  final DateTime Function() _now;
  final _entries = <String, _RamEntry<T>>{};
  int _bytes = 0;
  int _generation = 0;

  // A lower bound. Removing or replacing the first expiring entry can
  // cause one early scan, but can never keep an expired value alive.
  DateTime? _nextExpiry;

  /// Capture before an asynchronous fetch to avoid repopulating cleared data.
  int get generation => _generation;
  int get length => _entries.length;
  int get sizeBytes => _bytes;
  Iterable<String> get keys => _entries.keys;
  Iterable<T> get values => _entries.values.map((entry) => entry.value);

  T? get(String key) {
    prune();
    final entry = _entries.remove(key);
    if (entry == null) return null;
    _entries[key] = entry;
    return entry.value;
  }

  bool put(
    String key,
    T value, {
    required int sizeBytes,
    required Duration retention,
  }) {
    assert(sizeBytes >= 0);
    prune();
    _remove(key);
    if (sizeBytes > maxBytes || retention <= Duration.zero) return false;

    final expires = _now().add(retention);
    _trackExpiry(expires);
    _entries[key] = _RamEntry(value, sizeBytes, expires);
    _bytes += sizeBytes;
    while (length > maxEntries || _bytes > maxBytes) {
      _remove(_entries.keys.first);
    }
    return true;
  }

  void _trackExpiry(DateTime expiry) {
    final next = _nextExpiry;
    if (next == null || expiry.isBefore(next)) _nextExpiry = expiry;
  }

  int prune() {
    final next = _nextExpiry;
    if (next == null) return 0;
    final now = _now();
    if (now.isBefore(next)) return 0;

    _nextExpiry = null;
    return _removeWhere((_, entry) {
      if (!entry.expiresAt.isAfter(now)) return true;
      _trackExpiry(entry.expiresAt);
      return false;
    });
  }

  void clear() {
    _generation++;
    _entries.clear();
    _nextExpiry = null;
    _bytes = 0;
  }

  void remove(String key) {
    _generation++;
    _remove(key);
  }

  int removeWhere(bool Function(String key, T value) predicate) {
    _generation++;
    return _removeWhere((key, entry) => predicate(key, entry.value));
  }

  int _removeWhere(bool Function(String key, _RamEntry<T> entry) predicate) {
    final removed = _entries.entries
        .where((entry) => predicate(entry.key, entry.value))
        .map((entry) => entry.key)
        .toList(growable: false);
    for (final key in removed) {
      _remove(key);
    }
    return removed.length;
  }

  void _remove(String key) {
    _bytes -= _entries.remove(key)?.sizeBytes ?? 0;
  }
}

class _RamEntry<T> {
  const _RamEntry(this.value, this.sizeBytes, this.expiresAt);

  final T value;
  final int sizeBytes;
  final DateTime expiresAt;
}
