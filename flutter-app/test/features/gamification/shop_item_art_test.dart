import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/features/achievements/data/badge_asset_mapper.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';

/// The seeded catalog: every consumable must get its own picture.
const _catalog = <(String, Map<String, dynamic>)>[
  ('hint_pack', {'quantity': 2}),
  ('hint_pack', {'quantity': 5}),
  ('hint_pack', {'quantity': 10}),
  ('heart_refill', {'hearts': 3}),
  ('double_xp', {'duration_hours': 1, 'multiplier': 2}),
  ('double_xp', {'duration_hours': 2, 'multiplier': 2}),
  ('double_xp', {'duration_hours': 4, 'multiplier': 2}),
  ('double_xp', {'duration_hours': 1, 'multiplier': 3}),
  ('streak_freeze', {'quantity': 1}),
  ('streak_freeze', {'quantity': 3}),
  ('time_freeze', {'seconds': 10}),
  ('extra_time', {'seconds': 20}),
  ('skip_token', {}),
  ('reveal_hint', {}),
  ('translate_hint', {}),
  ('mistake_shield', {}),
  ('extra_heart', {'lives': 1}),
  ('lucky_clover', {'chance': 0.3}),
  ('score_multiplier', {'multiplier': 2}),
  ('pair_swap', {}),
  ('bundle', {'pack': 'starter'}),
  ('bundle', {'pack': 'streak'}),
  ('bundle', {'pack': 'gamer'}),
  ('bundle', {'pack': 'xp_rush'}),
];

void main() {
  test('each catalog item has its own bundled icon', () {
    final assets = [
      for (final (type, fx) in _catalog) shopItemAsset(type, fx)!,
    ];
    expect(assets.toSet(), hasLength(24));
    expect(assets.where((path) => !File(path).existsSync()), isEmpty);
    expect(shopItemAsset('avatar'), isNull);
  });

  test('every in-game power-up has art (the tray relies on it)', () {
    for (final type in gamePowerUpIcons.keys) {
      expect(shopItemAsset(type), isNotNull, reason: type);
    }
  });

  test('every mapped badge has its file and no file is orphaned', () {
    final mapped = BadgeAssetMapper.getAllRequiredAssets().toSet();
    final files = Directory(
      'assets/badges',
    ).listSync().map((f) => f.path).where((p) => p.endsWith('.png')).toSet();
    expect(mapped, files);
    expect(files, hasLength(77));
  });
}
