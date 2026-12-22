import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import '../../core/network/admin_api_error.dart';

typedef RecordMap = Map<String, dynamic>;

/// A scrollable action sheet that keeps the primary action in reach even
/// with a keyboard open. Validate before submitting, retain input on failure.
class DeskField {
  const DeskField(
    this.key, {
    this.initial = '',
    this.number = false,
    this.min,
    this.max,
    this.lines = 1,
    this.optional = false,
    this.options = const [],
    this.labels = const {},
    this.minLength = 1,
    this.maxLength = 300,
  });
  final String key, initial;
  final int? min, max;
  final bool number, optional;
  final int lines, minLength, maxLength;
  final List<String> options;
  final Map<String, String> labels;

  String? validate(String input) {
    final text = input.trim();
    if (optional && text.isEmpty) return null;
    if (number) {
      final n = int.tryParse(text);
      if (n == null ||
          (min != null && n < min!) ||
          (max != null && n > max!) ||
          (key == 'delta' && n == 0)) {
        return 'adminDesk.invalidNumber'.tr();
      }
    }
    if (text.length < minLength || text.length > maxLength) {
      return 'adminDesk.length'.tr(args: ['$minLength', '$maxLength']);
    }
    return null;
  }
}

Future<bool> deskAction(
  BuildContext context, {
  required String title,
  required String subject,
  required Future<void> Function(RecordMap) submit,
  List<DeskField> fields = const [],
  bool danger = false,
  String? confirm,
  Widget? extra,
}) async =>
    await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      isDismissible: false,
      enableDrag: false,
      builder: (_) =>
          _ActionBody(title, subject, fields, submit, danger, confirm, extra),
    ) ??
    false;

class _ActionBody extends StatefulWidget {
  const _ActionBody(
    this.title,
    this.subject,
    this.fields,
    this.submit,
    this.danger,
    this.confirm,
    this.extra,
  );
  final String title, subject;
  final String? confirm;
  final bool danger;
  final Widget? extra;
  final List<DeskField> fields;
  final Future<void> Function(RecordMap) submit;
  @override
  State<_ActionBody> createState() => _ActionBodyState();
}

class _ActionBodyState extends State<_ActionBody> {
  final _form = GlobalKey<FormState>();
  final _values = <String, dynamic>{};
  bool _busy = false;
  String? _error;
  Future<void> _send() async {
    if (_busy || !_form.currentState!.validate()) return;
    _values.clear();
    _form.currentState!.save();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.submit(_values);
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e is DeskProblem
              ? e.message
              : AdminApiError.from(e).message.resolve();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return PopScope(
      canPop: !_busy,
      child: Padding(
        padding: EdgeInsets.only(
          bottom: MediaQuery.viewInsetsOf(context).bottom,
        ),
        child: SafeArea(
          top: false,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Flexible(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(20, 20, 20, 8),
                  child: Form(
                    key: _form,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(widget.title, style: theme.textTheme.titleLarge),
                        const SizedBox(height: 8),
                        Text(widget.subject, style: theme.textTheme.bodyMedium),
                        if (widget.extra != null)
                          AbsorbPointer(absorbing: _busy, child: widget.extra!),
                        for (final field in widget.fields)
                          Padding(
                            padding: const EdgeInsets.only(top: 16),
                            child: field.options.isNotEmpty
                                ? DropdownButtonFormField<String>(
                                    isExpanded: true,
                                    initialValue:
                                        field.options.contains(field.initial)
                                        ? field.initial
                                        : null,
                                    decoration: InputDecoration(
                                      labelText: ('adminDesk.${field.key}')
                                          .tr(),
                                    ),
                                    items: [
                                      for (final option in field.options)
                                        DropdownMenuItem(
                                          value: option,
                                          child: Text(
                                            field.labels[option] ?? option,
                                            overflow: TextOverflow.ellipsis,
                                          ),
                                        ),
                                    ],
                                    onChanged: _busy ? null : (_) {},
                                    validator: (v) => field.validate(v ?? ''),
                                    onSaved: (v) => _values[field.key] =
                                        field.number ? int.parse(v!) : v,
                                  )
                                : TextFormField(
                                    initialValue: field.initial,
                                    enabled: !_busy,
                                    keyboardType: field.number
                                        ? const TextInputType.numberWithOptions(
                                            signed: true,
                                          )
                                        : field.lines > 1
                                        ? TextInputType.multiline
                                        : TextInputType.text,
                                    maxLines: field.lines,
                                    validator: (v) => field.validate(v ?? ''),
                                    decoration: InputDecoration(
                                      labelText: ('adminDesk.${field.key}')
                                          .tr(),
                                      border: const OutlineInputBorder(),
                                      errorMaxLines: 3,
                                    ),
                                    onSaved: (value) {
                                      final v = value!.trim();
                                      if (v.isEmpty && field.optional) return;
                                      _values[field.key] = field.number
                                          ? int.parse(v)
                                          : v;
                                    },
                                  ),
                          ),
                        if (widget.confirm != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 16),
                            child: TextFormField(
                              enabled: !_busy,
                              autocorrect: false,
                              decoration: InputDecoration(
                                labelText: 'adminDesk.repeat'.tr(
                                  args: [widget.confirm!],
                                ),
                                helperText: widget.confirm,
                                helperMaxLines: 4,
                              ),
                              validator: (v) => v?.trim() == widget.confirm
                                  ? null
                                  : 'adminDesk.mismatch'.tr(),
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 20),
                  child: Text(
                    _error!,
                    style: TextStyle(color: theme.colorScheme.error),
                  ),
                ),
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 10, 16, 14),
                child: Row(
                  children: [
                    Expanded(
                      child: TextButton(
                        onPressed: _busy ? null : () => Navigator.pop(context),
                        child: Text(
                          MaterialLocalizations.of(context).cancelButtonLabel,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      flex: 2,
                      child: FilledButton(
                        style: FilledButton.styleFrom(
                          minimumSize: const Size(0, 48),
                          backgroundColor: widget.danger
                              ? theme.colorScheme.error
                              : null,
                          foregroundColor: widget.danger
                              ? theme.colorScheme.onError
                              : null,
                        ),
                        onPressed: _busy ? null : _send,
                        child: _busy
                            ? const AppLoader(size: 20)
                            : Text(
                                widget.title,
                                textAlign: TextAlign.center,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class DeskProblem implements Exception {
  const DeskProblem(this.message);
  final String message;
}
