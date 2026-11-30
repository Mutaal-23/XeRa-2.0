import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

/// Thrown for any non-2xx backend response.
class ApiException implements Exception {
  ApiException(this.statusCode, this.message);

  final int statusCode;
  final String message;

  @override
  String toString() =>
      statusCode == 0 ? message : 'HTTP $statusCode — $message';
}

/// A single Server-Sent Event frame from the turns/resume stream.
class SseEvent {
  SseEvent(this.type, this.data);

  final String type;
  final Map<String, dynamic> data;

  String get text {
    final value =
        data['text'] ?? data['content'] ?? data['delta'] ?? data['chunk'];
    return value is String ? value : '';
  }
}

/// Override this if the backend exposes the post-approval stream elsewhere.
String resumePath(String approvalId) => '/api/v1/approvals/$approvalId/resume';

class ApiClient {
  ApiClient(this.baseUrl);

  String baseUrl;

  final http.Client _http = http.Client();

  static const Map<String, String> _jsonHeaders = {
    'Content-Type': 'application/json',
    'Accept': 'application/json',
  };

  void close() => _http.close();

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = baseUrl.replaceFirst(RegExp(r'/+$'), '');
    final uri = Uri.parse('$base$path');
    return query == null ? uri : uri.replace(queryParameters: query);
  }

  // ---------------------------------------------------------------- sessions

  Future<List<Map<String, dynamic>>> voices() async {
    final res = await _http
        .get(_uri('/api/v1/speech/voices'))
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400)
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    final decoded = jsonDecode(utf8.decode(res.bodyBytes));
    return _mapList(decoded, const ['voices', 'items', 'data']);
  }

  Future<String?> lastSession() async {
    final res = await _http
        .get(_uri('/api/v1/sessions/last/flutter'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400)
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    final decoded =
        jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
    final id = decoded['session_id'];
    return id is String && id.isNotEmpty ? id : null;
  }

  Future<String> createSession() async {
    final res = await _http
        .post(
          _uri('/api/v1/sessions'),
          headers: _jsonHeaders,
          body: jsonEncode(<String, dynamic>{'client': 'flutter'}),
        )
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
    final id = (decoded['session_id'] ?? decoded['id']).toString();
    if (id.isEmpty)
      throw ApiException(res.statusCode, 'No session id returned');
    return id;
  }

  Future<List<Map<String, dynamic>>> listSessions() async {
    final res = await _http
        .get(_uri('/api/v1/sessions'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    return _mapList(decoded, const ['sessions', 'items', 'data', 'results']);
  }

  Future<bool> sessionExists(String id) async {
    final res = await _http
        .get(_uri('/api/v1/sessions/$id/exists'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode == 404) return false;
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    try {
      final decoded = jsonDecode(utf8.decode(res.bodyBytes));
      if (decoded is Map) return decoded['exists'] == true;
    } catch (_) {
      // Treat an unreadable body as "not open".
    }
    return false;
  }

  Future<List<Map<String, dynamic>>> sessionHistory(String id) async {
    final res = await _http
        .get(_uri('/api/v1/sessions/$id/history?client=flutter'),
            headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    var messages =
        _mapList(decoded, const ['messages', 'history', 'turns', 'items']);
    if (messages.isEmpty && decoded is Map && decoded['session'] is Map) {
      messages = _mapList((decoded['session'] as Map)['messages'], const []);
    }
    return messages;
  }

  // ------------------------------------------------------------------- turns

  Stream<SseEvent> streamTurn({
    String? sessionId,
    required String message,
    required String agent,
  }) {
    return _ssePost('/api/v1/turns', <String, dynamic>{
      'text': message,
      'agent': agent,
      if (sessionId != null && sessionId.isNotEmpty) 'session_id': sessionId,
    });
  }

  Stream<SseEvent> streamResume({
    required String approvalId,
  }) {
    return _ssePost(resumePath(approvalId), const <String, dynamic>{});
  }

  Future<List<Map<String, dynamic>>> pendingApprovals() async {
    final res = await _http
        .get(_uri('/api/v1/approvals'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    return _mapList(decoded, const ['approvals', 'items', 'data']);
  }

  /// Resolve an approval and return the server's authoritative status.
  ///
  /// The status can be `approved`, `denied`, `expired` or another value when
  /// the approval was already settled, so callers must not assume success.
  Future<String> resolveApproval(String approvalId, bool approve) async {
    final res = await _http
        .post(
          _uri('/api/v1/approvals/$approvalId/resolve'),
          headers: _jsonHeaders,
          body: jsonEncode(<String, dynamic>{
            'decision': approve ? 'approve' : 'deny',
          }),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    try {
      final decoded = jsonDecode(utf8.decode(res.bodyBytes));
      if (decoded is Map && decoded['status'] is String) {
        return (decoded['status'] as String).trim().toLowerCase();
      }
    } catch (_) {
      // Fall through to the decision we sent.
    }
    return approve ? 'approved' : 'denied';
  }

  /// Ask the server to stop a turn. A turn that already ended is not an error.
  Future<void> cancelTurn(String turnId) async {
    final res = await _http
        .post(
          _uri('/api/v1/turns/${Uri.encodeComponent(turnId)}/cancel'),
          headers: _jsonHeaders,
          body: jsonEncode(<String, dynamic>{}),
        )
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400 && res.statusCode != 404) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
  }

  // ---------------------------------------------------------------- reminders

  Future<List<Map<String, dynamic>>> dueReminders() async {
    final res = await _http
        .get(_uri('/api/v1/reminders/due'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    return _mapList(decoded, const ['reminders', 'items', 'data']);
  }

  Future<void> completeReminder(String id) async {
    final res = await _http
        .post(
          _uri('/api/v1/reminders/$id/complete'),
          headers: _jsonHeaders,
          body: jsonEncode(<String, dynamic>{}),
        )
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
  }

  // ------------------------------------------------------------------ speech

  /// Raw body upload (Content-Type: audio/wav) of the recorded PCM/WAV bytes.
  Future<String> transcribe(Uint8List wavBytes) async {
    final request = http.Request('POST', _uri('/api/v1/speech/transcribe'))
      ..headers['Content-Type'] = 'audio/wav'
      ..headers['Accept'] = 'application/json'
      ..bodyBytes = wavBytes;
    final streamed =
        await _http.send(request).timeout(const Duration(seconds: 60));
    final res = await http.Response.fromStream(streamed);
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final raw = utf8.decode(res.bodyBytes, allowMalformed: true).trim();
    if (raw.isEmpty) return '';
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map) {
        final value =
            decoded['text'] ?? decoded['transcript'] ?? decoded['result'];
        if (value is String) return value.trim();
      }
      if (decoded is String) return decoded.trim();
    } catch (_) {
      // Plain-text body: fall through.
    }
    return raw;
  }

  Future<void> behaviorFact(String sessionId, String fact,
      {String agent = 'hera'}) async {
    final request =
        http.Request('POST', _uri('/api/v1/sessions/$sessionId/behavior'))
          ..headers['Content-Type'] = 'application/json'
          ..body = jsonEncode(<String, dynamic>{'fact': fact, 'agent': agent});
    final streamed =
        await _http.send(request).timeout(const Duration(seconds: 10));
    final res = await http.Response.fromStream(streamed);
    if (res.statusCode >= 400)
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
  }

  Future<Uint8List> synthesize(String text, {String? voice}) async {
    final request = http.Request('POST', _uri('/api/v1/speech/synthesize'))
      ..headers['Content-Type'] = 'application/json'
      ..headers['Accept'] = 'audio/wav, application/octet-stream'
      ..body = jsonEncode(<String, dynamic>{
        'text': text,
        if (voice != null) 'voice': voice,
        'format': 'wav',
      });
    final streamed =
        await _http.send(request).timeout(const Duration(seconds: 60));
    final res = await http.Response.fromStream(streamed);
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    return res.bodyBytes;
  }

  // ---------------------------------------------------------------- internals

  Stream<SseEvent> _ssePost(String path, Map<String, dynamic> payload) async* {
    final request = http.Request('POST', _uri(path))
      ..headers['Content-Type'] = 'application/json'
      ..headers['Accept'] = 'text/event-stream'
      ..body = jsonEncode(payload);

    final http.StreamedResponse response;
    try {
      response = await _http.send(request).timeout(const Duration(seconds: 30));
    } on TimeoutException {
      throw ApiException(0, 'Timed out connecting to $baseUrl');
    }

    if (response.statusCode >= 400) {
      final bytes = await response.stream.toBytes();
      throw ApiException(response.statusCode, _failure(bytes));
    }

    yield* _parseSse(response.stream);
  }

  Stream<SseEvent> _parseSse(http.ByteStream stream) async* {
    final buffer = StringBuffer();
    String? eventName;

    await for (final line
        in stream.transform(utf8.decoder).transform(const LineSplitter())) {
      if (line.isEmpty) {
        if (buffer.isNotEmpty) {
          yield _decode(eventName, buffer.toString());
          buffer.clear();
          eventName = null;
        }
        continue;
      }
      if (line.startsWith(':')) continue;
      if (line.startsWith('event:')) {
        eventName = line.substring(6).trim();
      } else if (line.startsWith('data:')) {
        buffer.write(line.substring(5).trimLeft());
      }
    }

    if (buffer.isNotEmpty) yield _decode(eventName, buffer.toString());
  }

  SseEvent _decode(String? eventName, String raw) {
    final trimmed = raw.trim();
    if (trimmed == '[DONE]') return SseEvent('done', const <String, dynamic>{});

    var data = const <String, dynamic>{};
    try {
      final decoded = jsonDecode(trimmed);
      if (decoded is Map) {
        data = decoded.cast<String, dynamic>();
        final payload = data['payload'];
        if (payload is Map) {
          data = <String, dynamic>{
            ...data,
            ...payload.cast<String, dynamic>(),
          };
        }
      } else if (decoded is String) {
        data = <String, dynamic>{'text': decoded};
      }
    } catch (_) {
      data = <String, dynamic>{'text': trimmed};
    }

    final type =
        (data['type'] ?? data['event'] ?? eventName ?? 'message').toString();
    return SseEvent(type, data);
  }

  List<Map<String, dynamic>> _mapList(dynamic value, List<String> keys) {
    if (value is List) {
      return value
          .whereType<Map>()
          .map((e) => e.cast<String, dynamic>())
          .toList(growable: false);
    }
    if (value is Map) {
      for (final key in keys) {
        final nested = value[key];
        if (nested is List) {
          return nested
              .whereType<Map>()
              .map((e) => e.cast<String, dynamic>())
              .toList(growable: false);
        }
      }
    }
    return const <Map<String, dynamic>>[];
  }

  String _failure(Uint8List bytes) {
    final raw = utf8.decode(bytes, allowMalformed: true).trim();
    if (raw.isEmpty) return 'Request failed';
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map) {
        final detail =
            decoded['detail'] ?? decoded['error'] ?? decoded['message'];
        if (detail is String) return detail;
        if (detail != null) return detail.toString();
      }
    } catch (_) {
      // Not JSON.
    }
    return raw.length > 300 ? '${raw.substring(0, 300)}…' : raw;
  }
}
