import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/network/api_client.dart';
import '../../core/permissions/admin_permissions.dart';
import '../../shared/widgets/admin_async_body.dart';
import '../../shared/widgets/admin_page.dart';
import '../system/data/system_repository.dart';
import 'console_widgets.dart';

const _base = '/admin/kg/prerequisites';

class PrerequisiteScreen extends StatefulWidget {
  const PrerequisiteScreen({super.key, this.api});
  final ApiClient? api;
  @override
  State<PrerequisiteScreen> createState() => _PrerequisiteState();
}

class _PrerequisiteState extends State<PrerequisiteScreen> {
  ApiClient get _api => widget.api ?? ApiClient.instance;
  String _view = 'proposed', _query = '';
  final _search = TextEditingController();
  int _page = 1, _revision = 0;
  bool get _local => _view == 'coverage' || _view == 'file';
  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<RecordMap> _load() async {
    if (_local) {
      final data = await _api.getData(
        _view == 'file' ? '$_base/file-edges' : '$_base/coverage',
      );
      return {'items': extractList(data)};
    }
    return Map<String, dynamic>.from(
      await _api.getData(
        _base,
        params: {
          'status': _view,
          'page': _page,
          'page_size': 20,
          if (_query.isNotEmpty) 'q': _query,
        },
      ),
    );
  }

  void _check(String action) {
    if (!mounted ||
        !context.read<AdminPermissions>().can('knowledge_graph:$action')) {
      throw DeskProblem('adminDesk.denied'.tr());
    }
  }

  Future<void> _propose() async {
    final from = await _choose('prerequisite');
    if (!mounted || from == null) return;
    final to = await _choose('dependent', except: from['id']);
    if (!mounted || to == null) return;
    final ok = await deskAction(
      context,
      title: 'adminDesk.propose'.tr(),
      subject: "${from['title'] ?? from['id']} → ${to['title'] ?? to['id']}",
      fields: const [
        DeskField('rationale', minLength: 20, lines: 4, maxLength: 2000),
      ],
      submit: (fields) async {
        _check('create');
        await _api.post(
          _base,
          data: {
            ...fields,
            'prerequisite_id': from['id'],
            'dependent_id': to['id'],
          },
        );
      },
    );
    if (ok && mounted) {
      _search.clear();
      setState(() {
        _view = 'proposed';
        _query = '';
        _page = 1;
        _revision++;
      });
    }
  }

  Future<RecordMap?> _choose(String field, {String? except}) {
    String q = '';
    return showModalBottomSheet<RecordMap>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (sheet) => StatefulBuilder(
        builder: (context, update) => Padding(
          padding: EdgeInsets.only(
            bottom: MediaQuery.viewInsetsOf(context).bottom,
          ),
          child: FractionallySizedBox(
            heightFactor: .85,
            child: Column(
              children: [
                Padding(
                  padding: const EdgeInsets.all(16),
                  child: TextField(
                    textInputAction: TextInputAction.search,
                    decoration: InputDecoration(
                      prefixIcon: const Icon(Icons.search),
                      labelText: ('adminDesk.$field').tr(),
                    ),
                    onSubmitted: (v) => update(() => q = v.trim()),
                  ),
                ),
                Expanded(
                  child: AdminAsyncBody<List<Map>>(
                    key: ValueKey(q),
                    load: () async => extractList(
                      await _api.getData(
                        '$_base/concepts',
                        params: {'q': q, 'limit': 20},
                      ),
                    ),
                    builder: (_, rows) => ListView.builder(
                      physics: const AlwaysScrollableScrollPhysics(),
                      itemCount: rows.isEmpty ? 1 : rows.length,
                      itemBuilder: (_, i) {
                        if (rows.isEmpty) {
                          return ListTile(title: Text('common.noData'.tr()));
                        }
                        final row = rows[i];
                        return ListTile(
                          title: Text(row['title'] ?? row['id']),
                          subtitle: Text(
                            "${row['level'] ?? ''} · ${row['id']}",
                          ),
                          enabled: row['id'] != except,
                          onTap: () =>
                              Navigator.pop(sheet, RecordMap.from(row)),
                        );
                      },
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  String _edge(Map row) =>
      "${row['prerequisite_title'] ?? row['prerequisite_id']} → ${row['dependent_title'] ?? row['dependent_id']}";
  Future<void> _review(Map row, String action) async {
    final ok = await deskAction(
      context,
      title: ('adminDesk.$action').tr(),
      subject: _edge(row),
      danger: action != 'approve',
      fields: [
        DeskField(
          'review_note',
          optional: action == 'approve',
          minLength: action == 'approve' ? 1 : 10,
          lines: 3,
        ),
      ],
      submit: (values) async {
        _check('update');
        await _api.post(
          '$_base/${Uri.encodeComponent(row['id'])}/$action',
          data: values,
        );
      },
    );
    if (ok && mounted) setState(() => _revision++);
  }

  @override
  Widget build(BuildContext context) {
    final permissions = context.watch<AdminPermissions>();
    final colors = Theme.of(context).colorScheme;
    return AdminPage(
      title: 'adminDesk.graph'.tr(),
      actions: [
        IconButton(
          onPressed: () => setState(() => _revision++),
          icon: const Icon(Icons.refresh),
          tooltip: 'adminGrowth.common.refresh'.tr(),
        ),
      ],
      floatingActionButton: permissions.can('knowledge_graph:create')
          ? FloatingActionButton(
              tooltip: 'adminDesk.propose'.tr(),
              onPressed: _propose,
              child: const Icon(Icons.add),
            )
          : null,
      body: Column(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12),
            child: Row(
              children: [
                for (final mode in [
                  'proposed',
                  'approved',
                  'rejected',
                  'retired',
                  'file',
                  'coverage',
                ])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      selected: _view == mode,
                      label: Text(('adminDesk.$mode').tr()),
                      onSelected: (_) => setState(() {
                        _view = mode;
                        _page = 1;
                      }),
                    ),
                  ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 6, 16, 12),
            child: TextField(
              controller: _search,
              textInputAction: TextInputAction.search,
              onSubmitted: (v) => setState(() {
                _query = v.trim();
                _page = 1;
              }),
              decoration: InputDecoration(
                hintText: 'adminDesk.findEdge'.tr(),
                prefixIcon: const Icon(Icons.search),
                suffixIcon: IconButton(
                  tooltip: MaterialLocalizations.of(context).clearButtonTooltip,
                  icon: const Icon(Icons.clear),
                  onPressed: () {
                    _search.clear();
                    setState(() {
                      _query = '';
                      _page = 1;
                    });
                  },
                ),
              ),
            ),
          ),
          Expanded(
            child: AdminAsyncBody<RecordMap>(
              key: ValueKey((_view, _query, _page, _revision)),
              load: _load,
              builder: (_, data) {
                final rows = extractList(data)
                    .where(
                      (r) =>
                          !_local ||
                          r.values
                              .join(' ')
                              .toLowerCase()
                              .contains(_query.toLowerCase()),
                    )
                    .toList();
                final total = data['total'] ?? rows.length;
                return ListView.builder(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 100),
                  itemCount: rows.length + 1,
                  itemBuilder: (_, i) {
                    if (i == rows.length) {
                      return Column(
                        children: [
                          if (rows.isEmpty) Text('common.noData'.tr()),
                          if (!_local && (_page > 1 || total > 20))
                            Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                IconButton(
                                  onPressed: _page > 1
                                      ? () => setState(() => _page--)
                                      : null,
                                  icon: const Icon(Icons.chevron_left),
                                  tooltip: MaterialLocalizations.of(
                                    context,
                                  ).previousPageTooltip,
                                ),
                                Text('$_page / ${(total / 20).ceil()}'),
                                IconButton(
                                  onPressed: _page * 20 < total
                                      ? () => setState(() => _page++)
                                      : null,
                                  icon: const Icon(Icons.chevron_right),
                                  tooltip: MaterialLocalizations.of(
                                    context,
                                  ).nextPageTooltip,
                                ),
                              ],
                            ),
                        ],
                      );
                    }
                    final row = rows[i];
                    if (_view == 'coverage') {
                      return ListTile(
                        title: Text(row['title'] ?? row['id']),
                        subtitle: Text(
                          "${'adminDesk.file'.tr()} · ${row['prerequisites_file']}",
                        ),
                        trailing: Text("${row['prerequisites_approved']} ✓"),
                      );
                    }
                    return Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Text(
                              _edge(row),
                              style: Theme.of(context).textTheme.titleMedium,
                            ),
                            for (final key in [
                              'rationale',
                              'review_note',
                              'proposed_by_name',
                              'reviewed_by_name',
                            ])
                              if ((row[key] ?? '').toString().isNotEmpty)
                                Padding(
                                  padding: const EdgeInsets.only(top: 8),
                                  child: Text(
                                    "${('adminDesk.$key').tr()} · ${row[key]}",
                                  ),
                                ),
                            if (permissions.can('knowledge_graph:update'))
                              Wrap(
                                spacing: 6,
                                children: [
                                  for (final action in [
                                    if (row['status'] == 'proposed') ...[
                                      'approve',
                                      'reject',
                                    ],
                                    if (row['status'] == 'approved') 'retire',
                                  ])
                                    TextButton(
                                      style: TextButton.styleFrom(
                                        foregroundColor: action == 'approve'
                                            ? colors.onPrimaryContainer
                                            : colors.error,
                                      ),
                                      onPressed: () => _review(row, action),
                                      child: Text(('adminDesk.$action').tr()),
                                    ),
                                ],
                              ),
                          ],
                        ),
                      ),
                    );
                  },
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
