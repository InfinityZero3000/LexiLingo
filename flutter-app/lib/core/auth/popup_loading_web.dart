import 'dart:js_interop';

@JS('lexilingoWatchAuthPopupClosure')
external JSFunction? get _watch;

/// Only releases UI loading; Firebase still owns completion and cancellation.
void Function() watchAuthPopupClosure(void Function() onClosed) {
  final watch = _watch;
  if (watch == null) return () {};
  final stop = watch.callAsFunction(null, onClosed.toJS) as JSFunction;
  return () => stop.callAsFunction();
}
