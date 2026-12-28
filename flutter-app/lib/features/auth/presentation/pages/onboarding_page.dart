import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/cefr_level_picker.dart';

/// The starter survey is seven steps: name and native language are asked
/// before sign-up ([kPreAuthSurveySteps]), the other five on this page.
const int kPreAuthSurveySteps = 2;
const int kOnboardingSurveySteps = 7;

const int kMaxInterests = 5;

const List<String> onboardingGoals = [
  'career',
  'travel',
  'exams',
  'study_abroad',
  'culture',
  'daily_life',
];
const List<String> onboardingTopics = [
  'music',
  'movies',
  'technology',
  'sports',
  'food',
  'gaming',
  'business',
  'science',
  'art',
  'nature',
];
const List<int> onboardingMinutes = [5, 10, 15, 20, 30];
const Map<String, String> onboardingReminderTimes = {
  'reminderMorning': '08:00',
  'reminderNoon': '12:00',
  'reminderEvening': '19:00',
  'reminderNight': '21:30',
};
const List<String> onboardingSkills = [
  'speaking',
  'listening',
  'reading',
  'writing',
];
const List<String> onboardingExperience = ['new', 'basic', 'some', 'fluent'];

const Map<String, String> _suggestedLevel = {
  'new': 'A1',
  'basic': 'A2',
  'some': 'B1',
  'fluent': 'B2',
};

/// What the survey collected. [level] is null when a placement test already
/// set it on the server; sending one again would overwrite the test's result.
class OnboardingAnswers {
  final String goal;
  final List<String> interests;
  final int? dailyMinutes;
  final String? reminderTime;
  final List<String> prioritySkills;
  final String? experience;
  final String lexiReplyLanguage;
  final String? level;

  const OnboardingAnswers({
    required this.goal,
    this.interests = const [],
    this.dailyMinutes,
    this.reminderTime,
    this.prioritySkills = const [],
    this.experience,
    this.lexiReplyLanguage = 'app',
    this.level,
  });

  Map<String, dynamic> toJson() => {
    'goal': goal,
    if (interests.isNotEmpty) 'interest': interests.first,
    'lexi_reply_language': lexiReplyLanguage,
    'onboarding_profile': {
      'version': 1,
      'interests': interests,
      'daily_minutes': ?dailyMinutes,
      'reminder_time': ?reminderTime,
      'priority_skills': prioritySkills,
      'experience': ?experience,
    },
    'level': ?level,
  };
}

class OnboardingPage extends StatefulWidget {
  final Future<void> Function(OnboardingAnswers answers) onComplete;

  /// Runs the placement test. Returns the level it assigned, or null when the
  /// learner left without finishing it.
  final Future<String?> Function()? onTakePlacementTest;

  /// Survey steps already answered before this page (name, language).
  final int stepsBefore;

  const OnboardingPage({
    super.key,
    required this.onComplete,
    this.onTakePlacementTest,
    this.stepsBefore = 0,
  });

  @override
  State<OnboardingPage> createState() => _OnboardingPageState();
}

class _OnboardingPageState extends State<OnboardingPage> {
  // goal, interests, time, skills, experience, then the level choice.
  static const int _surveyPages = 5;
  static const int _pathPage = _surveyPages;
  static const Set<int> _skippable = {1, 2, 3, 4};

  int _page = 0;
  bool _submitting = false;
  bool _pickingLevel = false;

  String? _goal;
  final List<String> _interests = [];
  int? _minutes;
  String? _reminder;
  final List<String> _skills = [];
  String? _experience;
  String _explain = 'app';
  String? _level;

  int get _total => widget.stepsBefore + _surveyPages;

  bool get _canContinue => _page != 0 || _goal != null;

  void _go(int page) => setState(() {
    _page = page;
    _pickingLevel = false;
  });

  void _next() {
    if (!_canContinue) return;
    if (_page == _surveyPages - 1) {
      _level = _suggestedLevel[_experience] ?? 'A1';
    }
    _go(_page + 1);
  }

  void _skip() {
    switch (_page) {
      case 1:
        _interests.clear();
      case 2:
        _minutes = null;
        _reminder = null;
      case 3:
        _skills.clear();
      case 4:
        _experience = null;
        _explain = 'app';
    }
    _next();
  }

  void _toggle(List<String> list, String value, {int? max}) {
    setState(() {
      if (!list.remove(value) && (max == null || list.length < max)) {
        list.add(value);
      }
    });
  }

  OnboardingAnswers _answers({String? level}) => OnboardingAnswers(
    goal: _goal ?? onboardingGoals.first,
    interests: List.unmodifiable(_interests),
    dailyMinutes: _minutes,
    reminderTime: _reminder,
    prioritySkills: List.unmodifiable(_skills),
    experience: _experience,
    lexiReplyLanguage: _explain,
    level: level,
  );

  Future<void> _finish(OnboardingAnswers answers) async {
    setState(() => _submitting = true);
    try {
      await widget.onComplete(answers);
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  Future<void> _takePlacementTest() async {
    final assigned = await widget.onTakePlacementTest?.call();
    if (!mounted || assigned == null) return;
    await _finish(_answers());
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final onPath = _page == _pathPage;
    final stepNumber = widget.stepsBefore + _page + 1;

    return Scaffold(
      backgroundColor: theme.brightness == Brightness.dark
          ? AppColors.accentMintDark
          : AppColors.backgroundLight,
      body: SafeArea(
        child: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 680),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.sm,
                AppSpacing.lg,
                AppSpacing.lg,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      SizedBox(
                        width: kMinTapTarget,
                        height: kMinTapTarget,
                        child: _page == 0 || _submitting
                            ? null
                            : IconButton(
                                tooltip: 'common.back'.tr(),
                                onPressed: () => _go(_page - 1),
                                icon: const Icon(Icons.arrow_back_rounded),
                              ),
                      ),
                      Expanded(
                        child: Text(
                          'onboarding.personalizeTitle'.tr(),
                          textAlign: TextAlign.center,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const SizedBox(width: kMinTapTarget),
                    ],
                  ),
                  if (!onPath) ...[
                    Semantics(
                      label: 'onboardingSurvey.stepCounter'.tr(
                        args: ['$stepNumber', '$_total'],
                      ),
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(AppRadius.pill),
                        child: LinearProgressIndicator(
                          value: stepNumber / _total,
                          minHeight: 6,
                          backgroundColor: scheme.outlineVariant,
                          valueColor: const AlwaysStoppedAnimation(
                            AppColors.accentMint,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Text(
                      '$stepNumber/$_total',
                      textAlign: TextAlign.end,
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                  const SizedBox(height: AppSpacing.sm),
                  Expanded(
                    child: AnimatedSwitcher(
                      duration: const Duration(milliseconds: 220),
                      child: KeyedSubtree(
                        key: ValueKey('$_page-$_pickingLevel'),
                        child: _buildPage(context),
                      ),
                    ),
                  ),
                  if (!onPath) ...[
                    const SizedBox(height: AppSpacing.md),
                    _buildFooter(context),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildFooter(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FilledButton(
          onPressed: _canContinue ? _next : null,
          style: FilledButton.styleFrom(
            backgroundColor: AppColors.accentMint,
            foregroundColor: AppColors.accentMintDark,
            minimumSize: const Size.fromHeight(54),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppRadius.md),
            ),
          ),
          child: Text('onboarding.continueBtn'.tr()),
        ),
        if (_skippable.contains(_page))
          TextButton(
            onPressed: _skip,
            style: TextButton.styleFrom(
              minimumSize: const Size.fromHeight(kMinTapTarget),
            ),
            child: Text('common.skip'.tr()),
          ),
      ],
    );
  }

  Widget _buildPage(BuildContext context) {
    final theme = Theme.of(context);
    switch (_page) {
      case 0:
        return _StepScaffold(
          title: 'onboarding.goalQuestion'.tr(),
          subtitle: 'onboarding.goalSubtitle'.tr(),
          children: [
            for (final goal in onboardingGoals)
              _ChoiceTile(
                label: _goalLabel(goal),
                icon: _goalIcon(goal),
                selected: _goal == goal,
                onTap: () => setState(() => _goal = goal),
              ),
          ],
        );
      case 1:
        return _StepScaffold(
          title: 'onboardingSurvey.interestsQuestion'.tr(),
          subtitle: 'onboardingSurvey.interestsSubtitle'.tr(
            args: ['$kMaxInterests'],
          ),
          children: [
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.sm,
              children: [
                for (final topic in onboardingTopics)
                  FilterChip(
                    label: Text(_topicLabel(topic)),
                    selected: _interests.contains(topic),
                    onSelected: (_) =>
                        _toggle(_interests, topic, max: kMaxInterests),
                  ),
              ],
            ),
          ],
        );
      case 2:
        return _StepScaffold(
          title: 'onboardingSurvey.timeQuestion'.tr(),
          subtitle: 'onboardingSurvey.timeSubtitle'.tr(),
          children: [
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.sm,
              children: [
                for (final minutes in onboardingMinutes)
                  ChoiceChip(
                    label: Text(
                      'onboardingSurvey.minutesPerDay'.tr(args: ['$minutes']),
                    ),
                    selected: _minutes == minutes,
                    onSelected: (_) => setState(() => _minutes = minutes),
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.xl),
            Text(
              'onboardingSurvey.reminderQuestion'.tr(),
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              'onboardingSurvey.reminderSubtitle'.tr(),
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.sm,
              children: [
                ChoiceChip(
                  label: Text('onboardingSurvey.reminderNone'.tr()),
                  selected: _reminder == null,
                  onSelected: (_) => setState(() => _reminder = null),
                ),
                for (final entry in onboardingReminderTimes.entries)
                  ChoiceChip(
                    label: Text('onboardingSurvey.${entry.key}'.tr()),
                    selected: _reminder == entry.value,
                    onSelected: (_) => setState(() => _reminder = entry.value),
                  ),
              ],
            ),
          ],
        );
      case 3:
        return _StepScaffold(
          title: 'onboardingSurvey.skillsQuestion'.tr(),
          subtitle: 'onboardingSurvey.skillsSubtitle'.tr(),
          children: [
            for (final skill in onboardingSkills)
              _ChoiceTile(
                label: 'onboardingSurvey.skill${_cap(skill)}'.tr(),
                icon: _skillIcon(skill),
                selected: _skills.contains(skill),
                multi: true,
                onTap: () => _toggle(_skills, skill),
              ),
          ],
        );
      case 4:
        return _StepScaffold(
          title: 'onboardingSurvey.experienceQuestion'.tr(),
          subtitle: 'onboardingSurvey.experienceSubtitle'.tr(),
          children: [
            for (final level in onboardingExperience)
              _ChoiceTile(
                label: 'onboardingSurvey.exp${_cap(level)}'.tr(),
                selected: _experience == level,
                onTap: () => setState(() => _experience = level),
              ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              'onboardingSurvey.explainQuestion'.tr(),
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            _ChoiceTile(
              label: 'onboardingSurvey.explainApp'.tr(),
              selected: _explain == 'app',
              onTap: () => setState(() => _explain = 'app'),
            ),
            _ChoiceTile(
              label: 'onboardingSurvey.explainNative'.tr(),
              selected: _explain == 'native',
              onTap: () => setState(() => _explain = 'native'),
            ),
          ],
        );
      default:
        return _buildPath(context);
    }
  }

  Widget _buildPath(BuildContext context) {
    final theme = Theme.of(context);
    if (_pickingLevel) {
      return _StepScaffold(
        title: 'onboardingSurvey.pathPickLevel'.tr(),
        subtitle: 'onboardingSurvey.pathSelfHint'.tr(),
        footer: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            FilledButton(
              onPressed: _submitting || _level == null
                  ? null
                  : () => _finish(_answers(level: _level)),
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(54),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
              ),
              child: _submitting
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: LottieLoadingWidget.tiny(),
                    )
                  : Text(
                      'onboardingSurvey.pathStartAt'.tr(args: [_level ?? '']),
                    ),
            ),
            TextButton(
              onPressed: _submitting
                  ? null
                  : () => setState(() => _pickingLevel = false),
              style: TextButton.styleFrom(
                minimumSize: const Size.fromHeight(kMinTapTarget),
              ),
              child: Text('common.back'.tr()),
            ),
          ],
        ),
        children: [
          for (final option in cefrLevelOptions)
            _ChoiceTile(
              label: option.labelKey.tr(),
              icon: option.icon,
              selected: _level == option.code,
              onTap: () => setState(() => _level = option.code),
            ),
        ],
      );
    }
    return _StepScaffold(
      groupFooter: true,
      title: 'onboardingSurvey.pathTitle'.tr(),
      subtitle: 'onboardingSurvey.pathSubtitle'.tr(),
      footer: _submitting
          ? const Center(child: LottieLoadingWidget.tiny())
          : Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                FilledButton(
                  onPressed: widget.onTakePlacementTest == null
                      ? null
                      : _takePlacementTest,
                  style: FilledButton.styleFrom(
                    backgroundColor: AppColors.accentMint,
                    foregroundColor: AppColors.accentMintDark,
                    minimumSize: const Size.fromHeight(54),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                  ),
                  child: Text('onboardingSurvey.pathPlacement'.tr()),
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  'onboardingSurvey.pathPlacementHint'.tr(),
                  textAlign: TextAlign.center,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: AppSpacing.md),
                OutlinedButton(
                  onPressed: () => setState(() => _pickingLevel = true),
                  style: OutlinedButton.styleFrom(
                    minimumSize: const Size.fromHeight(54),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                  ),
                  child: Text('onboardingSurvey.pathSelf'.tr()),
                ),
              ],
            ),
      children: [
        const SizedBox(height: AppSpacing.xl),
        Center(
          child: CircleAvatar(
            radius: 56,
            backgroundColor: AppColors.accentMint.withValues(alpha: 0.35),
            child: Icon(
              Icons.insights_rounded,
              size: 56,
              color: AppColors.accentMintDark,
            ),
          ),
        ),
      ],
    );
  }

  static String _cap(String s) => s[0].toUpperCase() + s.substring(1);

  static String _goalLabel(String goal) => switch (goal) {
    'career' => 'onboarding.goalCareer'.tr(),
    'travel' => 'onboarding.goalTravel'.tr(),
    'exams' => 'onboarding.goalExams'.tr(),
    'culture' => 'onboarding.goalCulture'.tr(),
    'study_abroad' => 'onboardingSurvey.goalStudyAbroad'.tr(),
    _ => 'onboardingSurvey.goalDailyLife'.tr(),
  };

  static IconData _goalIcon(String goal) => switch (goal) {
    'career' => Icons.work_outline_rounded,
    'travel' => Icons.flight_takeoff_rounded,
    'exams' => Icons.menu_book_rounded,
    'culture' => Icons.theater_comedy_rounded,
    'study_abroad' => Icons.school_outlined,
    _ => Icons.forum_outlined,
  };

  static String _topicLabel(String topic) =>
      'onboardingSurvey.topic${_cap(topic)}'.tr();

  static IconData _skillIcon(String skill) => switch (skill) {
    'speaking' => Icons.record_voice_over_outlined,
    'listening' => Icons.headphones_outlined,
    'reading' => Icons.auto_stories_outlined,
    _ => Icons.edit_outlined,
  };
}

/// Title, subtitle and a scrolling body, with an optional pinned footer; the
/// body scrolls so a 320px screen at 200% text still reaches every option.
class _StepScaffold extends StatelessWidget {
  const _StepScaffold({
    required this.title,
    required this.subtitle,
    required this.children,
    this.footer,
    this.groupFooter = false,
  });

  final String title;
  final String subtitle;
  final List<Widget> children;
  final Widget? footer;

  /// Keeps a short step together instead of pinning its buttons to the bottom
  /// of a tall window, hundreds of pixels from the content.
  final bool groupFooter;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (groupFooter) {
      return Center(
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                title,
                textAlign: TextAlign.center,
                style: theme.textTheme.titleLarge?.copyWith(
                  fontWeight: FontWeight.bold,
                  height: 1.25,
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(
                subtitle,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: AppSpacing.xl),
              ...children,
              if (footer != null) ...[
                const SizedBox(height: AppSpacing.xl),
                footer!,
              ],
            ],
          ),
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          child: ListView(
            padding: const EdgeInsets.only(top: AppSpacing.md),
            children: [
              Text(
                title,
                textAlign: TextAlign.center,
                style: theme.textTheme.titleLarge?.copyWith(
                  fontWeight: FontWeight.bold,
                  height: 1.25,
                ),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(
                subtitle,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: AppSpacing.xl),
              ...children,
            ],
          ),
        ),
        if (footer != null) ...[const SizedBox(height: AppSpacing.md), footer!],
      ],
    );
  }
}

class _ChoiceTile extends StatelessWidget {
  const _ChoiceTile({
    required this.label,
    required this.selected,
    required this.onTap,
    this.icon,
    this.multi = false,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final IconData? icon;
  final bool multi;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final accent = AppColorRoles.authAccent(
      theme.brightness == Brightness.dark,
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.md),
      child: Semantics(
        button: true,
        selected: selected,
        child: Material(
          color: selected ? accent.withValues(alpha: 0.12) : scheme.surface,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AppRadius.lg),
            side: BorderSide(
              color: selected ? accent : scheme.outlineVariant,
              width: selected ? 2 : 1.5,
            ),
          ),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 56),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: AppSpacing.md,
                ),
                child: Row(
                  children: [
                    if (icon != null) ...[
                      Icon(
                        icon,
                        color: selected ? accent : scheme.onSurfaceVariant,
                      ),
                      const SizedBox(width: AppSpacing.md),
                    ],
                    Expanded(
                      child: Text(
                        label,
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: selected
                              ? FontWeight.w700
                              : FontWeight.w500,
                        ),
                      ),
                    ),
                    Icon(
                      selected
                          ? (multi
                                ? Icons.check_box_rounded
                                : Icons.check_circle_rounded)
                          : (multi
                                ? Icons.check_box_outline_blank_rounded
                                : Icons.radio_button_unchecked_rounded),
                      color: selected ? accent : scheme.outline,
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
