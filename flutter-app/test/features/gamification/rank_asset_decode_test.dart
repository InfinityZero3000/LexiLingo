import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_asset_icon.dart';

void main() {
  testWidgets('rank decode buckets include display density and icon scale', (
    tester,
  ) async {
    Future<ImageProvider> show(double size, double scale) async {
      await tester.pumpWidget(
        MediaQuery(
          data: const MediaQueryData(devicePixelRatio: 2),
          child: RankAssetIcon(rank: 'bronze', size: size, iconScale: scale),
        ),
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.width, size);
      expect(image.height, size);
      return image.image;
    }

    final small = await show(24, 1);
    expect((small as ResizeImage).width, 64);
    expect(await show(32, 1), small);
    expect((await show(32, 1.5) as ResizeImage).width, 128);
    expect((await show(64, 1) as ResizeImage).width, 128);
    expect(await show(64, 1.5), isA<AssetImage>());
  });
}
