import 'package:flutter/painting.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/image_cache_limits.dart';

void main() {
  test('the web image cache is capped below Flutter defaults', () {
    final cache = ImageCache();
    expect(cache.maximumSize, 1000);
    applyWebImageCacheLimits(cache);
    expect(cache.maximumSize, webImageCacheMaxImages);
    expect(cache.maximumSizeBytes, webImageCacheMaxBytes);
  });

  test('a limit already lower is left alone', () {
    final cache = ImageCache()
      ..maximumSize = 10
      ..maximumSizeBytes = 1024;
    applyWebImageCacheLimits(cache);
    expect(cache.maximumSize, 10);
    expect(cache.maximumSizeBytes, 1024);
  });
}
