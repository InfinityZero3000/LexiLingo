import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/features/admin/features/gem_ledger/data/gem_ledger_repository.dart';
import 'package:lexilingo_app/features/admin/features/users/data/users_repository.dart';

import 'admin_test_api.dart';

void main() {
  test(
    'course gifts include the second page and deduplicate overlapping courses by ID',
    () async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': {
              'total_pages': 2,
              'courses': [
                {'id': 'shared', 'title': 'Grammar'},
                if (q['page'] == 1)
                  {'id': 'beginner', 'title': 'Essentials'}
                else
                  {'id': 'advanced', 'title': 'Exam prep'},
              ],
            },
          },
        ),
      );
      final choices = await UsersRepository(
        api: api.client,
      ).giftChoices('course');
      expect(choices, {
        'shared': 'Grammar',
        'beginner': 'Essentials',
        'advanced': 'Exam prep',
      });
      expect(api.where('GET', '/admin/courses').map((r) => r.query), [
        {'page': 1, 'page_size': 100},
        {'page': 2, 'page_size': 100},
      ]);
    },
  );

  test(
    'a repeated catalog page stops the fetch even with stale page totals',
    () async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': {
              'total_pages': 5,
              'courses': [
                {'id': 'shared', 'title': 'Starter'},
              ],
            },
          },
        ),
      );
      final choices = await UsersRepository(
        api: api.client,
      ).giftChoices('course');
      expect(choices, {'shared': 'Starter'});
      expect(api.sent.map((r) => r.query['page']), [1, 2]);
    },
  );

  test(
    'gift choices map course titles and isolate avatars from other shop items',
    () async {
      final api = FakeAdminApi((m, path, q) async {
        if (path == '/admin/courses') {
          return (
            200,
            {
              'data': {
                'courses': [
                  {'id': 'course1', 'title': 'Grammar'},
                  {'title': 'Missing ID'},
                  {'id': 'no-title'},
                ],
              },
            },
          );
        }
        return (
          200,
          {
            'data': {
              'shop_items': [
                {'id': 'pic', 'name': 'Fire', 'item_type': 'avatar'},
                {'id': 'boost', 'name': 'Booster', 'item_type': 'xp_boost'},
                {'id': '', 'name': 'Invalid', 'item_type': 'avatar'},
              ],
            },
          },
        );
      });
      final repo = UsersRepository(api: api.client);
      expect(await repo.giftChoices('course'), {'course1': 'Grammar'});
      expect(api.where('GET', '/admin/courses').single.query['page_size'], 100);
      expect(await repo.giftChoices('avatar'), {'pic': 'Fire'});
      expect(await repo.giftChoices('shop_item'), {'boost': 'Booster'});
      expect(api.where('GET', '/admin/shop'), hasLength(2));
    },
  );

  test('gift payloads send only fields accepted by their gift type', () async {
    final api = FakeAdminApi((m, p, q) async => (200, {'success': true}));
    final repo = UsersRepository(api: api.client);
    const reason = 'Competition prize';
    await repo.giftItem('u/1', 'course', 'c1', reason);
    await repo.giftItem('u/1', 'avatar', 'a1', reason);
    await repo.giftItem('u/1', 'shop_item', 'i1', reason, quantity: 3);
    expect(api.where('POST', '/admin/users/u%2F1/gift').map((r) => r.body), [
      {'gift_type': 'course', 'course_id': 'c1', 'reason': reason},
      {'gift_type': 'avatar', 'shop_item_id': 'a1', 'reason': reason},
      {
        'gift_type': 'shop_item',
        'shop_item_id': 'i1',
        'amount': 3,
        'reason': reason,
      },
    ]);
  });

  test(
    'invalid gift kind, missing item or invalid quantity never posts',
    () async {
      final api = FakeAdminApi((m, p, q) async => (200, {}));
      final repo = UsersRepository(api: api.client);
      for (final input in const [
        ('gems', 'id', 1),
        ('course', '', null),
        ('shop_item', 's', null),
        ('shop_item', 's', 0),
        ('shop_item', 's', -1),
      ]) {
        await expectLater(
          () => repo.giftItem(
            'u1',
            input.$1,
            input.$2,
            'Contest prize',
            quantity: input.$3,
          ),
          throwsArgumentError,
        );
      }
      expect(api.sent, isEmpty);
    },
  );

  test('listUsers sends page, filters and sort, and reads the page', () async {
    final api = FakeAdminApi(
      (method, path, query) async => (
        200,
        {
          'success': true,
          'data': {
            'users': [
              {'id': '1', 'email': 'a@x.io', 'display_name': 'A'},
              {'id': '2', 'email': 'b@x.io', 'display_name': 'B'},
            ],
            'total': 45,
            'page': 2,
            'page_size': 20,
            'total_pages': 3,
          },
        },
      ),
    );
    final repo = UsersRepository(api: api.client);

    final page = await repo.listUsers(const PageRequest(index: 1, size: 20), {
      'search': ' ada ',
      'role': 1,
      'is_active': false,
      'sort': UserSort.topXp,
    });

    final q = api.sent.single.query;
    expect(api.sent.single.path, '/admin/users');
    expect(q['page'], 2);
    expect(q['page_size'], 20);
    expect(q['search'], 'ada');
    expect(q['role'], 1);
    expect(q['is_active'], false);
    expect(q['sort_by'], 'total_xp');
    expect(q['order'], 'desc');
    expect(page.items.map((u) => u.id), ['1', '2']);
    expect(page.total, 45);
    expect(page.hasMore, isTrue);
  });

  test('listUsers omits empty filters and stops on the last page', () async {
    final api = FakeAdminApi(
      (m, p, q) async => (
        200,
        {
          'data': {'users': [], 'total': 0, 'total_pages': 1},
        },
      ),
    );
    final page = await UsersRepository(
      api: api.client,
    ).listUsers(const PageRequest(index: 0, size: 20), const {});
    final q = api.sent.single.query;
    expect(q.containsKey('search'), isFalse);
    expect(q.containsKey('role'), isFalse);
    expect(q.containsKey('is_active'), isFalse);
    expect(q['sort_by'], 'created_at');
    expect(page.hasMore, isFalse);
  });

  test(
    'detail, activity, wallet, xp, inventory and premium hit their paths',
    () async {
      final api = FakeAdminApi((method, path, query) async {
        if (path.endsWith('/activity')) {
          return (
            200,
            {
              'data': [
                {
                  'activity_date': '2026-11-01',
                  'activity_type': 'lesson_completed',
                  'description': 'Completed lesson',
                  'xp_earned': 15,
                },
              ],
            },
          );
        }
        if (path.endsWith('/wallet')) {
          return (
            200,
            {
              'data': {'balance': 7, 'total': 0, 'transactions': []},
            },
          );
        }
        if (path.endsWith('/xp-transactions')) {
          return (
            200,
            {
              'data': {'total_xp': 9, 'total': 0, 'transactions': []},
            },
          );
        }
        if (path.endsWith('/inventory')) {
          return (
            200,
            {
              'data': {
                'items': [
                  {
                    'id': 'i',
                    'name': 'Hat',
                    'item_type': 'avatar',
                    'quantity': 1,
                  },
                ],
              },
            },
          );
        }
        if (path.endsWith('/entitlements')) {
          return (
            200,
            {
              'data': {'exists': false, 'status': 'none'},
            },
          );
        }
        return (
          200,
          {
            'data': {'id': 'u9', 'email': 'z@x.io', 'username': 'z'},
          },
        );
      });
      final repo = UsersRepository(api: api.client);

      expect((await repo.getUser('u9')).id, 'u9');
      expect((await repo.getActivity('u9')).single.xpEarned, 15);
      expect(
        api.where('GET', '/admin/users/u9/activity').single.query['days'],
        30,
      );

      final wallet = await repo.getWallet(
        'u9',
        const PageRequest(index: 2, size: 20),
      );
      expect(wallet.balance, 7);
      final walletQuery = api
          .where('GET', '/admin/users/u9/wallet')
          .single
          .query;
      expect(walletQuery['limit'], 20);
      expect(walletQuery['offset'], 40);

      expect(
        (await repo.getXp('u9', const PageRequest(index: 0, size: 20))).totalXp,
        9,
      );
      expect((await repo.getInventory('u9')).single.name, 'Hat');
      expect((await repo.getPremium('u9')).exists, isFalse);
    },
  );

  test('setActive PUTs the status and giftGems POSTs a gems gift', () async {
    final api = FakeAdminApi((m, p, q) async => (200, {'success': true}));
    final repo = UsersRepository(api: api.client);

    await repo.setActive('u1', false);
    final put = api.where('PUT', '/admin/users/u1/status').single;
    expect(put.body, {'is_active': false});

    await repo.giftGems('u1', amount: 50, reason: 'contest prize');
    final post = api.where('POST', '/admin/users/u1/gift').single;
    expect(post.body, {
      'gift_type': 'gems',
      'amount': 50,
      'reason': 'contest prize',
    });
  });

  test('gem ledger reads grants with filters and the limits', () async {
    final api = FakeAdminApi((method, path, query) async {
      if (path == '/admin/gem-limits') {
        return (
          200,
          {
            'data': {
              'usage': {
                'role': 'admin',
                'max_per_action': 100,
                'daily_budget': 500,
                'spent_today': 100,
                'remaining_today': 400,
                'item_gift_max_qty': 3,
              },
            },
          },
        );
      }
      return (
        200,
        {
          'data': {
            'total': 31,
            'items': [
              {
                'id': 'g1',
                'kind': 'gift',
                'amount': 10,
                'reason': 'welcome',
                'actor': {'username': 'boss'},
                'user': {'username': 'ada', 'email': 'ada@x.io'},
              },
            ],
          },
        },
      );
    });
    final repo = GemLedgerRepository(api: api.client);

    final page = await repo.listGrants(const PageRequest(index: 1, size: 20), {
      'kind': 'gift',
      'date_from': '2026-11-01',
    });
    final q = api.where('GET', '/admin/gem-grants').single.query;
    expect(q['limit'], 20);
    expect(q['offset'], 20);
    expect(q['kind'], 'gift');
    expect(q['date_from'], '2026-11-01');
    expect(q.containsKey('date_to'), isFalse);
    expect(page.total, 31);
    expect(page.items.single.recipient, 'ada');

    final limits = await repo.getLimits();
    expect(limits.usage.remainingToday, 400);
    expect(limits.config, isNull);
  });

  test(
    'admin writes encode IDs and use distinct paths for role, premium, wallet and deletion',
    () async {
      final api = FakeAdminApi((m, p, q) async => (200, {'success': true}));
      final repo = UsersRepository(api: api.client);
      const id = 'u/1';
      const path = '/admin/users/u%2F1';
      await repo.rename(id, 'Ada');
      await repo.changeRole(id, 'admin');
      await repo.changeRole(id, 'admin', removePassword: true);
      await repo.adjustWallet(id, -12, 'incorrect award');
      await repo.premium(id, 'trial', days: 10);
      await repo.premium(id, 'trial ended');
      await repo.deleteAccount(id);
      expect(api.where('PUT', path).single.body, {'display_name': 'Ada'});
      expect(api.where('PUT', '$path/role').map((r) => r.body), [
        {'slug': 'admin'},
        {'slug': 'admin', 'remove_password': true},
      ]);
      expect(api.where('POST', '$path/wallet/adjust').single.body, {
        'delta': -12,
        'reason': 'incorrect award',
      });
      expect(api.where('POST', '$path/entitlements/grant').single.body, {
        'days': 10,
        'reason': 'trial',
      });
      expect(api.where('POST', '$path/entitlements/revoke').single.body, {
        'reason': 'trial ended',
      });
      expect(api.where('DELETE', '$path/permanent'), hasLength(1));
      expect(api.sent, hasLength(7));
    },
  );

  test(
    'active roles and productive grading parse enveloped responses',
    () async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': p == '/admin/rbac/roles'
                ? [
                    {'slug': 'inactive', 'is_active': false},
                    {'slug': 'student', 'is_active': true},
                    {'slug': null, 'is_active': true},
                  ]
                : {'score': 84},
          },
        ),
      );
      final repo = UsersRepository(api: api.client);
      expect(await repo.activeRoles(), ['student']);
      expect(await repo.grading('u/1'), {'score': 84});
      expect(
        api.where('GET', '/admin/users/u%2F1/productive-grading'),
        hasLength(1),
      );
    },
  );

  test(
    'bulk status validates selection size and uses the updated count from the server',
    () async {
      final api = FakeAdminApi(
        (m, p, q) async => (
          200,
          {
            'data': {'updated_count': 1},
          },
        ),
      );
      final repo = UsersRepository(api: api.client);
      final ids = Set.of(List.generate(101, (i) => 'u$i'));
      await expectLater(repo.bulkStatus({}, true), throwsArgumentError);
      await expectLater(repo.bulkStatus(ids, false), throwsArgumentError);
      expect(api.sent, isEmpty);
      ids.remove('u100');
      expect(await repo.bulkStatus(ids, false), 1);
      expect(api.where('POST', '/admin/users/bulk-action').single.body, {
        'user_ids': ids.toList(),
        'action': 'deactivate',
      });
      expect(await repo.bulkStatus({'u1'}, true), 1);
      expect(api.sent.last.body, {
        'user_ids': ['u1'],
        'action': 'activate',
      });
    },
  );
}
