import 'package:web/web.dart' as web;

/// Keep the token in page state only, so refresh/history cannot submit it again.
void clearEmailLinkToken() {
  var url = Uri.parse(web.window.location.href);
  final query = Map<String, String>.from(url.queryParameters)..remove('token');
  final fragment = Uri.tryParse(url.fragment);
  String cleanFragment = url.fragment;
  if (fragment != null && fragment.queryParameters.containsKey('token')) {
    final params = Map<String, String>.from(fragment.queryParameters)
      ..remove('token');
    cleanFragment = Uri(
      path: fragment.path,
      queryParameters: params.isEmpty ? null : params,
      fragment: fragment.hasFragment ? fragment.fragment : null,
    ).toString();
  }
  url = Uri(
    scheme: url.scheme,
    userInfo: url.userInfo,
    host: url.host,
    port: url.hasPort ? url.port : null,
    path: url.path,
    queryParameters: query.isEmpty ? null : query,
    fragment: cleanFragment.isEmpty ? null : cleanFragment,
  );
  // The engine keeps its own bookkeeping in history.state and throws without it.
  web.window.history.replaceState(web.window.history.state, '', url.toString());
}
