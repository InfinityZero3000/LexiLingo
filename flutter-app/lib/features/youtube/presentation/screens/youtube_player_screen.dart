import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:youtube_player_iframe/youtube_player_iframe.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/services/known_words_service.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import '../../data/web/csp_safe_player.dart';
import '../../../../core/theme/app_theme.dart';
import '../../domain/entities/youtube_entities.dart';
import '../../domain/services/playback_progress.dart';
import '../providers/youtube_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

part 'youtube_player/word_translation_sheet.dart';
part 'youtube_player/player_chrome.dart';
part 'youtube_player/player_tabs.dart';

/// YouTube Player Screen — player + subtitles with tap-to-translate,
/// save video, speed control, and translation history.
class YouTubePlayerScreen extends StatefulWidget {
  final YouTubeVideo video;

  const YouTubePlayerScreen({super.key, required this.video});

  @override
  State<YouTubePlayerScreen> createState() => _YouTubePlayerScreenState();
}

class _YouTubePlayerScreenState extends State<YouTubePlayerScreen>
    with TickerProviderStateMixin {
  late final YoutubePlayerController _ytController;
  late final AnimationController _fadeController;
  late final TabController _tabController;
  final ScrollController _captionScrollController = ScrollController();
  final Map<int, GlobalKey> _captionRowKeys = {};
  // Layouts re-arrange around the player; the key lets it be re-parented
  // instead of rebuilt, so a rotate or resize does not reload the video.
  final GlobalKey _playerKey = GlobalKey();
  final GlobalKey _studyKey = GlobalKey();

  int _currentPositionMs = 0;
  Timer? _positionTimer;
  int _activeCaptionIndex = -1;
  double _playbackSpeed = 1.0;
  bool _streakUpdated = false;
  final _view = PlaybackProgress();
  late final YouTubeProvider _videos;
  late final int _viewerEpoch;

  bool _polling = false;

  /// Watch time, credited in idempotent chunks by the shared tracker.
  ///
  /// Fed position *advances* rather than wall-clock ticks: a tick can only ever
  /// contribute as much as a tick covers, so dragging the scrubber forward
  /// credits nothing because the jump is clamped to [_kWatchTickCapMs].
  late final ContentTimeTracker _watchTime;

  /// Wall time between polls. A poll credits no more than this, so 2x speed
  /// earns real minutes, not video minutes.
  final Stopwatch _sincePoll = Stopwatch();

  late final AppLifecycleListener _lifecycle;

  static const _kWatchTickCapMs = 1000;

  static const _kSpeeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0];

  @override
  void initState() {
    super.initState();
    _videos = context.read<YouTubeProvider>();
    _viewerEpoch = _videos.resetEpoch;

    _fadeController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 350),
    )..forward();

    _tabController = TabController(length: 2, vsync: this);

    useCspSafePlayer();
    _ytController = YoutubePlayerController(
      // A video-id key makes the package fetch a thumbnail directly from
      // ytimg.com, which rejects CanvasKit's cross-origin image requests.
      // Without it, the package shows its plain loading background instead.
      params: const YoutubePlayerParams(
        showControls: true,
        showFullscreenButton: true,
        enableCaption: false,
        strictRelatedVideos: true,
        playsInline: true,
      ),
    );
    // fromVideoId(autoPlay:) fires this unawaited, so a player that is not
    // ready within the package's 30s timeout became an uncaught error.
    _ytController.loadVideoById(videoId: widget.video.videoId).ignore();

    // No start(): the tracker's own ticker would count wall clock, and watching
    // is measured from playback advancing instead.
    _watchTime = ContentTimeTracker(
      source: 'youtube',
      sourceIdPrefix: widget.video.videoId,
      sourceDetail: 'video_watch',
    );

    // A WebView keeps the video's sound going after the app is hidden, which
    // YouTube's terms forbid and which plays over everything else.
    _lifecycle = AppLifecycleListener(
      onHide: () => _ytController.pauseVideo().ignore(),
    );

    // Two soundtracks at once: the episode left playing in the background
    // would talk over the video.
    PodcastAudioHandler.pauseBackgroundPlayback();

    _sincePoll.start();
    _positionTimer = Timer.periodic(const Duration(milliseconds: 500), (_) {
      _syncPosition();
    });

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !_videos.isStale(_viewerEpoch)) {
        _videos.loadCaptions(widget.video.videoId);
      }
    });
  }

  @override
  void dispose() {
    _fadeController.dispose();
    _tabController.dispose();
    _lifecycle.dispose();
    _positionTimer?.cancel();
    _ytController.close().ignore();
    _watchTime.stop();
    _captionScrollController.dispose();
    super.dispose();
  }

  /// Credit each completed chunk of watching. Fire-and-forget: a learner has
  /// already watched the video by the time this runs, and a failed award must
  /// never interrupt playback.
  Future<void> _syncPosition() async {
    if (_polling) return;
    _polling = true;
    try {
      final seconds = await _ytController.currentTime;
      final posMs = (seconds * 1000).round();
      final wallMs = _sincePoll.elapsedMilliseconds;
      _sincePoll.reset();
      if (!mounted || posMs == _currentPositionMs) return;

      if (_videos.isStale(_viewerEpoch)) return;
      final elapsed = (posMs - _currentPositionMs).clamp(
        0,
        wallMs.clamp(0, _kWatchTickCapMs),
      );
      _watchTime.add(Duration(milliseconds: elapsed));
      // Suppress this video immediately, before navigation can return to
      // Explore. A meaningful watch replaces this session-only skip.
      if (elapsed > 0 && _view.watchedMs == 0) {
        _videos.skipVideo(widget.video.videoId);
      }
      if (_view.advance(
        elapsed,
        _ytController.metadata.duration.inMilliseconds,
      )) {
        unawaited(_videos.addToHistory(widget.video, fraction: _view.fraction));
      }

      if (!_streakUpdated && _view.watchedMs >= 30000) {
        _streakUpdated = true;
        context.read<StreakProvider>().updateStreak();
      }

      final provider = context.read<YouTubeProvider>();
      int newIndex = -1;
      for (int i = 0; i < provider.captions.length; i++) {
        if (provider.captions[i].isActiveAt(posMs)) {
          newIndex = i;
          break;
        }
      }

      _currentPositionMs = posMs;
      // Only the caption highlight reads this; rebuilding the whole screen
      // twice a second for an unchanged line was wasted work.
      if (newIndex == _activeCaptionIndex) return;
      setState(() => _activeCaptionIndex = newIndex);

      if (newIndex >= 0) _scrollToCaption(newIndex);
    } catch (_) {
    } finally {
      _polling = false;
    }
  }

  /// Keeps the active line a third of the way down, like synced lyrics.
  /// Rows vary in height, so position comes from the built row, not an index.
  void _scrollToCaption(int index, {bool retry = true}) {
    final ctx = _captionRowKeys[index]?.currentContext;
    final row = ctx?.findRenderObject();
    if (row != null && row.attached && _captionScrollController.hasClients) {
      // Only follow lyrics in the transcript. Scrolling every ancestor would
      // move the phone's title/actions out from under the learner's finger.
      _captionScrollController.position.ensureVisible(
        row,
        alignment: 0.3,
        duration: const Duration(milliseconds: 550),
        curve: Curves.easeInOutCubic,
      );
      return;
    }
    // Row not built (seeked far away): jump near it, then settle once built.
    if (!retry || !_captionScrollController.hasClients) return;
    final pos = _captionScrollController.position;
    _captionScrollController.jumpTo(
      (index * 72.0).clamp(pos.minScrollExtent, pos.maxScrollExtent),
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _scrollToCaption(index, retry: false);
    });
  }

  void _onWordTap(String word, {String? contextSentence}) {
    final cleanWord = word
        .replaceAll(RegExp(r"[^\w\s'-]"), '')
        .trim()
        .toLowerCase();
    if (cleanWord.isEmpty) return;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (_) => _WordTranslationSheet(
        word: cleanWord,
        contextSentence: contextSentence,
        videoId: widget.video.videoId,
        provider: context.read<YouTubeProvider>(),
      ),
    );
  }

  Future<void> _setPlaybackSpeed(double speed) async {
    try {
      await _ytController.setPlaybackRate(speed);
      if (mounted) setState(() => _playbackSpeed = speed);
    } catch (error) {
      debugPrint('YouTube playback speed failed: $error');
      if (mounted) AppNotifier.error('errors.genericRetry'.tr());
    }
  }

  Future<void> _seekToCaption(CaptionSegment segment) async {
    try {
      await _ytController.seekTo(
        seconds: segment.startMs / 1000,
        allowSeekAhead: true,
      );
    } catch (error) {
      debugPrint('YouTube caption seek failed: $error');
      if (mounted) AppNotifier.error('errors.genericRetry'.tr());
    }
  }

  Future<void> _showSpeedSheet() async {
    final speed = await showChoiceSheet<double>(
      context,
      title: 'voice.playbackSpeed'.tr(),
      selected: _playbackSpeed,
      options: {
        for (final speed in _kSpeeds)
          speed: speed == 1.0 ? 'voice.speedNormal'.tr() : '${speed}x',
      },
    );
    if (speed != null && mounted) await _setPlaybackSpeed(speed);
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Scaffold(
      backgroundColor: isDark
          ? AppColors.backgroundDark
          : const Color(0xFFF7F8FC),
      body: SafeArea(
        child: FadeTransition(
          opacity: _fadeController,
          child: LayoutBuilder(
            builder: (context, constraints) {
              final wide =
                  constraints.maxWidth >= 960 &&
                  constraints.maxHeight >= 540 &&
                  MediaQuery.textScalerOf(context).scale(16) <= 22;
              final details = Column(
                children: [
                  _buildActiveSubtitleCard(isDark),
                  _buildInfoBar(isDark),
                  _buildActionBar(isDark),
                ],
              );
              final study = Column(
                key: _studyKey,
                children: [
                  _buildTabBar(isDark),
                  Expanded(
                    child: TabBarView(
                      controller: _tabController,
                      physics: const NeverScrollableScrollPhysics(),
                      children: [
                        _buildCaptionsTab(isDark),
                        _buildVocabTab(isDark),
                      ],
                    ),
                  ),
                ],
              );
              final player = _buildPlayerArea(isDark);
              final surface = isDark
                  ? AppColors.backgroundDark
                  : AppColors.textInverted;
              if (wide) {
                return Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 1440),
                    child: Column(
                      children: [
                        _buildTopHeader(isDark),
                        Expanded(
                          child: Padding(
                            padding: const EdgeInsets.fromLTRB(20, 16, 20, 20),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Expanded(
                                  flex: 3,
                                  child: SingleChildScrollView(
                                    primary: false,
                                    child: Material(
                                      borderRadius: BorderRadius.circular(22),
                                      color: surface,
                                      clipBehavior: Clip.antiAlias,
                                      child: Column(
                                        children: [player, details],
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 18),
                                Expanded(
                                  flex: 2,
                                  child: Material(
                                    shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(22),
                                      side: BorderSide(
                                        color: Theme.of(
                                          context,
                                        ).colorScheme.outlineVariant,
                                      ),
                                    ),
                                    clipBehavior: Clip.antiAlias,
                                    color: surface,
                                    child: Padding(
                                      padding: const EdgeInsets.only(top: 16),
                                      child: study,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              }
              // Pin video on phones with enough height. A short landscape
              // viewport scrolls as one page so the transcript stays reachable.
              final pin = constraints.maxHeight >= 540;
              final video = Center(
                heightFactor: 1,
                child: ConstrainedBox(
                  constraints: BoxConstraints(
                    maxHeight: constraints.maxHeight * (pin ? .36 : .74),
                  ),
                  child: player,
                ),
              );
              return Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 760),
                  child: ColoredBox(
                    color: surface,
                    child: Column(
                      children: [
                        _buildTopHeader(isDark),
                        if (pin) video,
                        Expanded(
                          child: CustomScrollView(
                            slivers: [
                              SliverToBoxAdapter(
                                child: Column(
                                  children: [if (!pin) video, details],
                                ),
                              ),
                              SliverLayoutBuilder(
                                builder: (context, sliver) {
                                  final left =
                                      sliver.viewportMainAxisExtent -
                                      sliver.precedingScrollExtent;
                                  // Reserve space for the tab strip and at least a few
                                  // lines. Long captions can scroll out above the tabs.
                                  return SliverToBoxAdapter(
                                    child: SizedBox(
                                      height: left.clamp(
                                        280.0,
                                        double.infinity,
                                      ),
                                      child: study,
                                    ),
                                  );
                                },
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );
  }

  // ─────────────────────────────────────────────
  //  Top Header Bar
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Player
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Info Bar (title + channel)
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Action Bar (Save / Speed / Share / Open)
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Tab Bar
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Captions Tab
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Vocab / History Tab
  // ─────────────────────────────────────────────

  // ─────────────────────────────────────────────
  //  Helpers
  // ─────────────────────────────────────────────

  void _showSnack(String msg) {
    if (!mounted) return;
    AppNotifier.info(msg, duration: const Duration(seconds: 2));
  }
}

// ─────────────────────────────────────────────────────────────────────────────
//  Action Button widget
// ─────────────────────────────────────────────────────────────────────────────

// ─────────────────────────────────────────────────────────────────────────────
//  Word Translation Bottom Sheet
// ─────────────────────────────────────────────────────────────────────────────

// ─────────────────────────────────────────────────────────────────────────────
//  Highlighted Sentence — bolds the tapped word in its context sentence
// ─────────────────────────────────────────────────────────────────────────────
