import 'package:dartz/dartz.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/usecase/usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocab_word.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocab_repository.dart';

/// Forgets this device's own copy of a saved word.
class RemoveWordUseCase implements UseCase<void, VocabWord> {
  final VocabRepository repository;

  RemoveWordUseCase(this.repository);

  @override
  Future<Either<Failure, void>> call(VocabWord word) =>
      repository.removeWord(word);
}
