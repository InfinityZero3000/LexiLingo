import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/storage/fresh_preferences.dart';

/// Server notifications this learner deleted that the server has not confirmed.
class NotificationPendingDeletes {
  const NotificationPendingDeletes();

  static const _key = 'notifications_pending_deletes';

  Future<Set<String>> read() async {
    final prefs = await freshPreferences();
    return {...?prefs.getStringList(await UserScopeService.scopedKey(_key))};
  }

  Future<void> add(Iterable<String> ids) =>
      _change((pending) => pending.addAll(ids));

  Future<void> remove(Iterable<String> ids) =>
      _change((pending) => pending.removeAll(ids));

  Future<void> _change(void Function(Set<String>) change) async {
    final pending = await read();
    final before = pending.length;
    change(pending);
    if (pending.length == before) return;
    final prefs = await freshPreferences();
    final key = await UserScopeService.scopedKey(_key);
    if (pending.isEmpty) {
      await prefs.remove(key);
    } else {
      await prefs.setStringList(key, pending.toList());
    }
  }
}
