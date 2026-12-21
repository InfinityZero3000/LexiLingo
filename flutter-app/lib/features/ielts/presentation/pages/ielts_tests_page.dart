import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../../../core/di/service_locator.dart';
import '../../domain/entities/ielts_entities.dart';
import '../providers/ielts_provider.dart';
import '../widgets/ielts_preview_sheet.dart';
import 'ielts_sitting_page.dart';
import 'ielts_result_page.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

class IeltsTestsPage extends StatelessWidget {
  const IeltsTestsPage({super.key});

  @override
  Widget build(BuildContext context) {
    return ChangeNotifierProvider<IeltsProvider>(
      create: (_) => sl<IeltsProvider>()
        ..loadTests()
        ..loadHistory(),
      child: const _IeltsTestsView(),
    );
  }
}

class _IeltsTestsView extends StatelessWidget {
  const _IeltsTestsView();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final provider = context.watch<IeltsProvider>();

    final colors = theme.colorScheme;
    Future<void> refresh() async {
      await Future.wait([provider.loadTests(), provider.loadHistory()]);
    }

    // The page context survives a resize while a modal or sitting is open.
    Widget card(IeltsTestSummary test) =>
        _TestCard(test: test, onTap: () => _TestCard.preview(context, test));
    final recent = provider.history.take(3);
    final history = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: Row(
            children: [
              Icon(Icons.history_rounded, color: colors.primary),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'ielts.yourResults'.tr(),
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ],
          ),
        ),
        for (final attempt in recent)
          _HistoryTile(
            attempt: attempt,
            onOpen: (title) =>
                _HistoryTile.openAttempt(context, attempt, title),
          ),
      ],
    );
    return Scaffold(
      appBar: AppBar(
        title: Text(
          'ielts.testsTitle'.tr(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          IconButton(
            tooltip: 'ielts.refresh'.tr(),
            onPressed: provider.isLoading ? null : refresh,
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: LayoutBuilder(
          builder: (context, box) {
            final wide =
                box.maxWidth >= 960 &&
                box.maxHeight >= 450 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22;
            final split =
                wide && provider.tests.isNotEmpty && recent.isNotEmpty;
            final grid = wide && !split && provider.tests.length > 1;
            final catalog = Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Material(
                  color: colors.primaryContainer,
                  borderRadius: BorderRadius.circular(20),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Row(
                      children: [
                        Image.asset(
                          'assets/badges/ielts-practice-regular.png',
                          width: wide ? 72 : 50,
                          height: wide ? 72 : 50,
                          excludeFromSemantics: true,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            'ielts.availableTests'.tr(),
                            style: theme.textTheme.titleLarge?.copyWith(
                              color: colors.onPrimaryContainer,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                        if (provider.tests.isNotEmpty)
                          Text(
                            '${provider.tests.length}',
                            style: theme.textTheme.headlineMedium?.copyWith(
                              color: colors.onPrimaryContainer,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 14),
                if (provider.tests.isEmpty &&
                    !provider.isLoading &&
                    provider.error == null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 36),
                    child: Text(
                      'ielts.noTests'.tr(),
                      textAlign: TextAlign.center,
                    ),
                  ),
                if (grid)
                  LayoutBuilder(
                    builder: (context, width) => Wrap(
                      spacing: 16,
                      children: [
                        for (final test in provider.tests)
                          SizedBox(
                            width: (width.maxWidth - 16) / 2,
                            child: card(test),
                          ),
                      ],
                    ),
                  )
                else
                  for (final test in provider.tests) card(test),
              ],
            );
            return ContentWidth(
              maxWidth: split || grid
                  ? ContentWidth.wide
                  : ContentWidth.reading,
              child: RefreshIndicator(
                onRefresh: refresh,
                child: provider.isLoading && provider.tests.isEmpty
                    ? const Center(child: CircularProgressIndicator())
                    : ListView(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.all(16),
                        children: [
                          if (provider.error != null)
                            Material(
                              color: colors.errorContainer,
                              borderRadius: BorderRadius.circular(16),
                              child: Padding(
                                padding: const EdgeInsets.all(14),
                                child: Text(
                                  provider.error!,
                                  style: TextStyle(
                                    color: colors.onErrorContainer,
                                  ),
                                ),
                              ),
                            ),
                          if (split)
                            Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Expanded(flex: 7, child: catalog),
                                const SizedBox(width: 24),
                                Expanded(flex: 4, child: history),
                              ],
                            )
                          else ...[
                            if (recent.isNotEmpty) ...[
                              history,
                              const SizedBox(height: 16),
                            ],
                            catalog,
                          ],
                        ],
                      ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _TestCard extends StatelessWidget {
  final IeltsTestSummary test;
  final VoidCallback onTap;
  const _TestCard({required this.test, required this.onTap});

  /// Opening a test used to create (or resume) a sitting straight away; show
  /// what is inside first and only start once the learner confirms.
  static Future<void> preview(
    BuildContext context,
    IeltsTestSummary test,
  ) async {
    final provider = context.read<IeltsProvider>();
    late final paper = provider.previewPaper(test.id);
    final start = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => IeltsPreviewSheet(
        test: test,
        loadPaper: () => paper,
        hasSittingInProgress: provider.hasSittingInProgress(test.id),
      ),
    );
    if (start != true || !context.mounted) return;
    await Navigator.of(
      context,
    ).push(MaterialPageRoute(builder: (_) => IeltsSittingPage(test: test)));
    if (context.mounted) await provider.loadHistory();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.md),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Wrap(
                      spacing: 12,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          test.isAcademic
                              ? 'ielts.academic'.tr()
                              : 'ielts.general'.tr(),
                          style: theme.textTheme.labelLarge?.copyWith(
                            color: theme.colorScheme.primary,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        if (test.targetBand?.isNotEmpty == true)
                          _Meta(
                            icon: Icons.flag_outlined,
                            label: 'ielts.bandValue'.tr(
                              namedArgs: {'band': test.targetBand!},
                            ),
                          ),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                test.title,
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              if (test.description != null && test.description!.isNotEmpty) ...[
                const SizedBox(height: AppSpacing.xs),
                Text(
                  test.description!,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
              ],
              const SizedBox(height: AppSpacing.md),
              Wrap(
                spacing: 16,
                runSpacing: 4,
                children: [
                  _Meta(
                    icon: Icons.help_outline,
                    label: 'ielts.previewQuestions'.tr(
                      namedArgs: {'count': '${test.questionCount}'},
                    ),
                  ),
                  _Meta(
                    icon: Icons.schedule,
                    label: 'ielts.previewMinutes'.tr(
                      namedArgs: {'count': '${test.durationMinutes}'},
                    ),
                  ),
                  if (test.sectionCount > 0)
                    _Meta(
                      icon: Icons.layers_outlined,
                      label: 'ielts.previewParts'.tr(
                        namedArgs: {'count': '${test.sectionCount}'},
                      ),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Meta extends StatelessWidget {
  final IconData icon;
  final String label;
  const _Meta({required this.icon, required this.label});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 14, color: theme.colorScheme.onSurfaceVariant),
        const SizedBox(width: AppSpacing.xs),
        Flexible(
          child: Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
        ),
      ],
    );
  }
}

class _HistoryTile extends StatelessWidget {
  final Map<String, dynamic> attempt;
  final ValueChanged<String> onOpen;
  const _HistoryTile({required this.attempt, required this.onOpen});

  static Future<void> openAttempt(
    BuildContext context,
    Map<String, dynamic> attempt,
    String title,
  ) async {
    final status = attempt['status'];

    final provider = context.read<IeltsProvider>();
    // An unfinished sitting has no bands to show, so a result page is a
    // dead end — resume it the same way the test card does, which the
    // backend keys on (user, test_id, in_progress) regardless of which
    // attempt_id this history row names.
    if (status == 'in_progress') {
      final testId = attempt['test_id']?.toString();
      if (testId == null) return;
      await Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => IeltsSittingPage(
            test: IeltsTestSummary(
              id: testId,
              title: title,
              testType: 'academic',
              skillScope: attempt['skill_scope']?.toString() ?? 'full',
            ),
          ),
        ),
      );
      if (context.mounted) await provider.loadHistory();
      return;
    }
    final id = attempt['attempt_id']?.toString();
    if (id == null) return;
    await Navigator.of(
      context,
    ).push(MaterialPageRoute(builder: (_) => IeltsResultPage(attemptId: id)));
    if (context.mounted) await provider.loadHistory();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final overall = attempt['overall_band'];
    final status = attempt['status']?.toString() ?? '';
    final title =
        attempt['test_title']?.toString() ?? 'ielts.historyDefaultTitle'.tr();

    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        title: Text(title, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle: Text(
          status == 'graded'
              ? 'ielts.historyGraded'.tr()
              : status == 'submitted'
              ? 'ielts.historyGrading'.tr()
              : 'ielts.historyInProgress'.tr(),
        ),
        trailing: overall != null
            ? Text(
                overall.toString(),
                style: theme.textTheme.titleLarge?.copyWith(
                  color: theme.colorScheme.primary,
                ),
              )
            : const Icon(Icons.chevron_right),
        onTap: () => onOpen(title),
      ),
    );
  }
}
