import 'dart:async';
import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/repositories/course_repository.dart';
import 'package:lexilingo_app/features/course/domain/usecases/enroll_in_course_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_categories_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_course_detail_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_by_category_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_enrolled_courses_usecase.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';

typedef _CourseResult = Either<Failure, (List<CourseEntity>, int)>;

class _Repo implements CourseRepository {
  final pending = <Completer<_CourseResult>>[];
  @override
  Future<_CourseResult> getCourses({
    int page = 1,
    int pageSize = 20,
    String? language,
    String? level,
  }) {
    final request = Completer<_CourseResult>();
    pending.add(request);
    return request.future;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

CourseProvider _provider(_Repo repo) => CourseProvider(
  getCoursesUseCase: GetCoursesUseCase(repo),
  getCourseDetailUseCase: GetCourseDetailUseCase(repo),
  enrollInCourseUseCase: EnrollInCourseUseCase(repo),
  getCategoriesUseCase: GetCategoriesUseCase(repo),
  getCoursesByCategoryUseCase: GetCoursesByCategoryUseCase(repo),
  getEnrolledCoursesUseCase: GetEnrolledCoursesUseCase(repo),
);
CourseEntity _course(String id) => CourseEntity(
  id: id,
  title: id,
  language: 'English',
  level: 'A2',
  tags: const [],
  totalXp: 0,
  estimatedDuration: 0,
  totalLessons: 0,
  isPublished: true,
  createdAt: DateTime(2026),
  updatedAt: DateTime(2026),
);
void main() {
  test(
    'a cached read does not swallow a simultaneous explicit refresh',
    () async {
      final repo = _Repo();
      final provider = _provider(repo);
      final first = provider.loadCourses();
      repo.pending.single.complete(Right(([_course('cached')], 1)));
      await first;
      final cachedRead = provider.loadCourses();
      final refresh = provider.refreshCourses();
      expect(repo.pending.length, 2);
      repo.pending.last.complete(Right(([_course('refreshed')], 1)));
      await Future.wait([cachedRead, refresh]);
      expect(provider.courses.single.id, 'refreshed');
      provider.dispose();
    },
  );

  test('overlapping discovery and refresh await one list request', () async {
    final repo = _Repo();
    final provider = _provider(repo);
    final first = provider.loadCourses();
    var refreshCompleted = false;
    final refresh = provider.refreshCourses().then(
      (_) => refreshCompleted = true,
    );
    expect(repo.pending.length, 1);
    expect(refreshCompleted, false);
    repo.pending.single.complete(Right(([_course('a')], 2)));
    await Future.wait([first, refresh]);
    expect(provider.courses.single.id, 'a');
    expect(provider.isLoadingCourses, false);
    provider.dispose();
  });
  test(
    'failed shared request is released so manual retry can succeed',
    () async {
      final repo = _Repo();
      final provider = _provider(repo);
      final first = provider.loadCourses();
      final duplicate = provider.loadCourses();
      repo.pending.single.complete(const Left(RateLimitFailure('limited')));
      await Future.wait([first, duplicate]);
      expect(provider.coursesError, 'limited');
      final retry = provider.loadCourses();
      expect(repo.pending.length, 2);
      repo.pending.last.complete(Right(([_course('retry')], 1)));
      await retry;
      expect(provider.coursesError, isNull);
      expect(provider.courses.single.id, 'retry');
      provider.dispose();
    },
  );
  test(
    'a distinct filter supersedes the old request and reset discards late reads',
    () async {
      final repo = _Repo();
      final provider = _provider(repo);
      final old = provider.loadCourses(level: 'A1');
      final latest = provider.loadCourses(level: 'A2');
      expect(repo.pending.length, 2);
      repo.pending.last.complete(Right(([_course('latest')], 1)));
      await latest;
      repo.pending.first.complete(Right(([_course('old')], 1)));
      await old;
      expect(provider.courses.single.id, 'latest');
      final resetPending = provider.refreshCourses();
      provider.reset();
      final newSession = provider.loadCourses();
      expect(repo.pending.length, 4);
      repo.pending[2].complete(Right(([_course('previous user')], 1)));
      await resetPending;
      expect(provider.courses, isEmpty);
      repo.pending[3].complete(Right(([_course('new user')], 1)));
      await newSession;
      expect(provider.courses.single.id, 'new user');
      provider.dispose();
    },
  );
  test(
    'a fresh first page does not suppress a request for another page',
    () async {
      final repo = _Repo();
      final provider = _provider(repo);
      final first = provider.loadCourses();
      repo.pending.single.complete(Right(([_course('page1')], 2)));
      await first;
      final second = provider.loadCourses(page: 2);
      expect(repo.pending.length, 2);
      repo.pending.last.complete(Right(([_course('page2')], 2)));
      await second;
      expect(provider.currentPage, 2);
      expect(provider.courses.single.id, 'page2');
      provider.dispose();
    },
  );
}
