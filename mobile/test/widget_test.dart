import 'package:flutter_test/flutter_test.dart';
import 'package:xera/app_state.dart';
import 'package:xera/main.dart';

void main() {
  test('XeRa app entrypoint exists', () {
    expect(XeRaApp, isA<Type>());
  });

  test('speech strips presentation-only stage directions', () {
    expect(
        spokenText('(soft smile.)\n\nI missed you too.'), 'I missed you too.');
    expect(spokenText('*go cold. now.* Not a chance.'), 'Not a chance.');
  });
}
