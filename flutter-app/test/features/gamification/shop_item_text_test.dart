import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FileLoader extends AssetLoader {
  const _FileLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(
            File('assets/i18n/${locale.languageCode}.json').readAsStringSync(),
          )
          as Map<String, dynamic>;
}

ShopItemEntity _item(
  String type,
  Map<String, dynamic> effects, {
  String name = 'Server name',
}) => ShopItemEntity(
  id: type,
  name: name,
  description: 'Server description',
  category: ShopItemEntity.categoryPowerUps,
  priceGems: 10,
  iconUrl: '',
  effectType: type,
  effects: effects,
);

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  Future<void> pumpIn(
    WidgetTester tester,
    String lang,
    void Function() body,
  ) async {
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: [Locale(lang)],
        path: 'assets/i18n',
        fallbackLocale: Locale(lang),
        startLocale: Locale(lang),
        useOnlyLangCode: true,
        assetLoader: const _FileLoader(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: Builder(
              builder: (_) {
                body();
                return const SizedBox();
              },
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('names and descriptions follow the app language', (tester) async {
    await EasyLocalization.ensureInitialized();
    await pumpIn(tester, 'vi', () {
      expect(
        shopItemName(_item('hint_pack', {'quantity': 5})),
        'Gói gợi ý (5)',
      );
      expect(
        shopItemName(
          _item('double_xp', {'multiplier': 2, 'duration_hours': 2}),
        ),
        '2x XP (2 giờ)',
      );
      expect(
        shopItemName(_item('streak_freeze', {'quantity': 3})),
        'Gói đóng băng chuỗi (3)',
      );
      expect(
        shopItemName(_item('streak_freeze', {'quantity': 1})),
        'Đóng băng chuỗi',
      );
      expect(shopItemName(_item('extra_time', {})), isNot('Server name'));
      final triple = _item('score_multiplier', {'multiplier': 3});
      expect(shopItemName(triple), contains('3'));
      expect(shopItemDescription(triple), contains('3'));
      expect(
        shopItemDescription(_item('extra_time', {'seconds': 45})),
        contains('45'),
      );
      expect(
        shopItemDescription(_item('extra_heart', {'lives': 2})),
        contains('2'),
      );
      expect(
        shopItemDescription(_item('heart_refill', {'hearts': 3})),
        'Hồi bài học đang làm lên 3 tim',
      );
    });
  });

  testWidgets('an avatar or bundle keeps the name an admin gave it', (
    tester,
  ) async {
    await EasyLocalization.ensureInitialized();
    await pumpIn(tester, 'vi', () {
      expect(
        shopItemName(_item('avatar', {}, name: 'Luna Avatar')),
        'Luna Avatar',
      );
      expect(
        shopItemName(_item('bundle', {}, name: 'Starter Pack')),
        'Starter Pack',
      );
    });
  });
}
