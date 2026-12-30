import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_remote_datasource.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  group('MistakeNotebookRepository', () {
    setUp(() {
      SharedPreferences.setMockInitialValues({});
    });

    test('saves entries sorted by review state and recency', () async {
      final repository = MistakeNotebookRepository();
      final older = _entry(id: 'older', createdAt: DateTime(2026));
      final newer = _entry(id: 'newer', createdAt: DateTime(2026, 1, 2));

      await repository.saveMistake(older);
      await repository.saveMistake(newer);

      final entries = await repository.getEntries();

      expect(entries.map((entry) => entry.id), ['newer', 'older']);
    });

    test(
      'review, reopen and delete return the exact persisted order',
      () async {
        const repository = MistakeNotebookRepository(syncEnabled: false);
        await repository.saveMistake(
          _entry(id: 'older', createdAt: DateTime(2026)),
        );
        await repository.saveMistake(
          _entry(id: 'newer', createdAt: DateTime(2026, 1, 2)),
        );
        Future<void> verify(
          List<MistakeNotebookEntry> updated,
          List<String> ids,
        ) async {
          final stored = await repository.getEntries(localOnly: true);
          expect(updated.map((e) => e.id), ids);
          expect(updated.map((e) => e.toJson()), stored.map((e) => e.toJson()));
        }

        final reviewed = await repository.markReviewed('newer');
        await verify(reviewed, ['older', 'newer']);
        expect(reviewed.last.reviewCount, 1);
        await verify(await repository.reopen('newer'), ['newer', 'older']);
        await verify(await repository.delete('newer'), ['older']);
        await verify(await repository.markReviewed('missing'), ['older']);
      },
    );

    test(
      'a new mistake saved during review prevents a stale all-clear',
      () async {
        final remote = _FakeMistakeRemoteDataSource();
        final repo = MistakeNotebookRepository(remoteDataSource: remote);
        await repo.saveMistake(_entry(id: 'first'));
        remote.onReview = () => const MistakeNotebookRepository(
          syncEnabled: false,
        ).saveMistake(_entry(id: 'new'));
        final result = await repo.markReviewed('first');
        expect(result.map((e) => e.id), ['new', 'first']);
        expect(result.first.isReviewed, isFalse);
        expect(result.last.reviewCount, 1);
      },
    );

    test('upserts repeated mistake and makes it unreviewed again', () async {
      final repository = MistakeNotebookRepository();
      final mistake = _entry(id: 'repeat', createdAt: DateTime(2026));

      await repository.saveMistake(mistake);
      await repository.markReviewed('repeat');
      await repository.saveMistake(
        mistake.copyWith(selectedAnswer: 'C', createdAt: DateTime(2026, 1, 3)),
      );

      final entries = await repository.getEntries();

      expect(entries, hasLength(1));
      expect(entries.single.selectedAnswer, 'C');
      expect(entries.single.isReviewed, isFalse);
      expect(entries.single.reviewCount, 1);
    });

    test('marks entries reviewed and clears reviewed items', () async {
      final repository = MistakeNotebookRepository();

      await repository.saveMistake(_entry(id: 'a'));
      await repository.saveMistake(_entry(id: 'b'));
      await repository.markReviewed('a');

      var entries = await repository.getEntries();
      expect(entries.first.id, 'b');
      expect(entries.last.id, 'a');
      expect(entries.last.reviewCount, 1);

      await repository.clearReviewed();
      entries = await repository.getEntries();

      expect(entries.map((entry) => entry.id), ['b']);
    });

    test(
      'reopening a reviewed entry puts it back in the to-review list',
      () async {
        final repository = MistakeNotebookRepository();
        await repository.saveMistake(_entry(id: 'r'));
        await repository.markReviewed('r');

        await repository.reopen('r');

        final entry = (await repository.getEntries()).single;
        expect(entry.isReviewed, isFalse);
        expect(entry.reviewCount, 1);
      },
    );

    test('buildId is stable for identical quiz context', () {
      final first = MistakeNotebookEntry.buildId(
        sourceType: 'book_quiz',
        sourceId: 'book-1',
        questionId: 'q1',
      );
      final second = MistakeNotebookEntry.buildId(
        sourceType: 'book_quiz',
        sourceId: 'book-1',
        questionId: 'q1',
      );

      expect(first, second);
    });

    test('syncs saved mistakes to remote datasource when available', () async {
      final remote = _FakeMistakeRemoteDataSource();
      final repository = MistakeNotebookRepository(remoteDataSource: remote);
      final mistake = _entry(id: 'remote-save');

      await repository.saveMistake(mistake);

      expect(remote.saved.map((entry) => entry.id), ['remote-save']);
      final entries = await repository.getEntries();
      expect(entries.map((entry) => entry.id), ['remote-save']);
    });

    test('queues failed remote saves and retries on next load', () async {
      final remote = _FakeMistakeRemoteDataSource(shouldFail: true);
      final repository = MistakeNotebookRepository(remoteDataSource: remote);
      final mistake = _entry(id: 'queued');

      await repository.saveMistake(mistake);

      expect(remote.saved, isEmpty);
      remote.shouldFail = false;

      final entries = await repository.getEntries();

      expect(entries.map((entry) => entry.id), ['queued']);
      expect(remote.saved.map((entry) => entry.id), ['queued']);
      expect(remote.saveCalls, 2);
    });

    test(
      'does not flush queued user A operations while user B is active',
      () async {
        final remote = _FakeMistakeRemoteDataSource(shouldFail: true);
        final repository = MistakeNotebookRepository(remoteDataSource: remote);

        await UserScopeService.setActiveUserId('user-a');
        await repository.saveMistake(_entry(id: 'queued-user-a'));
        expect(remote.saveCalls, 1);

        remote.shouldFail = false;
        await UserScopeService.setActiveUserId('user-b');
        await repository.getEntries();
        expect(remote.saveCalls, 1);
        expect(remote.saved, isEmpty);

        await UserScopeService.setActiveUserId('user-a');
        await repository.getEntries();
        expect(remote.saveCalls, 2);
        expect(remote.saved.map((entry) => entry.id), ['queued-user-a']);
      },
    );

    test('an operation queued while the queue is being sent is kept', () async {
      final remote = _FakeMistakeRemoteDataSource(shouldFail: true);
      final repository = MistakeNotebookRepository(remoteDataSource: remote);
      await repository.saveMistake(_entry(id: 'first'));

      remote.shouldFail = false;
      final prefs = await SharedPreferences.getInstance();
      const key = 'mistake_notebook_pending_ops_v1';
      remote.onSave = () async {
        remote.onSave = null;
        final ops = jsonDecode(prefs.getString(key)!) as List<dynamic>;
        // What another tab, or a tap during the request, would append.
        await prefs.setString(
          key,
          jsonEncode([
            ...ops,
            {'type': 'delete', 'id': 'second'},
          ]),
        );
      };

      await repository.getEntries();

      expect(remote.saved.map((entry) => entry.id), ['first']);
      expect(remote.deletedIds, ['second']);
      expect(jsonDecode(prefs.getString(key)!), isEmpty);
    });

    test('suppresses remote entries while delete is still pending', () async {
      final remote = _FakeMistakeRemoteDataSource();
      remote.saved.add(_entry(id: 'delete-pending'));
      final repository = MistakeNotebookRepository(remoteDataSource: remote);

      await repository.getEntries();
      remote.failDeletes = true;
      await repository.delete('delete-pending');

      final entries = await repository.getEntries();

      expect(entries, isEmpty);
      expect(remote.saved.map((entry) => entry.id), ['delete-pending']);
    });

    test('syncs a reopen to the remote datasource', () async {
      final remote = _FakeMistakeRemoteDataSource();
      final repository = MistakeNotebookRepository(remoteDataSource: remote);

      await repository.saveMistake(_entry(id: 'reopen-me'));
      await repository.markReviewed('reopen-me');
      await repository.reopen('reopen-me');

      expect(remote.reopenedIds, ['reopen-me']);
    });

    test('syncs review and delete operations to remote datasource', () async {
      final remote = _FakeMistakeRemoteDataSource();
      final repository = MistakeNotebookRepository(remoteDataSource: remote);

      await repository.saveMistake(_entry(id: 'review-delete'));
      await repository.markReviewed('review-delete');
      await repository.delete('review-delete');

      expect(remote.reviewedIds, ['review-delete']);
      expect(remote.deletedIds, ['review-delete']);
    });

    test('a mistake deleted elsewhere does not hold back the queue', () async {
      final remote = _FakeMistakeRemoteDataSource();
      final repository = MistakeNotebookRepository(remoteDataSource: remote);
      await repository.saveMistake(_entry(id: 'gone'));
      await repository.saveMistake(_entry(id: 'kept'));

      remote.shouldFail = true;
      await repository.markReviewed('gone');
      await repository.markReviewed('kept');
      remote
        ..shouldFail = false
        ..missingIds.add('gone');
      await repository.getEntries();

      expect(remote.reviewedIds, ['kept']);
      final prefs = await SharedPreferences.getInstance();
      const key = 'mistake_notebook_pending_ops_v1';
      expect(jsonDecode(prefs.getString(key)!), isEmpty);

      await repository.reopen('gone');
      expect(jsonDecode(prefs.getString(key)!), isEmpty);
    });

    test('scopes local entries by active user', () async {
      final repository = MistakeNotebookRepository();

      await UserScopeService.setActiveUserId('user-a');
      await repository.saveMistake(_entry(id: 'user-a-entry'));

      await UserScopeService.setActiveUserId('user-b');
      expect(await repository.getEntries(), isEmpty);

      await repository.saveMistake(_entry(id: 'user-b-entry'));
      expect((await repository.getEntries()).map((entry) => entry.id), [
        'user-b-entry',
      ]);

      await UserScopeService.setActiveUserId('user-a');
      expect((await repository.getEntries()).map((entry) => entry.id), [
        'user-a-entry',
      ]);
    });
  });
}

MistakeNotebookEntry _entry({required String id, DateTime? createdAt}) {
  return MistakeNotebookEntry(
    id: id,
    sourceType: 'book_quiz',
    sourceId: 'book-1',
    sourceTitle: 'Demo book',
    question: 'What happened?',
    selectedAnswer: 'A',
    correctAnswer: 'B',
    explanation: 'Because the text says so.',
    skill: 'reading',
    createdAt: createdAt ?? DateTime(2026),
  );
}

class _FakeMistakeRemoteDataSource implements MistakeNotebookRemoteDataSource {
  final saved = <MistakeNotebookEntry>[];
  final reviewedIds = <String>[];
  final reopenedIds = <String>[];
  final deletedIds = <String>[];
  final missingIds = <String>{};
  bool shouldFail;
  bool failDeletes = false;
  int saveCalls = 0;
  Future<void> Function()? onSave;
  Future<void> Function()? onReview;

  _FakeMistakeRemoteDataSource({this.shouldFail = false});

  @override
  Future<List<MistakeNotebookEntry>> getEntries({String status = 'all'}) async {
    if (shouldFail) throw Exception('offline');
    return saved;
  }

  @override
  Future<MistakeNotebookEntry> saveMistake(MistakeNotebookEntry entry) async {
    saveCalls++;
    if (shouldFail) throw Exception('offline');
    await onSave?.call();
    saved.removeWhere((item) => item.id == entry.id);
    saved.add(entry);
    return entry;
  }

  void _requireStored(String id) {
    if (!missingIds.contains(id)) return;
    throw ApiErrorException(
      ErrorResponseEnvelope.fromJson({
        'error': {'code': 'NOT_FOUND', 'message': 'Mistake not found'},
        'meta': {'request_id': 'request', 'timestamp': '2026-01-01T00:00:00Z'},
      }),
    );
  }

  @override
  Future<MistakeNotebookEntry> markReviewed(String id) async {
    if (shouldFail) throw Exception('offline');
    await onReview?.call();
    _requireStored(id);
    reviewedIds.add(id);
    return saved.firstWhere((entry) => entry.id == id);
  }

  @override
  Future<MistakeNotebookEntry> reopen(String id) async {
    if (shouldFail) throw Exception('offline');
    _requireStored(id);
    reopenedIds.add(id);
    return saved.firstWhere((entry) => entry.id == id);
  }

  @override
  Future<void> delete(String id) async {
    if (shouldFail || failDeletes) throw Exception('offline');
    deletedIds.add(id);
    saved.removeWhere((entry) => entry.id == id);
  }
}
