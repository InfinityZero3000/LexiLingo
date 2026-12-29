import 'dart:convert';
import 'dart:io';
import 'dart:ui';

import 'package:easy_localization/easy_localization.dart';
// ignore: implementation_imports
import 'package:easy_localization/src/localization.dart';
// ignore: implementation_imports
import 'package:easy_localization/src/translations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/wallet_transaction_row.dart';

String _title(
  String? source,
  String description, {
  String? key,
  Map<String, dynamic>? effects,
}) => walletTransactionTitle(
  WalletTransactionEntity.fromJson({
    'id': 'x',
    'transaction_type': 'earn',
    'amount': 5,
    'source': source,
    'description': description,
    'subject_key': key,
    'subject_effects': effects,
    'created_at': '2026-11-30T00:00:00Z',
  }),
);

/// Every `source=` the backend writes to the gem ledger.
Set<String> _backendSources() {
  final sources = <String>{};
  final files = Directory('../backend-service/app')
      .listSync(recursive: true)
      .whereType<File>()
      .where((file) => file.path.endsWith('.py'));
  for (final file in files) {
    final code = file.readAsStringSync();
    final calls = RegExp(r'(add_gems|spend_gems|WalletTransaction)\(');
    for (final call in calls.allMatches(code)) {
      var depth = 1;
      var end = call.end;
      while (depth > 0) {
        depth += switch (code[end++]) {
          '(' => 1,
          ')' => -1,
          _ => 0,
        };
      }
      final value = RegExp(
        r'\bsource=([^,\n)]+)',
      ).firstMatch(code.substring(call.end, end))?[1];
      if (value == null) continue;
      final literals = RegExp(r'"(\w+)"').allMatches(value);
      if (literals.isNotEmpty) {
        sources.addAll(literals.map((match) => match[1]!));
        continue;
      }
      final constant = RegExp(
        '^${value.trim()} = "(\\w+)"',
        multiLine: true,
      ).firstMatch(code)?[1];
      // `source=source` is WalletCRUD passing its own argument through.
      if (constant != null) sources.add(constant);
    }
  }
  return sources;
}

void _load(String language) => Localization.load(
  Locale(language),
  translations: Translations(
    jsonDecode(File('assets/i18n/$language.json').readAsStringSync()),
  ),
);

void main() {
  setUp(() => _load('en'));

  test('names follow the app language when the server says what they are', () {
    _load('vi');
    for (final (source, description, key, effects, expected) in [
      (
        'achievement',
        'Unlocked: First Steps',
        'first_steps',
        null,
        'Thành tích: ${'achievements.catalog.first_steps.name'.tr()}',
      ),
      (
        'daily_challenge',
        'Challenge completed: XP Hunter',
        'earn_xp',
        null,
        'Thử thách: ${'home.challengeTexts.earn_xp.title'.tr()}',
      ),
      (
        'shop_purchase',
        'Purchased 2x Hint Pack (5)',
        'hint_pack',
        {'quantity': 5},
        'Đã mua: 2× Gói gợi ý (5)',
      ),
      (
        'shop_purchase',
        'Purchased 1x Shield',
        'mistake_shield',
        <String, dynamic>{},
        'Đã mua: Khiên chắn',
      ),
      (
        'shop_purchase',
        'Purchased 1x Starter Bundle',
        'bundle',
        {'pack': 'starter'},
        'Đã mua: Starter Bundle',
      ),
      (
        'shop_purchase',
        'Purchased 1x Sunny Avatar',
        'avatar',
        <String, dynamic>{},
        'Đã mua: Sunny Avatar',
      ),
    ]) {
      final title = _title(source, description, key: key, effects: effects);
      expect(title, expected);
      expect(title, isNot(contains('.')));
    }
  });

  test('a name the app has no translation for stays as written', () {
    _load('vi');
    expect(
      _title('achievement', 'Unlocked: Brand New', key: 'brand_new'),
      'Thành tích: Brand New',
    );
    expect(
      _title('shop_purchase', 'Purchased 1x Mystery Box', key: 'mystery'),
      'Đã mua: Mystery Box',
    );
    expect(
      _title('daily_challenge', 'Challenge completed: Old One'),
      'Thử thách: Old One',
    );
  });

  test('each source has its own label and keeps the detail', () {
    for (final (source, description, expected) in [
      ('achievement', 'Unlocked: First Step', 'Achievement: First Step'),
      ('achievement_batch', 'Achievement: Scholar', 'Achievement: Scholar'),
      (
        'daily_streak_reward',
        'Claimed 10 gems for day 2 of streak',
        'Streak reward, day 2 of 7',
      ),
      (
        'daily_challenge',
        'Challenge completed: XP Hunter',
        'Challenge: XP Hunter',
      ),
      (
        'daily_bonus',
        'All daily challenges completed!',
        'All daily challenges completed',
      ),
      ('level_reward', 'level_reward:4', 'Level 4 reward'),
      ('unit_complete', 'unit_complete:1f0e-9a', 'Unit completed'),
      ('unit_scramble', 'unit_scramble:1f0e-9a', 'Unit word challenge'),
      ('league_week', 'league_week:2026-11-23', 'Weekly league reward'),
      (
        'referral_bonus',
        'Welcome bonus for using referral code AB12',
        'Referral welcome bonus',
      ),
      (
        'referral_reward',
        'Referral reward for inviting a friend',
        'Reward for inviting a friend',
      ),
      (
        'new_user_starter_reward',
        'New learner starter gift',
        'New learner gift',
      ),
      ('starter_reward', '', 'New learner gift'),
      ('shop_purchase', 'Purchased 1x Heart Refill', 'Bought: Heart Refill'),
      ('shop_purchase', 'Purchased 3x Skip Token', 'Bought: 3× Skip Token'),
      ('lesson_complete', 'Completed a lesson', 'Lesson completed'),
    ]) {
      expect(_title(source, description), expected, reason: source);
    }
  });

  test('a description in another shape gets the generic label', () {
    for (final (source, expected) in [
      ('achievement', 'Achievement unlocked'),
      ('daily_streak_reward', 'Daily streak reward'),
      ('daily_challenge', 'Daily challenge reward'),
      ('level_reward', 'Level reward'),
      ('shop_purchase', 'Shop purchase'),
    ]) {
      expect(_title(source, 'something:else'), expected, reason: source);
    }
  });

  test('admin reasons and unknown sources keep the server text', () {
    expect(
      _title('admin_gift', 'Quà từ LexiLingo: bù lỗi'),
      'Quà từ LexiLingo: bù lỗi',
    );
    expect(_title('admin_adjust', 'Refund: double charge'), contains('Refund'));
    expect(_title('brand_new', 'Holiday bonus'), 'Holiday bonus');
    expect(_title(null, 'Holiday bonus'), 'Holiday bonus');
  });

  test('a raw key or an empty description is never shown', () {
    expect(_title('brand_new', 'brand_new:42'), 'Gem transaction');
    expect(_title('brand_new', ''), 'Gem transaction');
  });

  test('every source the backend writes is labelled', () {
    final sources = _backendSources();
    expect(
      sources,
      containsAll(['unit_complete', 'referral_reward', 'achievement_batch']),
    );
    final unlabelled = [
      for (final source in sources)
        if (!source.startsWith('admin_') && _title(source, 'zz') == 'zz')
          source,
    ];
    expect(unlabelled, isEmpty);
  });
}
