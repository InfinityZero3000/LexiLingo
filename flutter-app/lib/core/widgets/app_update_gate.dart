import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:lexilingo_app/core/services/app_version_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_button.dart';
import 'package:url_launcher/url_launcher.dart';

/// Shows [child] until the server says this build is too old, then only the update screen.
class AppUpdateGate extends StatefulWidget {
  const AppUpdateGate({
    super.key,
    required this.loadRequirement,
    required this.child,
    this.openStore,
  });

  final Future<AppUpdateRequirement?> Function() loadRequirement;
  final Widget child;
  final Future<void> Function(Uri url)? openStore;

  @override
  State<AppUpdateGate> createState() => _AppUpdateGateState();
}

class _AppUpdateGateState extends State<AppUpdateGate> {
  AppUpdateRequirement? _requirement;

  @override
  void initState() {
    super.initState();
    _check();
  }

  Future<void> _check() async {
    final requirement = await widget.loadRequirement();
    if (mounted && requirement != null) {
      setState(() => _requirement = requirement);
    }
  }

  Future<void> _openStore(Uri url) async {
    final open = widget.openStore;
    if (open != null) return open(url);
    await launchUrl(url, mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final requirement = _requirement;
    if (requirement == null) return widget.child;
    final theme = Theme.of(context);
    final storeUrl = requirement.storeUrl;
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(AppSpacing.xl),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  Icons.system_update_rounded,
                  size: AppSpacing.xxl * 2,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(height: AppSpacing.xl),
                Text(
                  LocaleKeys.appUpdate_title.tr(),
                  style: theme.textTheme.headlineSmall,
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: AppSpacing.md),
                Text(
                  LocaleKeys.appUpdate_message.tr(),
                  style: theme.textTheme.bodyLarge,
                  textAlign: TextAlign.center,
                ),
                if (storeUrl != null) ...[
                  const SizedBox(height: AppSpacing.xl),
                  AppButton(
                    label: LocaleKeys.appUpdate_action.tr(),
                    fullWidth: true,
                    onPressed: () => _openStore(storeUrl),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
