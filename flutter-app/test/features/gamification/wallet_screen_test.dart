import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/wallet_history_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/wallet_screen.dart';
import 'package:provider/provider.dart';

class _Ledger extends Fake implements GamificationRepository {
  _Ledger(int count)
    : rows = [
        for (var i = 0; i < count; i++)
          WalletTransactionEntity.fromJson({
            'id': 'tx$i',
            'transaction_type': 'earn',
            'amount': 5,
            'source': 'daily_streak_reward',
            'description': 'Reward $i',
            'created_at': DateTime(2026, 11, 30).toIso8601String(),
          }),
      ];

  final List<WalletTransactionEntity> rows;
  final requests = <(int, int)>[];

  @override
  Future<WalletEntity> getWallet() async => WalletEntity.fromJson({
    'id': 'w',
    'user_id': 'u',
    'gems': 335,
    'total_gems_earned': 335,
    'total_gems_spent': 0,
  });

  @override
  Future<List<WalletTransactionEntity>> getTransactions({
    int limit = 50,
    int offset = 0,
  }) async {
    requests.add((limit, offset));
    return rows.skip(offset).take(limit).toList();
  }
}

Future<_Ledger> _pump(
  WidgetTester tester, {
  int count = 25,
  Size size = const Size(390, 844),
  double textScale = 1,
  Widget home = const WalletScreen(),
  NavigatorObserver? observer,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repo = _Ledger(count);
  final provider = GamificationProvider(
    repository: repo,
    enableStarterReward: false,
  );
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: provider,
      child: MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(
            context,
          ).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!,
        ),
        navigatorObservers: [?observer],
        home: home,
      ),
    ),
  );
  await tester.pumpAndSettle();
  return repo;
}

class _Pushes extends NavigatorObserver {
  int count = 0;
  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) => count++;
}

void main() {
  testWidgets('the wallet asks for ten rows and shows no more', (tester) async {
    final repo = await _pump(tester);
    expect(repo.requests.first, (10, 0));
    await tester.scrollUntilVisible(find.text('Reward 9'), 300);
    expect(find.text('Reward 10'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('See all opens a new page', (tester) async {
    final observer = _Pushes();
    await _pump(tester, observer: observer);
    final before = observer.count;
    await tester.scrollUntilVisible(find.text('common.seeAll'), 300);
    // A tap on a list still flinging only stops the fling.
    await tester.pumpAndSettle();
    await tester.tap(find.text('common.seeAll'));
    await tester.pump();
    expect(observer.count, before + 1);
  });

  testWidgets('the history page pages through every kept row', (tester) async {
    final repo = await _pump(tester, home: const WalletHistoryScreen());
    expect(find.text('gamification.allTransactions'), findsOneWidget);
    await tester.scrollUntilVisible(find.text('Reward 24'), 400);
    expect(repo.requests, containsAll([(20, 0), (20, 20)]));
    expect(find.text('Reward 24'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('the ? opens the guide with where gems are spent', (
    tester,
  ) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('gamification.walletGuide'));
    await tester.pumpAndSettle();
    expect(find.text('gamification.faq.spendQ'), findsOneWidget);
    expect(find.text('gamification.faq.spendA'), findsOneWidget);
    expect(find.text('gamification.openShop'), findsOneWidget);
  });

  testWidgets('no history shows the empty state and no See all', (
    tester,
  ) async {
    await _pump(tester, count: 0);
    await tester.scrollUntilVisible(
      find.text('gamification.noTransactions'),
      300,
    );
    expect(find.text('gamification.noTransactions'), findsOneWidget);
    expect(find.text('common.seeAll'), findsNothing);
  });

  for (final size in const [Size(320, 640), Size(768, 1024)]) {
    for (final scale in const [1.0, 2.0]) {
      testWidgets('fits ${size.width.toInt()}px at ${scale}x text', (
        tester,
      ) async {
        await _pump(tester, size: size, textScale: scale);
        expect(tester.takeException(), isNull);
        await tester.tap(find.byTooltip('gamification.walletGuide'));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
      });
    }
  }

  test('a row takes its icon from the API source field', () {
    final row = WalletTransactionEntity.fromJson({
      'id': 'x',
      'transaction_type': 'earn',
      'amount': 50,
      'source': 'referral_bonus',
      'description': 'Referral',
      'created_at': '2026-11-30T00:00:00Z',
    });
    expect(row.referenceType, 'referral_bonus');
  });
}
