import 'package:lexilingo_app/core/widgets/list_sheet.dart';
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
      onLongPress: () => _pickSpeed(context, settings),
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
              label: Text(_speedLabel(speed)),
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
            onLongPress: () => _pickSpeed(context, settings),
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
}

String _speedLabel(double speed) => switch (speed) {
  0.5 => 'voice.speedOption.slow'.tr(namedArgs: {'speed': '0.5x'}),
  1.0 => 'voice.speedOption.normal'.tr(namedArgs: {'speed': '1x'}),
  1.5 => 'voice.speedOption.fast'.tr(namedArgs: {'speed': '1.5x'}),
  2.0 => 'voice.speedOption.fast'.tr(namedArgs: {'speed': '2x'}),
  _ => '${speed}x',
};

Future<void> _pickSpeed(
  BuildContext context,
  TtsSettingsProvider settings,
) async {
  final speed = await showChoiceSheet<double>(
    context,
    title: 'voice.playbackSpeed'.tr(),
    subtitle: 'voice.playbackSpeedDescription'.tr(),
    selected: settings.playbackSpeed,
    options: {
      for (final speed in TtsSettingsProvider.speedOptions)
        speed: _speedLabel(speed),
    },
  );
  if (speed != null) settings.setPlaybackSpeed(speed);
}
