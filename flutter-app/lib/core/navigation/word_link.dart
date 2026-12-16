const dailyWordPath = '/vocabulary/word-of-day';

String? vocabularyLinkId(Object? raw) {
  if (raw is! String || !RegExp(r'^[a-zA-Z0-9_-]{1,80}$').hasMatch(raw)) {
    return null;
  }
  return raw;
}

String dailyWordRoute(Object? raw) {
  final id = vocabularyLinkId(raw);
  return id == null ? dailyWordPath : '$dailyWordPath?vocabulary_id=$id';
}
