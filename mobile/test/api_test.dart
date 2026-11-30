import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:xera/api.dart';

void main() {
  test('cancelTurn posts to the server turn cancel endpoint', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final requests = <String>[];
    server.listen((request) async {
      requests.add('${request.method} ${request.uri.path}');
      // 404 means the turn already ended; Stop must not surface an error.
      request.response.statusCode = 404;
      request.response.write('{"detail":"turn is not active"}');
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}');
    try {
      await api.cancelTurn('turn-1');
      expect(requests, ['POST /api/v1/turns/turn-1/cancel']);
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('resolveApproval returns the server status, not the local guess',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    Map<String, dynamic>? body;
    server.listen((request) async {
      body = jsonDecode(await utf8.decoder.bind(request).join())
          as Map<String, dynamic>;
      request.response.headers.contentType = ContentType.json;
      request.response
          .write(jsonEncode({'approval_id': 7, 'status': 'expired'}));
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}');
    try {
      final status = await api.resolveApproval('7', false);
      expect(status, 'expired');
      expect(body?['decision'], 'deny');
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('bearer token reaches JSON, SSE and raw upload requests', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final seen = <String, String?>{};
    server.listen((request) async {
      final path = request.uri.path;
      seen[path] = request.headers.value(HttpHeaders.authorizationHeader);
      if (path == '/api/v1/turns') {
        request.response.headers.contentType =
            ContentType('text', 'event-stream');
        request.response.write('data: {"type":"done"}\n\n');
      } else if (path == '/api/v1/auth/status') {
        request.response.headers.contentType = ContentType.json;
        request.response.write('{"required":true,"authenticated":true}');
      } else {
        request.response.headers.contentType = ContentType.json;
        request.response.write('{"text":"ok","sessions":[]}');
      }
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}')
      ..setToken('secret-token');
    try {
      final status = await api.authStatus();
      expect(status.required, isTrue);
      expect(status.authenticated, isTrue);

      final events =
          await api.streamTurn(message: 'hello', agent: 'hera').toList();
      expect(events, isNotEmpty);

      final text = await api.transcribe(Uint8List.fromList(<int>[1, 2, 3]));
      expect(text, 'ok');

      await api.voices();

      expect(seen['/api/v1/auth/status'], 'Bearer secret-token');
      expect(seen['/api/v1/turns'], 'Bearer secret-token');
      expect(seen['/api/v1/speech/transcribe'], 'Bearer secret-token');
      expect(seen['/api/v1/speech/voices'], 'Bearer secret-token');
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('session cookie exchange returns only the signed cookie value',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    String? bodyToken;
    server.listen((request) async {
      bodyToken = jsonDecode(await utf8.decoder.bind(request).join())['token']
          as String;
      request.response.headers.set('set-cookie',
          'xera_session=9999999999.signature; Path=/; HttpOnly; SameSite=Strict');
      request.response.headers.contentType = ContentType.json;
      request.response.write('{"required":true,"authenticated":true}');
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}')
      ..setToken('local-test-token');
    try {
      expect(await api.createSessionCookie(), '9999999999.signature');
      expect(bodyToken, 'local-test-token');
      expect(api.authHeaders['Authorization'], 'Bearer local-test-token');
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('auth status parses the backend contract and tolerates gaps', () {
    final blocked = AuthStatus.fromJson(
        const <String, dynamic>{'required': true, 'authenticated': false});
    expect(blocked.required, isTrue);
    expect(blocked.authenticated, isFalse);
    expect(blocked.blocked, isTrue);

    final open = AuthStatus.fromJson(
        const <String, dynamic>{'required': false, 'authenticated': true});
    expect(open.blocked, isFalse);

    // Missing fields must not lock a working server.
    final sparse = AuthStatus.fromJson(const <String, dynamic>{});
    expect(sparse.blocked, isFalse);
  });

  test('clearToken removes the Authorization header', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final seen = <String?>[];
    server.listen((request) async {
      seen.add(request.headers.value(HttpHeaders.authorizationHeader));
      request.response.headers.contentType = ContentType.json;
      request.response.write('{"sessions":[]}');
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}')
      ..setToken(' secret-token ');
    try {
      await api.listSessions();
      api.clearToken();
      await api.listSessions();
      expect(seen, ['Bearer secret-token', null]);
      expect(api.hasToken, isFalse);
    } finally {
      api.close();
      await server.close(force: true);
    }
  });

  test('a rejected token is never echoed in errors', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      request.response.statusCode = 401;
      request.response.headers.contentType = ContentType.json;
      request.response
          .write('{"detail":"rejected token secret-token for this server"}');
      await request.response.close();
    });
    final api = ApiClient('http://127.0.0.1:${server.port}')
      ..setToken('secret-token');
    try {
      await api.listSessions();
      fail('a 401 must throw ApiException');
    } on ApiException catch (error) {
      expect(error.statusCode, 401);
      expect(error.message, isNot(contains('secret-token')));
      expect(error.toString(), isNot(contains('secret-token')));
      expect(error.message, contains('[redacted]'));
    } finally {
      api.close();
      await server.close(force: true);
    }
  });
}
