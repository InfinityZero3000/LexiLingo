import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lexilingo_app/features/books/presentation/layout/reader_typography.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('the serif face ships with the app, so no download is needed', () async {
    GoogleFonts.config.allowRuntimeFetching = false;
    ReaderTypography.debugLoaded = null;
    addTearDown(() => ReaderTypography.debugLoaded = false);
    final errors = <Object>[];
    final original = FlutterError.onError;
    FlutterError.onError = (d) => errors.add(d.exception);
    addTearDown(() => FlutterError.onError = original);

    final typography = await ReaderTypography.resolve(
      fontSize: 18,
      lineSpacing: 1.6,
      color: Colors.black,
    );

    expect(errors, isEmpty);
    final assets = (await AssetManifest.loadFromAssetBundle(
      rootBundle,
    )).listAssets();
    expect(assets, contains('assets/google_fonts/Literata-Regular.ttf'));
    expect(assets, contains('assets/google_fonts/Literata-Bold.ttf'));
    expect(typography.body.fontFamily, startsWith('Literata'));
    expect(typography.heading.fontWeight, FontWeight.w700);
    expect(typography.body.fontSize, 18);
    expect(typography.heading.fontSize, greaterThan(18));
  });
}
