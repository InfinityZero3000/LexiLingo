import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_list_screen.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_models.dart';
import 'package:lexilingo_app/features/voice/presentation/screens/voice_practice_screen.dart';

Future<void> openTodayPlanTask(BuildContext context, TodayPlanTask task) async {
  trackProductEvent(
    'task_tapped',
    source: 'today_plan',
    properties: {
      'task_type': task.type.name,
      'destination': task.destination.name,
      'completed': task.isCompleted,
    },
  );
  switch (task.destination) {
    case TodayPlanDestination.vocabularyReview:
      await Navigator.of(context).pushNamed('/vocabulary/review');
      return;
    case TodayPlanDestination.courseList:
      await LearnerRoute.push(context, (_) => const CourseListScreen());
      return;
    case TodayPlanDestination.games:
      await Navigator.of(context).pushNamed('/games');
      return;
    case TodayPlanDestination.lexi:
      await Navigator.of(context).pushNamed('/lexi');
      return;
    case TodayPlanDestination.voice:
      await LearnerRoute.push(context, (_) => const VoicePracticeScreen());
      return;
    case TodayPlanDestination.news:
      await Navigator.of(context).pushNamed('/news');
      return;
    case TodayPlanDestination.podcast:
      await Navigator.of(context).pushNamed('/podcast');
      return;
  }
}
