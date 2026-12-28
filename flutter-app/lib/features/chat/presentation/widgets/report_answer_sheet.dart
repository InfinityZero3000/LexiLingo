import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/http_status.dart';
import 'package:lexilingo_app/core/services/ai_answer_report_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/app_text_field.dart';
import 'package:lexilingo_app/core/widgets/tap_target.dart';

/// The flag on an AI message. It opens a sheet that asks what was wrong.
class ReportAnswerButton extends StatelessWidget {
  const ReportAnswerButton({
    super.key,
    required this.source,
    required this.messageId,
    required this.question,
    required this.answer,
  });

  final String source;
  final String messageId;
  final String question;
  final String answer;

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: 'aiReport.action'.tr(),
    child: Tooltip(
      message: 'aiReport.action'.tr(),
      excludeFromSemantics: true,
      child: TapTarget(
        onTap: () => showModalBottomSheet<void>(
          context: context,
          isScrollControlled: true,
          useSafeArea: true,
          showDragHandle: true,
          builder: (_) => ReportAnswerSheet(target: this),
        ),
        child: Icon(
          Icons.outlined_flag_rounded,
          size: 16,
          color: Theme.of(context).colorScheme.onSurfaceVariant,
        ),
      ),
    ),
  );
}

class ReportAnswerSheet extends StatefulWidget {
  const ReportAnswerSheet({super.key, required this.target, this.service});

  final ReportAnswerButton target;
  final AiAnswerReportService? service;

  @override
  State<ReportAnswerSheet> createState() => _ReportAnswerSheetState();
}

class _ReportAnswerSheetState extends State<ReportAnswerSheet> {
  final _note = TextEditingController();
  AiReportReason? _reason;
  bool _sending = false;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final reason = _reason;
    if (reason == null || _sending) return;
    setState(() => _sending = true);
    try {
      await (widget.service ?? sl<AiAnswerReportService>()).report(
        source: widget.target.source,
        messageId: widget.target.messageId,
        question: widget.target.question,
        answer: widget.target.answer,
        reason: reason,
        note: _note.text,
      );
      AppNotifier.success('aiReport.sent'.tr());
      if (mounted) Navigator.pop(context);
    } catch (e) {
      AppNotifier.error(
        (httpStatusOf(e) == 429 ? 'aiReport.limit' : 'aiReport.failed').tr(),
      );
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(
        AppSpacing.lg,
        0,
        AppSpacing.lg,
        AppSpacing.lg + MediaQuery.viewInsetsOf(context).bottom,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('aiReport.title'.tr(), style: text.titleLarge),
          const SizedBox(height: AppSpacing.xs),
          Text('aiReport.privacy'.tr(), style: text.bodyMedium),
          const SizedBox(height: AppSpacing.md),
          RadioGroup<AiReportReason>(
            groupValue: _reason,
            onChanged: (value) {
              if (!_sending) setState(() => _reason = value);
            },
            child: Column(
              children: [
                for (final reason in AiReportReason.values)
                  RadioListTile<AiReportReason>(
                    contentPadding: EdgeInsets.zero,
                    value: reason,
                    title: Text('aiReport.reason.${reason.name}'.tr()),
                  ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          AppTextField(
            controller: _note,
            label: 'aiReport.note'.tr(),
            maxLength: 500,
            maxLines: 3,
          ),
          const SizedBox(height: AppSpacing.lg),
          FilledButton(
            onPressed: _reason == null || _sending ? null : _send,
            child: Text((_sending ? 'aiReport.sending' : 'aiReport.send').tr()),
          ),
        ],
      ),
    );
  }
}
