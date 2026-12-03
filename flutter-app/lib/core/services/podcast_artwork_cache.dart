import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';

const _maxBytes = 5 * 1024 * 1024;
const _maxAge = Duration(days: 7);

// The lock screen cannot fetch `http://` artwork (iOS blocks cleartext) and
// shows the app icon instead, so the cover is saved to a file it can read.
Future<Uri?> cachePodcastArtwork(
  String url, {
  http.Client? client,
  Directory? cacheDir,
}) async {
  final parsed = Uri.tryParse(url);
  if (parsed == null || !parsed.hasScheme) return null;
  final secure = parsed.scheme == 'http'
      ? parsed.replace(scheme: 'https')
      : parsed;
  final ownsClient = client == null;
  final httpClient = client ?? http.Client();
  try {
    final dir = cacheDir ?? await getTemporaryDirectory();
    final file = File(
      '${dir.path}/podcast_art_${sha1.convert(secure.toString().codeUnits)}',
    );
    // A publisher may replace the cover at the same URL.
    final fresh =
        file.existsSync() &&
        file.lengthSync() > 0 &&
        DateTime.now().difference(file.lastModifiedSync()) < _maxAge;
    if (!fresh) {
      final res = await httpClient
          .get(secure)
          .timeout(const Duration(seconds: 10));
      final type = res.headers['content-type'] ?? '';
      if (res.statusCode != 200 ||
          res.bodyBytes.isEmpty ||
          res.bodyBytes.length > _maxBytes ||
          (type.isNotEmpty && !type.startsWith('image/'))) {
        debugPrint(
          'Podcast artwork refused (${res.statusCode}, $type) from ${secure.host}',
        );
        return null;
      }
      // Written aside and renamed, so the final path only ever holds a whole image.
      final part = File('${file.path}.${Random().nextInt(1 << 32)}.part');
      await part.writeAsBytes(res.bodyBytes, flush: true);
      await part.rename(file.path);
    }
    return file.uri;
  } catch (error) {
    debugPrint('Podcast artwork failed from ${secure.host}: $error');
    return null;
  } finally {
    if (ownsClient) httpClient.close();
  }
}
