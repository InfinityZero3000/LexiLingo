import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/features/mistakes/presentation/pages/mistake_notebook_page.dart';

class _FakeRepository extends MistakeNotebookRepository {
  _FakeRepository();

  bool failLoad = false;
  bool failMutation = false;
  int loads = 0;
  int marks = 0;
  Completer<void>? pending;
  final List<MistakeNotebookEntry> entries = [_entry];

  @override
  Future<List<MistakeNotebookEntry>> getEntries() async {
    loads++;
    if (failLoad) throw StateError('storage unavailable');
    return sortMistakes(List.of(entries));
  }

  @override
  Future<void> markReviewed(String id) async {
    marks++;
    await pending?.future;
    if (failMutation) throw StateError('write failed');
    final index = entries.indexWhere((entry) => entry.id == id);
    entries[index] = entries[index].copyWith(
      reviewedAt: DateTime(2026),
      reviewCount: 1,
    );
  }

  @override
  Future<void> delete(String id) async {
    entries.removeWhere((entry) => entry.id == id);
  }

  @override
  Future<void> reopen(String id) async {
    final index = entries.indexWhere((entry) => entry.id == id);
    entries[index] = entries[index].copyWith(clearReviewedAt: true);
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
    expect(find.byType(CircularProgressIndicator), findsNothing);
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
