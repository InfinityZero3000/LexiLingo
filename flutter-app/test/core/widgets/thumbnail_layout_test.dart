import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/content_kit.dart';
import 'package:lexilingo_app/core/widgets/thumbnail_layout.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';

void main() {
  testWidgets('nearby widths share a bucket and update for screen density', (
    tester,
  ) async {
    Future<int?> resolve(double width, double dpr) async {
      int? target;
      await tester.pumpWidget(
        MediaQuery(
          data: MediaQueryData(devicePixelRatio: dpr),
          child: UnconstrainedBox(
            child: SizedBox(
              width: width,
              height: 40,
              child: ThumbnailLayout(
                builder: (pixels) {
                  target = pixels;
                  return const SizedBox.shrink();
                },
              ),
            ),
          ),
        ),
      );
      return target;
    }

    expect(await resolve(48, 3), 192);
    expect(await resolve(64, 3), 192);
    expect(await resolve(64, 2), 128);
    expect(await resolve(65, 2), 192);
    expect(await resolve(720, 4), 2048);
    expect(await resolve(0, 2), isNull);
    expect(
      ThumbnailLayout.decodeWidth(
        tester.element(find.byType(SizedBox).first),
        double.infinity,
      ),
      isNull,
    );
  });

  testWidgets(
    'primary and fallback artwork use the same width and preserve aspect ratio',
    (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: MediaQuery(
            data: MediaQueryData(devicePixelRatio: 3),
            child: Center(
              child: SizedBox.square(
                dimension: 56,
                child: ContentImage(
                  url: 'https://example.test/a',
                  fallbackUrl: 'https://example.test/b',
                ),
              ),
            ),
          ),
        ),
      );
      final original = tester.widget<Image>(find.byType(Image));
      final fallback =
          original.errorBuilder!(
                tester.element(find.byType(Image)),
                Exception(),
                null,
              )
              as Image;
      for (final image in [original, fallback]) {
        final decode = image.image as ResizeImage;
        expect(decode.width, 192);
        expect(decode.height, isNull);
        expect(image.fit, BoxFit.cover);
      }
      expect(
        (fallback.image as ResizeImage).imageProvider,
        const NetworkImage('https://example.test/b'),
      );
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets(
    'small boosts decode below the source size, large icons keep the original',
    (tester) async {
      const item = ShopItemEntity(
        id: 'boost',
        name: 'Boost',
        description: '',
        category: 'boosts',
        priceGems: 0,
        iconUrl: '',
        effectType: 'double_xp',
      );
      Future<ImageProvider> show(double size) async {
        await tester.pumpWidget(
          MediaQuery(
            data: const MediaQueryData(devicePixelRatio: 3),
            child: Center(
              child: ShopItemIcon(
                item: item,
                size: size,
                fallback: const SizedBox.shrink(),
              ),
            ),
          ),
        );
        return tester.widget<Image>(find.byType(Image)).image;
      }

      final small = await show(20) as ResizeImage;
      expect(small.width, 64);
      expect(
        small.imageProvider,
        const AssetImage('assets/shop/shop-xp2-1h.png'),
      );
      expect(await show(96), small.imageProvider);
    },
  );
}
