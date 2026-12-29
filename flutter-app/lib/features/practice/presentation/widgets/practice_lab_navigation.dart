import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_models.dart';
import 'package:lexilingo_app/features/voice/presentation/screens/voice_practice_screen.dart';

Future<void> openPracticeLabItem(
  BuildContext context,
  PracticeLabItem item,
) async {
  switch (item.destination) {
    case PracticeLabDestination.vocabularyReview:
      await Navigator.of(context).pushNamed('/vocabulary/review');
      break;
    case PracticeLabDestination.voicePractice:
      await Navigator.of(
        context,
      ).push(MaterialPageRoute(builder: (_) => const VoicePracticeScreen()));
      break;
    case PracticeLabDestination.podcast:
      await Navigator.of(context).pushNamed('/podcast');
      break;
    case PracticeLabDestination.news:
      await Navigator.of(context).pushNamed('/news');
      break;
    case PracticeLabDestination.games:
      await Navigator.of(context).pushNamed('/games');
      break;
    case PracticeLabDestination.lexi:
      await Navigator.of(context).pushNamed('/lexi');
      break;
    case PracticeLabDestination.mistakeNotebook:
      await Navigator.of(context).pushNamed('/mistake-notebook');
      break;
    case PracticeLabDestination.grammarLibrary:
      await Navigator.of(context).pushNamed('/grammar');
      break;
  }
}
