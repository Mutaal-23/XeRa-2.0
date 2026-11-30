import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:xera/app_state.dart';
import 'package:xera/main.dart';
import 'package:xera/models.dart';

Future<void> _sendJson(
  HttpResponse response,
  Object body, {
  int status = 200,
}) async {
  response.statusCode = status;
  response.headers.contentType = ContentType.json;
  response.write(jsonEncode(body));
  await response.close();
}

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
    // The binding installs a mock HttpClient that answers every request with
    // 400. The local HttpServer tests below need a real client.
    HttpOverrides.global = null;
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

  test('changing servers never forwards the previous bearer token', () async {
    SharedPreferences.setMockInitialValues(<String, Object>{
      'xera.api_token': 'server-a-token',
    });
    final state = await AppState.create();
    try {
      expect(state.hasApiToken, isTrue);
      await state.saveConnection(baseUrl: 'http://127.0.0.1:9');
      expect(state.hasApiToken, isFalse);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('xera.api_token'), isNull);
    } finally {
      state.api.close();
    }
  });

  test('an auth-required bootstrap never opens a chat', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final paths = <String>[];
    server.listen((request) async {
      paths.add(request.uri.path);
      if (request.uri.path == '/api/v1/auth/status') {
        await _sendJson(
          request.response,
          <String, dynamic>{'required': true, 'authenticated': false},
        );
      } else {
        await _sendJson(
          request.response,
          <String, dynamic>{'detail': 'unauthorized'},
          status: 401,
        );
      }
    });
    SharedPreferences.setMockInitialValues(<String, Object>{
      'xera.base_url': 'http://127.0.0.1:${server.port}',
    });
    final state = await AppState.create();
    try {
      await state.bootstrap();
      expect(state.ready, isTrue);
      expect(state.authRequired, isTrue);
      expect(state.authenticated, isFalse);
      expect(state.authBlocked, isTrue);
      expect(state.sessionId, isNull);
      // No /sessions, /turns or /approvals calls that would only 401.
      expect(paths, <String>['/api/v1/auth/status']);
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('saving a token persists it and restores chat; clearing removes it',
      () async {
    const token = 'local-test-token';
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      final auth = request.headers.value(HttpHeaders.authorizationHeader);
      final authorized = auth == 'Bearer $token';
      final path = request.uri.path;
      if (path == '/api/v1/auth/status') {
        await _sendJson(request.response, <String, dynamic>{
          'required': true,
          'authenticated': authorized,
        });
      } else if (path == '/api/v1/sessions' && request.method == 'POST') {
        if (!authorized) {
          await _sendJson(
              request.response, <String, dynamic>{'detail': 'unauthorized'},
              status: 401);
        } else {
          await _sendJson(
              request.response, <String, dynamic>{'session_id': 's1'});
        }
      } else if (path == '/api/v1/sessions') {
        await _sendJson(request.response, <String, dynamic>{'sessions': []});
      } else if (path == '/api/v1/sessions/last/flutter') {
        await _sendJson(request.response, <String, dynamic>{});
      } else if (path == '/api/v1/approvals') {
        await _sendJson(request.response, <String, dynamic>{'approvals': []});
      } else if (path == '/api/v1/reminders/due') {
        await _sendJson(request.response, <String, dynamic>{'reminders': []});
      } else {
        await _sendJson(request.response, <String, dynamic>{});
      }
    });
    SharedPreferences.setMockInitialValues(<String, Object>{});
    final state = await AppState.create();
    try {
      // The default remote base is never contacted: the new base and token are
      // applied before the first status check.
      await state.saveConnection(
        baseUrl: 'http://127.0.0.1:${server.port}',
        token: token,
      );
      expect(state.authenticated, isTrue);
      expect(state.authBlocked, isFalse);
      expect(state.hasApiToken, isTrue);
      expect(state.sessionId, 's1');

      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('xera.api_token'), token);

      await state.clearApiToken();
      expect(state.hasApiToken, isFalse);
      expect(prefs.getString('xera.api_token'), isNull);
      expect(state.authBlocked, isTrue);
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('a rejected token never appears in state.error', () async {
    const token = 'state-secret-token';
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      if (request.uri.path == '/api/v1/auth/status') {
        await _sendJson(
          request.response,
          <String, dynamic>{'required': true, 'authenticated': true},
        );
      } else {
        await _sendJson(
          request.response,
          <String, dynamic>{
            'detail': 'rejected token $token for this server',
          },
          status: 401,
        );
      }
    });
    SharedPreferences.setMockInitialValues(<String, Object>{
      'xera.base_url': 'http://127.0.0.1:${server.port}',
      'xera.api_token': token,
    });
    final state = await AppState.create();
    try {
      await state.bootstrap();
      expect(state.authBlocked, isTrue);
      expect(state.error, isNotNull);
      expect(state.error, isNot(contains(token)));
      expect(state.error, contains('[redacted]'));
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });
}
