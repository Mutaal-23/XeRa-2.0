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

const String xeraSessionCookieName = 'xera_session';

/// Parsed `GET /api/v1/auth/status` response.
class AuthStatus {
  const AuthStatus({required this.required, required this.authenticated});

  /// True when the backend has `HERA_API_TOKEN` configured.
  final bool required;

  /// True when the request's bearer token (if any) was accepted.
  final bool authenticated;

  bool get blocked => required && !authenticated;

  static AuthStatus fromJson(Map<String, dynamic> json) {
    bool read(List<String> keys, bool fallback) {
      for (final key in keys) {
        final value = json[key];
        if (value is bool) return value;
      }
      return fallback;
    }

    return AuthStatus(
      // An unreadable body must not lock the user out of a working server.
      required: read(const ['required', 'auth_required'], false),
      authenticated: read(const ['authenticated', 'is_authenticated'], true),
    );
  }
}

class ApiClient {
  ApiClient(this.baseUrl);

  String baseUrl;

  final http.Client _http = http.Client();

  String? _token;

  static const Map<String, String> _baseJsonHeaders = {
    'Content-Type': 'application/json',
    'Accept': 'application/json',
  };

  /// Bearer token used for every `/api` request when configured.
  void setToken(String? token) {
    final clean = token?.trim();
    _token = clean == null || clean.isEmpty ? null : clean;
  }

  void clearToken() => _token = null;

  bool get hasToken => _token != null;

  Map<String, String> get _jsonHeaders => _authHeaders(_baseJsonHeaders);

  /// Headers for authenticated media requests such as generated images.
  Map<String, String> get authHeaders => _authHeaders();

  Map<String, String> _authHeaders([Map<String, String>? base]) {
    final headers = <String, String>{...?base};
    final token = _token;
    if (token != null) headers['Authorization'] = 'Bearer $token';
    return headers;
  }

  void close() => _http.close();

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = baseUrl.replaceFirst(RegExp(r'/+$'), '');
    final uri = Uri.parse('$base$path');
    return query == null ? uri : uri.replace(queryParameters: query);
  }

  // -------------------------------------------------------------------- auth

  /// Exchange the bearer token for the same signed cookie the web client uses.
  /// Only the cookie value is returned; it is kept in memory for the avatar
  /// WebView and never contains the raw API token.
  Future<String?> createSessionCookie() async {
    final token = _token;
    if (token == null) return null;
    final res = await _http
        .post(
          _uri('/api/v1/auth/login'),
          headers: _baseJsonHeaders,
          body: jsonEncode(<String, dynamic>{'token': token}),
        )
        .timeout(const Duration(seconds: 20));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final header = res.headers['set-cookie'] ?? '';
    for (final part in header.split(',')) {
      final pair = part.trim().split(';').first;
      if (pair.startsWith('$xeraSessionCookieName=')) {
        return pair.substring(xeraSessionCookieName.length + 1);
      }
    }
    return null;
  }

  /// Ask the backend whether a token is required and whether ours works.
  Future<AuthStatus> authStatus() async {
    final res = await _http
        .get(_uri('/api/v1/auth/status'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded =
        res.bodyBytes.isEmpty ? null : jsonDecode(utf8.decode(res.bodyBytes));
    if (decoded is Map) {
      return AuthStatus.fromJson(decoded.cast<String, dynamic>());
    }
    return const AuthStatus(required: false, authenticated: true);
  }

  // ---------------------------------------------------------------- sessions

  Future<List<Map<String, dynamic>>> voices() async {
    final res = await _http
        .get(_uri('/api/v1/speech/voices'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
    final decoded = jsonDecode(utf8.decode(res.bodyBytes));
    return _mapList(decoded, const ['voices', 'items', 'data']);
  }

  Future<String?> lastSession() async {
    final res = await _http
        .get(_uri('/api/v1/sessions/last/flutter'), headers: _jsonHeaders)
        .timeout(const Duration(seconds: 15));
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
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
    if (id.isEmpty) {
      throw ApiException(res.statusCode, 'No session id returned');
    }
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
      ..headers.addAll(_authHeaders(const {
        'Content-Type': 'audio/wav',
        'Accept': 'application/json',
      }))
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
          ..headers.addAll(_authHeaders(const {
            'Content-Type': 'application/json',
          }))
          ..body = jsonEncode(<String, dynamic>{'fact': fact, 'agent': agent});
    final streamed =
        await _http.send(request).timeout(const Duration(seconds: 10));
    final res = await http.Response.fromStream(streamed);
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, _failure(res.bodyBytes));
    }
  }

  Future<Uint8List> synthesize(String text, {String? voice}) async {
    final request = http.Request('POST', _uri('/api/v1/speech/synthesize'))
      ..headers.addAll(_authHeaders(const {
        'Content-Type': 'application/json',
        'Accept': 'audio/wav, application/octet-stream',
      }))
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
      ..headers.addAll(_authHeaders(const {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
      }))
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
    final text = utf8.decode(bytes, allowMalformed: true).trim();
    if (text.isEmpty) return 'Request failed';
    var message = text;
    try {
      final decoded = jsonDecode(text);
      if (decoded is Map) {
        final detail =
            decoded['detail'] ?? decoded['error'] ?? decoded['message'];
        if (detail is String) {
          message = detail;
        } else if (detail != null) {
          message = detail.toString();
        }
      }
    } catch (_) {
      // Not JSON.
    }
    // A misbehaving backend must never echo the bearer token into an error that
    // ends up on screen, in a cache or in a log.
    final safe = _redact(message);
    return safe.length > 300 ? '${safe.substring(0, 300)}…' : safe;
  }

  String _redact(String text) {
    final token = _token;
    if (token == null || token.isEmpty) return text;
    return text.replaceAll(token, '[redacted]');
  }
}
