import 'dart:convert';
import 'dart:io';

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
}
