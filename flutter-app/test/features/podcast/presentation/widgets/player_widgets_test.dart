import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:just_audio/just_audio.dart' show PlayerState;
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/features/podcast/domain/entities/podcast_entities.dart';
import 'package:lexilingo_app/features/podcast/presentation/screens/podcast_player_screen.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/audio_player_controls.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/player_header.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/transcript_panel.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Reads the shipped en.json so a missing key shows up here, not on a device.
class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

/// The shared handler already has this episode playing at two minutes.
class _Handler extends Fake implements PodcastAudioHandler {
  _Handler({this.sleepTimerSecondsStream = const Stream.empty()});

  int loads = 0;
  Duration? timer;
  @override
  double speed = 1.0;
  @override
  bool get playing => true;
  @override
  Duration get currentPosition => const Duration(minutes: 2);
  @override
  Stream<Duration> get positionStream => const Stream.empty();
  @override
  Stream<Duration?> get durationStream =>
      Stream.value(const Duration(minutes: 6));
  @override
  Stream<PlayerState> get playerStateStream => const Stream.empty();
  @override
  int? get sleepTimerSecondsRemaining => null;
  @override
  final Stream<int?> sleepTimerSecondsStream;
  @override
  Future<bool> setEpisode(
    PodcastEpisode episode, {
    String podcastTitle = '',
    String artworkUrl = '',
  }) async {
    loads++;
    return false;
  }

  @override
  Future<void> setSpeed(double speed) async {
    this.speed = speed;
  }

  @override
  void setSleepTimer(Duration? duration) {
    timer = duration;
  }
}

Future<void> _pump(
  WidgetTester tester,
  Widget home, {
  ThemeData? theme,
  Size size = const Size(375, 812),
  double textScale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      path: 'assets/i18n',
      fallbackLocale: const Locale('en'),
      startLocale: const Locale('en'),
      useOnlyLangCode: true,
      assetLoader: const _DiskAssetLoader(),
      child: Builder(
        builder: (context) => MaterialApp(
          theme: theme ?? AppTheme.lightTheme,
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
            ).copyWith(textScaler: TextScaler.linear(textScale)),
            child: child!,
          ),
          home: home,
        ),
      ),
    ),
  );
  await tester.pump();
}

const _episode = PodcastEpisode(
  guid: 'g1',
  title: 'What should you eat for a better night\'s sleep?',
  audioUrl: 'https://x/a.mp3',
  durationSeconds: 360,
  feedUrl: 'feed://one',
  cefrLevel: 'B2',
);

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  setUp(() {
    final original = FlutterError.onError;
    FlutterError.onError = (details) {
      if ('${details.exception}'.contains('GoogleFonts')) return;
      original?.call(details);
    };
    addTearDown(() => FlutterError.onError = original);
  });

  group('PlayerHeader', () {
    testWidgets('shows the episode, the show and the level', (tester) async {
      await _pump(
        tester,
        const Scaffold(
          body: PlayerHeader(
            title: 'Episode title',
            podcastTitle: 'Show title',
            artworkUrl: '',
            level: 'B2',
          ),
        ),
      );
      expect(find.text('Episode title'), findsOneWidget);
      expect(find.text('Show title'), findsOneWidget);
      final colors = Theme.of(
        tester.element(find.byType(PlayerHeader)),
      ).colorScheme;
      expect(
        tester.widget<Text>(find.text('Episode title')).style?.color,
        colors.onSurface,
      );
      expect(
        tester.widget<Text>(find.text('Show title')).style?.color,
        colors.onSurfaceVariant,
      );
      expect(find.text('B2'), findsOneWidget);
    });

    testWidgets('leaves out the show line when there is none', (tester) async {
      await _pump(
        tester,
        const Scaffold(
          body: PlayerHeader(
            title: 'Episode title',
            podcastTitle: '',
            artworkUrl: '',
            level: 'A1',
          ),
        ),
      );
      expect(find.text('Episode title'), findsOneWidget);
      expect(find.text(''), findsNothing);
    });

    testWidgets('artwork fills a phone but never grows past 280', (
      tester,
    ) async {
      Size artwork() => tester.getSize(
        find
            .descendant(
              of: find.byType(PlayerHeader),
              matching: find.byType(ClipRRect),
            )
            .at(1),
      );
      const header = Scaffold(
        body: PlayerHeader(
          title: 't',
          podcastTitle: 'p',
          artworkUrl: '',
          level: 'B1',
        ),
      );
      await _pump(tester, header);
      expect(artwork().width, 375 - 96);

      await _pump(tester, header, size: const Size(900, 800));
      expect(artwork().width, 280);
    });

    for (final (name, buildTheme) in <(String, ThemeData Function())>[
      ('light', () => AppTheme.lightTheme),
      ('dark', () => AppTheme.darkTheme),
    ]) {
      testWidgets('lays out at 320px and 2x text ($name)', (tester) async {
        await _pump(
          tester,
          const Scaffold(
            body: SingleChildScrollView(
              child: PlayerHeader(
                title:
                    'A very long episode title that has to wrap over several lines',
                podcastTitle: 'A long show title as well',
                artworkUrl: '',
                level: 'C1',
              ),
            ),
          ),
          theme: buildTheme(),
          size: const Size(320, 640),
          textScale: 2,
        );
        expect(tester.takeException(), isNull);
      });
    }
  });

  group('TranscriptPanel', () {
    testWidgets('loading shows a skeleton, not the empty message', (
      tester,
    ) async {
      await _pump(
        tester,
        const Scaffold(body: TranscriptPanel(isLoading: true)),
      );
      expect(find.text('No transcript available'), findsNothing);
      expect(find.text('Transcript'), findsOneWidget);
    });

    testWidgets('a transcript is split into one block per paragraph', (
      tester,
    ) async {
      await _pump(
        tester,
        const Scaffold(
          body: SingleChildScrollView(
            child: TranscriptPanel(
              isLoading: false,
              transcript: 'First paragraph.\n\nSecond paragraph.\n\n\n\nThird.',
            ),
          ),
        ),
      );
      expect(find.text('First paragraph.'), findsOneWidget);
      expect(find.text('Second paragraph.'), findsOneWidget);
      expect(find.text('Third.'), findsOneWidget);
    });

    testWidgets('empty offers to generate one, and the button works', (
      tester,
    ) async {
      var taps = 0;
      await _pump(
        tester,
        Scaffold(
          body: SingleChildScrollView(
            child: TranscriptPanel(
              isLoading: false,
              onGenerateTranscript: () => taps++,
            ),
          ),
        ),
      );
      expect(find.text('No transcript available'), findsOneWidget);
      await tester.tap(find.text('Generate Transcript'));
      expect(taps, 1);
    });

    testWidgets('the heading can be left to the screen', (tester) async {
      await _pump(
        tester,
        const Scaffold(
          body: TranscriptPanel(isLoading: true, showHeading: false),
        ),
      );
      expect(find.text('Transcript'), findsNothing);
    });
  });

  group('PodcastPlayerScreen', () {
    Future<void> openScreen(
      WidgetTester tester, {
      Size? size,
      double scale = 1,
    }) => _pump(
      tester,
      const PodcastPlayerScreen(
        episode: _episode,
        artworkUrl: '',
        podcastTitle: 'Show title',
      ),
      size: size ?? const Size(375, 812),
      textScale: scale,
    );

    testWidgets(
      'short episode notes remain fully readable at 320px with double text size',
      (tester) async {
        const notes =
            'Hear two friends planning their next holiday and learn how to ask about flights, hotel rooms and train tickets.';
        sl.registerSingleton<PodcastAudioHandler>(_Handler());
        addTearDown(() => sl.unregister<PodcastAudioHandler>());
        await _pump(
          tester,
          const PodcastPlayerScreen(
            episode: PodcastEpisode(
              guid: 'travel',
              title: 'Planning a holiday',
              description: notes,
              audioUrl: 'https://x/holiday.mp3',
              durationSeconds: 360,
              feedUrl: 'feed://one',
            ),
            artworkUrl: '',
            podcastTitle: 'Travel English',
          ),
          size: const Size(320, 640),
          textScale: 2,
        );
        await tester.pumpAndSettle();
        final more = find.text('Show more');
        if (more.evaluate().isNotEmpty) {
          await tester.ensureVisible(more);
          await tester.pumpAndSettle();
          await tester.tap(more);
          await tester.pumpAndSettle();
        }
        expect(tester.widget<Text>(find.text(notes)).maxLines, isNull);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'resizing keeps live playback while the transcript switches layouts',
      (tester) async {
        final handler = _Handler();
        sl.registerSingleton<PodcastAudioHandler>(handler);
        addTearDown(() => sl.unregister<PodcastAudioHandler>());
        await _pump(
          tester,
          const PodcastPlayerScreen(
            episode: PodcastEpisode(
              guid: 'active',
              title:
                  'The stories behind everyday English expressions used in conversations around the world',
              description:
                  'Hear a conversation between friends, then follow the transcript and practise their expressions.',
              audioUrl: 'https://x/a.mp3',
              durationSeconds: 360,
              feedUrl: 'feed://one',
              cefrLevel: 'B2',
            ),
            artworkUrl: '',
            podcastTitle:
                'English conversation for intermediate and advanced learners',
          ),
          size: const Size(1366, 850),
        );
        await tester.pumpAndSettle();
        expect(find.byType(TranscriptPanel), findsOneWidget);
        expect(
          tester.getTopLeft(find.byType(TranscriptPanel)).dx,
          greaterThan(tester.getTopRight(find.byType(PlayerHeader)).dx),
        );
        for (final size in [const Size(844, 390), const Size(320, 640)]) {
          tester.view.physicalSize = size;
          await tester.pumpAndSettle();
          expect(find.byType(TranscriptPanel), findsNothing);
          final elapsed = tester.getRect(find.text('02:00'));
          final total = tester.getRect(find.text('06:00'));
          expect(total.left - elapsed.right, greaterThanOrEqualTo(8));
          expect(
            tester.widget<Slider>(find.byType(Slider)).value,
            closeTo(1 / 3, .001),
          );
          expect(tester.takeException(), isNull);
        }
        await tester.ensureVisible(find.text('1.0×'));
        await tester.tap(find.text('1.0×'));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.text('1.5×'));
        await tester.tap(find.text('1.5×'));
        await tester.pumpAndSettle();
        expect(handler.speed, 1.5);
        await tester.tap(find.byTooltip('Sleep Timer'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('15 min'));
        await tester.pumpAndSettle();
        expect(handler.timer, const Duration(minutes: 15));

        tester.view.physicalSize = const Size(1200, 800);
        await tester.pumpAndSettle();
        expect(find.byType(TranscriptPanel), findsOneWidget);
        expect(find.text('1.5×'), findsOneWidget);
        expect(handler.loads, 1);
      },
    );

    testWidgets('leaving before audio is ready cancels the retry', (
      tester,
    ) async {
      await openScreen(tester);
      expect(find.byType(LottieLoadingWidget), findsOneWidget);
      // Leave before 500 ms. The binding fails if a retry timer is pending.
      await tester.pumpWidget(const SizedBox.shrink());
    });

    testWidgets('sleep ticks update the controls and keep the header', (
      tester,
    ) async {
      final ticks = StreamController<int?>.broadcast(sync: true);
      sl.registerSingleton<PodcastAudioHandler>(
        _Handler(sleepTimerSecondsStream: ticks.stream),
      );
      addTearDown(() async {
        await sl.unregister<PodcastAudioHandler>();
        await ticks.close();
      });
      await openScreen(tester);
      await tester.pumpAndSettle();
      final header = tester.widget<PlayerHeader>(find.byType(PlayerHeader));
      for (final remaining in [60, 59, null]) {
        ticks.add(remaining);
        await tester.pump();
        final controls = tester.widget<AudioPlayerControls>(
          find.byType(AudioPlayerControls),
        );
        expect(controls.sleepTimerSecondsRemaining, remaining);
        expect(tester.widget(find.byType(PlayerHeader)), same(header));
      }
      await tester.pumpWidget(const SizedBox.shrink());
      expect(ticks.hasListener, isFalse);
    });

    testWidgets('shows the header and a loader instead of controls', (
      tester,
    ) async {
      await openScreen(tester);
      expect(find.text('NOW PLAYING'), findsOneWidget);
      expect(find.text(_episode.title), findsOneWidget);
      expect(find.text('Show title'), findsOneWidget);
      expect(find.byType(LottieLoadingWidget), findsOneWidget);
      expect(find.byType(Slider), findsNothing);
      // The player polls for the audio handler every 500ms for up to 10s.
      await tester.pump(const Duration(seconds: 11));
    });

    testWidgets('the transcript section folds open and shut', (tester) async {
      await openScreen(tester);
      expect(find.byType(TranscriptPanel), findsNothing);

      await tester.ensureVisible(find.text('Transcript'));
      await tester.tap(find.text('Transcript'));
      await tester.pump();
      expect(find.byType(TranscriptPanel), findsOneWidget);
      expect(
        tester
            .widget<TranscriptPanel>(find.byType(TranscriptPanel))
            .showHeading,
        isFalse,
      );

      await tester.tap(find.text('Transcript'));
      await tester.pump();
      expect(find.byType(TranscriptPanel), findsNothing);
      await tester.pump(const Duration(seconds: 11));
    });

    testWidgets('lays out at 320px and 2x text', (tester) async {
      await openScreen(tester, size: const Size(320, 640), scale: 2);
      expect(tester.takeException(), isNull);
      await tester.drag(
        find.byType(SingleChildScrollView),
        const Offset(0, -500),
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
      await tester.pump(const Duration(seconds: 11));
    });
  });
}
