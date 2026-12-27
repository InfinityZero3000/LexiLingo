import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/core/permissions/admin_permissions.dart';
import 'package:lexilingo_app/features/admin/features/content_qa/data/content_qa_repository.dart';
import 'package:lexilingo_app/features/admin/features/content_qa/presentation/content_qa_screen.dart';
import 'package:provider/provider.dart';

class _Repo extends ContentQaRepository {
  _Repo({this.queue, this.error});
  final ContentQaQueue? queue;
  final Object? error;

  @override
  Future<ContentQaQueue> getQueue() async {
    if (error != null) throw error!;
    return queue!;
  }
}

class _FailedPreviewRepo extends _Repo {
  _FailedPreviewRepo({super.queue});

  @override
  Future<ContentQaJob> getJob(String id) async => ContentQaJob.fromJson({
    'id': id,
    'status': 'failed',
    'error_message': 'No words matched the level',
  });

  @override
  Future<ContentQaPreview> getPreview(String id) async => throw DioException(
    requestOptions: RequestOptions(path: '/x'),
    response: Response(
      requestOptions: RequestOptions(path: '/x'),
      statusCode: 409,
      data: {'detail': 'Preview is not ready'},
    ),
    type: DioExceptionType.badResponse,
  );
}

ContentQaJob _job(String id, String status) => ContentQaJob.fromJson({
  'id': id,
  'status': status,
  'config': {'title_focus': 'Job $id'},
});

Future<void> _pump(
  WidgetTester tester,
  ContentQaRepository repo, {
  List<String> slugs = const ['content_agent:read'],
}) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = const Size(390, 844);
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final p = AdminPermissions()..apply({'all': false, 'permissions': slugs});
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: p,
      child: MaterialApp(home: ContentQaScreen(repository: repo)),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(seconds: 2));
}

void main() {
  testWidgets('shows the needs-approval bucket first and switches buckets', (
    tester,
  ) async {
    await _pump(
      tester,
      _Repo(
        queue: ContentQaQueue(
          reviewable: [_job('a', 'preview_ready')],
          failed: [_job('b', 'failed')],
          applied: const [],
          total: 2,
        ),
      ),
    );
    expect(find.text('Job a'), findsOneWidget);
    expect(find.text('Job b'), findsNothing);
    final repair = find.textContaining('adminGrowth.qa.tabRepair');
    await tester.ensureVisible(repair);
    await tester.pump();
    await tester.tap(repair);
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('Job b'), findsOneWidget);
  });

  testWidgets(
    'a failed job says why it stopped, not that a preview is missing',
    (tester) async {
      await _pump(
        tester,
        _FailedPreviewRepo(
          queue: ContentQaQueue(
            reviewable: const [],
            failed: [_job('b', 'failed')],
            applied: const [],
            total: 1,
          ),
        ),
        slugs: ['content_agent:read', 'content_agent:create'],
      );
      final repair = find.textContaining('adminGrowth.qa.tabRepair');
      await tester.ensureVisible(repair);
      await tester.pump();
      await tester.tap(repair);
      await tester.pump(const Duration(seconds: 2));
      await tester.tap(find.text('Job b'));
      await tester.pumpAndSettle();
      expect(find.text('adminGrowth.qa.previewFailed'), findsOneWidget);
      expect(find.text('No words matched the level'), findsOneWidget);
      expect(find.text('Preview is not ready'), findsNothing);
      expect(find.text('adminGrowth.jobs.retry'), findsOneWidget);
    },
  );

  testWidgets('empty bucket', (tester) async {
    await _pump(
      tester,
      _Repo(
        queue: const ContentQaQueue(
          reviewable: [],
          failed: [],
          applied: [],
          total: 0,
        ),
      ),
    );
    expect(find.text('adminGrowth.qa.emptyBucket'), findsOneWidget);
  });

  testWidgets('503 (agent switched off) is a normal state', (tester) async {
    final err = DioException(
      requestOptions: RequestOptions(path: '/x'),
      response: Response(
        requestOptions: RequestOptions(path: '/x'),
        statusCode: 503,
      ),
      type: DioExceptionType.badResponse,
    );
    await _pump(tester, _Repo(error: err));
    expect(find.text('admin.access.featureOffTitle'), findsOneWidget);
  });
}
