import 'package:flutter/painting.dart';

/// Flutter keeps up to 1000 decoded images / 100 MiB. In a browser tab that is memory the page
/// never gets back, and phones kill tabs for it. Evicted images re-decode from the HTTP cache.
const webImageCacheMaxImages = 150;
const webImageCacheMaxBytes = 48 * 1024 * 1024;

void applyWebImageCacheLimits(ImageCache cache) {
  if (cache.maximumSize > webImageCacheMaxImages) {
    cache.maximumSize = webImageCacheMaxImages;
  }
  if (cache.maximumSizeBytes > webImageCacheMaxBytes) {
    cache.maximumSizeBytes = webImageCacheMaxBytes;
  }
}
