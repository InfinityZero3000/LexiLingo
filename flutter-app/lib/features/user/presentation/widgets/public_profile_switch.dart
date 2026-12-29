import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

class PublicProfileSwitch extends StatelessWidget {
  const PublicProfileSwitch({
    super.key,
    required this.value,
    required this.onChanged,
  });

  final bool value;
  final Future<bool> Function(bool) onChanged;

  @override
  Widget build(BuildContext context) {
    final primary = AppColorRoles.primary(
      Theme.of(context).brightness == Brightness.dark,
    );
    return SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: Text('settings.publicProfile'.tr()),
      subtitle: Text('settings.publicProfileHint'.tr()),
      value: value,
      activeTrackColor: primary.withValues(alpha: 0.5),
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? primary : null,
      ),
      onChanged: (value) async {
        if (!await onChanged(value)) {
          AppNotifier.error('errors.saveFailed'.tr());
        }
      },
    );
  }
}
