import '../../gamification/data/gamification_repository.dart';
import '../../gem_ledger/data/gem_ledger_repository.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_client.dart';
import 'user_models.dart';

export 'user_models.dart';

/// How `GET /admin/users` may be ordered.
enum UserSort {
  newest('created_at', 'desc'),
  recentLogin('last_login', 'desc'),
  topXp('total_xp', 'desc'),
  email('email', 'asc');

  const UserSort(this.field, this.order);
  final String field;
  final String order;
}

Map<String, dynamic> _asMap(dynamic body) =>
    body is Map ? Map<String, dynamic>.from(body) : const {};

List<T> _list<T>(dynamic body, T Function(Map<String, dynamic>) parse) =>
    body is List
    ? body
          .whereType<Map>()
          .map((e) => parse(Map<String, dynamic>.from(e)))
          .toList()
    : <T>[];

/// Learner support operations. API access is also enforced by the backend.
class UsersRepository {
  UsersRepository({ApiClient? api}) : _api = api ?? ApiClient.instance;

  final ApiClient _api;

  /// One page of learners. [filters] may hold `search`, `role` (0-2),
  /// `is_active` (bool) and `sort` ([UserSort]).
  Future<PageResult<AdminUserItem>> listUsers(
    PageRequest request,
    Map<String, Object?> filters,
  ) async {
    final search = (filters['search'] as String?)?.trim();
    final sort = filters['sort'] as UserSort? ?? UserSort.newest;
    final data = _asMap(
      await _api.getData(
        ApiEndpoints.adminUsers,
        params: {
          'page': request.page,
          'page_size': request.size,
          if (search != null && search.isNotEmpty) 'search': search,
          if (filters['role'] != null) 'role': filters['role'],
          if (filters['is_active'] != null) 'is_active': filters['is_active'],
          'sort_by': sort.field,
          'order': sort.order,
        },
      ),
    );
    final total = data['total'];
    final pages = data['total_pages'];
    return PageResult(
      items: _list(data['users'], AdminUserItem.fromJson),
      total: total is num ? total.toInt() : null,
      hasMore: pages is num ? request.page < pages.toInt() : null,
    );
  }

  Future<AdminUserDetail> getUser(String id) async => AdminUserDetail.fromJson(
    _asMap(await _api.getData('${ApiEndpoints.adminUsers}/$id')),
  );

  Future<List<UserActivityEntry>> getActivity(
    String id, {
    int days = 30,
  }) async => _list(
    await _api.getData(
      '${ApiEndpoints.adminUsers}/$id/activity',
      params: {'days': days},
    ),
    UserActivityEntry.fromJson,
  );

  Future<WalletPage> getWallet(String id, PageRequest request) async =>
      WalletPage.fromJson(
        _asMap(
          await _api.getData(
            '${ApiEndpoints.adminUsers}/$id/wallet',
            params: {'limit': request.limit, 'offset': request.offset},
          ),
        ),
      );

  Future<XpPage> getXp(String id, PageRequest request) async => XpPage.fromJson(
    _asMap(
      await _api.getData(
        '${ApiEndpoints.adminUsers}/$id/xp-transactions',
        params: {'limit': request.limit, 'offset': request.offset},
      ),
    ),
  );

  Future<List<InventoryEntry>> getInventory(String id) async => _list(
    _asMap(
      await _api.getData('${ApiEndpoints.adminUsers}/$id/inventory'),
    )['items'],
    InventoryEntry.fromJson,
  );

  Future<PremiumStatus> getPremium(String id) async => PremiumStatus.fromJson(
    _asMap(await _api.getData('${ApiEndpoints.adminUsers}/$id/entitlements')),
  );

  Future<void> setActive(String id, bool isActive) => _api.put(
    '${ApiEndpoints.adminUsers}/$id/status',
    data: {'is_active': isActive},
  );

  /// The backend checks the per-action cap and today's budget.
  Future<void> giftGems(
    String id, {
    required int amount,
    required String reason,
  }) => _api.post(
    '${ApiEndpoints.adminUsers}/$id/gift',
    data: {'gift_type': 'gems', 'amount': amount, 'reason': reason},
  );

  Future<Map<String, String>> giftChoices(String kind) async {
    if (kind == 'course') {
      final choices = <String, String>{};
      var pages = 1;
      for (var page = 1; page <= pages; page++) {
        final response = await _api.getData(
          ApiEndpoints.adminCourses,
          params: {'page_size': 100, 'page': page},
        );
        final courses = _list(
          response is Map ? response['courses'] : response,
          (row) => row,
        );
        if (response is Map && page == 1) {
          pages = (response['total_pages'] as int?) ?? 1;
        }
        final count = choices.length;
        for (final course in courses) {
          if (course['id'] is String && course['title'] is String) {
            choices[course['id']] = course['title'];
          }
        }
        if (choices.length == count) break;
      }
      return choices;
    }
    final items = await GamificationRepository(api: _api).listShop();
    return {
      for (final item in items)
        if (item.id.isNotEmpty &&
            (item.itemType == 'avatar') == (kind == 'avatar'))
          item.id: item.name,
    };
  }

  Future<int> itemGiftLimit() async =>
      (await GemLedgerRepository(api: _api).getLimits()).usage.itemGiftMaxQty;

  Future<void> giftItem(
    String userId,
    String kind,
    String itemId,
    String reason, {
    int? quantity,
  }) {
    if (!const {'course', 'avatar', 'shop_item'}.contains(kind) ||
        itemId.isEmpty ||
        (kind == 'shop_item' && (quantity == null || quantity < 1))) {
      throw ArgumentError('Invalid gift');
    }
    return _api.post(
      '${_path(userId)}/gift',
      data: {
        'gift_type': kind,
        'reason': reason,
        if (kind == 'course') 'course_id': itemId else 'shop_item_id': itemId,
        if (kind == 'shop_item') 'amount': quantity,
      },
    );
  }

  String _path(String id) =>
      '${ApiEndpoints.adminUsers}/${Uri.encodeComponent(id)}';

  Future<void> rename(String id, String displayName) =>
      _api.put(_path(id), data: {'display_name': displayName});
  Future<void> changeRole(
    String id,
    String slug, {
    bool removePassword = false,
  }) => _api.put(
    '${_path(id)}/role',
    data: {'slug': slug, if (removePassword) 'remove_password': true},
  );
  Future<void> deleteAccount(String id) =>
      _api.delete('${_path(id)}/permanent');
  Future<void> adjustWallet(String id, int delta, String reason) => _api.post(
    '${_path(id)}/wallet/adjust',
    data: {'delta': delta, 'reason': reason},
  );
  Future<void> premium(String id, String reason, {int? days}) => _api.post(
    "${_path(id)}/entitlements/${days == null ? 'revoke' : 'grant'}",
    data: {if (days != null) 'days': days, 'reason': reason},
  );
  Future<Map<String, dynamic>> grading(String id) async =>
      _asMap(await _api.getData('${_path(id)}/productive-grading'));
  Future<List<String>> activeRoles() async =>
      _list(await _api.getData('/admin/rbac/roles'), (r) => r)
          .where((e) => e['is_active'] == true)
          .map((e) => e['slug'])
          .whereType<String>()
          .toList();

  Future<int> bulkStatus(Set<String> ids, bool activate) async {
    if (ids.isEmpty || ids.length > 100) {
      throw ArgumentError('Select 1–100 accounts');
    }
    final response = await _api.post(
      '${ApiEndpoints.adminUsers}/bulk-action',
      data: {
        'user_ids': ids.toList(),
        'action': activate ? 'activate' : 'deactivate',
      },
    );
    return (response['data'] ?? response)['updated_count'] as int;
  }
}
