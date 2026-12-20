import 'package:lexilingo_app/core/widgets/thumbnail_layout.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/data/badge_asset_mapper.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';

/// Bundled art for a shop item, picked from what the item does (type and
/// amounts), so a renamed or admin-made variant still gets the right picture.
String? shopItemAsset(String? type, [Map<String, dynamic> effects = const {}]) {
  num amount(String key) => effects[key] as num? ?? 0;
  final name = switch (type) {
    'hint_pack' when amount('quantity') >= 10 => 'hint-10',
    'hint_pack' when amount('quantity') >= 5 => 'hint-5',
    'hint_pack' => 'hint-2',
    'double_xp' when amount('multiplier') >= 3 => 'xp3-1h',
    'double_xp' when amount('duration_hours') >= 4 => 'xp2-4h',
    'double_xp' when amount('duration_hours') >= 2 => 'xp2-2h',
    'double_xp' => 'xp2-1h',
    'streak_freeze' when amount('quantity') >= 3 => 'streak-freeze-3',
    'streak_freeze' => 'streak-freeze',
    'heart_refill' => 'heart-refill',
    'time_freeze' => 'time-freeze',
    'extra_time' => 'extra-time',
    'skip_token' => 'skip-token',
    'reveal_hint' => 'magnifier',
    'translate_hint' => 'translate',
    'mistake_shield' => 'shield',
    'extra_heart' => 'extra-heart',
    'lucky_clover' => 'lucky-clover',
    // The art says x2.
    'score_multiplier' when amount('multiplier') <= 2 => 'score-x2',
    'pair_swap' => 'pair-swap',
    'bundle' => switch (effects['pack']) {
      'starter' => 'bundle-starter',
      'streak' => 'bundle-streak',
      'gamer' => 'bundle-gamer',
      'xp_rush' => 'bundle-xp-rush',
      _ => null,
    },
    _ => null,
  };
  return name == null ? null : 'assets/shop/shop-$name.png';
}

/// An icon an admin set on the item, else the bundled art, else [fallback].
class ShopItemIcon extends StatelessWidget {
  const ShopItemIcon({
    super.key,
    required this.item,
    required this.size,
    required this.fallback,
  });

  final ShopItemEntity item;
  final double size;
  final Widget fallback;

  @override
  Widget build(BuildContext context) {
    final pixels = ThumbnailLayout.decodeWidth(context, size);
    final asset = shopItemAsset(item.effectType, item.effects);
    final bundled = asset == null
        ? fallback
        : Image.asset(
            asset,
            cacheWidth: pixels != null && pixels < 256 ? pixels : null,
            width: size,
            height: size,
            errorBuilder: (_, _, _) => fallback,
          );
    final custom = resolveBadgeImage(slug: '', badgeIcon: item.iconUrl);
    if (custom.kind != BadgeImageKind.network) return bundled;
    return Image.network(
      custom.value!,
      cacheWidth: pixels,
      width: size,
      height: size,
      fit: BoxFit.contain,
      errorBuilder: (_, _, _) => bundled,
    );
  }
}
