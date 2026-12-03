import 'package:flutter/material.dart';

/// Resolves a route name that carries a query, like `/verify-email?token=…`, against the
/// app's own routes table, passing the query parameters as the route arguments.
///
/// Deep links open routes with `pushNamed('/reset-password?token=…')`. A routes table only
/// matches the exact name, so without this the push failed with "could not find a generator
/// for route" and the mailed link never reached its page.
Route<dynamic>? queryRoute(
  RouteSettings settings,
  Map<String, WidgetBuilder> routes,
) {
  final uri = Uri.tryParse(settings.name ?? '');
  if (uri == null || !uri.hasQuery) return null;
  final builder = routes[uri.path];
  if (builder == null) return null;
  return MaterialPageRoute<void>(
    settings: RouteSettings(
      name: uri.path,
      arguments: Map<String, dynamic>.from(uri.queryParameters),
    ),
    builder: builder,
  );
}

const _emailLinkPaths = {'/verify-email', '/reset-password'};

/// The route a mailed link means when it was opened as a path
/// (`/verify-email?token=…`) instead of a hash route (`/#/verify-email?token=…`).
///
/// Flutter web reads only the hash, so a path link lands on `/` and the learner sees the
/// login page with the token ignored. Mails sent before the hash base was configured, and
/// environments still overriding it, keep producing path links.
String? emailLinkInitialRoute(Uri pageUrl) {
  if (!_emailLinkPaths.contains(pageUrl.path)) return null;
  if (pageUrl.fragment.isNotEmpty && pageUrl.fragment != '/') return null;
  final token = pageUrl.queryParameters['token'];
  if (token == null || token.isEmpty) return null;
  return Uri(path: pageUrl.path, queryParameters: {'token': token}).toString();
}
