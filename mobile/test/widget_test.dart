import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:xera/app_state.dart';
import 'package:xera/main.dart';
import 'package:xera/models.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    // The recorder plugin has no test implementation; its constructor probes
    // the platform channel. A null reply is enough for state-only tests.
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
      const MethodChannel('com.llfbandit.record/messages'),
      (call) async => null,
    );
  });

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

  test('server approval status maps without losing deny or expiry', () {
    expect(approvalStatusFrom('APPROVED'), ApprovalStatus.approved);
    expect(approvalStatusFrom('denied'), ApprovalStatus.denied);
    expect(approvalStatusFrom('expired'), ApprovalStatus.expired);
    expect(approvalStatusFrom('pending'), ApprovalStatus.pending);
    expect(approvalStatusFrom('unexpected'), isNull);
  });

  test('speech strips presentation-only stage directions', () {
    expect(
        spokenText('(soft smile.)\n\nI missed you too.'), 'I missed you too.');
    expect(spokenText('*go cold. now.* Not a chance.'), 'Not a chance.');
  });

  test('session summaries survive a cache round-trip', () {
    final encoded = encodeSessionSummaries([
      SessionSummary(
        id: 's1',
        title: 'Groceries',
        agent: 'hera',
        updatedAt: '2026-01-01T00:00:00Z',
      ),
      SessionSummary(id: 's2', title: 'Untitled chat'),
    ]);
    final decoded = decodeSessionSummaries(encoded);
    expect(decoded, hasLength(2));
    expect(decoded.first.id, 's1');
    expect(decoded.first.title, 'Groceries');
    expect(decoded.first.agent, 'hera');
    expect(decoded.first.updatedAt, '2026-01-01T00:00:00Z');
    expect(decoded.last.agent, isNull);

    expect(decodeSessionSummaries('not json'), isEmpty);
    expect(decodeSessionSummaries('[{"title":"no id"}]'), isEmpty);
    expect(decodeSessionSummaries(''), isEmpty);
  });

  test('stop settles busy state even when no server turn is known', () async {
    SharedPreferences.setMockInitialValues({});
    final state = await AppState.create();
    state.busy = true;
    state.activityLabel = 'Thinking…';
    final reply = ChatItem(id: 'r1', role: 'assistant', streaming: true);
    state.items.add(reply);

    await state.stop();

    expect(state.busy, isFalse);
    expect(state.activityLabel, isNull);
    expect(state.canStop, isFalse);
    expect(reply.streaming, isFalse);
    state.api.close();
  });

  test('switching servers drops a transcript the new server cannot open',
      () async {
    SharedPreferences.setMockInitialValues({});
    final state = await AppState.create();
    state.sessionId = 'old-session';
    state.items.add(ChatItem(id: 'u1', role: 'user', text: 'old server text'));

    // The test binding answers every HTTP request with 400, which is exactly
    // the "new server cannot open the old chat" case.
    await state.setBaseUrl('http://127.0.0.1:9');

    expect(state.sessionId, isNull);
    expect(state.items, isEmpty);
    expect(state.offline, isTrue);
    state.api.close();
  });
}
