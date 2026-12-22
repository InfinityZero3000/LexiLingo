import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart';

class _FakeRepository extends MistakeNotebookRepository {
  _FakeRepository();

  bool failLoad = false;
  bool failMutation = false;
  int loads = 0;
  int localLoads = 0;
  int marks = 0;
  Completer<void>? pending;
  final List<MistakeNotebookEntry> entries = [_entry];

  @override
  Future<List<MistakeNotebookEntry>> getEntries({
    bool localOnly = false,
  }) async {
    if (localOnly) {
      localLoads++;
    } else {
      loads++;
    }
    if (failLoad) throw StateError('storage unavailable');
    return sortMistakes(List.of(entries));
  }

  @override
  Future<List<MistakeNotebookEntry>> markReviewed(String id) async {
    marks++;
    await pending?.future;
    if (failMutation) throw StateError('write failed');
    final index = entries.indexWhere((entry) => entry.id == id);
    entries[index] = entries[index].copyWith(
      reviewedAt: DateTime(2026),
      reviewCount: 1,
    );
    return sortMistakes(entries);
  }

  @override
  Future<List<MistakeNotebookEntry>> delete(String id) async {
    entries.removeWhere((entry) => entry.id == id);
    return sortMistakes(entries);
  }

  @override
  Future<List<MistakeNotebookEntry>> reopen(String id) async {
    final index = entries.indexWhere((entry) => entry.id == id);
    entries[index] = entries[index].copyWith(clearReviewedAt: true);
    return sortMistakes(entries);
  }
}

final _entry = MistakeNotebookEntry(
  id: 'm1',
  sourceType: 'book_quiz',
  sourceId: 'b1',
  sourceTitle: 'Book',
  question: 'Pick one',
  selectedAnswer: 'a',
  correctAnswer: 'b',
  explanation: '',
  skill: 'reading',
  createdAt: DateTime(2026),
);

Widget _host(_FakeRepository repository) =>
    MaterialApp(home: MistakeNotebookPage(repository: repository));

void main() {
  testWidgets(
    'desktop filters keep their counts and selection after a phone review',
    (tester) async {
      tester.view.physicalSize = const Size(1366, 850);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final repo = _FakeRepository();
      repo.entries.add(
        _entry.copyWith(
          id: 'm2',
          question: 'Already reviewed',
          reviewedAt: DateTime(2026),
        ),
      );
      await tester.pumpWidget(_host(repo));
      await tester.pumpAndSettle();

      final pending = find.widgetWithText(
        ListTile,
        'mistakeNotebook.filterToReview',
      );
      final reviewed = find.widgetWithText(
        ListTile,
        'mistakeNotebook.filterReviewed',
      );
      final question = find.text('Pick one');
      expect(
        tester.getTopRight(pending).dx,
        lessThan(tester.getTopLeft(question).dx),
      );
      expect(
        find.descendant(of: reviewed, matching: find.text('1')),
        findsOneWidget,
      );
      await tester.tap(pending);
      await tester.pumpAndSettle();
      expect(tester.widget<ListTile>(pending).selected, isTrue);
      expect(find.text('Already reviewed'), findsNothing);
      expect(
        tester.getTopLeft(find.text('b')).dx,
        greaterThan(tester.getTopRight(find.text('a')).dx),
      );

      tester.view.physicalSize = const Size(390, 844);
      await tester.pumpAndSettle();
      expect(pending, findsNothing);
      expect(find.text('Already reviewed'), findsNothing);
      expect(
        tester.getTopLeft(find.text('b')).dy,
        greaterThan(tester.getBottomLeft(find.text('a')).dy),
      );
      final mark = find.text('mistakeNotebook.markReviewed');
      await tester.ensureVisible(mark);
      await tester.pumpAndSettle();
      await tester.tap(mark);
      await tester.pumpAndSettle();
      expect(repo.marks, 1);
      expect(question, findsNothing);
      tester.view.physicalSize = const Size(1366, 850);
      await tester.pumpAndSettle();
      expect(tester.widget<ListTile>(pending).selected, isTrue);
      expect(
        find.descendant(of: pending, matching: find.text('0')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: reviewed, matching: find.text('2')),
        findsOneWidget,
      );
      expect(repo.loads, 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('an unrelated parent rebuild retains the notebook and filter', (
    tester,
  ) async {
    final repo = _FakeRepository();
    late StateSetter rebuild;
    await tester.pumpWidget(
      MaterialApp(
        home: StatefulBuilder(
          builder: (_, update) {
            rebuild = update;
            return MistakeNotebookPage(repository: repo);
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('mistakeNotebook.filterReviewed'));
    await tester.pumpAndSettle();
    final host = find.byType(MistakeNotebookPage);
    final scaffold = find.byType(Scaffold);
    final before = tester.widget(host);
    final element = tester.element(scaffold);
    final widget = tester.widget(scaffold);

    rebuild(() {});
    await tester.pump();
    expect(tester.widget(host), isNot(same(before)));
    expect(tester.element(scaffold), same(element));
    expect(tester.widget(scaffold), same(widget));
    expect(find.text('mistakeNotebook.emptyFilterTitle'), findsOneWidget);
    expect(find.text('Pick one'), findsNothing);
    expect(repo.loads, 1);
  });

  testWidgets('a replacement repository loads a fresh unfiltered notebook', (
    tester,
  ) async {
    final first = _FakeRepository();
    final second = _FakeRepository();
    second.entries[0] = _entry.copyWith(question: 'Replacement question');
    await tester.pumpWidget(_host(first));
    await tester.pumpAndSettle();
    await tester.tap(find.text('mistakeNotebook.filterReviewed'));
    await tester.pumpAndSettle();
    expect(find.text('mistakeNotebook.emptyFilterTitle'), findsOneWidget);

    await tester.pumpWidget(_host(second));
    await tester.pumpAndSettle();
    expect(first.loads, 1);
    expect(second.loads, 1);
    expect(find.text('Replacement question'), findsOneWidget);
    expect(find.text('Pick one'), findsNothing);
    expect(find.text('mistakeNotebook.emptyFilterTitle'), findsNothing);
  });

  testWidgets('theme and text scale still reach the retained notebook', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final repo = _FakeRepository();
    final dark = ThemeData.dark();
    var changed = false;
    late StateSetter rebuild;
    await tester.pumpWidget(
      MaterialApp(
        home: StatefulBuilder(
          builder: (context, update) {
            rebuild = update;
            return Theme(
              data: changed ? dark : ThemeData.light(),
              child: MediaQuery(
                data: MediaQuery.of(
                  context,
                ).copyWith(textScaler: TextScaler.linear(changed ? 2 : 1)),
                child: MistakeNotebookPage(repository: repo),
              ),
            );
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    final question = find.text('Pick one');
    final height = tester.getSize(question).height;
    final scaffold = find.byType(Scaffold);
    final element = tester.element(scaffold);
    rebuild(() => changed = true);
    await tester.pumpAndSettle();
    expect(tester.element(scaffold), same(element));
    expect(
      tester.widget<Scaffold>(scaffold).backgroundColor,
      dark.scaffoldBackgroundColor,
    );
    expect(tester.getSize(question).height, greaterThan(height));
    expect(repo.loads, 1);
  });

  testWidgets(
    'rapid reviews publish committed rows without reading the list again',
    (tester) async {
      tester.view.physicalSize = const Size(800, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final repo = _FakeRepository()..pending = Completer<void>();
      repo.entries.add(
        _entry.copyWith(
          id: 'm2',
          question: 'Pick two',
          createdAt: DateTime(2025),
        ),
      );
      await tester.pumpWidget(_host(repo));
      await tester.pumpAndSettle();
      final actions = find.text('mistakeNotebook.markReviewed');
      await tester.tap(actions.first);
      await tester.tap(actions.last);
      await tester.pump();
      expect(repo.marks, 1);
      expect(repo.localLoads, 0);
      expect(actions, findsNWidgets(2));

      repo.pending!.complete();
      await tester.pumpAndSettle();
      expect(repo.marks, 2);
      expect(repo.entries.map((entry) => entry.reviewCount), [1, 1]);
      expect(find.text('mistakeNotebook.reopen'), findsNWidgets(2));
      expect(repo.localLoads, 0);
      expect(repo.loads, 1);

      await tester.tap(find.byTooltip('common.refresh'));
      await tester.pumpAndSettle();
      expect(repo.loads, 2);
      expect(repo.localLoads, 0);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    },
  );

  testWidgets('back keeps accepted reviews for two different rows', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final repo = _FakeRepository()..pending = Completer<void>();
    repo.entries.add(
      _entry.copyWith(
        id: 'm2',
        question: 'Pick two',
        createdAt: DateTime(2025),
      ),
    );
    final navigator = GlobalKey<NavigatorState>();
    await tester.pumpWidget(
      MaterialApp(navigatorKey: navigator, home: const SizedBox()),
    );
    navigator.currentState!.push<void>(
      MaterialPageRoute(builder: (_) => MistakeNotebookPage(repository: repo)),
    );
    await tester.pumpAndSettle();
    final actions = find.text('mistakeNotebook.markReviewed');
    await tester.tap(actions.first);
    await tester.tap(actions.last);
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byType(MistakeNotebookPage), findsNothing);
    expect(repo.marks, 1);

    repo.pending!.complete();
    await tester.pumpAndSettle();
    expect(repo.marks, 2);
    expect(repo.entries.map((entry) => entry.reviewCount), [1, 1]);
    expect(repo.localLoads, 0);
    expect(repo.loads, 1);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.takeException(), isNull);
  });

  testWidgets('all entries use a lazy delegate with stable row positions', (
    tester,
  ) async {
    final repo = _FakeRepository();
    for (var i = 2; i <= 500; i++) {
      repo.entries.add(
        _entry.copyWith(
          id: 'm$i',
          question: 'Question $i',
          createdAt: _entry.createdAt.subtract(Duration(minutes: i)),
        ),
      );
    }
    await tester.pumpWidget(_host(repo));
    await tester.pumpAndSettle();

    SliverChildDelegate delegate() =>
        tester.widget<SliverList>(find.byType(SliverList)).delegate;
    expect(delegate(), isA<SliverChildBuilderDelegate>());
    expect(delegate().estimatedChildCount, 500);
    expect(delegate().findIndexByKey(const ValueKey('m1')), 0);
    expect(find.text('Question 500'), findsNothing);
    final mark = find.text('mistakeNotebook.markReviewed').first;
    await tester.ensureVisible(mark);
    await tester.pumpAndSettle();
    await tester.tap(mark);
    await tester.pumpAndSettle();
    expect(delegate().findIndexByKey(const ValueKey('m1')), 499);
    expect(delegate().findIndexByKey(const ValueKey('m2')), 0);
    expect(tester.takeException(), isNull);
  });

  testWidgets('deleting the last pending entry does not celebrate a review', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final repository = _FakeRepository();
    repository.entries.add(
      _entry.copyWith(id: 'm2', reviewedAt: DateTime(2026)),
    );
    await tester.pumpWidget(_host(repository));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.delete_outline_rounded).first);
    await tester.pumpAndSettle();
    await tester.tap(find.text('mistakeNotebook.delete'));
    await tester.pumpAndSettle();
    expect(repository.entries.length, 1);
    expect(tester.widget<FxBurst>(find.byType(FxBurst)).eventId, isNull);
  });

  testWidgets(
    'a failed first load shows an error with retry, not an empty book',
    (tester) async {
      final repository = _FakeRepository()..failLoad = true;

      await tester.pumpWidget(_host(repository));
      await tester.pumpAndSettle();

      expect(find.text('mistakeNotebook.emptyTitle'), findsNothing);
      expect(find.text('common.retry'), findsOneWidget);

      repository.failLoad = false;
      await tester.tap(find.text('common.retry'));
      await tester.pumpAndSettle();

      expect(find.text('Pick one'), findsOneWidget);
    },
  );

  testWidgets('a failed refresh keeps the entries already on screen', (
    tester,
  ) async {
    final repository = _FakeRepository();
    await tester.pumpWidget(_host(repository));
    await tester.pumpAndSettle();

    repository.failLoad = true;
    await tester.tap(find.byTooltip('common.refresh'));
    await tester.pumpAndSettle();

    expect(find.text('Pick one'), findsOneWidget);
  });

  testWidgets('marking reviewed reloads in place and survives a failed write', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(800, 1600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final repository = _FakeRepository();
    await tester.pumpWidget(_host(repository));
    await tester.pumpAndSettle();

    repository.failMutation = true;
    await tester.tap(find.text('mistakeNotebook.markReviewed'));
    await tester.pump();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('mistakeNotebook.markReviewed'), findsOneWidget);

    await tester.pump(const Duration(seconds: 6));
    await tester.pumpAndSettle();
    repository.failMutation = false;
    await tester.tap(find.text('mistakeNotebook.markReviewed'));
    await tester.pump();
    expect(find.byType(SkeletonRowList), findsNothing);
    expect(find.text('Pick one'), findsOneWidget);
    expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));
    await tester.pumpAndSettle();
    expect(find.text('mistakeNotebook.reopen'), findsOneWidget);
  });

  testWidgets(
    'only confirmed reviews leave the pending filter and the last row clears once',
    (tester) async {
      tester.view.physicalSize = const Size(800, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final repository = _FakeRepository()..pending = Completer<void>();
      repository.entries.add(
        _entry.copyWith(
          id: 'm2',
          question: 'Pick two',
          createdAt: DateTime(2025),
        ),
      );
      await tester.pumpWidget(_host(repository));
      await tester.pumpAndSettle();
      await tester.tap(find.text('mistakeNotebook.filterToReview'));
      await tester.pumpAndSettle();

      final review = find.text('mistakeNotebook.markReviewed').first;
      await tester.tap(review);
      await tester.tap(review);
      await tester.pump();
      expect(repository.marks, 1);
      expect(find.text('Pick one'), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);

      repository.pending!.complete();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 80));
      expect(find.text('Pick one'), findsOneWidget);
      final second = find.text('Pick two');
      final initialY = tester.getTopLeft(second).dy;
      await tester.pump(const Duration(milliseconds: 200));
      expect(tester.getTopLeft(second).dy, lessThan(initialY));
      await tester.pumpAndSettle();
      expect(find.text('Pick one'), findsNothing);
      expect(second, findsOneWidget);
      expect(find.text('1'), findsNWidgets(2));

      await tester.tap(review);
      await tester.pumpAndSettle();
      expect(second, findsNothing);
      expect(find.text('2'), findsNWidgets(2));
      expect(find.text('mistakeNotebook.emptyFilterTitle'), findsOneWidget);
      expect(find.byIcon(Icons.task_alt_rounded), findsOneWidget);
      await tester.tap(find.byTooltip('common.refresh'));
      await tester.pump();
      expect(FxFrameMonitor.instance.activeEffects, 0);

      await tester.tap(find.text('mistakeNotebook.filterAll'));
      await tester.pumpAndSettle();
      expect(find.text('mistakeNotebook.reopen'), findsNWidgets(2));
      await tester.tap(find.text('mistakeNotebook.reopen').first);
      await tester.pumpAndSettle();
      expect(find.text('mistakeNotebook.markReviewed'), findsOneWidget);
      expect(find.byIcon(Icons.task_alt_rounded), findsNothing);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    },
  );

  testWidgets(
    'reduced motion clears the row immediately in a narrow dark view at 2x',
    (tester) async {
      tester.view.physicalSize = const Size(320, 568);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final repository = _FakeRepository();
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData.dark(),
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(320, 568),
              disableAnimations: true,
              textScaler: TextScaler.linear(2),
            ),
            child: MistakeNotebookPage(repository: repository),
          ),
        ),
      );
      await tester.pumpAndSettle();
      Future<void> tap(String key) async {
        final target = find.text('mistakeNotebook.$key');
        await tester.scrollUntilVisible(target, 150);
        await tester.pumpAndSettle();
        await tester.tap(target);
        await tester.pump();
      }

      await tap('filterToReview');
      await tap('markReviewed');
      expect(find.text('Pick one'), findsNothing);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await tester.pumpAndSettle();
      expect(find.text('mistakeNotebook.emptyFilterTitle'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'changing filter during collapse and leaving clears outstanding effects',
    (tester) async {
      tester.view.physicalSize = const Size(800, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final repository = _FakeRepository();
      await tester.pumpWidget(_host(repository));
      await tester.pumpAndSettle();
      await tester.tap(find.text('mistakeNotebook.filterToReview'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('mistakeNotebook.markReviewed'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));
      await tester.tap(find.text('mistakeNotebook.filterAll'));
      await tester.pump();
      expect(find.text('mistakeNotebook.reopen'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpAndSettle();
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.takeException(), isNull);
    },
  );
}
