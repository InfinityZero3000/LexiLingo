import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_session_screen.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';

void openRecommendation(BuildContext context, RecommendationItem item) {
  trackContentInteraction(
    itemType: item.kind.name,
    itemId: item.id,
    action: 'open',
    topic: item.topic,
    source: 'today_plan',
  );
  switch (item.kind) {
    case RecommendationKind.lesson:
      LearnerRoute.push(
        context,
        (_) =>
            LearningSessionScreen(lessonId: item.id, courseId: item.courseId!),
      );
    case RecommendationKind.course:
      LearnerRoute.push(context, (_) => CourseDetailScreen(courseId: item.id));
  }
}

String recommendationReasonText(RecommendationItem item) {
  final topic = item.reasonArgs['topic'] ?? item.topic ?? '';
  final level = item.reasonArgs['level'] ?? item.level ?? '';
  return switch (item.reasonCode) {
    'due' => 'home.recommendationReason.due'.tr(),
    'topic' when topic.isNotEmpty => 'home.recommendationReason.topic'.tr(
      namedArgs: {'topic': topic},
    ),
    'gap' => 'home.recommendationReason.gap'.tr(),
    'level' when level.isNotEmpty => 'home.recommendationReason.level'.tr(
      namedArgs: {'level': level},
    ),
    'similar' => 'home.recommendationReason.similar'.tr(),
    _ => 'home.recommendationReason.default'.tr(),
  };
}
