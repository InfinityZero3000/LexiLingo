import 'dart:js_interop';

import 'package:web/web.dart' as web;
import 'package:webview_flutter_platform_interface/webview_flutter_platform_interface.dart';
// The package exports only the parameters of these classes.
// ignore: implementation_imports
import 'package:youtube_player_iframe_web/src/web_youtube_player_iframe_controller.dart';
// ignore: implementation_imports
import 'package:youtube_player_iframe_web/src/web_youtube_player_iframe_platform.dart';

import 'inline_script.dart';

/// youtube_player_iframe puts its player in a `srcdoc` frame, which inherits our policy, and drives
/// it with an inline script, which that policy blocks. The same script is served from a `blob:` URL
/// instead: only code already running on the page can create one, so injected HTML gains nothing.
void useCspSafePlayer() {
  if (WebViewPlatform.instance is! _CspSafePlatform) {
    WebViewPlatform.instance = _CspSafePlatform();
  }
}

class _CspSafePlatform extends WebYoutubePlayerIframePlatform {
  @override
  PlatformWebViewController createPlatformWebViewController(
    PlatformWebViewControllerCreationParams params,
  ) => _CspSafeController(params);
}

class _CspSafeController extends WebYoutubePlayerIframeController {
  _CspSafeController(super.params);

  String? _scriptUrl;

  @override
  Future<void> loadHtmlString(String html, {String? baseUrl}) {
    final previous = _scriptUrl;
    if (previous != null) web.URL.revokeObjectURL(previous);
    return super.loadHtmlString(
      externalizeInlineScript(html, (code) {
        final blob = web.Blob(
          [code.toJS].toJS,
          web.BlobPropertyBag(type: 'text/javascript'),
        );
        return _scriptUrl = web.URL.createObjectURL(blob);
      }),
      baseUrl: baseUrl,
    );
  }
}
