import 'dart:convert';
import 'package:share_plus/share_plus.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import '../../../core/network/admin_api_error.dart';
import '../../../core/permissions/admin_permissions.dart';
import '../../auth/presentation/auth_provider.dart';
import '../../console/console_widgets.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/state/paginated_list_controller.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/paginated_list_view.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';

import '../../../shared/admin_labels.dart';
import '../../../shared/widgets/admin_error_view.dart';
import '../../system/presentation/widgets/system_widgets.dart';
import '../data/logs_repository.dart';

/// Audit trail: paged list, filtered by the action and resource that occur.
class LogsScreen extends StatefulWidget {
  LogsScreen({super.key, LogsRepository? repository})
    : repository = repository ?? LogsRepository();

  final LogsRepository repository;

  @override
  State<LogsScreen> createState() => _LogsScreenState();
}

class _LogsScreenState extends State<LogsScreen> {
  late final PaginatedListController<AuditLogEntry> _controller =
      PaginatedListController<AuditLogEntry>(
        fetcher: FunctionPageFetcher(widget.repository.fetchPage),
        pageSize: 30,
      );
  AuditFacets _facets = const AuditFacets();
  Object? _facetError;

  bool _exporting = false;

  Future<void> _filter() async {
    final filters = _controller.filters;
    final keys = ['q', 'user_id', 'resource_id'];
    Map<String, Object?>? next;
    final ok = await deskAction(
      context,
      title: 'adminDesk.filter'.tr(),
      subject: 'admin.nav.logs'.tr(),
      fields: [
        for (final key in keys)
          DeskField(
            key,
            initial: filters[key]?.toString() ?? '',
            optional: true,
            maxLength: 100,
          ),
      ],
      submit: (values) async {
        next = {...filters}
          ..removeWhere((k, _) => keys.contains(k))
          ..addAll(values);
      },
    );
    if (ok && mounted) await _controller.setFilters(next!);
  }

  Future<void> _dates() async {
    final today = DateTime.now();
    final chosen = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2000),
      lastDate: today,
    );
    if (!mounted || chosen == null) return;
    final end = chosen.end;
    await _controller.setFilters({
      ..._controller.filters,
      'date_from': chosen.start.toUtc().toIso8601String(),
      'date_to': DateTime(
        end.year,
        end.month,
        end.day + 1,
      ).subtract(const Duration(microseconds: 1)).toUtc().toIso8601String(),
    });
  }

  Future<void> _export(BuildContext button) async {
    if (_exporting) return;
    final auth = context.read<AuthProvider?>();
    final actor = auth?.user?.id;
    bool allowed() =>
        mounted &&
        actor != null &&
        context.read<AuthProvider?>()?.user?.id == actor &&
        context.read<AuthProvider?>()?.isAuthenticated == true &&
        context.read<AdminPermissions>().can('rbac:read');
    if (!allowed()) return;
    final render = button.findRenderObject() as RenderBox;
    final anchor = render.localToGlobal(Offset.zero) & render.size;
    final filters = Map<String, Object?>.of(_controller.filters);
    setState(() => _exporting = true);
    try {
      final csv = await widget.repository.exportCsv(filters);
      if (!allowed() || !mounted || ModalRoute.of(context)?.isCurrent != true) {
        return;
      }
      final file = XFile.fromData(
        utf8.encode(csv),
        mimeType: 'text/csv',
        name: 'audit-logs.csv',
      );
      await SharePlus.instance.share(
        ShareParams(
          files: [file],
          fileNameOverrides: const ['audit-logs.csv'],
          sharePositionOrigin: anchor,
        ),
      );
    } catch (e) {
      if (mounted) {
        AppNotifier.local(
          context,
          AppNoticeKind.error,
          AdminApiError.from(e).message.resolve(),
        );
      }
    } finally {
      if (mounted) setState(() => _exporting = false);
    }
  }

  @override
  void initState() {
    super.initState();
    _loadFacets();
  }

  Future<void> _loadFacets() async {
    try {
      final facets = await widget.repository.facets();
      if (mounted) setState(() => _facets = facets);
    } catch (e) {
      if (mounted) setState(() => _facetError = e);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    // The list cannot be read without rbac:read, so a refused facet call is the
    // whole screen's answer rather than an empty filter bar.
    if (_facetError != null && _facets.actions.isEmpty) {
      return SystemPage(
        title: 'admin.nav.logs'.tr(),
        body: AdminErrorView(
          error: _facetError!,
          onRetry: () {
            setState(() => _facetError = null);
            _loadFacets();
          },
        ),
      );
    }
    return SystemPage(
      title: 'admin.nav.logs'.tr(),
      actions: [
        IconButton(
          tooltip: 'adminDesk.filter'.tr(),
          icon: const Icon(Icons.tune),
          onPressed: _filter,
        ),
        IconButton(
          tooltip: 'adminDesk.period'.tr(),
          icon: const Icon(Icons.date_range_outlined),
          onPressed: _dates,
        ),
        if (context.watch<AdminPermissions?>()?.can('rbac:read') == true)
          Builder(
            builder: (button) => IconButton(
              tooltip: 'adminDesk.csv'.tr(),
              icon: const Icon(Icons.ios_share_outlined),
              onPressed: _exporting ? null : () => _export(button),
            ),
          ),
      ],
      body: ListenableBuilder(
        listenable: _controller,
        builder: (context, _) {
          final action = _controller.filters['action'] as String?;
          final resource = _controller.filters['resource_type'] as String?;
          return PaginatedListView<AuditLogEntry>(
            controller: _controller,
            emptyTitle: 'admin.sys.audit.empty'.tr(),
            emptyIcon: Icons.manage_search_outlined,
            padding: const EdgeInsets.only(bottom: AppSpacing.xxl),
            header: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: AppSpacing.md),
                if (_controller.filters.keys.any(
                  (k) => !['action', 'resource_type'].contains(k),
                ))
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: Wrap(
                      spacing: 6,
                      children: [
                        for (final entry in _controller.filters.entries)
                          if (![
                                'action',
                                'resource_type',
                              ].contains(entry.key) &&
                              entry.value != null)
                            InputChip(
                              label: Text(
                                "${'adminDesk.${entry.key}'.tr()} · ${entry.key.startsWith('date_') ? formatAdminDate(entry.value.toString()) : entry.value}",
                                overflow: TextOverflow.ellipsis,
                              ),
                              onDeleted: () =>
                                  _controller.setFilter(entry.key, null),
                            ),
                      ],
                    ),
                  ),
                FilterChipBar<String>(
                  options: [
                    for (final a in _facets.actions)
                      FilterOption(value: a, label: adminLabel(a)),
                  ],
                  selected: action,
                  allowClear: true,
                  onSelected: (v) => _controller.setFilter('action', v),
                ),
                const SizedBox(height: AppSpacing.sm),
                FilterChipBar<String>(
                  options: [
                    for (final r in _facets.resourceTypes)
                      FilterOption(value: r, label: adminLabel(r)),
                  ],
                  selected: resource,
                  allowClear: true,
                  onSelected: (v) => _controller.setFilter('resource_type', v),
                ),
                const SizedBox(height: AppSpacing.md),
              ],
            ),
            itemBuilder: (context, log, _) => _LogTile(log: log),
          );
        },
      ),
    );
  }
}

class _LogTile extends StatelessWidget {
  const _LogTile({required this.log});

  final AuditLogEntry log;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
    );
    return Container(
      margin: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.xs,
      ),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: AppRadius.lgAll,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(
                  '${adminLabel(log.action)} · ${adminLabel(log.resourceType)}',
                  style: theme.textTheme.titleSmall,
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Text(formatAdminDateTime(log.createdAt), style: muted),
            ],
          ),
          if (log.resourceId != null)
            Text(
              log.resourceId!,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: muted,
            ),
          if (log.details != null && log.details!.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: Text(
                adminDetails(log.details!),
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.bodySmall,
              ),
            ),
        ],
      ),
    );
  }
}
