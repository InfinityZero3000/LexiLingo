import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/domain/entities/proficiency_entity.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/proficiency_card.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/proficiency_radar_chart.dart';
import 'package:provider/provider.dart';

Map<String, dynamic> _skill(double score) => {
  'score': score,
  'confidence': 0.5,
  'estimated_level': 'A2',
  'accuracy': 0.8,
  'trend': 'stable',
  'exercises_completed': 20,
};

class _Source extends ProficiencyDataSource {
  _Source() : super(apiClient: ApiClient(enableLogging: false));

  @override
  Future<ProficiencyProfile> getProfile() async => ProficiencyProfile.fromJson({
    'assessed_level': 'A2',
    'statistics': {'exercises_completed': 40, 'lessons_completed': 20},
    'skills': {
      'vocabulary': _skill(60),
      'grammar': _skill(50),
      'reading': _skill(55),
      'listening': _skill(45),
      'speaking': _skill(90),
      'writing': _skill(95),
    },
  });
}

void main() {
  testWidgets('the radar shows only the four graded skills, with a caption', (
    tester,
  ) async {
    final provider = ProficiencyProvider(dataSource: _Source());
    await provider.loadProfile();

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: provider,
        child: const MaterialApp(
          home: Scaffold(body: SingleChildScrollView(child: ProficiencyCard())),
        ),
      ),
    );
    await tester.pump(const Duration(seconds: 2));

    final radar = tester.widget<ProficiencyRadarChart>(
      find.byType(ProficiencyRadarChart),
    );
    expect(radar.scores.keys.toSet(), {
      SkillType.listening.displayName,
      SkillType.reading.displayName,
      SkillType.vocabulary.displayName,
      SkillType.grammar.displayName,
    });
    expect(radar.scores.values.every((v) => v < 0.9), isTrue);
    expect(find.text('profile.productiveSkillsNotMeasured'), findsOneWidget);
  });
}
