import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_detail_entity.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_category_entity.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_course_detail_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/enroll_in_course_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_categories_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_by_category_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_enrolled_courses_usecase.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// Course Provider
/// Manages course state and business logic for UI
/// Discovery shelves group what is loaded, so a small page leaves a shelf
/// showing a fraction of its category (Grammar showed 1 of 4 at 20).
const int discoveryPageSize = 100;

class CourseProvider with ChangeNotifier, ResetEpoch {
  final GetCoursesUseCase getCoursesUseCase;
  final GetCourseDetailUseCase getCourseDetailUseCase;
  final EnrollInCourseUseCase enrollInCourseUseCase;
  final GetCategoriesUseCase getCategoriesUseCase;
  final GetCoursesByCategoryUseCase getCoursesByCategoryUseCase;
  final GetEnrolledCoursesUseCase getEnrolledCoursesUseCase;

  CourseProvider({
    required this.getCoursesUseCase,
    required this.getCourseDetailUseCase,
    required this.enrollInCourseUseCase,
    required this.getCategoriesUseCase,
    required this.getCoursesByCategoryUseCase,
    required this.getEnrolledCoursesUseCase,
  });

  // State: Course List
  List<CourseEntity> _courses = [];
  bool _isLoadingCourses = false;
  String? _coursesError;
  int _currentPage = 1;
  int _totalPages = 1;
  String? _selectedLanguage;
  String? _selectedLevel;

  // Category screen has its own list so it never replaces the discovery list.
  List<CourseEntity> _categoryCourses = [];
  bool _isLoadingCategoryCourses = false;
  String? _categoryCoursesError;
  int _categoryPage = 1;
  String? _activeCategoryId;
  Future<void>? _categoryLoad;
  int _categoryTotalPages = 1;

  // Fresh-enough first page is reused instead of refetched on every visit.
  static const Duration _listFreshFor = Duration(seconds: 60);
  DateTime? _coursesLoadedAt;
  int _coursesRequestId = 0;
  Future<void>? _coursesLoad;
  (int, String?, String?, bool)? _coursesLoadQuery;

  // Memoised derived data; rebuilt only when inputs change.
  int _dataVersion = 0;
  int _filteredVersion = -1;
  List<CourseEntity> _filteredCache = const [];

  // Client-side filters (applied on top of server-fetched courses)
  String? _selectedCategorySlug;
  bool _showEnrolledOnly = false;
  String _sortOrder = 'default';
  // "Recommended" is the default view whenever the recommender returned
  // courses that are in the list; without any it falls back to everything.
  bool _recommendedOnly = true;
  List<String> _recommendedIds = const [];

  // State: Course Detail
  CourseDetailEntity? _courseDetail;
  bool _isLoadingDetail = false;
  String? _refreshingDetailId;
  // The course the screen asked for last; a slower response for another
  // course must not take its place.
  String? _wantedDetailId;
  String? _detailError;
  final Map<String, CourseDetailEntity> _detailCache = {};

  // State: Enrollment
  bool _isEnrolling = false;
  String? _enrollmentError;
  String? _enrollmentSuccess;

  // State: Categories
  List<CourseCategoryEntity> _categories = [];
  bool _isLoadingCategories = false;
  String? _categoriesError;

  // State: Enrolled Courses
  List<CourseEntity> _enrolledCourses = [];
  bool _isLoadingEnrolled = false;
  Future<void>? _enrolledLoad;
  final Map<String, Future<void>> _detailLoads = {};
  String? _enrolledError;

  // Getters
  List<CourseEntity> get courses => _courses;
  bool get isLoadingCourses => _isLoadingCourses;
  String? get coursesError => _coursesError;
  int get currentPage => _currentPage;
  int get totalPages => _totalPages;
  bool get hasMorePages => _currentPage < _totalPages;
  String? get selectedLanguage => _selectedLanguage;
  String? get selectedLevel => _selectedLevel;
  String? get selectedCategorySlug => _selectedCategorySlug;
  bool get showEnrolledOnly => _showEnrolledOnly;
  String get sortOrder => _sortOrder;

  bool get hasActiveFilters =>
      _selectedLanguage != null ||
      _selectedLevel != null ||
      _selectedCategorySlug != null ||
      _showEnrolledOnly ||
      _sortOrder != 'default';

  bool get hasRecommendations {
    if (_recommendedIds.isEmpty) return false;
    final ids = _recommendedIds.toSet();
    return _courses.any((c) => ids.contains(c.id));
  }

  bool get showRecommendedOnly => _recommendedOnly && hasRecommendations;

  /// Recommender order for the course surface; ids not in the list are ignored.
  void setRecommendedCourseIds(List<String> ids) {
    if (listEquals(ids, _recommendedIds)) return;
    _recommendedIds = List.unmodifiable(ids);
    _dataVersion++;
    notifyListeners();
  }

  void setRecommendedOnly(bool value) {
    if (_recommendedOnly == value) return;
    _recommendedOnly = value;
    _dataVersion++;
    notifyListeners();
  }

  /// Courses after applying client-side category/enrolled/sort filters
  List<CourseEntity> get filteredCourses {
    if (_filteredVersion == _dataVersion) return _filteredCache;
    final recommendedRank = showRecommendedOnly
        ? {for (final (i, id) in _recommendedIds.indexed) id: i}
        : null;
    final slug = _selectedCategorySlug?.toLowerCase();
    CourseCategoryEntity? selectedCategory;
    if (slug != null) {
      for (final cat in _categories) {
        if (cat.slug.toLowerCase() == slug) {
          selectedCategory = cat;
          break;
        }
      }
    }
    var result = _courses.where((c) {
      if (recommendedRank != null && !recommendedRank.containsKey(c.id)) {
        return false;
      }
      if (slug != null) {
        final matchesId =
            selectedCategory != null && c.categoryId == selectedCategory.id;
        final matchesTag = c.tags.any((t) => t.toLowerCase() == slug);
        if (!matchesId && !matchesTag) return false;
      }
      if (_showEnrolledOnly && c.isEnrolled != true) return false;
      return true;
    }).toList();

    switch (_sortOrder) {
      case 'default' when recommendedRank != null:
        result.sort(
          (a, b) => recommendedRank[a.id]!.compareTo(recommendedRank[b.id]!),
        );
      case 'lessons':
        result.sort((a, b) => b.totalLessons.compareTo(a.totalLessons));
      case 'xp':
        result.sort((a, b) => b.totalXp.compareTo(a.totalXp));
      case 'az':
        result.sort((a, b) => a.title.compareTo(b.title));
    }
    _filteredVersion = _dataVersion;
    return _filteredCache = result;
  }

  List<CourseEntity> get categoryCourses => _categoryCourses;
  bool get isLoadingCategoryCourses => _isLoadingCategoryCourses;
  String? get categoryCoursesError => _categoryCoursesError;
  int get categoryPage => _categoryPage;
  bool get hasMoreCategoryPages => _categoryPage < _categoryTotalPages;

  CourseDetailEntity? get courseDetail => _courseDetail;
  bool get isLoadingDetail => _isLoadingDetail;
  String? get detailError => _detailError;

  bool get isEnrolling => _isEnrolling;
  String? get enrollmentError => _enrollmentError;
  String? get enrollmentSuccess => _enrollmentSuccess;

  List<CourseCategoryEntity> get categories => _categories;
  bool get isLoadingCategories => _isLoadingCategories;
  String? get categoriesError => _categoriesError;

  List<CourseEntity> get enrolledCourses => _enrolledCourses;
  bool get isLoadingEnrolled => _isLoadingEnrolled;
  String? get enrolledError => _enrolledError;

  /// Load courses with pagination and filters.
  ///
  /// Stale-while-revalidate: a refresh keeps the current list on screen and
  /// swaps it when the response lands; a fresh first page is not refetched
  /// unless [force]. A newer request supersedes an older one in flight.
  Future<void> loadCourses({
    int page = 1,
    String? language,
    String? level,
    bool append = false,
    bool force = false,
  }) {
    final query = (page, language, level, append);
    // Home refresh and discovery can request the same list in one frame.
    // Share the pending read, including explicit refreshes, instead of spending
    // another request from the user's rate-limit budget.
    if (_coursesLoad != null && _coursesLoadQuery == query) {
      return _coursesLoad!;
    }
    if (append && _isLoadingCourses) return Future.value();
    final sameQuery = language == _selectedLanguage && level == _selectedLevel;
    final loadedAt = _coursesLoadedAt;
    if (!append &&
        page == 1 &&
        _currentPage == 1 &&
        !force &&
        sameQuery &&
        _courses.isNotEmpty &&
        loadedAt != null &&
        DateTime.now().difference(loadedAt) < _listFreshFor) {
      return Future.value();
    }

    final run = _loadCourses(
      page: page,
      language: language,
      level: level,
      append: append,
    );
    _coursesLoad = run;
    _coursesLoadQuery = query;
    return run.whenComplete(() {
      if (identical(_coursesLoad, run)) {
        _coursesLoad = null;
        _coursesLoadQuery = null;
      }
    });
  }

  Future<void> _loadCourses({
    required int page,
    String? language,
    String? level,
    required bool append,
  }) async {
    final sameQuery = language == _selectedLanguage && level == _selectedLevel;
    final requestId = ++_coursesRequestId;
    _isLoadingCourses = true;
    _coursesError = null;
    if (!append) {
      _selectedLanguage = language;
      _selectedLevel = level;
      if (!sameQuery) {
        _courses = [];
        _dataVersion++;
      }
    }
    notifyListeners();

    final result = await getCoursesUseCase(
      GetCoursesParams(
        page: page,
        pageSize: discoveryPageSize,
        language: language,
        level: level,
      ),
    );
    if (requestId != _coursesRequestId) return;

    result.fold(
      (failure) {
        _coursesError = _getErrorMessage(failure);
      },
      (data) {
        final (coursesList, totalPages) = data;
        if (append) {
          final known = _courses.map((c) => c.id).toSet();
          _courses = [
            ..._courses,
            ...coursesList.where((c) => !known.contains(c.id)),
          ];
        } else {
          _courses = coursesList;
          _coursesLoadedAt = DateTime.now();
        }
        _currentPage = page;
        _totalPages = totalPages;
        _dataVersion++;
      },
    );
    _isLoadingCourses = false;
    notifyListeners();
  }

  /// Load more courses (pagination)
  Future<void> loadMoreCourses() async {
    if (!hasMorePages || _isLoadingCourses) return;
    await loadCourses(
      page: _currentPage + 1,
      language: _selectedLanguage,
      level: _selectedLevel,
      append: true,
    );
  }

  /// Refresh courses (pull to refresh)
  Future<void> refreshCourses() async {
    await loadCourses(
      page: 1,
      language: _selectedLanguage,
      level: _selectedLevel,
      force: true,
    );
  }

  /// Shows the progress a lesson completion just reported without waiting for
  /// the full progress pass, which can lag behind or be deferred by its budget.
  void applyCourseProgress(String courseId, double percent) {
    List<CourseEntity> patch(List<CourseEntity> list) => [
      for (final c in list)
        c.id == courseId
            ? c.copyWith(isEnrolled: true, userProgress: percent)
            : c,
    ];
    _courses = patch(_courses);
    _enrolledCourses = patch(_enrolledCourses);
    _categoryCourses = patch(_categoryCourses);
    _dataVersion++;
    notifyListeners();
  }

  /// Refresh retained user progress without losing filters or the visible detail.
  Future<void> refreshProgress() async {
    final epoch = resetEpoch;
    await Future.wait([
      if (_enrolledLoad != null) _enrolledLoad!,
      if (_categoryLoad != null) _categoryLoad!,
      ..._detailLoads.values,
    ]);
    if (isStale(epoch)) return;
    await Future.wait([
      refreshCourses(),
      loadEnrolledCourses(),
      if (_activeCategoryId != null) _refreshCategoryProgress(),
      if (_wantedDetailId != null) loadCourseDetail(_wantedDetailId!),
    ]);
  }

  Future<void> _refreshCategoryProgress() async {
    final categoryId = _activeCategoryId;
    if (categoryId == null || _isLoadingCategoryCourses) return;
    final epoch = resetEpoch;
    _categoryCoursesError = null;
    final results = await Future.wait([
      for (var page = 1; page <= _categoryPage; page++)
        getCoursesByCategoryUseCase(
          categoryId: categoryId,
          page: page,
          pageSize: 20,
        ),
    ]);
    if (isStale(epoch) || _activeCategoryId != categoryId) return;
    final refreshed = <CourseEntity>[];
    for (final result in results) {
      result.fold(
        (failure) => _categoryCoursesError = _getErrorMessage(failure),
        (data) {
          refreshed.addAll(data.$1);
          _categoryTotalPages = data.$2;
        },
      );
    }
    if (_categoryCoursesError == null) _categoryCourses = refreshed;
    notifyListeners();
  }

  /// Filter courses by language
  Future<void> filterByLanguage(String? language) async {
    await loadCourses(
      page: 1,
      language: language,
      level: _selectedLevel,
      force: true,
    );
  }

  /// Filter courses by level
  Future<void> filterByLevel(String? level) async {
    await loadCourses(
      page: 1,
      language: _selectedLanguage,
      level: level,
      force: true,
    );
  }

  /// Apply client-side filters (category, enrolled, sort)
  void setClientFilters({
    String? categorySlug,
    bool clearCategory = false,
    bool? enrolledOnly,
    String? sortOrder,
  }) {
    _dataVersion++;
    if (clearCategory) {
      _selectedCategorySlug = null;
    } else if (categorySlug != null) {
      _selectedCategorySlug = _selectedCategorySlug == categorySlug
          ? null
          : categorySlug;
    }
    if (enrolledOnly != null) _showEnrolledOnly = enrolledOnly;
    if (sortOrder != null) _sortOrder = sortOrder;
    notifyListeners();
  }

  /// Clear all filters (server + client)
  Future<void> clearFilters() async {
    _selectedCategorySlug = null;
    _showEnrolledOnly = false;
    _recommendedOnly = false;
    _sortOrder = 'default';
    _dataVersion++;
    await loadCourses(page: 1, force: true);
  }

  /// Group courses by category (level)
  /// Returns a map with category names as keys and list of courses as values
  Map<String, List<CourseEntity>> get coursesByCategory {
    final Map<String, List<CourseEntity>> grouped = {};

    // Define category order
    const categoryOrder = ['Beginner', 'Intermediate', 'Advanced'];

    // Initialize categories
    for (final category in categoryOrder) {
      grouped[category] = [];
    }

    // Group courses by level
    for (final course in _courses) {
      final category = course.level;
      if (grouped.containsKey(category)) {
        grouped[category]!.add(course);
      } else {
        // For any other levels, add to a separate category
        grouped[category] = [course];
      }
    }

    // Remove empty categories
    grouped.removeWhere((key, value) => value.isEmpty);

    return grouped;
  }

  /// Group courses by language
  Map<String, List<CourseEntity>> get coursesByLanguage {
    final Map<String, List<CourseEntity>> grouped = {};

    for (final course in _courses) {
      final language = course.language;
      if (grouped.containsKey(language)) {
        grouped[language]!.add(course);
      } else {
        grouped[language] = [course];
      }
    }

    return grouped;
  }

  /// Group courses by first tag (if available)
  Map<String, List<CourseEntity>> get coursesByTopic {
    final Map<String, List<CourseEntity>> grouped = {};

    for (final course in _courses) {
      // Use first tag as topic, or "General" if no tags
      final topic = course.tags.isNotEmpty ? course.tags.first : 'General';
      if (grouped.containsKey(topic)) {
        grouped[topic]!.add(course);
      } else {
        grouped[topic] = [course];
      }
    }

    return grouped;
  }

  /// Get all unique categories/levels from courses
  List<String> get availableCategories {
    return _courses.map((c) => c.level).toSet().toList();
  }

  /// Get all unique languages from courses
  List<String> get availableLanguages {
    return _courses.map((c) => c.language).toSet().toList();
  }

  /// Get all unique topics (tags) from courses
  List<String> get availableTopics {
    final topics = <String>{};
    for (final course in _courses) {
      topics.addAll(course.tags);
    }
    return topics.toList();
  }

  /// Load course detail with roadmap
  Future<void> loadCourseDetail(String courseId) {
    _wantedDetailId = courseId;
    final pending = _detailLoads[courseId];
    if (pending != null) return pending;
    final run = _loadCourseDetail(courseId);
    _detailLoads[courseId] = run;
    return run.whenComplete(() {
      if (identical(_detailLoads[courseId], run)) _detailLoads.remove(courseId);
    });
  }

  Future<void> _loadCourseDetail(String courseId) async {
    // Progress and lesson ticks change whenever the learner studies, so the
    // cache only paints the screen instantly; the fetch below always runs.
    final epoch = resetEpoch;
    final cached = _detailCache[courseId];
    _wantedDetailId = courseId;
    if (cached != null) {
      _isLoadingDetail = false;
      _refreshingDetailId = courseId;
      _courseDetail = cached;
      _detailError = null;
    } else {
      _refreshingDetailId = null;
      _isLoadingDetail = true;
      _detailError = null;
      if (_courseDetail?.id != courseId) {
        _courseDetail = null;
      }
    }
    notifyListeners();

    try {
      final result = await getCourseDetailUseCase(courseId);
      if (isStale(epoch)) return;

      result.fold(
        (failure) {
          if (_wantedDetailId == courseId) {
            _detailError = _getErrorMessage(failure);
          }
        },
        (detail) {
          _detailCache[courseId] = detail;
          if (_wantedDetailId == courseId) {
            _courseDetail = detail;
            _detailError = null;
          }
        },
      );
    } catch (e) {
      if (!isStale(epoch) && _wantedDetailId == courseId) {
        _detailError = userErrorText(e);
      }
    } finally {
      // A background refresh never set the flag, so it must not clear the
      // flag of the course the learner opened meanwhile. After a reset the
      // flags already belong to whoever loads next.
      if (!isStale(epoch)) {
        if (cached == null && _wantedDetailId == courseId) {
          _isLoadingDetail = false;
        }
        if (_refreshingDetailId == courseId) _refreshingDetailId = null;
        notifyListeners();
      }
    }
  }

  /// Enroll in a course
  Future<bool> enrollInCourse(String courseId) async {
    final epoch = resetEpoch;
    _isEnrolling = true;
    _enrollmentError = null;
    _enrollmentSuccess = null;
    notifyListeners();

    final result = await enrollInCourseUseCase(courseId);
    if (isStale(epoch)) return false;

    return result.fold(
      (failure) {
        _enrollmentError = _getErrorMessage(failure);
        _isEnrolling = false;
        notifyListeners();
        return false;
      },
      (message) {
        _enrollmentSuccess = message;
        _isEnrolling = false;

        // Update course detail enrollment status
        if (_courseDetail != null && _courseDetail!.id == courseId) {
          _courseDetail = CourseDetailEntity(
            id: _courseDetail!.id,
            title: _courseDetail!.title,
            description: _courseDetail!.description,
            language: _courseDetail!.language,
            level: _courseDetail!.level,
            tags: _courseDetail!.tags,
            thumbnailUrl: _courseDetail!.thumbnailUrl,
            totalXp: _courseDetail!.totalXp,
            estimatedDuration: _courseDetail!.estimatedDuration,
            totalLessons: _courseDetail!.totalLessons,
            isPublished: _courseDetail!.isPublished,
            createdAt: _courseDetail!.createdAt,
            updatedAt: _courseDetail!.updatedAt,
            isEnrolled: true,
            userProgress: _courseDetail!.userProgress ?? 0.0,
            units: _courseDetail!.units,
          );
          _detailCache[courseId] = _courseDetail!;
        }

        // Update course in list
        final index = _courses.indexWhere((c) => c.id == courseId);
        if (index != -1) {
          _courses[index] = _courses[index].copyWith(isEnrolled: true);
          _dataVersion++;
        }

        notifyListeners();
        return true;
      },
    );
  }

  /// Clear enrollment messages
  void clearEnrollmentMessages() {
    _enrollmentError = null;
    _enrollmentSuccess = null;
    notifyListeners();
  }

  /// Load all categories
  final Freshness _categoriesFreshness = Freshness();

  /// Categories change when an admin edits them, so passive callers may reuse a recent read.
  Future<void> loadCategories({
    bool activeOnly = true,
    Duration? maxAge,
  }) async {
    if (_isLoadingCategories) return;
    if (_categories.isNotEmpty && _categoriesFreshness.isFresh(maxAge)) return;

    _isLoadingCategories = true;
    _categoriesError = null;
    notifyListeners();

    final epoch = resetEpoch;
    final result = await getCategoriesUseCase(activeOnly: activeOnly);
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        _categoriesError = _getErrorMessage(failure);
        _isLoadingCategories = false;
        notifyListeners();
      },
      (categories) {
        _categories = categories;
        _categoriesFreshness.mark();
        _categoriesError = null;
        _isLoadingCategories = false;
        notifyListeners();
      },
    );
  }

  /// Load courses by specific category (kept apart from the discovery list)
  Future<void> loadCoursesByCategory(
    String categoryId, {
    int page = 1,
    bool append = false,
  }) async {
    final epoch = resetEpoch;
    final pending = _categoryLoad;
    if (pending != null) {
      await pending;
      if (isStale(epoch) || _activeCategoryId == categoryId) return;
    }
    final run = _loadCoursesByCategory(categoryId, page: page, append: append);
    _categoryLoad = run;
    try {
      await run;
    } finally {
      if (identical(_categoryLoad, run)) _categoryLoad = null;
    }
  }

  Future<void> _loadCoursesByCategory(
    String categoryId, {
    required int page,
    required bool append,
  }) async {
    _activeCategoryId = categoryId;
    _isLoadingCategoryCourses = true;
    _categoryCoursesError = null;
    if (!append) _categoryCourses = [];
    notifyListeners();

    final epoch = resetEpoch;
    final result = await getCoursesByCategoryUseCase(
      categoryId: categoryId,
      page: page,
      pageSize: 20,
    );
    if (isStale(epoch)) return;

    result.fold(
      (failure) => _categoryCoursesError = _getErrorMessage(failure),
      (data) {
        final (newCourses, totalPages) = data;
        _categoryCourses = append
            ? [..._categoryCourses, ...newCourses]
            : newCourses;
        _categoryPage = page;
        _categoryTotalPages = totalPages;
      },
    );
    _isLoadingCategoryCourses = false;
    notifyListeners();
  }

  /// Load enrolled courses
  Future<void> loadEnrolledCourses({int page = 1, bool append = false}) {
    final pending = _enrolledLoad;
    if (pending != null) return pending;
    final run = _loadEnrolledCourses(page: page, append: append);
    _enrolledLoad = run;
    return run.whenComplete(() {
      if (identical(_enrolledLoad, run)) _enrolledLoad = null;
    });
  }

  Future<void> _loadEnrolledCourses({
    required int page,
    required bool append,
  }) async {
    _isLoadingEnrolled = true;
    _enrolledError = null;

    notifyListeners();

    final epoch = resetEpoch;
    final result = await getEnrolledCoursesUseCase(page: page, pageSize: 20);
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        _enrolledError = _getErrorMessage(failure);
        _isLoadingEnrolled = false;
        notifyListeners();
      },
      (data) {
        final (newCourses, totalPages) = data;
        if (append) {
          _enrolledCourses.addAll(newCourses);
        } else {
          _enrolledCourses = newCourses;
        }
        _enrolledError = null;
        _isLoadingEnrolled = false;
        notifyListeners();
      },
    );
  }

  /// Get user-friendly error message
  String _getErrorMessage(dynamic failure) {
    return userErrorText(failure as Object);
  }

  /// Reset state
  void reset() {
    bumpResetEpoch();
    _categoriesFreshness.invalidate();
    _enrolledLoad = null;
    _detailLoads.clear();
    _categoryLoad = null;
    _courses = [];
    _activeCategoryId = null;
    _categoryCourses = [];
    _enrolledCourses = [];
    _enrolledError = null;
    _isLoadingEnrolled = false;
    _isLoadingCategoryCourses = false;
    _categoryCoursesError = null;
    _isLoadingCategories = false;
    _categoryPage = 1;
    _categoryTotalPages = 1;
    _coursesLoadedAt = null;
    _coursesLoad = null;
    _coursesLoadQuery = null;
    _coursesRequestId++;
    _dataVersion++;
    _courseDetail = null;
    _detailCache.clear();
    _isLoadingCourses = false;
    _isLoadingDetail = false;
    _refreshingDetailId = null;
    _wantedDetailId = null;
    _isEnrolling = false;
    _coursesError = null;
    _detailError = null;
    _enrollmentError = null;
    _enrollmentSuccess = null;
    _currentPage = 1;
    _totalPages = 1;
    _selectedLanguage = null;
    _selectedLevel = null;
    _selectedCategorySlug = null;
    _showEnrolledOnly = false;
    _sortOrder = 'default';
    _recommendedOnly = true;
    _recommendedIds = const [];
    notifyListeners();
  }
}
