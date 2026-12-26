import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/auth/domain/entities/user_entity.dart';
import 'package:lexilingo_app/features/auth/domain/repositories/auth_repository.dart';

class SignInWithAppleUseCase
    implements UseCase<UserEntity, SignInWithAppleParams> {
  final AuthRepository repository;

  SignInWithAppleUseCase(this.repository);

  @override
  Future<Either<Failure, UserEntity>> call(SignInWithAppleParams params) {
    return repository.loginWithApple(
      identityToken: params.identityToken,
      rawNonce: params.rawNonce,
      givenName: params.givenName,
      familyName: params.familyName,
    );
  }
}

class SignInWithAppleParams {
  final String identityToken;
  final String rawNonce;
  final String? givenName;
  final String? familyName;

  const SignInWithAppleParams({
    required this.identityToken,
    required this.rawNonce,
    this.givenName,
    this.familyName,
  });
}
