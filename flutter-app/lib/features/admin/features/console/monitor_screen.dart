import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import '../../core/network/api_client.dart';
import '../../shared/admin_labels.dart';
import '../../shared/widgets/admin_async_body.dart';
import '../../shared/widgets/admin_page.dart';
import '../system/data/system_models.dart';
import '../system/presentation/widgets/system_widgets.dart';

enum MonitorMode { chat, models, database }

const _ai = '/admin/ai-proxy/monitoring';

class MonitorScreen extends StatefulWidget {
  const MonitorScreen(this.mode, {super.key, this.api});
  final MonitorMode mode;
  final ApiClient? api;
  @override
  State<MonitorScreen> createState() => _MonitorState();
}

class _MonitorState extends State<MonitorScreen> {
  String _window = '24h';
  int _revision = 0;
  @override
  Widget build(BuildContext context) {
    final chat = widget.mode == MonitorMode.chat;
    final tabs = switch (widget.mode) {
      MonitorMode.chat => {
        'chat': '$_ai/chat',
        'spool': '$_ai/observation-spool',
        'pool': '$_ai/llm-keys',
      },
      MonitorMode.models => {
        'models': '$_ai/dashboard',
        'pool': '$_ai/llm-keys',
      },
      MonitorMode.database => {
        'database': '/admin/monitoring/db-stats',
        'system': '/admin/system-info',
        'spool': '$_ai/observation-spool',
      },
    };
    return DefaultTabController(
      length: tabs.length,
      child: AdminPage(
        title: ('adminDesk.${chat ? 'aiMonitoring' : widget.mode.name}').tr(),
        actions: [
          IconButton(
            onPressed: () => setState(() => _revision++),
            tooltip: 'adminGrowth.common.refresh'.tr(),
            icon: const Icon(Icons.refresh),
          ),
        ],
        bottom: TabBar(
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          tabs: [
            for (final key in tabs.keys) Tab(text: ('adminDesk.$key').tr()),
          ],
        ),
        body: TabBarView(
          children: [
            for (final entry in tabs.entries)
              Column(
                children: [
                  if (entry.key == 'chat')
                    Padding(
                      padding: const EdgeInsets.all(12),
                      child: SegmentedButton<String>(
                        showSelectedIcon: false,
                        segments: [
                          for (final period in ['1h', '24h', '7d'])
                            ButtonSegment(value: period, label: Text(period)),
                        ],
                        selected: {_window},
                        onSelectionChanged: (v) =>
                            setState(() => _window = v.first),
                      ),
                    ),
                  Expanded(
                    child: AdminAsyncBody<JsonSnapshot>(
                      key: ValueKey((
                        entry.value,
                        _revision,
                        entry.key == 'chat' ? _window : '',
                      )),
                      load: () async => JsonSnapshot.from(
                        await (widget.api ?? ApiClient.instance).getData(
                          entry.value,
                          params: entry.key == 'chat'
                              ? {'window': _window}
                              : null,
                        ),
                      ),
                      builder: (_, snapshot) => ReportBody(snapshot.raw),
                    ),
                  ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class ReportBody extends StatelessWidget {
  const ReportBody(this.values, {super.key});
  final Map<String, dynamic> values;
  @override
  Widget build(BuildContext context) {
    final groups = values.entries.where(
      (e) => e.value is Map || e.value is List,
    );
    final metrics = values.entries.where(
      (e) => e.value is! Map && e.value is! List,
    );
    return ListView(
      padding: const EdgeInsets.all(16),
      physics: const AlwaysScrollableScrollPhysics(),
      children: [
        if (values.isEmpty) Text('common.noData'.tr()),
        if (metrics.isNotEmpty)
          SystemSection(
            title: 'admin.sys.analytics.overview'.tr(),
            child: Column(
              children: [
                for (final e in metrics)
                  KeyValueRow(
                    label: adminLabel(e.key),
                    value: _value(e.key, e.value),
                  ),
              ],
            ),
          ),
        for (final entry in groups)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: _Group(entry.key, entry.value),
          ),
      ],
    );
  }
}

String _value(String key, dynamic value) {
  if (value is num && (key.endsWith('_rate') || key == 'share')) {
    return '${(value * 100).toStringAsFixed(1)}%';
  }
  return adminValue(value);
}

class _Group extends StatefulWidget {
  const _Group(this.label, this.data);
  final String label;
  final dynamic data;
  @override
  State<_Group> createState() => _GroupState();
}

class _GroupState extends State<_Group> {
  int _limit = 12;
  @override
  Widget build(BuildContext context) {
    final data = widget.data;
    final entries = data is List ? data.asMap().entries : (data as Map).entries;
    return Card(
      margin: EdgeInsets.zero,
      child: ExpansionTile(
        title: Text(adminLabel(widget.label)),
        subtitle: data is List ? Text('${data.length}') : null,
        childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
        children: [
          if (entries.isEmpty) Text('common.noData'.tr()),
          for (final e in entries.take(_limit))
            if (e.value is Map || e.value is List)
              _Group(e.key is int ? '#${e.key + 1}' : e.key.toString(), e.value)
            else
              KeyValueRow(
                label: adminLabel(e.key.toString()),
                value: _value(e.key.toString(), e.value),
              ),
          if (entries.length > _limit)
            TextButton(
              onPressed: () => setState(() => _limit += 12),
              child: Text('adminDesk.more'.tr()),
            ),
        ],
      ),
    );
  }
}
