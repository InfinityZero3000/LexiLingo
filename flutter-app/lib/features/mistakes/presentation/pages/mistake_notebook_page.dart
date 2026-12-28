import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:flutter/foundation.dart' show listEquals;
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

enum _MistakeFilter { all, unreviewed, reviewed }

class MistakeNotebookPage extends StatefulWidget {
  final MistakeNotebookRepository repository;

  const MistakeNotebookPage({
    super.key,
    this.repository = const MistakeNotebookRepository(),
  });

  @override
  State<MistakeNotebookPage> createState() => _NotebookHostState();
}

class _NotebookHostState extends State<MistakeNotebookPage> {
  _Notebook? _page;
  Locale? _locale;

  @override
  Widget build(BuildContext context) {
    final id = context.select<AuthProvider?, String?>(
      (auth) => auth?.currentUser?.id,
    );
    // Keep the mounted subtree on unrelated parent updates. A new learner
    // or repository needs a fresh state, a locale change only a rebuild.
    final key = ValueKey((id, widget.repository));
    final locale = Localizations.localeOf(context);
    if (_page?.key != key || _locale != locale) {
      _locale = locale;
      _page = _Notebook(key: key, repository: widget.repository);
    }
    return _page!;
  }
}

class _Notebook extends StatefulWidget {
  const _Notebook({super.key, required this.repository});
  final MistakeNotebookRepository repository;
  @override
  State<_Notebook> createState() => _MistakeNotebookPageState();
}

class _MistakeNotebookPageState extends State<_Notebook> {
  List<MistakeNotebookEntry> _entries = const [];
  _MistakeFilter _filter = _MistakeFilter.all;
  bool _isLoading = true;
  bool _loadFailed = false;
  int _request = 0;
  int _reviewed = 0;
  SliverChildBuilderDelegate? _allRows;
  List<MistakeNotebookEntry>? _filteredRows;
  final _pending = <String>{};
  Future<void> _writes = Future<void>.value();
  Object? _cleared;
  GlobalKey<SliverAnimatedListState> _list = GlobalKey();
  String? get _learner => context.read<AuthProvider?>()?.currentUser?.id;

  final _scroll = ScrollController();

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  void _filterBy(_MistakeFilter filter) {
    if (_filter == filter) return;
    if (_scroll.hasClients) _scroll.jumpTo(0);
    setState(() {
      _filter = filter;
      _filteredRows = null;
      _list = GlobalKey();
    });
  }

  // Keep the outgoing row in its original slot while the remaining rows
  // move up. A refresh that also changes membership starts a fresh sliver.
  void _replaceEntries(List<MistakeNotebookEntry> entries, String? marked) {
    final pending = _entries.where((e) => !e.isReviewed);
    final reviewed = {
      for (final e in entries)
        if (e.isReviewed) e.id: e,
    };
    if (entries.isEmpty || reviewed.length != entries.length) {
      _cleared = null;
    } else if (marked != null &&
        pending.any((e) => e.id == marked) &&
        pending.every((e) => reviewed.containsKey(e.id))) {
      _cleared = (marked, reviewed[marked]!.reviewCount);
    }
    final before = _filteredEntries;
    _entries = entries;
    _filteredRows = null;
    _reviewed = reviewed.length;
    _allRows = null;
    // Only animated filters need to compare membership or remove rows.
    if (_filter == _MistakeFilter.all) return;
    final after = _filteredEntries;
    final list = _list.currentState;
    final ids = after.map((e) => e.id).toList();
    if (listEquals(before.map((e) => e.id).toList(), ids)) return;
    if (list != null && !FxPolicy.reduced(context) && !FxPolicy.isLite) {
      final leaving = _filter == _MistakeFilter.unreviewed
          ? reviewed
          : {
              for (final e in entries)
                if (!e.isReviewed) e.id: e,
            };
      final remaining = [
        for (final e in before)
          if (!leaving.containsKey(e.id)) e.id,
      ];
      if (listEquals(remaining, ids)) {
        for (int i = before.length - 1; i >= 0; i--) {
          final row = leaving[before[i].id];
          if (row == null) continue;
          list.removeItem(
            i,
            (_, animation) => ExcludeSemantics(
              child: IgnorePointer(
                child: SizeTransition(
                  sizeFactor: animation.drive(
                    CurveTween(
                      curve: const Interval(0, .65, curve: Curves.easeInOut),
                    ),
                  ),
                  axisAlignment: -1,
                  child: FadeTransition(
                    opacity: animation,
                    child: _card(row, departing: true),
                  ),
                ),
              ),
            ),
            duration: const Duration(milliseconds: 380),
          );
        }
        return;
      }
    }
    _list = GlobalKey();
  }

  @override
  void initState() {
    super.initState();
    _loadEntries();
  }

  Future<void> _refresh({bool showSpinner = true}) {
    final learner = _learner;
    return _writes = _writes.then((_) async {
      if (mounted && learner == _learner) {
        await _loadEntries(showSpinner: showSpinner);
      }
    });
  }

  Future<void> _loadEntries({bool showSpinner = true}) async {
    final request = ++_request;
    final learner = _learner;
    if (showSpinner && _entries.isEmpty) setState(() => _isLoading = true);
    var failed = false;
    var entries = _entries;
    try {
      entries = await widget.repository.getEntries();
    } catch (_) {
      failed = true;
    }
    if (!mounted || request != _request || learner != _learner) return;
    if (failed &&
        entries.isNotEmpty &&
        ModalRoute.isCurrentOf(context) != false) {
      AppNotifier.error(
        'errors.loadFailed'.tr(),
        actionLabel: 'common.retry'.tr(),
        onAction: () {
          if (mounted && learner == _learner) _refresh(showSpinner: false);
        },
      );
    }
    setState(() {
      if (!failed) _replaceEntries(entries, null);
      _loadFailed = failed && entries.isEmpty;
      _isLoading = false;
    });
  }

  Future<void> _mutate(
    String id,
    Future<List<MistakeNotebookEntry>> Function(MistakeNotebookRepository)
    change, {
    bool reviewing = false,
  }) async {
    if (!_pending.add(id)) return;
    if (reviewing && _entries.length - _reviewed == 1) {
      EngagementCue.cleared.warm(context);
    }
    final auth = context.read<AuthProvider?>();
    final learner = auth?.currentUser?.id;
    final repository = widget.repository;
    // These writes update one shared local snapshot. Serialize distinct
    // rows so two taps cannot overwrite each other while reading preferences.
    final previous = _writes;
    Future<void> apply() async {
      try {
        await previous;
        // A back gesture cancels presentation, not an accepted review.
        if (learner != auth?.currentUser?.id) return;
        final List<MistakeNotebookEntry> updated;
        try {
          updated = await change(repository);
        } catch (_) {
          if (!mounted || learner != _learner) return;
          AppNotifier.error('errors.submitFailed'.tr());
          await _loadEntries(showSpinner: false);
          return;
        }
        if (!mounted || learner != _learner) return;
        setState(() => _replaceEntries(updated, reviewing ? id : null));
      } finally {
        _pending.remove(id);
      }
    }

    await (_writes = apply());
  }

  Widget _card(MistakeNotebookEntry entry, {bool departing = false}) => Padding(
    key: ValueKey(entry.id),
    padding: const EdgeInsets.only(bottom: AppSpacing.md),
    child: _MistakeCard(
      entry: entry,
      departing: departing,
      onMarkReviewed: () => _mutate(
        entry.id,
        (repo) => repo.markReviewed(entry.id),
        reviewing: true,
      ),
      onReopen: () => _mutate(entry.id, (repo) => repo.reopen(entry.id)),
      onDelete: () => _deleteEntry(entry),
    ),
  );

  Future<void> _deleteEntry(MistakeNotebookEntry entry) async {
    final learner = _learner;
    final shouldDelete = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('mistakeNotebook.deleteTitle'.tr()),
        content: Text('mistakeNotebook.deleteMessage'.tr()),
        actions: [
          TextButton(
            style: TextButton.styleFrom(
              minimumSize: const Size(kMinTapTarget, kMinTapTarget),
            ),
            onPressed: () => Navigator.of(context).pop(false),
            child: Text('common.cancel'.tr()),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: Text('mistakeNotebook.delete'.tr()),
          ),
        ],
      ),
    );
    if (!mounted || learner != _learner || shouldDelete != true) return;

    await _mutate(entry.id, (repo) => repo.delete(entry.id));
  }

  List<MistakeNotebookEntry> get _filteredEntries {
    return _filteredRows ??= switch (_filter) {
      _MistakeFilter.all => _entries,
      _MistakeFilter.unreviewed =>
        _entries.where((entry) => !entry.isReviewed).toList(growable: false),
      _MistakeFilter.reviewed =>
        _entries.where((entry) => entry.isReviewed).toList(growable: false),
    };
  }

  // Retain the index and builder while an ancestor rebuilds with unchanged
  // data. Keys keep row state attached to the same entry after a reorder.
  SliverChildBuilderDelegate _buildRows(List<MistakeNotebookEntry> rows) {
    // Flutter needs the reverse lookup only when reconciling a new list.
    late final positions = <String, int>{
      for (var i = 0; i < rows.length; i++) rows[i].id: i,
    };
    return SliverChildBuilderDelegate(
      (_, index) => _card(rows[index]),
      childCount: rows.length,
      findChildIndexCallback: (key) =>
          key is ValueKey<String> ? positions[key.value] : null,
    );
  }

  @override
  Widget build(BuildContext context) {
    final rows = _filteredEntries;
    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      appBar: AppBar(
        title: Text(
          'mistakeNotebook.title'.tr(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          IconButton(
            tooltip: 'common.refresh'.tr(),
            onPressed: () => _refresh(),
            icon: const Icon(Icons.refresh_rounded),
          ),
        ],
      ),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, box) {
            if (_isLoading) {
              return const ContentWidth(child: SkeletonRowList(leading: 40));
            }
            if (_loadFailed) return _NotebookError(onRetry: _loadEntries);
            final wide =
                box.maxWidth >= 960 &&
                box.maxHeight >= 480 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22;
            final header = _NotebookHeader(
              cleared: _cleared,
              total: _entries.length,
              unreviewed: _entries.length - _reviewed,
              reviewed: _reviewed,
              wide: wide,
            );
            final panel = Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                header,
                const SizedBox(height: 14),
                if (wide) ...[
                  for (final (filter, icon, label, count) in [
                    (
                      _MistakeFilter.all,
                      Icons.layers_outlined,
                      'mistakeNotebook.filterAll',
                      _entries.length,
                    ),
                    (
                      _MistakeFilter.unreviewed,
                      Icons.history_rounded,
                      'mistakeNotebook.filterToReview',
                      _entries.length - _reviewed,
                    ),
                    (
                      _MistakeFilter.reviewed,
                      Icons.done_all_rounded,
                      'mistakeNotebook.filterReviewed',
                      _reviewed,
                    ),
                  ])
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Material(
                        clipBehavior: Clip.antiAlias,
                        borderRadius: BorderRadius.circular(16),
                        color: _filter == filter
                            ? Theme.of(context).colorScheme.primaryContainer
                            : Theme.of(context).colorScheme.surface,
                        child: ListTile(
                          selected: _filter == filter,
                          selectedColor: Theme.of(
                            context,
                          ).colorScheme.onPrimaryContainer,
                          leading: Icon(icon),
                          title: Text(label.tr()),
                          trailing: Text(
                            '$count',
                            style: const TextStyle(fontWeight: FontWeight.w800),
                          ),
                          onTap: () => _filterBy(filter),
                        ),
                      ),
                    ),
                ] else
                  _FilterRow(selected: _filter, onChanged: _filterBy),
              ],
            );
            return ContentWidth(
              maxWidth: wide ? ContentWidth.wide : ContentWidth.reading,
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(
                    width: wide ? 350 : 0,
                    child: wide
                        ? SingleChildScrollView(
                            primary: false,
                            padding: const EdgeInsets.fromLTRB(16, 16, 4, 20),
                            child: panel,
                          )
                        : null,
                  ),
                  Expanded(
                    child: RefreshIndicator(
                      onRefresh: () => _refresh(showSpinner: false),
                      child: CustomScrollView(
                        controller: _scroll,
                        physics: const AlwaysScrollableScrollPhysics(),
                        slivers: [
                          SliverToBoxAdapter(
                            child: wide
                                ? const SizedBox(height: 16)
                                : Padding(
                                    padding: const EdgeInsets.fromLTRB(
                                      16,
                                      12,
                                      16,
                                      14,
                                    ),
                                    child: panel,
                                  ),
                          ),
                          SliverPadding(
                            padding: const EdgeInsets.symmetric(horizontal: 16),
                            sliver: _filter != _MistakeFilter.all
                                ? SliverAnimatedList(
                                    key: _list,
                                    initialItemCount: rows.length,
                                    itemBuilder: (_, index, animation) =>
                                        _card(rows[index]),
                                  )
                                : SliverList(
                                    delegate: _allRows ??= _buildRows(rows),
                                  ),
                          ),
                          if (rows.isEmpty)
                            SliverPadding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 16,
                              ),
                              sliver: SliverToBoxAdapter(
                                child: _NotebookEmptyState(
                                  hasAnyEntry: _entries.isNotEmpty,
                                ),
                              ),
                            ),
                          const SliverToBoxAdapter(child: SizedBox(height: 24)),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}

class _NotebookError extends StatelessWidget {
  const _NotebookError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.error_outline_rounded,
              size: 42,
              color: Theme.of(context).colorScheme.error,
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              'common.error'.tr(),
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: AppSpacing.lg),
            FilledButton(onPressed: onRetry, child: Text('common.retry'.tr())),
          ],
        ),
      ),
    );
  }
}

class _NotebookHeader extends StatelessWidget {
  final Object? cleared;
  final bool wide;
  const _NotebookHeader({
    required this.wide,
    required this.cleared,
    required this.total,
    required this.unreviewed,
    required this.reviewed,
  });

  final int total;
  final int unreviewed;
  final int reviewed;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);

    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              FxBurst(
                eventId: cleared,
                duration: EngagementCue.cleared.duration,
                artBuilder: EngagementCue.cleared.art,
                kind: FxPolicy.isLite ? FxKind.micro : FxKind.reward,
                tone: FxTone.success,
                child: total > 0 && unreviewed == 0
                    ? Icon(
                        Icons.task_alt_rounded,
                        size: wide ? 72 : 50,
                        color: context.status.success,
                      )
                    : Icon(
                        Icons.fact_check_outlined,
                        size: wide ? 52 : 36,
                        color: accent,
                      ),
              ),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'mistakeNotebook.heroTitle'.tr(),
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w900,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      'mistakeNotebook.heroSubtitle'.tr(),
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: AppColorRoles.textSecondary(isDark),
                        height: 1.35,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.lg),
          if (total > 0)
            LinearProgressIndicator(
              minHeight: 7,
              borderRadius: BorderRadius.circular(8),
              backgroundColor: accent.withValues(alpha: .13),
              color: accent,
              value: reviewed / total,
              semanticsLabel: 'mistakeNotebook.reviewed'.tr(),
            ),
          if (!wide) ...[
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: _HeaderMetric(
                    value: total,
                    label: 'mistakeNotebook.total'.tr(),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: _HeaderMetric(
                    value: unreviewed,
                    label: 'mistakeNotebook.toReview'.tr(),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: _HeaderMetric(
                    value: reviewed,
                    label: 'mistakeNotebook.reviewed'.tr(),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class _HeaderMetric extends StatelessWidget {
  const _HeaderMetric({required this.value, required this.label});

  final int value;
  final String label;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          FxCount(
            value: value,
            eventId: value,
            semanticLabel: '$label $value',
            builder: (context, count) => Text(
              '$count',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w900),
            ),
          ),
          const SizedBox(height: 2),
          Text(
            label,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: AppColorRoles.textSecondary(isDark),
            ),
          ),
        ],
      ),
    );
  }
}

class _FilterRow extends StatelessWidget {
  const _FilterRow({required this.selected, required this.onChanged});

  final _MistakeFilter selected;
  final ValueChanged<_MistakeFilter> onChanged;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        _FilterChipButton(
          label: 'mistakeNotebook.filterAll'.tr(),
          selected: selected == _MistakeFilter.all,
          onSelected: () => onChanged(_MistakeFilter.all),
        ),
        _FilterChipButton(
          label: 'mistakeNotebook.filterToReview'.tr(),
          selected: selected == _MistakeFilter.unreviewed,
          onSelected: () => onChanged(_MistakeFilter.unreviewed),
        ),
        _FilterChipButton(
          label: 'mistakeNotebook.filterReviewed'.tr(),
          selected: selected == _MistakeFilter.reviewed,
          onSelected: () => onChanged(_MistakeFilter.reviewed),
        ),
      ],
    );
  }
}

class _FilterChipButton extends StatelessWidget {
  const _FilterChipButton({
    required this.label,
    required this.selected,
    required this.onSelected,
  });

  final String label;
  final bool selected;
  final VoidCallback onSelected;

  @override
  Widget build(BuildContext context) {
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => onSelected(),
      labelStyle: TextStyle(
        fontWeight: FontWeight.w700,
        color: selected ? Theme.of(context).colorScheme.onPrimary : null,
      ),
      selectedColor: AppColorRoles.primary(
        Theme.of(context).brightness == Brightness.dark,
      ),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
    );
  }
}

class _NotebookEmptyState extends StatelessWidget {
  const _NotebookEmptyState({required this.hasAnyEntry});

  final bool hasAnyEntry;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Container(
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
      ),
      child: Column(
        children: [
          Icon(
            hasAnyEntry
                ? Icons.check_circle_rounded
                : Icons.auto_stories_rounded,
            size: 42,
            color: hasAnyEntry
                ? context.status.success
                : AppColorRoles.primary(isDark),
          ),
          const SizedBox(height: AppSpacing.md),
          Text(
            hasAnyEntry
                ? 'mistakeNotebook.emptyFilterTitle'.tr()
                : 'mistakeNotebook.emptyTitle'.tr(),
            textAlign: TextAlign.center,
            style: Theme.of(
              context,
            ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w900),
          ),
          const SizedBox(height: 6),
          Text(
            hasAnyEntry
                ? 'mistakeNotebook.emptyFilterSubtitle'.tr()
                : 'mistakeNotebook.emptySubtitle'.tr(),
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: AppColorRoles.textSecondary(isDark),
              height: 1.35,
            ),
          ),
        ],
      ),
    );
  }
}

class _MistakeCard extends StatelessWidget {
  const _MistakeCard({
    required this.entry,
    required this.departing,
    required this.onMarkReviewed,
    required this.onReopen,
    required this.onDelete,
  });

  final MistakeNotebookEntry entry;
  final bool departing;
  final VoidCallback onMarkReviewed;
  final VoidCallback onReopen;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final sourceLabel = _sourceLabel(entry.sourceType);
    final sourceTitle = _sourceTitle();
    final dateText = MaterialLocalizations.of(
      context,
    ).formatShortDate(entry.createdAt.toLocal());

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: entry.isReviewed
              ? context.status.success.withValues(alpha: 0.4)
              : Theme.of(
                  context,
                ).colorScheme.error.withValues(alpha: isDark ? 0.45 : 0.3),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      sourceLabel,
                      style: Theme.of(context).textTheme.labelMedium?.copyWith(
                        color: AppColorRoles.primary(isDark),
                        fontWeight: FontWeight.w900,
                      ),
                    ),
                    const SizedBox(height: 3),
                    if (sourceTitle.isNotEmpty)
                      Text(
                        sourceTitle,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: AppColorRoles.textSecondary(isDark),
                        ),
                      ),
                  ],
                ),
              ),
              Flexible(
                child: Text(
                  dateText,
                  textAlign: TextAlign.end,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    color: AppColorRoles.textSecondary(isDark),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Text(
            entry.question,
            style: Theme.of(
              context,
            ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 14),
          LayoutBuilder(
            builder: (context, box) {
              final chosen = _AnswerLine(
                icon: Icons.close_rounded,
                iconColor: Theme.of(context).colorScheme.error,
                label: 'mistakeNotebook.yourAnswer'.tr(),
                value: entry.selectedAnswer,
              );
              final correct = _AnswerLine(
                icon: Icons.check_rounded,
                iconColor: context.status.success,
                label: 'mistakeNotebook.correctAnswer'.tr(),
                value: entry.correctAnswer,
              );
              if (box.maxWidth >= 560 &&
                  MediaQuery.textScalerOf(context).scale(16) <= 22) {
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: chosen),
                    const SizedBox(width: 12),
                    Expanded(child: correct),
                  ],
                );
              }
              return Column(
                children: [chosen, const SizedBox(height: 8), correct],
              );
            },
          ),
          if (entry.explanation.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.md),
            Text(
              'mistakeNotebook.explanation'.tr(),
              style: Theme.of(
                context,
              ).textTheme.labelMedium?.copyWith(fontWeight: FontWeight.w900),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              entry.explanation,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: AppColorRoles.textSecondary(isDark),
                height: 1.35,
              ),
            ),
          ],
          const SizedBox(height: 14),
          Wrap(
            spacing: AppSpacing.sm,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              FxPop(
                animateInitial: departing,
                eventId: entry.isReviewed
                    ? (entry.id, entry.reviewCount)
                    : null,
                strength: .08,
                child: entry.isReviewed
                    ? _ReviewedPill(reviewCount: entry.reviewCount)
                    : OutlinedButton(
                        onPressed: onMarkReviewed,
                        child: Text('mistakeNotebook.markReviewed'.tr()),
                      ),
              ),
              if (entry.isReviewed && !departing)
                TextButton(
                  onPressed: onReopen,
                  child: Text('mistakeNotebook.reopen'.tr()),
                ),
              IconButton(
                tooltip: 'mistakeNotebook.delete'.tr(),
                onPressed: onDelete,
                icon: const Icon(Icons.delete_outline_rounded),
              ),
            ],
          ),
        ],
      ),
    );
  }

  String _sourceTitle() {
    final title = entry.sourceTitle;
    return switch ((entry.sourceType, title)) {
      ('topic_chat', 'topic_chat' || 'Topic Chat') =>
        'mistakeNotebook.topicChat'.tr(),
      ('lexi_chat', 'lexi_chat' || 'Lexi Chat') =>
        'mistakeNotebook.lexiChat'.tr(),
      ('book_quiz', 'book_quiz' || 'Book quiz') =>
        'mistakeNotebook.sourceBookQuiz'.tr(),
      ('news_quiz', 'news_quiz' || 'News quiz') =>
        'mistakeNotebook.sourceNewsQuiz'.tr(),
      ('game_fill_blank', 'game_fill_blank' || 'Fill in the Blank') =>
        'games.type.fillBlank.name'.tr(),
      ('game_grammar_quiz', 'game_grammar_quiz' || 'Grammar Quiz') =>
        'games.type.grammarQuiz.name'.tr(),
      ('game_grammar_quiz', _)
          when title.startsWith('game_grammar_quiz:') ||
              title.startsWith('Grammar Quiz - ') =>
        'mistakeNotebook.grammarQuizTopic'.tr(
          namedArgs: {
            'game': 'games.type.grammarQuiz.name'.tr(),
            'topic': title.startsWith('game_grammar_quiz:')
                ? title.substring('game_grammar_quiz:'.length)
                : title.substring('Grammar Quiz - '.length),
          },
        ),
      _ => title,
    };
  }

  String _sourceLabel(String sourceType) {
    return switch (sourceType) {
      'book_quiz' => 'mistakeNotebook.sourceBookQuiz'.tr(),
      'news_quiz' => 'mistakeNotebook.sourceNewsQuiz'.tr(),
      'lesson' => 'mistakeNotebook.sourceLesson'.tr(),
      'game_fill_blank' => 'mistakeNotebook.sourceFillBlank'.tr(),
      'game_grammar_quiz' => 'mistakeNotebook.sourceGrammarQuiz'.tr(),
      'topic_chat' ||
      'lexi_chat' => 'mistakeNotebook.sourceChatCorrection'.tr(),
      _ => 'mistakeNotebook.sourceQuiz'.tr(),
    };
  }
}

class _AnswerLine extends StatelessWidget {
  const _AnswerLine({
    required this.icon,
    required this.iconColor,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final Color iconColor;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Material(
      borderRadius: BorderRadius.circular(12),
      color: iconColor.withValues(alpha: isDark ? .14 : .07),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: iconColor, size: 20),
            const SizedBox(width: 8),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label,
                    style: Theme.of(context).textTheme.labelMedium?.copyWith(
                      color: AppColorRoles.textSecondary(isDark),
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    value.isEmpty ? '–' : value,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ReviewedPill extends StatelessWidget {
  const _ReviewedPill({required this.reviewCount});

  final int reviewCount;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
      decoration: BoxDecoration(
        color: context.status.success.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(AppRadius.pill),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            Icons.check_circle_rounded,
            color: context.status.success,
            size: 16,
          ),
          const SizedBox(width: 6),
          Flexible(
            child: Text(
              reviewCount > 1
                  ? 'mistakeNotebook.reviewedTimes'.tr(
                      namedArgs: {'count': '$reviewCount'},
                    )
                  : 'mistakeNotebook.reviewed'.tr(),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: context.status.success,
                fontWeight: FontWeight.w800,
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }
}
