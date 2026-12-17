import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_purchase_dialog.dart';
import 'package:shared_preferences/shared_preferences.dart';

ShopItemEntity _item({int price = 8, int? stock}) => ShopItemEntity(
  id: 'i1',
  name: 'Magnifying Glass',
  description: 'Reveal a letter',
  category: ShopItemEntity.categoryPowerUps,
  priceGems: price,
  iconUrl: '',
  effectType: ShopItemEntity.effectRevealHint,
  stockLimit: stock,
  stockRemaining: stock,
);

Future<int?> _open(
  WidgetTester tester, {
  required ShopItemEntity item,
  required int gems,
}) async {
  int? result;
  var done = false;
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      path: 'unused',
      fallbackLocale: const Locale('en'),
      startLocale: const Locale('en'),
      useOnlyLangCode: true,
      saveLocale: false,
      assetLoader: const _EmptyLoader(),
      child: Builder(
        builder: (context) => MaterialApp(
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          home: Builder(
            builder: (ctx) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  result = await ShopPurchaseDialog.show(
                    ctx,
                    item: item,
                    userGems: gems,
                  );
                  done = true;
                },
                child: const Text('open'),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
  addTearDown(() => done);
  return result;
}

class _EmptyLoader extends AssetLoader {
  const _EmptyLoader();
  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      const {};
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  testWidgets('stepper and presets change quantity, capped by gems', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(412, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await _open(tester, item: _item(), gems: 40); // max 5

    expect(find.text('×1'), findsWidgets);
    await tester.tap(find.byKey(const ValueKey('shop_qty_plus')));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('×2'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('shop_preset_5')));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('×5'), findsWidgets);

    // ×10 preset is disabled: more than the gems allow.
    await tester.tap(find.byKey(const ValueKey('shop_preset_10')));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('×10'), findsOneWidget); // chip label only
    expect(find.text('40'), findsWidgets); // total cost 8 × 5
  });

  testWidgets('confirm returns the chosen quantity', (tester) async {
    await tester.binding.setSurfaceSize(const Size(412, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    int? popped;
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        path: 'unused',
        fallbackLocale: const Locale('en'),
        startLocale: const Locale('en'),
        useOnlyLangCode: true,
        saveLocale: false,
        assetLoader: const _EmptyLoader(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: Builder(
              builder: (ctx) => Scaffold(
                body: TextButton(
                  onPressed: () async => popped = await ShopPurchaseDialog.show(
                    ctx,
                    item: _item(),
                    userGems: 100,
                  ),
                  child: const Text('open'),
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('shop_preset_3')));
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.byKey(const ValueKey('shop_confirm_purchase_btn')));
    await tester.pumpAndSettle();
    expect(popped, 3);
  });

  testWidgets('avatars are single-quantity (no stepper)', (tester) async {
    await tester.binding.setSurfaceSize(const Size(412, 900));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await _open(
      tester,
      item: const ShopItemEntity(
        id: 'a',
        name: 'Sunny',
        description: '',
        category: ShopItemEntity.categoryCosmetics,
        priceGems: 10,
        iconUrl: '',
        effectType: ShopItemEntity.effectAvatar,
      ),
      gems: 100,
    );
    expect(find.byKey(const ValueKey('shop_qty_plus')), findsNothing);
  });
}
