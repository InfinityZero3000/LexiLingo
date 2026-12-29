import 'dart:js_interop';

// Null when an older index.html is open: its splash leaves by itself.
@JS('lexilingoSplash')
external _Splash? get _splash;

extension type _Splash._(JSObject _) implements JSObject {
  external void hold();
  external void release();
}

/// Keeps the splash of `web/splash.js` past Flutter's first frame.
void holdWebSplash() => _splash?.hold();

void releaseWebSplash() => _splash?.release();
