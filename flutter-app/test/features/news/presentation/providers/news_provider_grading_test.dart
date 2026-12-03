import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/news/data/repositories/news_repository.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The quiz reaches the app without its key (F12 showed every answer), so the
/// server grades it, pays the XP and records the evidence; the app only shows
/// what came back.
void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));

  const quiz = NewsQuiz(
    questions: [
      QuizQuestion(
        id: 1,
        type: 'comprehension',
        question: 'Q1',
        options: ['A', 'B'],
      ),
      QuizQuestion(
        id: 2,
        type: 'vocabulary',
        question: 'Q2',
        options: ['A', 'B'],
      ),
    ],
    totalQuestions: 2,
    quizKey: 'news:quiz:v4:a1:ctx:x',
  );

  Future<(NewsProvider, _GradingRepository)> answered(
    Map<int, int> answers,
  ) async {
    final repo = _GradingRepository(quiz: quiz, key: {1: 1, 2: 0});
    final provider = NewsProvider(repository: repo);
    await provider.loadQuiz('a1');
    answers.forEach(provider.answerQuestion);
    return (provider, repo);
  }

  test('nothing is graded or shown before the server answers', () async {
    final (provider, _) = await answered({1: 0, 2: 0});
    expect(provider.currentQuiz!.questions.every((q) => !q.isGraded), isTrue);
    expect(provider.quizScore, 0);
  });

  test('the score and the right answers come from the server', () async {
    final (provider, repo) = await answered({1: 0, 2: 0});
    await provider.submitQuiz();

    expect(repo.sent.single, {1: 0, 2: 0});
    expect(repo.sentKey, 'news:quiz:v4:a1:ctx:x');
    expect(provider.quizSubmitted, isTrue);
    expect(provider.quizScore, 1);
    expect(provider.currentQuiz!.questions.map((q) => q.correctIndex), [1, 0]);
    expect(provider.currentQuiz!.questions.first.explanation, 'Because 1.');
  });

  test('a quiz is sent for grading once', () async {
    final (provider, repo) = await answered({1: 1, 2: 0});
    await Future.wait([provider.submitQuiz(), provider.submitQuiz()]);
    await provider.submitQuiz();
    expect(repo.sent, hasLength(1));
  });

  test('a failed send leaves the quiz open with an error', () async {
    final (provider, repo) = await answered({1: 1, 2: 0});
    repo.fail = true;
    await provider.submitQuiz();
    expect(provider.quizSubmitted, isFalse);
    expect(provider.quizError, isNotNull);
  });
}

class _GradingRepository extends NewsRepository {
  _GradingRepository({required this.quiz, required this.key});

  final NewsQuiz quiz;
  final Map<int, int> key;
  final List<Map<int, int>> sent = [];
  String? sentKey;
  bool fail = false;

  @override
  Future<NewsQuiz?> getQuiz(String articleId, {NewsArticle? article}) async =>
      quiz;

  @override
  Future<Map<String, dynamic>> completeQuiz({
    required String quizKey,
    required Map<int, int> answers,
    String? cefrLevel,
  }) async {
    if (fail) throw Exception('offline');
    sent.add(Map.of(answers));
    sentKey = quizKey;
    return {
      'score': key.entries.where((e) => answers[e.key] == e.value).length,
      'total': key.length,
      'xp_awarded': 10,
      'results': [
        for (final e in key.entries)
          {
            'question_id': '${e.key}',
            'selected_index': answers[e.key],
            'correct': answers[e.key] == e.value,
            'correct_index': e.value,
            'explanation': 'Because ${e.value}.',
          },
      ],
    };
  }
}
