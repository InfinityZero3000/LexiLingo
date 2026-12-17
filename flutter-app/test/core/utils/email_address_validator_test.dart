import 'package:easy_localization/easy_localization.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/utils/email_address_validator.dart';

void main() {
  setUp(() => EasyLocalization.logger.enableLevels = []);

  test('empty input asks for an email rather than guessing an address', () {
    for (final value in [null, '', '   ']) {
      expect(
        EmailAddressValidator.validate(value)?.resolve(),
        'auth.pleaseEnterEmail',
      );
    }
  });

  for (final email in [
    'learnergmail.com',
    'learner@@gmail.com',
    '@gmail.com',
    'learner@',
    'learner@gmail',
    'learner@.com',
    'learner@gmail.',
    'learner@gma il.com',
    'learner @gmail.com',
    'learner@gmail..com',
    'learner@-gmail.com',
    'learner@gmail-.com',
    'learner@gmail.c',
    'learner@gmail.123',
    '.learner@gmail.com',
    'learner.@gmail.com',
    'learn..er@gmail.com',
    'learner@bad_domain.com',
  ]) {
    test('rejects malformed address $email', () {
      expect(
        EmailAddressValidator.validate(email)?.resolve(),
        'auth.emailFormatError',
      );
    });
  }

  test('gmail.con reproduction suggests the correct complete address', () {
    const typed = 'nhthang.dev@gmail.con';
    expect(
      EmailAddressValidator.suggestedAddress(typed),
      'nhthang.dev@gmail.com',
    );
    expect(
      EmailAddressValidator.validate(typed)?.resolve(),
      'auth.emailDomainTypo',
    );
  });

  for (final provider in [
    'gmail',
    'hotmail',
    'outlook',
    'yahoo',
    'icloud',
    'live',
  ]) {
    for (final suffix in ['con', 'cmo']) {
      test('suggests .com for common $provider.$suffix typo', () {
        final typed = 'learner@$provider.$suffix';
        expect(
          EmailAddressValidator.suggestedAddress(typed),
          'learner@$provider.com',
        );
        expect(EmailAddressValidator.validate(typed), isNotNull);
      });
    }
  }

  for (final email in [
    'learner@gmail.com',
    'learner+courses@gmail.com',
    'first.last@college.edu.vn',
    'learner@charity.org',
    'learner@startup.io',
    'learner@history.museum',
    'learner@team.company',
    'learner@dept.example.co.uk',
  ]) {
    test('accepts valid address without a domain whitelist: $email', () {
      expect(EmailAddressValidator.validate(email), isNull);
      expect(EmailAddressValidator.suggestedAddress(email), isNull);
    });
  }

  test(
    'suggestion matches domain case-insensitively and preserves the local part',
    () {
      expect(
        EmailAddressValidator.suggestedAddress('  Learner+Courses@GMAIL.CON  '),
        'Learner+Courses@gmail.com',
      );
    },
  );

  test('rejects oversized local and domain labels', () {
    expect(EmailAddressValidator.validate('${'a' * 65}@gmail.com'), isNotNull);
    expect(
      EmailAddressValidator.validate('learner@${'a' * 64}.com'),
      isNotNull,
    );
  });
}
