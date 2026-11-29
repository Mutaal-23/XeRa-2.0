import 'package:flutter_test/flutter_test.dart';
import 'package:xera/app_state.dart';
import 'package:xera/main.dart';
import 'package:xera/models.dart';

void main() {
  test('XeRa app entrypoint exists', () {
    expect(XeRaApp, isA<Type>());
  });

  test('approvals expire without authorising a late resume', () {
    final expired = Approval(
      id: '1',
      tool: 'avatar.selfie',
      expiresAt: DateTime.now().subtract(const Duration(seconds: 1)),
    );
    expect(expired.isExpired, isTrue);
    expect(expired.isPending, isFalse);
  });

  test('speech strips presentation-only stage directions', () {
    expect(
        spokenText('(soft smile.)\n\nI missed you too.'), 'I missed you too.');
    expect(spokenText('*go cold. now.* Not a chance.'), 'Not a chance.');
  });
}
