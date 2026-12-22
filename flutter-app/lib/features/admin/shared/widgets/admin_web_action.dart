import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../core/constants/api_endpoints.dart';
import 'package:go_router/go_router.dart';
import '../../core/navigation/admin_nav.dart';

const adminWebUrl = 'https://admin.lexilingo.me';

/// Explicit routes only. The browser uses its own admin login. Never pass
/// the learner session, user IDs, or credentials through a browser URL.
const adminWebPaths = {
  '/dashboard': '/admin',
  '/users': '/admin/users',
  '/curriculum': '/admin/courses',
  '/categories': '/admin/categories',
  '/topics': '/admin/topics',
  '/ielts': '/admin/ielts',
  '/vocabulary': '/admin/vocabulary',
  '/grammar': '/admin/content-lab',
  '/content-lab': '/admin/content-lab',
  '/content-qa': '/admin/content-qa',
  '/kg/prerequisites': '/admin/kg/prerequisites',
  '/achievements': '/admin/achievements',
  '/shop': '/admin/shop',
  '/ads': '/admin/ads',
  '/gem-ledger': '/admin/gem-ledger',
  '/ranking-agent': '/admin/ranking-agent',
  '/notification-campaign': '/admin/notification-campaign',
  '/content-analytics': '/admin/content-analytics',
  '/activation': '/admin/activation',
  '/logs': '/admin/logs',
  '/ops': '/admin/ops',
  '/ai-quality': '/admin/ai-quality',
  '/ai-monitoring': '/admin/ai-monitoring',
  '/roles': '/admin/roles',
  '/system-health': '/admin/monitoring',
  '/system-settings': '/admin/settings',
  '/super/dashboard': '/super',
  '/super/admins': '/super/admins',
  '/super/partner-keys': '/super/partner-keys',
  '/super/ai-models': '/super/ai-models',
  '/super/db': '/super/db',
};

Uri? adminBrowserUri(
  String route,
  String api, {
  String origin = const String.fromEnvironment('ADMIN_WEB_ORIGIN'),
}) {
  final path =
      adminWebPaths[route] ??
      (adminWebPaths.containsValue(route) ? route : null);
  if (path == null) return null;
  final backend = Uri.tryParse(api);
  if (origin.isEmpty &&
      (backend?.scheme != 'https' ||
          !const {
            'api.lexilingo.me',
            'lexilingo.me',
            'www.lexilingo.me',
          }.contains(backend?.host))) {
    return null;
  }
  final base = Uri.tryParse(origin.isEmpty ? adminWebUrl : origin);
  if (base == null ||
      base.scheme != 'https' ||
      base.host.isEmpty ||
      base.userInfo.isNotEmpty) {
    return null;
  }
  return base.resolve(path);
}

class AdminWebAction extends StatelessWidget {
  const AdminWebAction({super.key, required this.route});
  final String route;

  static Widget current(BuildContext context) {
    final location = GoRouter.maybeOf(
      context,
    )?.routerDelegate.currentConfiguration.uri.path;
    final route = location == null ? null : adminNavItemFor(location)?.route;
    if (route == null || !adminWebPaths.containsKey(route)) {
      return const Icon(Icons.open_in_new_rounded, size: 18);
    }
    return AdminWebAction(route: route);
  }

  static Future<void> open(BuildContext context, String route) async {
    final uri = adminBrowserUri(route, ApiEndpoints.baseUrl);
    if (uri != null) {
      try {
        if (await launchUrl(uri, mode: LaunchMode.inAppBrowserView)) return;
      } catch (_) {
        // Keep the current page usable when a device has no in-app browser.
      }
    }
    if (context.mounted) {
      AppNotifier.local(
        context,
        AppNoticeKind.error,
        'adminDesk.noBrowser'.tr(),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: 'adminDesk.browser'.tr(),
      icon: Icon(
        Icons.open_in_new_rounded,
        size: 18,
        color: Theme.of(context).colorScheme.onSurfaceVariant,
      ),
      onPressed: () => open(context, route),
    );
  }
}
