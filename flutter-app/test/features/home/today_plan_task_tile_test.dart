import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_models.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_section.dart';

void main() {
  testWidgets('aligns task labels and centers arrows at the trailing edge', (
    tester,
  ) async {
    const vocabularyTask = TodayPlanTask(
      type: TodayPlanTaskType.vocabulary,
      destination: TodayPlanDestination.vocabularyReview,
      icon: Icons.style,
      color: Colors.pink,
      title: 'Ôn từ vựng',
      subtitle: '1 từ đang chờ ôn tập.',
      actionLabel: 'Ôn tập',
      progress: 0,
      metaLabel: 'Flashcard',
    );
    const courseTask = TodayPlanTask(
      type: TodayPlanTaskType.course,
      destination: TodayPlanDestination.courseList,
      icon: Icons.book,
      color: Colors.blue,
      title: 'IELTS Starter',
      subtitle: 'Tiếp tục lộ trình A2 của bạn.',
      actionLabel: 'Tiếp tục',
      progress: 0,
      metaLabel: 'Đã học 0%',
      rewardLabel: '+850 XP',
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Center(
            child: SizedBox(
              width: 288,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TodayPlanTaskTile(task: vocabularyTask, onTap: () {}),
                  TodayPlanTaskTile(task: courseTask, onTap: () {}),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    final tiles = find.byType(TodayPlanTaskTile);
    final arrows = find.byIcon(Icons.arrow_forward_ios_rounded);
    final firstArrow = tester.getRect(arrows.first);
    final secondArrow = tester.getRect(arrows.last);
    final firstTile = tester.getRect(tiles.first);
    final secondTile = tester.getRect(tiles.last);

    expect(firstArrow.right, secondArrow.right);
    expect(firstTile.right - firstArrow.right, 15);
    expect(firstArrow.center.dy, firstTile.center.dy);
    expect(secondArrow.center.dy, secondTile.center.dy);

    final labelRight = tester.getRect(find.text('Flashcard')).right;
    expect(tester.getRect(find.text('Đã học 0%')).right, labelRight);
    expect(tester.getRect(find.text('+850 XP')).right, labelRight);
    expect(tester.takeException(), isNull);
  });
}
