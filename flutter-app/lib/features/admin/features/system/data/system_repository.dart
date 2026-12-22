import '../../../core/network/api_client.dart';
import 'system_models.dart';

/// Server snapshots and explicitly scoped super-admin commands.
class SystemRepository {
  SystemRepository({ApiClient? api}) : _api = api ?? ApiClient.instance;

  final ApiClient _api;

  Future<JsonSnapshot> _snapshot(
    String path, {
    Map<String, dynamic>? params,
  }) async => JsonSnapshot.from(await _api.getData(path, params: params));

  Future<JsonSnapshot> ops(String name, {int? days}) => _snapshot(
    '/admin/ops/$name',
    params: days == null ? null : {'days': days},
  );

  Future<JsonSnapshot> monitoring(String name) =>
      _snapshot('/admin/monitoring/$name');

  Future<JsonSnapshot> integrations() => _snapshot('/health/integrations');

  Future<JsonSnapshot> systemInfo() => _snapshot('/admin/system-info');

  Future<JsonSnapshot> aiQuality({int limit = 50}) =>
      _snapshot('/ai-audit/quality-summary', params: {'limit': limit});

  Future<JsonSnapshot> kpis() async {
    final body = await _api.getData('/admin/analytics/dashboard/kpis');
    final map = body is Map ? body : const {};
    return JsonSnapshot.from(map['kpis'] ?? body);
  }

  Future<List<CoursePopularity>> coursePopularity() async {
    final body = await _api.getData(
      '/admin/analytics/dashboard/course-popularity',
    );
    final data = body is Map ? body['data'] : body;
    return [
      for (final r in (data is List ? data : const []))
        if (r is Map) CoursePopularity.fromJson(Map<String, dynamic>.from(r)),
    ];
  }

  Future<JsonSnapshot> completionFunnel() =>
      _snapshot('/admin/analytics/dashboard/completion-funnel');

  Future<List<FunnelStep>> activationFunnel() async => parseFunnelSteps(
    await _api.getData('/admin/analytics/dashboard/activation-funnel'),
  );

  Future<JsonSnapshot> contentPerformance() =>
      _snapshot('/admin/analytics/content-performance');

  Future<JsonSnapshot> vocabularyEffectiveness() =>
      _snapshot('/admin/analytics/vocabulary-effectiveness');

  Future<List<RoleSummary>> roles() async {
    final body = await _api.getData('/admin/rbac/roles');
    return [
      for (final r in extractList(body))
        RoleSummary.fromJson(Map<String, dynamic>.from(r)),
    ];
  }

  Future<RolePermissions> rolePermissions(String slug) async =>
      RolePermissions.fromJson(await _api.getData('/admin/rbac/roles/$slug'));

  static const _roles = '/admin/rbac/roles';
  static const _limits = '/admin/gem-limits';
  static const _reports = '/admin/ops/error-report';

  Future<Set<String>> permissionSlugs([String? role]) async {
    final data = await _api.getData(
      role == null
          ? '/admin/rbac/permissions'
          : '$_roles/${Uri.encodeComponent(role)}',
    );
    final rows = role == null ? data : data['permissions'];
    // The PUT endpoint replaces the entire set. Reject partial payloads.
    if (rows is! List ||
        rows.any(
          (p) => p is! Map || p['slug'] is! String || p['slug'].isEmpty,
        )) {
      throw const FormatException('Invalid permission list');
    }
    return {for (final row in rows) row['slug'] as String};
  }

  Future<void> createRole(Map<String, dynamic> values) =>
      _api.post(_roles, data: values);
  Future<void> deleteRole(String role) =>
      _api.delete('$_roles/${Uri.encodeComponent(role)}');
  Future<void> setPermissions(String role, Set<String> slugs) => _api.put(
    '$_roles/${Uri.encodeComponent(role)}/permissions',
    data: {'permission_slugs': slugs.toList()..sort()},
  );
  Future<Map<String, dynamic>> settings(bool limits) async {
    final data = await _api.getData(limits ? _limits : '$_reports/settings');
    return Map<String, dynamic>.from(limits ? data['config'] : data);
  }

  Future<void> saveSettings(bool limits, Map<String, dynamic> patch) =>
      _api.put(limits ? _limits : '$_reports/settings', data: patch);
  Future<void> testReport() => _api.post('$_reports/test');

  /// Users holding admin (1) and super admin (2) roles, read only.
  Future<List<Map<String, dynamic>>> admins() async {
    final out = <Map<String, dynamic>>[];
    for (final role in const [1, 2]) {
      final body = await _api.getData(
        '/admin/users',
        params: {'page': 1, 'page_size': 100, 'role': role},
      );
      out.addAll(extractList(body).map((e) => Map<String, dynamic>.from(e)));
    }
    return out;
  }
}

/// The maps in a list body, whichever of the usual shapes it came in.
List<Map> extractList(dynamic body) {
  dynamic list = body;
  if (body is Map) {
    for (final k in const ['data', 'items', 'users', 'results']) {
      if (body[k] is List) {
        list = body[k];
        break;
      }
      if (body[k] is Map) return extractList(body[k]);
    }
  }
  return list is List ? list.whereType<Map>().toList() : const [];
}
