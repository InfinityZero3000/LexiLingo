import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/admin/features/auth/data/auth_repository.dart';
import 'package:lexilingo_app/features/admin/features/auth/presentation/auth_provider.dart';

class _Accounts extends Fake implements AuthRepository {
  _Accounts(this.level);
  final int level;
  @override
  Future<AdminUser?> getMe() async =>
      AdminUser.fromJson({'id': 'actor', 'role_level': level});
}

Future<AuthProvider> testAdminActor({required int level}) async {
  final actor = AuthProvider(repository: _Accounts(level));
  await actor.init();
  addTearDown(actor.dispose);
  return actor;
}
