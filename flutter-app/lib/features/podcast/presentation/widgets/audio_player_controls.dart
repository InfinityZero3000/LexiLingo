import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import '../../../../core/widgets/content_kit.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Bottom-bar style audio player controls widget.
///
/// Shows a seek bar, play/pause, ±15 s skip buttons, time labels,
/// and a speed selector (0.75×–2.0×).
///
/// Phase 4: Podcast.
class AudioPlayerControls extends StatelessWidget {
  final VoidCallback onPlay;
  final VoidCallback onPause;
  final VoidCallback onSkipBack;
  final VoidCallback onSkipForward;
  final ValueChanged<double> onSpeedChange;
  final ValueChanged<Duration> onSeek;
  final ValueChanged<Duration?> onSleepTimerSet;
  final bool isPlaying;
  final double playbackSpeed;
  final Duration position;
  final Duration duration;
  final String episodeTitle;
  final String artworkUrl;
  final int? sleepTimerSecondsRemaining;

  const AudioPlayerControls({
    super.key,
    required this.onPlay,
    required this.onPause,
    required this.onSkipBack,
    required this.onSkipForward,
    required this.onSpeedChange,
    required this.onSeek,
    required this.onSleepTimerSet,
    required this.isPlaying,
    required this.playbackSpeed,
    required this.position,
    required this.duration,
    required this.episodeTitle,
    required this.artworkUrl,
    this.sleepTimerSecondsRemaining,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final isDark = scheme.brightness == Brightness.dark;
    final muted = contentMuted(context);
    final progress = duration.inMilliseconds > 0
        ? (position.inMilliseconds / duration.inMilliseconds).clamp(0.0, 1.0)
        : 0.0;

    return DecoratedBox(
      decoration: BoxDecoration(
        color: scheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.xl),
        border: Border.all(color: scheme.outlineVariant),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: isDark ? 0.4 : 0.08),
            blurRadius: 20,
            offset: const Offset(0, 6),
          ),
        ],
      ),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, AppSpacing.md, 20, 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // ── Seek bar ──
            Semantics(
              label: episodeTitle,
              child: _SeekBar(
                progress: progress.toDouble(),
                duration: duration,
                onSeek: onSeek,
              ),
            ),

            // ── Time labels ──
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
              child: Wrap(
                alignment: WrapAlignment.spaceBetween,
                spacing: 8,
                children: [
                  Text(
                    _formatDuration(position),
                    style: Theme.of(
                      context,
                    ).textTheme.bodySmall?.copyWith(color: muted),
                  ),
                  Text(
                    _formatDuration(duration),
                    style: Theme.of(
                      context,
                    ).textTheme.bodySmall?.copyWith(color: muted),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.md),

            // ── Playback controls ──
            LayoutBuilder(
              builder: (context, box) {
                final separate =
                    box.maxWidth < 310 ||
                    MediaQuery.textScalerOf(context).scale(16) > 20;
                final speed = _SpeedButton(
                  speed: playbackSpeed,
                  onTap: () => _showSpeedSheet(context),
                );
                final timer = _SleepTimerButton(
                  secondsRemaining: sleepTimerSecondsRemaining,
                  onTap: () => _showSleepTimerSheet(context),
                );
                return Column(
                  children: [
                    Row(
                      mainAxisAlignment: separate
                          ? MainAxisAlignment.spaceEvenly
                          : MainAxisAlignment.spaceBetween,
                      children: [
                        if (!separate) speed,
                        IconButton(
                          onPressed: onSkipBack,
                          icon: const Icon(Icons.fast_rewind_rounded),
                          iconSize: 32,
                          color: scheme.onSurface,
                          tooltip: 'podcast.rewind15'.tr(),
                          style: IconButton.styleFrom(
                            minimumSize: const Size.square(48),
                          ),
                        ),
                        DecoratedBox(
                          decoration: BoxDecoration(
                            color: scheme.primary,
                            shape: BoxShape.circle,
                          ),
                          child: IconButton(
                            onPressed: isPlaying ? onPause : onPlay,
                            icon: Icon(
                              isPlaying
                                  ? Icons.pause_rounded
                                  : Icons.play_arrow_rounded,
                              size: 36,
                              color: scheme.onPrimary,
                            ),
                            tooltip: isPlaying
                                ? 'podcast.pause'.tr()
                                : 'podcast.play'.tr(),
                            style: IconButton.styleFrom(
                              minimumSize: const Size.square(64),
                            ),
                          ),
                        ),
                        IconButton(
                          onPressed: onSkipForward,
                          icon: const Icon(Icons.fast_forward_rounded),
                          iconSize: 32,
                          color: scheme.onSurface,
                          tooltip: 'podcast.forward15'.tr(),
                          style: IconButton.styleFrom(
                            minimumSize: const Size.square(48),
                          ),
                        ),

                        if (!separate) timer,
                      ],
                    ),
                    if (separate)
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [speed, timer],
                      ),
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }

  // ──────────────────────────────────────
  //  Speed bottom sheet
  // ──────────────────────────────────────

  Future<void> _showSpeedSheet(BuildContext context) async {
    const speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0];
    final speed = await showChoiceSheet<double>(
      context,
      title: 'podcast.playbackSpeed'.tr(),
      selected: playbackSpeed,
      options: {
        for (final s in speeds)
          s: s == 1.0 ? '1.0× · ${'podcast.speedNormal'.tr()}' : '$s×',
      },
    );
    if (speed != null) onSpeedChange(speed);
  }

  // ──────────────────────────────────────
  //  Sleep timer bottom sheet
  // ──────────────────────────────────────

  Future<void> _showSleepTimerSheet(BuildContext context) async {
    const presetMinutes = [5, 15, 30, 45, 60];
    final remaining = sleepTimerSecondsRemaining;
    // 0 is "no timer": turns a running one off.
    final minutes = await showChoiceSheet<int>(
      context,
      title: 'podcast.sleepTimer'.tr(),
      selected: remaining == null ? 0 : null,
      options: {
        0: remaining == null
            ? 'podcast.sleepTimerOff'.tr()
            : 'podcast.sleepTimerCancel'.tr(
                namedArgs: {'count': '${(remaining / 60).ceil()}'},
              ),
        for (final m in presetMinutes)
          m: 'podcast.sleepTimerMinutes'.tr(namedArgs: {'count': '$m'}),
      },
    );
    if (minutes == null) return;
    if (minutes > 0) {
      onSleepTimerSet(Duration(minutes: minutes));
    } else if (remaining != null) {
      onSleepTimerSet(null);
    }
  }

  // ──────────────────────────────────────
  //  Helpers
  // ──────────────────────────────────────

  String _formatDuration(Duration d) {
    final h = d.inHours;
    final m = d.inMinutes.remainder(60);
    final s = d.inSeconds.remainder(60);
    if (h > 0) {
      return '${h.toString()}:${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';
    }
    return '${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';
  }
}

// ──────────────────────────────────────
//  Private sub-widgets
// ──────────────────────────────────────

class _SeekBar extends StatefulWidget {
  final double progress; // 0.0 – 1.0, from the live position stream
  final Duration duration;
  final ValueChanged<Duration> onSeek;

  const _SeekBar({
    required this.progress,
    required this.duration,
    required this.onSeek,
  });

  @override
  State<_SeekBar> createState() => _SeekBarState();
}

class _SeekBarState extends State<_SeekBar> {
  // Non-null only while the user's thumb is down — while dragging, the
  // displayed value must follow the drag, not the live position stream,
  // or the two fight for control of the thumb.
  double? _dragValue;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final value = (_dragValue ?? widget.progress).clamp(0.0, 1.0);
    return SliderTheme(
      data: SliderTheme.of(context).copyWith(
        trackHeight: 4,
        activeTrackColor: scheme.primary,
        inactiveTrackColor: scheme.onSurface.withValues(alpha: 0.12),
        thumbColor: scheme.primary,
        thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7),
        overlayShape: const RoundSliderOverlayShape(overlayRadius: 18),
      ),
      child: Slider(
        value: value,
        // With no known length a drag would seek to 0 ms and restart the audio.
        onChanged: widget.duration == Duration.zero
            ? null
            : (v) => setState(() => _dragValue = v),
        onChangeEnd: (v) {
          final ms = (v * widget.duration.inMilliseconds).round();
          widget.onSeek(Duration(milliseconds: ms));
          setState(() => _dragValue = null);
        },
      ),
    );
  }
}

class _SleepTimerButton extends StatelessWidget {
  final int? secondsRemaining;
  final VoidCallback onTap;

  const _SleepTimerButton({
    required this.secondsRemaining,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final isActive = secondsRemaining != null;
    return IconButton(
      onPressed: onTap,
      icon: Icon(isActive ? Icons.bedtime_rounded : Icons.bedtime_outlined),
      iconSize: 24,
      color: isActive ? scheme.primary : scheme.onSurface,
      tooltip: 'podcast.sleepTimer'.tr(),
      style: IconButton.styleFrom(minimumSize: const Size.square(48)),
    );
  }
}

class _SpeedButton extends StatelessWidget {
  final double speed;
  final VoidCallback onTap;

  const _SpeedButton({required this.speed, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Semantics(
      button: true,
      label: 'podcast.playbackSpeed'.tr(),
      child: SizedBox(
        height: 48,
        child: Material(
          color: scheme.primary.withValues(alpha: 0.12),
          shape: StadiumBorder(
            side: BorderSide(color: scheme.primary.withValues(alpha: 0.4)),
          ),
          child: InkWell(
            onTap: onTap,
            customBorder: const StadiumBorder(),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14),
              child: Center(
                widthFactor: 1,
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    '$speed×',
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: scheme.primary,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
