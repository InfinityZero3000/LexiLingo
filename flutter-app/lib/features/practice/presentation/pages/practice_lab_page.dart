import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import '../../../ielts/presentation/pages/ielts_tests_page.dart'
    deferred as ielts_tests;
import 'package:lexilingo_app/core/navigation/deferred_page.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/services/premium_status.dart';
import 'package:lexilingo_app/features/premium/presentation/screens/paywall_screen.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_models.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_navigation.dart';
import 'package:lexilingo_app/features/vocabulary/due_vocabulary_count.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/home/presentation/pages/main_screen.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

class PracticeLabPage extends StatefulWidget {
  const PracticeLabPage({super.key});

  @override
  State<PracticeLabPage> createState() => _PracticeLabPageState();
}

class _PracticeLabPageState extends State<PracticeLabPage> {
  // Drives which cards may be recommended. Assume no entitlement until the
  // check answers, so a free learner is never shown a locked card as their
  // top suggestion while it resolves.
  bool _hasPremium = false;

  // Null until known. Zero removes the review card from the suggestions.
  int? _dueVocabularyCount;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      context.read<ProficiencyProvider>().loadProfile(
        maxAge: kPassiveReloadWindow,
      );
    });
    _loadPremiumStatus();
    _loadDueVocabulary();
  }

  Future<void> _loadPremiumStatus() async {
    try {
      final isPremium = await resolvePremium();
      if (!mounted || isPremium == _hasPremium) return;
      setState(() => _hasPremium = isPremium);
    } catch (_) {
      // Entitlement unknown — leave it locked rather than promoting a card
      // the learner may not be able to open.
    }
  }

  Future<void> _loadDueVocabulary() async {
    try {
      final due = await fetchDueVocabularyCount();
      if (!mounted || due == _dueVocabularyCount) return;
      setState(() => _dueVocabularyCount = due);
    } catch (_) {
      // Unknown, not zero: the review card stays suggested.
    }
  }

  Future<void> _open(PracticeLabItem item) async {
    if (item.premiumOnly && !_hasPremium) {
      final unlocked = await LearnerRoute.push<bool>(
        context,
        (_) => const PaywallScreen(),
      );
      if (mounted && unlocked == true) await _loadPremiumStatus();
      return;
    }
    await openPracticeLabItem(context, item);
    if (!mounted) return;
    if (item.destination == PracticeLabDestination.vocabularyReview) {
      await _loadDueVocabulary();
    }
    if (mounted) {
      await context.read<ProficiencyProvider>().loadProfile(
        maxAge: kPassiveReloadWindow,
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final profile = context.watch<ProficiencyProvider>();
    final items = buildPracticeLabItems(weakestSkills: profile.weakestSkills);
    final recommended = recommendedPracticeItems(
      items: items,
      hasPremium: _hasPremium,
      dueVocabularyCount: _dueVocabularyCount,
    );
    final theme = Theme.of(context);
    final scale = MediaQuery.textScalerOf(context).scale(1);
    Widget skill(PracticeLabItem item, {bool compact = false}) => _SkillTile(
      item: item,
      compact: compact,
      locked: item.premiumOnly && !_hasPremium,
      onTap: () => _open(item),
    );
    return Scaffold(
      body: ContentWidth(
        child: SafeArea(
          bottom: false,
          child: LayoutBuilder(
            builder: (context, box) {
              final split = box.maxWidth >= 900 && scale <= 1.3;
              final paired =
                  (split ? box.maxWidth * .62 : box.maxWidth) >= 566 * scale;
              final picks = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _PracticeLabHero(profile: profile),
                  const SizedBox(height: 20),
                  _Heading(
                    'practiceLab.recommendedTitle'.tr(),
                    recommended.any((i) => i.recommended)
                        ? 'practiceLab.recommendedSubtitle'.tr()
                        : 'practiceLab.fallbackSubtitle'.tr(),
                  ),
                  for (final item in recommended) ...[
                    const SizedBox(height: 10),
                    skill(item, compact: true),
                  ],
                  const SizedBox(height: 16),
                  const _IeltsEntryCard(),
                ],
              );
              final catalog = Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  _Heading(
                    'practiceLab.allSkillsTitle'.tr(),
                    'practiceLab.allSkillsSubtitle'.tr(),
                  ),
                  for (int i = 0; i < items.length; i += paired ? 2 : 1) ...[
                    const SizedBox(height: 12),
                    if (paired && i + 1 < items.length)
                      IntrinsicHeight(
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          spacing: 12,
                          children: [
                            Expanded(child: skill(items[i])),
                            Expanded(child: skill(items[i + 1])),
                          ],
                        ),
                      )
                    else
                      skill(items[i]),
                  ],
                ],
              );
              return RefreshIndicator(
                onRefresh: () => Future.wait([
                  profile.loadProfile(),
                  _loadDueVocabulary(),
                  _loadPremiumStatus(),
                ]),
                child: ListView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: EdgeInsets.fromLTRB(
                    16,
                    16,
                    16,
                    MainScreen.bottomBarClearance(context),
                  ),
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'practiceLab.title'.tr(),
                            style: theme.textTheme.headlineSmall?.copyWith(
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                        if (split)
                          IconButton(
                            tooltip: 'common.refresh'.tr(),
                            icon: const Icon(Icons.refresh_rounded),
                            onPressed: profile.isLoading
                                ? null
                                : () {
                                    profile.loadProfile();
                                    _loadDueVocabulary();
                                    _loadPremiumStatus();
                                  },
                          ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    if (split)
                      Row(
                        spacing: 24,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(flex: 37, child: picks),
                          Expanded(flex: 63, child: catalog),
                        ],
                      )
                    else ...[
                      picks,
                      const SizedBox(height: 22),
                      catalog,
                    ],
                  ],
                ),
              );
            },
          ),
        ),
      ),
    );
  }
}

class _PracticeLabHero extends StatelessWidget {
  const _PracticeLabHero({required this.profile});
  final ProficiencyProvider profile;
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final code = profile.levelCode.toUpperCase();
    final known = profile.profile.userId.isNotEmpty;
    final verified = known && profile.levelVerified;
    final count = profile.weakestSkills.length;
    final style = text.bodySmall?.copyWith(color: const Color(0xffd5f7fa));
    return Material(
      color: const Color(0xff094c59),
      borderRadius: BorderRadius.circular(24),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    spacing: 5,
                    children: [
                      Text('practiceLab.currentLevel'.tr(), style: style),
                      Text(
                        !known
                            ? '—'
                            : verified
                            ? 'CEFR  $code'
                            : 'profile.levelUnverifiedValue'.tr(
                                namedArgs: {
                                  'level': code,
                                  'certified': profile.certifiedLevel,
                                },
                              ),
                        style:
                            (verified ? text.headlineSmall : text.titleMedium)
                                ?.copyWith(
                                  fontWeight: FontWeight.w800,
                                  color: Colors.white,
                                ),
                      ),
                    ],
                  ),
                ),
                if (verified && RegExp(r'^[ABC][12]$').hasMatch(code))
                  Image.asset(
                    'assets/badges/cefr-${code.toLowerCase()}.png',
                    width: 78,
                    height: 78,
                    cacheWidth: 192,
                    excludeFromSemantics: true,
                  ),
              ],
            ),
            if (profile.isLoading)
              const LinearProgressIndicator()
            else if (profile.errorMessage != null)
              TextButton(
                onPressed: () => profile.loadProfile(),
                child: Text('common.retry'.tr(), style: style),
              )
            else if (count == 0)
              Text('practiceLab.noFocusHint'.tr(), style: style)
            else ...[
              const Divider(height: 1, color: Colors.white24),
              Row(
                children: [
                  const Icon(
                    Icons.track_changes_rounded,
                    color: Color(0xffa9f3d0),
                    size: 22,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'practiceLab.recommended'.tr(),
                      style: text.titleSmall?.copyWith(color: Colors.white),
                    ),
                  ),
                  Text(
                    '$count',
                    style: text.titleLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: const Color(0xffa9f3d0),
                    ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading(this.title, this.subtitle);
  final String title, subtitle;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 4,
      children: [
        Text(
          title,
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        Text(
          subtitle,
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
      ],
    );
  }
}

class _SkillTile extends StatelessWidget {
  const _SkillTile({
    required this.item,
    required this.compact,
    required this.locked,
    required this.onTap,
  });
  final PracticeLabItem item;
  final bool compact, locked;
  final VoidCallback onTap;

  String get art => switch (item.destination) {
    PracticeLabDestination.vocabularyReview => 'common-vocabulary',
    PracticeLabDestination.games => 'grammar-guardian',
    PracticeLabDestination.news => 'reading-explorer',
    PracticeLabDestination.podcast => 'listening-legend',
    PracticeLabDestination.voicePractice => 'voice-pro',
    PracticeLabDestination.lexi => 'writing-wizard',
    PracticeLabDestination.mistakeNotebook => 'mistake-keeper',
  };
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final big = MediaQuery.textScalerOf(context).scale(1) > 1.4;
    final title = Wrap(
      spacing: 8,
      runSpacing: 5,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          item.titleKey.tr(),
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.w800,
          ),
        ),
        if (item.recommended && !locked)
          Material(
            color: scheme.primaryContainer,
            borderRadius: BorderRadius.circular(16),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              child: Text(
                'practiceLab.focus'.tr(),
                style: theme.textTheme.labelSmall?.copyWith(
                  color: scheme.onPrimaryContainer,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ),
          ),
      ],
    );
    final icon = Image.asset(
      'assets/badges/$art.png',
      width: compact ? 42 : 56,
      height: compact ? 42 : 56,
      cacheWidth: 144,
      excludeFromSemantics: true,
    );
    final caption = Text(
      locked ? 'practiceLab.premiumLockedSubtitle'.tr() : item.subtitleKey.tr(),
      style: theme.textTheme.bodySmall?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
    );
    final time = Text(
      item.estimateKey.tr(),
      style: theme.textTheme.labelMedium?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
    );
    return Material(
      color: compact
          ? Color.alphaBlend(item.color.withValues(alpha: .08), scheme.surface)
          : scheme.surface,
      borderRadius: BorderRadius.circular(19),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(19),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            spacing: 8,
            children: [
              Row(
                spacing: 10,
                children: [
                  icon,
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      spacing: 4,
                      children: [title, if (compact) time],
                    ),
                  ),
                  if (compact)
                    Icon(Icons.chevron_right_rounded, color: scheme.primary),
                ],
              ),
              if (!compact) ...[
                caption,
                SizedBox(
                  width: double.infinity,
                  child: Wrap(
                    spacing: 12,
                    runSpacing: 4,
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      time,
                      Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Flexible(
                            child: Text(
                              locked
                                  ? 'practiceLab.unlockPremium'.tr()
                                  : item.actionKey.tr(),
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: scheme.primary,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                          const SizedBox(width: 4),
                          Icon(
                            locked
                                ? Icons.lock_outline_rounded
                                : Icons.arrow_forward_rounded,
                            size: big ? 20 : 16,
                            color: scheme.primary,
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

class _IeltsEntryCard extends StatelessWidget {
  const _IeltsEntryCard();
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Material(
      color: theme.colorScheme.secondaryContainer,
      borderRadius: BorderRadius.circular(20),
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: () => Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => DeferredPage(
              loadLibrary: ielts_tests.loadLibrary,
              builder: (_) => ielts_tests.IeltsTestsPage(),
            ),
          ),
        ),

        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            spacing: 10,
            children: [
              Image.asset(
                'assets/badges/ielts-practice-scholar.png',
                width: 58,
                height: 58,
                cacheWidth: 144,
                excludeFromSemantics: true,
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 5,
                  children: [
                    Text(
                      'practiceLab.ielts.title'.tr(),
                      style: theme.textTheme.titleMedium?.copyWith(
                        color: theme.colorScheme.onSecondaryContainer,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    Text(
                      'practiceLab.ielts.subtitle'.tr(),
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: theme.colorScheme.onSecondaryContainer,
                      ),
                    ),
                  ],
                ),
              ),
              Icon(
                Icons.arrow_outward_rounded,
                size: 20,
                color: theme.colorScheme.onSecondaryContainer,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
