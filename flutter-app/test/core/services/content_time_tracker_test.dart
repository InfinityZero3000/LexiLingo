import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/content_time_ledger.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Reading and watching time, credited in idempotent chunks.
///
/// The two things worth pinning down: an open screen is not reading, and the
/// same chunk must never be paid twice.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => SharedPreferences.setMockInitialValues({}));

  ContentTimeTracker tracker(_RecordingRepository repository) =>
      ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        ledger: repository.ledger,
      );

  group('chunking', () {
    test('awards nothing until a whole chunk is spent', () async {
      final repository = _RecordingRepository();
      tracker(repository).add(const Duration(minutes: 4, seconds: 59));
      await repository.ledger.resume();

      expect(repository.awards, isEmpty);
    });

    test('awards one chunk per completed chunk, in order', () async {
      final repository = _RecordingRepository();
      tracker(repository).add(const Duration(minutes: 11));
      await repository.ledger.resume();

      expect(repository.awards.map((a) => a.sourceId), [
        'read:book-1:0',
        'read:book-1:1',
      ]);
    });

    test('never re-awards a chunk already paid', () async {
      final repository = _RecordingRepository();
      final instance = tracker(repository);

      instance.add(const Duration(minutes: 5));
      instance.add(const Duration(minutes: 1));
      instance.add(const Duration(minutes: 4));
      await repository.ledger.resume();

      expect(repository.awards.map((a) => a.sourceId), [
        'read:book-1:0',
        'read:book-1:1',
      ]);
    });

    test('add() credits nothing while the app is backgrounded', () async {
      final repository = _RecordingRepository();
      final instance = tracker(repository);

      instance.add(const Duration(minutes: 1));
      instance.didChangeAppLifecycleState(AppLifecycleState.paused);
      instance.add(const Duration(minutes: 10));
      instance.didChangeAppLifecycleState(AppLifecycleState.resumed);
      instance.add(const Duration(minutes: 1));
      await repository.ledger.resume();

      expect(instance.elapsed, const Duration(minutes: 2));
      expect(repository.awards, isEmpty);
      instance.stop();
    });

    test('audio keeps counting with the screen off', () async {
      final repository = _RecordingRepository();
      final instance = ContentTimeTracker(
        source: 'podcast',
        sourceIdPrefix: 'ep:abc',
        sourceDetail: 'listening_time',
        countsWhileHidden: true,
        ledger: repository.ledger,
      );

      instance.didChangeAppLifecycleState(AppLifecycleState.paused);
      instance.add(const Duration(minutes: 5));
      await repository.ledger.resume();

      expect(repository.awards.map((a) => a.sourceId), ['ep:abc:0']);
      instance.stop();
    });

    test('ignores a negative or zero delta', () async {
      final repository = _RecordingRepository();
      final instance = tracker(repository);

      instance.add(Duration.zero);
      instance.add(const Duration(minutes: -10));
      await repository.ledger.resume();

      expect(instance.elapsed, Duration.zero);
      expect(repository.awards, isEmpty);
    });

    test('carries the source and detail the quests filter on', () async {
      final repository = _RecordingRepository();
      tracker(repository).add(const Duration(minutes: 5));
      await repository.ledger.resume();

      expect(repository.awards.single.source, 'book');
      expect(repository.awards.single.sourceDetail, 'reading_time');
    });
  });

  group('idle and lifecycle', () {
    test('a tick counts only while something happened recently', () {
      final repository = _RecordingRepository();
      final instance = ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        idleAfter: const Duration(minutes: 2),
        ledger: repository.ledger,
      );

      // No start(): drive the same decision the ticker makes, without waiting
      // real seconds for it.
      instance.markActive();
      expect(instance.shouldCountTick(), isTrue);
    });

    test('stops counting once idle longer than the window', () {
      final repository = _RecordingRepository();
      final instance = ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        idleAfter: const Duration(milliseconds: 1),
        ledger: repository.ledger,
      );

      instance.markActive();
      expect(
        instance.shouldCountTick(
          now: DateTime.now().add(const Duration(minutes: 1)),
        ),
        isFalse,
      );
    });

    test('counts nothing before any activity is reported', () {
      final instance = ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        ledger: _RecordingRepository().ledger,
      );

      expect(instance.shouldCountTick(), isFalse);
    });

    test('a backgrounded app counts nothing', () {
      final instance = ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        ledger: _RecordingRepository().ledger,
      );

      instance.markActive();
      instance.didChangeAppLifecycleState(AppLifecycleState.paused);
      expect(instance.shouldCountTick(), isFalse);
    });

    test('coming back to the foreground counts as activity', () {
      final instance = ContentTimeTracker(
        source: 'book',
        sourceIdPrefix: 'read:book-1',
        sourceDetail: 'reading_time',
        ledger: _RecordingRepository().ledger,
      );

      instance.didChangeAppLifecycleState(AppLifecycleState.paused);
      instance.didChangeAppLifecycleState(AppLifecycleState.resumed);
      expect(instance.shouldCountTick(), isTrue);
    });
  });

  test('a part-finished chunk is dropped, not rounded up', () async {
    final repository = _RecordingRepository();
    final instance = tracker(repository);

    instance.add(const Duration(minutes: 4, seconds: 50));
    instance.stop();
    await repository.ledger.resume();

    expect(repository.awards, isEmpty);
  });
}

class _Award {
  _Award(this.source, this.sourceId, this.sourceDetail);

  final String source;
  final String sourceId;
  final String sourceDetail;
}

class _RecordingRepository {
  final List<_Award> awards = [];

  late final ledger = ContentTimeLedger(
    send: ({required source, required sourceId, required sourceDetail}) async =>
        awards.add(_Award(source, sourceId, sourceDetail)),
  );
}
