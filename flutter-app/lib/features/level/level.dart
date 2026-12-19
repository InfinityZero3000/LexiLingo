/// Level Feature
/// Provides level system functionality with CEFR-based progression
///
/// Exports:
/// - LevelEntity: Domain models (LevelTier, LevelStatus, LevelTiers)
/// - ProficiencyEntity: Multi-dimensional skill assessment models
/// - LevelCalculator: Level calculation algorithms
/// - LevelProvider: State management for XP-based level (gamification)
/// - ProficiencyProvider: State management for proficiency assessment
/// - LevelWidgets: UI components for level display
library;

// Domain entities
export 'domain/entities/level_entity.dart';
export 'domain/entities/proficiency_entity.dart';

// Domain services
export 'domain/services/level_calculator.dart';

// Providers
export 'presentation/providers/level_provider.dart';
export 'presentation/providers/proficiency_provider.dart';

// Data sources
export 'data/datasources/proficiency_data_source.dart';
export 'data/datasources/level_rewards_data_source.dart';

// Widgets
export 'presentation/widgets/level_widgets.dart';
export 'presentation/widgets/level_rewards_sheet.dart';
export 'presentation/widgets/proficiency_radar_chart.dart';
export 'presentation/widgets/proficiency_card.dart';
