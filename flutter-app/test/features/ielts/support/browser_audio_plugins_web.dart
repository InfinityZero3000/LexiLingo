// This test registrant deliberately uses the platform implementations already
// resolved by the app's audio plugins, rather than adding production deps.
// ignore_for_file: depend_on_referenced_packages

import 'package:audio_session/audio_session_web.dart';
import 'package:flutter_web_plugins/flutter_web_plugins.dart';
import 'package:just_audio_web/just_audio_web.dart';
import 'package:record_web/record_web.dart';
import 'package:web/web.dart' as web;

// Unit-test runners do not initialize the application's plugin registrant.
void registerBrowserAudioPlugins() {
  // Match web/index.html: record_web loads its worklet relative to the base URL.
  // flutter test does not serve bundled assets. Point this at a local CORS
  // asset server exposing build/unit_test_assets under /assets for the smoke.
  final base = web.HTMLBaseElement()
    ..href = const String.fromEnvironment(
      'IELTS_BROWSER_ASSET_BASE',
      defaultValue: '/',
    );
  web.document.head!.prepend(base);
  JustAudioPlugin.registerWith(webPluginRegistrar);
  RecordPluginWeb.registerWith(webPluginRegistrar);
  AudioSessionWeb.registerWith(webPluginRegistrar);
  webPluginRegistrar.registerMessageHandler();
}
