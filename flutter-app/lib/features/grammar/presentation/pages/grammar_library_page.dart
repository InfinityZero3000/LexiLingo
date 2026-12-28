import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/navigation/learner_route.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/core/widgets/debounced_search_field.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';
import 'package:lexilingo_app/core/widgets/paginated_list_view.dart';
import 'package:lexilingo_app/features/grammar/data/grammar_remote_datasource.dart';
import 'package:lexilingo_app/features/grammar/domain/grammar_lesson.dart';
import 'package:lexilingo_app/features/grammar/presentation/pages/grammar_lesson_page.dart';

class GrammarLibraryPage extends StatefulWidget {
  const GrammarLibraryPage({super.key, this.source});

  final GrammarRemoteDataSource? source;

  @override
  State<GrammarLibraryPage> createState() => _GrammarLibraryPageState();
}

class _GrammarLibraryPageState extends State<GrammarLibraryPage> {
  late final _source =
      widget.source ?? GrammarRemoteDataSource(sl<ApiClient>());
  late final _lessons = PaginatedListController<GrammarLessonSummary>(
    pageSize: 30,
    fetcher: FunctionPageFetcher((request, filters) async {
      final result = await _source.list(
        request,
        level: filters['level'] as String?,
        query: filters['q'] as String? ?? '',
      );
      if (mounted) setState(() => _levels = result.levels);
      return result.page;
    }),
  );
  List<String> _levels = const [];
  String? _level;

  @override
  void dispose() {
    _lessons.dispose();
    super.dispose();
  }

  void _pick(String? level) {
    setState(() => _level = level);
    _lessons.setFilter('level', level);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      leading: const AppBackButton(),
      title: Text('grammarLibrary.title'.tr()),
    ),
    body: SafeArea(
      top: false,
      child: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.sm,
                AppSpacing.lg,
                AppSpacing.sm,
              ),
              child: DebouncedSearchField(
                hint: 'grammarLibrary.searchHint'.tr(),
                onChanged: (text) =>
                    _lessons.setFilter('q', text.trim().isEmpty ? null : text),
              ),
            ),
            if (_levels.length > 1)
              FilterChipBar<String>(
                options: [
                  FilterOption(
                    value: '',
                    label: 'grammarLibrary.allLevels'.tr(),
                  ),
                  for (final level in _levels)
                    FilterOption(value: level, label: level),
                ],
                selected: _level ?? '',
                onSelected: (level) =>
                    _pick(level == null || level.isEmpty ? null : level),
              ),
            Expanded(
              child: PaginatedListView<GrammarLessonSummary>(
                controller: _lessons,
                emptyIcon: Icons.menu_book_rounded,
                emptyTitle: 'grammarLibrary.emptyTitle'.tr(),
                emptyDescription: _level == null && _lessons.filters.isEmpty
                    ? null
                    : 'grammarLibrary.emptyDescription'.tr(),
                separatorBuilder: (_, _) =>
                    const SizedBox(height: AppSpacing.md),
                itemBuilder: (context, lesson, _) => _LessonTile(
                  lesson: lesson,
                  onTap: () => LearnerRoute.push<void>(
                    context,
                    (_) => GrammarLessonPage(lesson: lesson, source: _source),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

class _LessonTile extends StatelessWidget {
  const _LessonTile({required this.lesson, required this.onTap});

  final GrammarLessonSummary lesson;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AppSurface(
      onTap: onTap,
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          CefrBadge(level: lesson.level, size: CefrBadgeSize.small),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  lesson.title,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                if (lesson.summary.isNotEmpty) ...[
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    lesson.summary,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Icon(
            Icons.chevron_right_rounded,
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ],
      ),
    );
  }
}
