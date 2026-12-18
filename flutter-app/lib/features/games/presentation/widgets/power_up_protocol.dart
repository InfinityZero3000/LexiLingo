/// Validate the protocol before mutating game state. Some items (shield,
/// skip) legitimately return an empty object. Timing defaults are legacy.
bool validPowerUpData(String type, Map<String, dynamic> data) {
  bool positive(String key, {int min = 1}) {
    final value = data[key];
    return !data.containsKey(key) ||
        value is num &&
            value.isFinite &&
            value >= min &&
            value == value.toInt();
  }

  bool text(Object? value) => value is String && value.trim().isNotEmpty;
  if (data['item_type'] != null && data['item_type'] != type) return false;
  return switch (type) {
    'extra_time' || 'time_freeze' => positive('seconds'),
    'extra_heart' => positive('lives'),
    'score_multiplier' => positive('multiplier', min: 2),
    'translate_hint' =>
      data['translation'] == null || text(data['translation']),
    'pair_swap' => switch (data['pair']) {
      {'word_id': String id, 'match_text': String match} =>
        text(id) && text(match),
      _ => false,
    },
    'reveal_hint'
        when [
              'reveal',
              'eliminate',
              'hangman',
            ].where(data.containsKey).length ==
            1 =>
      switch (data) {
        {'reveal': {'position': int i, 'letter': String letter}} =>
          i >= 0 &&
              letter.runes.length == 1 &&
              switch (data['reveal']['source_position']) {
                null => true,
                final int source => source >= 0 && source != i,
                _ => false,
              },
        {'eliminate': final List values} =>
          values.isNotEmpty && values.every(text),
        {'hangman': final Map<String, dynamic> view} => _validHangman(view),
        _ => false,
      },
    'lucky_clover' => data['rescue'] is bool,
    'skip_token' => switch (data['skip_result']) {
      null => !data.containsKey('skip_result'),
      {'resolved': true, 'correct': false, 'reveal': Map<String, dynamic> _} =>
        true,
      _ => false,
    },
    'mistake_shield' => true,
    _ => false,
  };
}

bool _validHangman(Map<String, dynamic> view) {
  final positions = view['positions'];
  if (positions is! Map || positions.isEmpty) return false;
  var revealed = false;
  // A missed letter is listed with no positions.
  for (final indices in positions.values) {
    if (indices is! List || indices.any((i) => i is! int || i < 0)) {
      return false;
    }
    revealed = revealed || indices.isNotEmpty;
  }
  if (!revealed) return false;
  if (view['resolved'] == true) {
    final reveal = view['reveal'];
    if (reveal is! Map || reveal['word'] is! String) return false;
  }
  for (final key in ['misses', 'lives']) {
    final value = view[key];
    if (value != null && (value is! int || value < 0)) return false;
  }
  return true;
}
