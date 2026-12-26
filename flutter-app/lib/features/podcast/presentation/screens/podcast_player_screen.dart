import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:phosphor_flutter/phosphor_flutter.dart';
import '../../../../core/di/service_locator.dart';
import '../../../../core/services/podcast_audio_handler.dart';
import '../../../../core/widgets/content_kit.dart';
import '../../../../core/widgets/lottie_loading_widget.dart';
import '../../../../core/services/content_time_tracker.dart';
import '../../data/repositories/podcast_repository.dart';
import '../../data/services/listening_history_recorder.dart';
import '../../domain/entities/podcast_entities.dart';
import '../widgets/audio_player_controls.dart';
import '../widgets/player_header.dart';
import '../widgets/transcript_panel.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Full podcast player screen.
///
/// Delegates all audio playback to the [PodcastAudioHandler] singleton
/// registered in GetIt. This means playback survives screen pops and the
/// user can control audio from the OS lock-screen / notification shade.
///
/// Listening time is reported in 5-minute chunks by [ContentTimeTracker],
/// fed with how far playback advanced, so seeking forward credits nothing.
///
/// Phase 4: Podcast — skill: audio-format-optimization.
class PodcastPlayerScreen extends StatefulWidget {
  final PodcastEpisode episode;
  final String _fallbackArtwork;

  // Use the same cover in the player, listening history and media session.
  String get artworkUrl => episode.artworkOr(_fallbackArtwork);

  /// Labels the "continue listening" card; empty when the caller has none.
  final String podcastTitle;

  const PodcastPlayerScreen({
    super.key,
    required this.episode,
    required String artworkUrl,
    this.podcastTitle = '',
  }) : _fallbackArtwork = artworkUrl;

  @override
  State<PodcastPlayerScreen> createState() => _PodcastPlayerScreenState();
}

class _PodcastPlayerScreenState extends State<PodcastPlayerScreen> {
  PodcastAudioHandler? _handler;
  Timer? _handlerRetry;
  final PodcastRepository _podcastRepository = PodcastRepository();

  final _position = ValueNotifier(Duration.zero);
  Duration _duration = Duration.zero;
  bool _isPlaying = false;
  double _playbackSpeed = 1.0;
  late final ContentTimeTracker _listenTime = ContentTimeTracker(
    source: 'podcast',
    // Guids are often long URLs; the award id must fit in 100 characters.
    sourceIdPrefix:
        'ep:${sha1.convert(utf8.encode(widget.episode.guid.isNotEmpty ? widget.episode.guid : widget.episode.audioUrl)).toString().substring(0, 20)}',
    sourceDetail: 'listening_time',
    countsWhileHidden: true,
  );
  final _sinceLastPosition = Stopwatch();
  bool _transcriptLoading = false;
  String? _transcript;
  bool _transcriptExpanded = false;
  bool _notesExpanded = false;
  bool _handlerInitializing = false;
  bool _loadError = false;

  // Mirrors PodcastAudioHandler.sleepTimerSecondsRemaining for display only —
  // the timer itself lives on the handler, not here, so it keeps running
  // after this screen is popped.
  final _sleepTimerSecondsRemaining = ValueNotifier<int?>(null);
  late final _clock = Listenable.merge([
    _position,
    _sleepTimerSecondsRemaining,
  ]);

  final List<StreamSubscription<dynamic>> _subs = [];

  @override
  void initState() {
    super.initState();
    _tryInitHandler();
  }

  void _tryInitHandler({int attempt = 0}) {
    if (!mounted) return;
    if (sl.isRegistered<PodcastAudioHandler>()) {
      _handler = sl<PodcastAudioHandler>();
      if (_handlerInitializing) {
        setState(() => _handlerInitializing = false);
      }
      _setupPlayer();
    } else if (attempt < 20) {
      // Handler still initializing in background — retry after 500 ms
      if (!_handlerInitializing) setState(() => _handlerInitializing = true);
      _handlerRetry = Timer(const Duration(milliseconds: 500), () {
        _tryInitHandler(attempt: attempt + 1);
      });
    } else {
      setState(() {
        _handlerInitializing = false;
        _loadError = true;
      });
    }
  }

  void _retryLoad() {
    if (_handler == null) {
      setState(() => _loadError = false);
      _tryInitHandler();
    } else {
      _loadEpisode();
    }
  }

  Future<void> _setupPlayer() async {
    // Position stream
    _subs.add(
      _handler!.positionStream.listen((pos) {
        // just_audio ticks ~5x/s; rebuilding the whole screen that often is
        // what made reopening a background podcast stutter.
        if (!mounted || pos.inSeconds == _position.value.inSeconds) return;
        _creditListening(_position.value, pos);
        _position.value = pos;
      }),
    );

    // Duration stream
    _subs.add(
      _handler!.durationStream.listen((dur) {
        if (!mounted) return;
        if (dur != null && dur != _duration) setState(() => _duration = dur);
      }),
    );

    // Player state stream
    _subs.add(
      _handler!.playerStateStream.listen((state) {
        if (!mounted || _isPlaying == state.playing) return;
        setState(() => _isPlaying = state.playing);
      }),
    );

    // Sleep timer — read the current value synchronously first (a timer may
    // already be running from before this screen was (re)opened), then
    // follow further ticks.
    _playbackSpeed = _handler!.speed;
    _sleepTimerSecondsRemaining.value = _handler!.sleepTimerSecondsRemaining;
    _subs.add(
      _handler!.sleepTimerSecondsStream.listen((seconds) {
        if (!mounted) return;
        _sleepTimerSecondsRemaining.value = seconds;
      }),
    );

    _recordHistory();
    await _loadEpisode();
  }

  /// Hands the episode to the app-wide recorder, which keeps writing the
  /// learner's place after this screen is popped.
  void _recordHistory() {
    if (!sl.isRegistered<ListeningHistoryRecorder>()) return;
    final handler = _handler!;
    sl<ListeningHistoryRecorder>()
      ..bind(
        owner: handler,
        position: handler.positionStream,
        duration: handler.durationStream,
        playing: handler.playerStateStream.map((s) => s.playing).distinct(),
      )
      ..track(
        episode: widget.episode,
        podcastTitle: widget.podcastTitle,
        artworkUrl: widget.artworkUrl,
      );
  }

  // Load episode into the handler (resolves local/remote source)
  Future<void> _loadEpisode() async {
    if (_loadError) setState(() => _loadError = false);
    try {
      final loaded = await _handler!.setEpisode(
        widget.episode,
        podcastTitle: widget.podcastTitle,
        artworkUrl: widget.artworkUrl,
      );
      if (!mounted) return;
      if (!loaded) {
        // Already playing in the background: adopt its live state instead of
        // restarting it from the saved position.
        setState(() {
          _position.value = _handler!.currentPosition;
          _isPlaying = _handler!.playing;
        });
        return;
      }
      // Pick up where the learner left off.
      final history = await _podcastRepository.getListeningHistory(
        widget.episode.guid,
        feedUrl: widget.episode.feedUrl,
      );
      // A finished episode has history with no resume point: start it over.
      // listenProgress is only the fallback for episodes with no history yet
      // (it is itself copied from the history's last position).
      final resume = history != null
          ? history.resumeFromSeconds
          : (widget.episode.listenProgress > 5
                ? widget.episode.listenProgress
                : null);
      // The learner may have left, or started another episode, while the
      // history was loading; seeking then would jump the wrong audio.
      if (!mounted || !_handler!.hasEpisode(widget.episode)) return;
      if (resume != null) await _handler!.seek(Duration(seconds: resume));
    } catch (e) {
      debugPrint('PodcastPlayerScreen: failed to load audio: $e');
      if (mounted) setState(() => _loadError = true);
    }
  }

  /// Credit how far playback advanced, never more than the wall-clock time
  /// since the last position: a seek or a 2x speed earns real time only.
  void _creditListening(Duration previous, Duration current) {
    final wall = _sinceLastPosition.elapsed;
    _sinceLastPosition
      ..reset()
      ..start();
    if (!(_handler?.playing ?? false)) return;
    final advanced = current - previous;
    if (advanced <= Duration.zero) return;
    _listenTime.add(advanced < wall ? advanced : wall);
  }

  void _skipBack() {
    if (_handler != null) _handler!.rewind();
  }

  void _skipForward() {
    if (_handler != null) _handler!.fastForward();
  }

  Future<void> _changeSpeed(double speed) async {
    setState(() => _playbackSpeed = speed);
    await _handler?.setSpeed(speed);
  }

  @override
  void dispose() {
    _handlerRetry?.cancel();
    _listenTime.stop();
    for (final sub in _subs) {
      sub.cancel();
    }
    _position.dispose();
    _sleepTimerSecondsRemaining.dispose();
    // Do NOT dispose the handler, and do NOT cancel its sleep timer — it is
    // a shared singleton and both background playback and any running sleep
    // timer must keep going after this screen is popped.
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;

    return Scaffold(
      backgroundColor: scheme.surfaceContainerLow,
      appBar: AppBar(
        systemOverlayStyle: Theme.of(context).brightness == Brightness.dark
            ? SystemUiOverlayStyle.light
            : SystemUiOverlayStyle.dark,
        backgroundColor: scheme.surfaceContainerLow,
        foregroundColor: scheme.onSurface,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: true,
        leading: IconButton(
          icon: const Icon(Icons.keyboard_arrow_down_rounded, size: 32),
          onPressed: () => Navigator.pop(context),
          tooltip: 'notifications.tooltipBack'.tr(),
        ),
        title: Text(
          'podcast.nowPlaying'.tr().toUpperCase(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: Theme.of(context).textTheme.bodySmall?.copyWith(
            fontWeight: FontWeight.w600,
            letterSpacing: 1.6,
          ),
        ),
      ),
      body: SafeArea(
        top: false,
        child: LayoutBuilder(
          builder: (context, box) {
            final wide =
                box.maxWidth >= 940 &&
                box.maxHeight >= 480 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22;
            final study = _studyPanel(scheme, wide: wide);
            return Center(
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxWidth: wide ? ContentWidth.wide : 600,
                ),
                child: Padding(
                  padding: EdgeInsets.symmetric(horizontal: wide ? 24 : 12),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(
                        flex: 5,
                        child: SingleChildScrollView(
                          primary: false,
                          child: Column(
                            children: [
                              PlayerHeader(
                                title: widget.episode.title,
                                podcastTitle: widget.podcastTitle,
                                artworkUrl: widget.artworkUrl,
                                level: widget.episode.cefrLevel ?? '',
                                compact: true,
                              ),
                              Padding(
                                padding: const EdgeInsets.only(
                                  top: 14,
                                  bottom: 20,
                                ),
                                child: Column(
                                  children: [
                                    _transport(scheme),
                                    const SizedBox(height: 20),
                                    if (!wide) study,
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                      if (wide) ...[
                        const SizedBox(width: 22),
                        Expanded(
                          flex: 6,
                          child: SingleChildScrollView(
                            primary: false,
                            padding: const EdgeInsets.only(bottom: 20),
                            child: study,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _studyPanel(ColorScheme scheme, {required bool wide}) {
    final notes = widget.episode.description.trim();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (!wide) ...[
          _buildTranscriptSection(wide: false),
          const SizedBox(height: 14),
        ],
        if (notes.isNotEmpty) ...[
          Material(
            color: scheme.surface,
            borderRadius: BorderRadius.circular(22),
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(Icons.graphic_eq_rounded, color: scheme.primary),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          widget.podcastTitle.isEmpty
                              ? 'podcast.pageTitle'.tr()
                              : widget.podcastTitle,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.titleMedium
                              ?.copyWith(fontWeight: FontWeight.w700),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  LayoutBuilder(
                    builder: (context, box) {
                      const limit = 5;
                      final style = Theme.of(context).textTheme.bodyMedium
                          ?.copyWith(
                            height: 1.65,
                            color: scheme.onSurfaceVariant,
                          );
                      // A short description may still span many lines on a
                      // narrow screen with accessibility text enabled.
                      final measure = TextPainter(
                        text: TextSpan(text: notes, style: style),
                        textDirection: Directionality.of(context),
                        textScaler: MediaQuery.textScalerOf(context),
                        locale: Localizations.localeOf(context),
                        maxLines: limit,
                        ellipsis: '…',
                      )..layout(maxWidth: box.maxWidth);
                      final overflows = measure.didExceedMaxLines;
                      measure.dispose();
                      if (!overflows) return Text(notes, style: style);
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            notes,
                            style: style,
                            maxLines: _notesExpanded ? null : limit,
                            overflow: _notesExpanded
                                ? TextOverflow.visible
                                : TextOverflow.ellipsis,
                          ),
                          TextButton(
                            onPressed: () => setState(
                              () => _notesExpanded = !_notesExpanded,
                            ),
                            child: Text(
                              (_notesExpanded
                                      ? 'podcast.showLess'
                                      : 'podcast.showMore')
                                  .tr(),
                            ),
                          ),
                        ],
                      );
                    },
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
        ],
        if (wide) _buildTranscriptSection(wide: true),
      ],
    );
  }

  Widget _transport(ColorScheme scheme) => Column(
    children: [
      if (_handler == null)
        if (!_loadError)
          const Padding(
            padding: EdgeInsets.all(AppSpacing.xxl),
            child: LottieLoadingWidget.medium(),
          )
        else
          const SizedBox.shrink()
      else
        ListenableBuilder(
          listenable: _clock,
          builder: (_, _) => AudioPlayerControls(
            onPlay: _handler!.play,
            onPause: _handler!.pause,
            onSkipBack: _skipBack,
            onSkipForward: _skipForward,
            onSpeedChange: _changeSpeed,
            onSeek: _handler!.seek,
            onSleepTimerSet: (duration) => _handler!.setSleepTimer(duration),
            isPlaying: _isPlaying,
            playbackSpeed: _playbackSpeed,
            position: _position.value,
            duration: _duration,
            episodeTitle: widget.episode.title,
            artworkUrl: widget.artworkUrl,
            sleepTimerSecondsRemaining: _sleepTimerSecondsRemaining.value,
          ),
        ),
      if (_loadError) ...[
        const SizedBox(height: AppSpacing.md),
        DecoratedBox(
          decoration: BoxDecoration(
            color: scheme.errorContainer,
            borderRadius: BorderRadius.circular(AppRadius.lg),
          ),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.lg,
              AppSpacing.md,
              AppSpacing.sm,
              AppSpacing.md,
            ),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    'podcast.audioLoadFailed'.tr(),
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: scheme.onErrorContainer,
                      height: 1.4,
                    ),
                  ),
                ),
                TextButton(
                  onPressed: _retryLoad,
                  style: TextButton.styleFrom(
                    foregroundColor: scheme.onErrorContainer,
                    minimumSize: const Size(44, 44),
                  ),
                  child: Text(
                    'common.retry'.tr(),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    ],
  );
  // ──────────────────────────────────────
  //  Transcript section (collapsible)
  // ──────────────────────────────────────

  Widget _buildTranscriptSection({required bool wide}) {
    final scheme = Theme.of(context).colorScheme;
    return Column(
      children: [
        if (!wide)
          Material(
            color: scheme.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppRadius.lg),
              side: BorderSide(color: scheme.outlineVariant),
            ),
            child: InkWell(
              onTap: () =>
                  setState(() => _transcriptExpanded = !_transcriptExpanded),
              customBorder: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppRadius.lg),
              ),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: 14,
                ),
                child: Row(
                  children: [
                    Icon(
                      PhosphorIconsBold.subtitles,
                      size: 20,
                      color: scheme.primary,
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Expanded(
                      child: Text(
                        'podcast.transcriptLabel'.tr(),
                        style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    Icon(
                      _transcriptExpanded
                          ? PhosphorIconsBold.caretUp
                          : PhosphorIconsBold.caretDown,
                      size: 18,
                      color: contentMuted(context),
                    ),
                  ],
                ),
              ),
            ),
          ),
        if (wide || _transcriptExpanded) ...[
          if (!wide) const SizedBox(height: AppSpacing.md),
          TranscriptPanel(
            transcript: _transcript,
            isLoading: _transcriptLoading,
            onGenerateTranscript: _generateTranscript,
            showHeading: wide,
            sourceReference: widget.episode.guid,
          ),
        ],
      ],
    );
  }

  Future<void> _generateTranscript() async {
    if (_transcriptLoading) return;
    setState(() => _transcriptLoading = true);
    try {
      final transcript = await _podcastRepository.generateTranscript(
        widget.episode,
      );
      if (!mounted) return;
      setState(() => _transcript = transcript);
    } catch (e) {
      debugPrint('PodcastPlayerScreen: failed to generate transcript: $e');
      if (mounted) setState(() => _transcript = null);
    } finally {
      if (mounted) setState(() => _transcriptLoading = false);
    }
  }
}
