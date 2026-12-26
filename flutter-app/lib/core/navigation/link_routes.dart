/// Named routes for the course and lesson links the app claims (`/course/*`,
/// `/lesson/*` in the AASA list and the Android filter). They carry an id, so
/// they cannot be keys of the routes table; `onGenerateRoute` resolves them.
const coursesListRoute = '/courses';

final _linkIdPattern = RegExp(r'^[A-Za-z0-9_-]{1,80}$');

/// The id when it is safe to put in a route, else null.
String? linkId(Object? raw) =>
    raw is String && _linkIdPattern.hasMatch(raw) ? raw : null;

/// The route for `/course/<id>`; a malformed id opens the course list.
String courseLinkRoute(Object? courseId) {
  final id = linkId(courseId);
  return id == null ? coursesListRoute : '/course/$id';
}

/// The route for `/lesson/<id>?course=<id>`. A lesson starts inside its course,
/// so without a valid course id the link opens the course list.
String lessonLinkRoute(Object? lessonId, Object? courseId) {
  final lesson = linkId(lessonId);
  final course = linkId(courseId);
  if (lesson == null || course == null) return coursesListRoute;
  return '/lesson/$lesson?course=$course';
}

sealed class ContentLink {
  const ContentLink();
}

class CourseLink extends ContentLink {
  const CourseLink(this.courseId);
  final String courseId;
}

class LessonLink extends ContentLink {
  const LessonLink(this.lessonId, this.courseId);
  final String lessonId;
  final String courseId;
}

/// Parses a route name built by [courseLinkRoute] / [lessonLinkRoute].
/// Null when the name is not a content link, or its ids are not valid.
ContentLink? parseContentLink(String? name) {
  final uri = Uri.tryParse(name ?? '');
  if (uri == null || uri.pathSegments.length != 2) return null;
  final id = linkId(uri.pathSegments[1]);
  if (id == null) return null;
  switch (uri.pathSegments[0]) {
    case 'course':
      return CourseLink(id);
    case 'lesson':
      final course = linkId(uri.queryParameters['course']);
      return course == null ? null : LessonLink(id, course);
  }
  return null;
}
