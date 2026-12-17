import 'package:lexilingo_app/core/widgets/tap_target.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/tts_settings_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// TTS Speed Selector Widget
/// Allows users to select playback speed for Text-to-Speech
class TtsSpeedSelector extends StatelessWidget {
  final bool showLabel;
  final bool compact;

  const TtsSpeedSelector({
    super.key,
    this.showLabel = true,
    this.compact = false,
  });

  @override
  Widget build(BuildContext context) {
    return Consumer<TtsSettingsProvider>(
      builder: (context, settings, child) {
        if (compact) {
          return _buildCompactSelector(context, settings);
        }
        return _buildFullSelector(context, settings);
      },
    );
  }

  Widget _buildCompactSelector(
    BuildContext context,
    TtsSettingsProvider settings,
  ) {
    return InkWell(
      onTap: () => settings.cycleSpeed(),
      onLongPress: () => _showSpeedDialog(context, settings),
      borderRadius: BorderRadius.circular(AppRadius.lg),
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: 6,
        ),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.primary.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.speed,
              size: 16,
              color: Theme.of(context).colorScheme.primary,
            ),
            const SizedBox(width: AppSpacing.xs),
            Text(
              settings.speedLabel,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.w600,
                color: Theme.of(context).colorScheme.primary,
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildFullSelector(
    BuildContext context,
    TtsSettingsProvider settings,
  ) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (showLabel)
          Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.sm),
            child: Text(
              'voice.playbackSpeed'.tr(),
              style: Theme.of(
                context,
              ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w600),
            ),
          ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: TtsSettingsProvider.speedOptions.map((speed) {
            final isSelected = settings.playbackSpeed == speed;
            return ChoiceChip(
              label: Text(_getSpeedLabel(speed)),
              selected: isSelected,
              onSelected: (_) => settings.setPlaybackSpeed(speed),
              selectedColor: Theme.of(context).colorScheme.primary,
              labelStyle: TextStyle(
                color: isSelected
                    ? Theme.of(context).colorScheme.onPrimary
                    : null,
                fontWeight: isSelected ? FontWeight.bold : null,
              ),
            );
          }).toList(),
        ),
      ],
    );
  }

  String _getSpeedLabel(double speed) {
    if (speed == 0.5)
      return 'voice.speedOption.slow'.tr(namedArgs: {'speed': '0.5x'});
    if (speed == 0.75) return '0.75x';
    if (speed == 1.0)
      return 'voice.speedOption.normal'.tr(namedArgs: {'speed': '1x'});
    if (speed == 1.25) return '1.25x';
    if (speed == 1.5)
      return 'voice.speedOption.fast'.tr(namedArgs: {'speed': '1.5x'});
    if (speed == 2.0)
      return 'voice.speedOption.fast'.tr(namedArgs: {'speed': '2x'});
    return '${speed}x';
  }

  void _showSpeedDialog(BuildContext context, TtsSettingsProvider settings) {
    showModalBottomSheet(
      context: context,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (context) => Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.speed, size: 24),
                const SizedBox(width: AppSpacing.md),
                Flexible(
                  child: Text(
                    'voice.playbackSpeed'.tr(),
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'voice.playbackSpeedDescription'.tr(),
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: AppSpacing.xl),
            ...TtsSettingsProvider.speedOptions.map((speed) {
              final isSelected = settings.playbackSpeed == speed;
              final primary = Theme.of(context).colorScheme.primary;
              return ListTile(
                leading: Icon(
                  _getSpeedIcon(speed),
                  color: isSelected ? primary : null,
                ),
                title: Text(
                  _getSpeedLabel(speed),
                  style: TextStyle(
                    fontWeight: isSelected ? FontWeight.bold : null,
                    color: isSelected ? primary : null,
                  ),
                ),
                trailing: isSelected
                    ? Icon(Icons.check_circle, color: primary)
                    : null,
                onTap: () {
                  settings.setPlaybackSpeed(speed);
                  Navigator.pop(context);
                },
              );
            }),
            const SizedBox(height: AppSpacing.lg),
          ],
        ),
      ),
    );
  }

  IconData _getSpeedIcon(double speed) {
    if (speed < 1.0) return Icons.slow_motion_video;
    if (speed > 1.0) return Icons.fast_forward;
    return Icons.play_arrow;
  }
}

/// TTS Speed Button
/// A simple button that cycles through speed options
class TtsSpeedButton extends StatelessWidget {
  final double size;

  const TtsSpeedButton({super.key, this.size = 40});

  @override
  Widget build(BuildContext context) {
    return Consumer<TtsSettingsProvider>(
      builder: (context, settings, child) {
        return Tooltip(
          message: 'voice.ttsSpeedTooltip'.tr(
            namedArgs: {'speed': settings.speedLabel},
          ),
          child: InkWell(
            onTap: () => settings.cycleSpeed(),
            onLongPress: () => _showSpeedBottomSheet(context, settings),
            borderRadius: BorderRadius.circular(size / 2),
            child: TapTargetBox(
              child: Container(
                width: size,
                height: size,
                decoration: BoxDecoration(
                  color: Theme.of(
                    context,
                  ).colorScheme.primary.withValues(alpha: 0.12),
                  shape: BoxShape.circle,
                ),
                child: Center(
                  child: Text(
                    settings.speedLabel,
                    style: TextStyle(
                      fontSize: size * 0.3,
                      fontWeight: FontWeight.bold,
                      color: Theme.of(context).colorScheme.primary,
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  void _showSpeedBottomSheet(
    BuildContext context,
    TtsSettingsProvider settings,
  ) {
    showModalBottomSheet(
      context: context,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (context) => Container(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              'voice.selectPlaybackSpeed'.tr(),
              style: Theme.of(
                context,
              ).textTheme.sectionTitle?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 20),
            Wrap(
              spacing: 12,
              runSpacing: 12,
              alignment: WrapAlignment.center,
              children: TtsSettingsProvider.speedOptions.map((speed) {
                final isSelected = settings.playbackSpeed == speed;
                return GestureDetector(
                  onTap: () {
                    settings.setPlaybackSpeed(speed);
                    Navigator.pop(context);
                  },
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 20,
                      vertical: AppSpacing.md,
                    ),
                    decoration: BoxDecoration(
                      color: isSelected
                          ? Theme.of(context).colorScheme.primary
                          : Theme.of(
                              context,
                            ).colorScheme.surfaceContainerHighest,
                      borderRadius: BorderRadius.circular(AppRadius.xl),
                    ),
                    child: Text(
                      speed == 1.0 ? 'Normal' : '${speed}x',
                      style: TextStyle(
                        fontWeight: FontWeight.bold,
                        color: isSelected
                            ? Theme.of(context).colorScheme.onPrimary
                            : Theme.of(context).colorScheme.onSurface,
                      ),
                    ),
                  ),
                );
              }).toList(),
            ),
            const SizedBox(height: AppSpacing.lg),
          ],
        ),
      ),
    );
  }
}
