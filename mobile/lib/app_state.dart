import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:just_audio/just_audio.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api.dart';
import 'models.dart';

const String kDefaultBaseUrl =
    'https://instance-20261110-1326.tail90e587.ts.net';

const String _kBase = 'xera.base_url';
const String _kSession = 'xera.session_id';
const String _kAgent = 'xera.agent';
const String _kMuted = 'xera.muted';
const String _kSessions = 'xera.sessions';
const String _kToken = 'xera.api_token';

/// Encode the session drawer so it survives an offline cold start.
String encodeSessionSummaries(List<SessionSummary> sessions) {
  final payload = sessions
      .take(60)
      .map((summary) => <String, dynamic>{
            'id': summary.id,
            'title': summary.title,
            'agent': summary.agent,
            'updatedAt': summary.updatedAt,
          })
      .toList(growable: false);
  return jsonEncode(payload);
}

/// Decode cached summaries, dropping malformed rows instead of throwing.
List<SessionSummary> decodeSessionSummaries(String raw) {
  if (raw.isEmpty) return const <SessionSummary>[];
  try {
    final decoded = jsonDecode(raw);
    if (decoded is! List) return const <SessionSummary>[];
    final out = <SessionSummary>[];
    for (final entry in decoded) {
      if (entry is! Map) continue;
      final id = entry['id'];
      if (id is! String || id.isEmpty) continue;
      final title = entry['title'];
      final agent = entry['agent'];
      final updatedAt = entry['updatedAt'];
      out.add(SessionSummary(
        id: id,
        title: title is String && title.isNotEmpty ? title : 'Untitled chat',
        agent: agent is String && agent.isNotEmpty ? agent : null,
        updatedAt:
            updatedAt is String && updatedAt.isNotEmpty ? updatedAt : null,
      ));
    }
    return out;
  } catch (_) {
    return const <SessionSummary>[];
  }
}

String spokenText(String text) {
  final lines = text.split('\n').where((line) =>
      !RegExp(r'^\s*(?:\([^()\n]{1,160}\)|\*[^*\n]{1,160}\*)\s*$')
          .hasMatch(line));
  final body = lines.join('\n').replaceAll(
        RegExp(r'\*[^*\n]{1,160}\*'),
        '',
      );
  return body
      .replaceFirst(RegExp(r'^\s*\([^()\n]{1,160}\)\s*'), '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
}

/// Single source of truth for the whole client.
class AppState extends ChangeNotifier {
  AppState._(this._prefs, this.baseUrl, this.agent, this.sessionId, this.muted,
      this.voiceByAgent, String? token)
      : _token = token {
    api = ApiClient(baseUrl)..setToken(token);
  }

  static Future<AppState> create() async {
    final prefs = await SharedPreferences.getInstance();
    return AppState._(
      prefs,
      _normalize(prefs.getString(_kBase) ?? kDefaultBaseUrl),
      prefs.getString(_kAgent) ?? 'hera',
      prefs.getString(_kSession),
      prefs.getBool(_kMuted) ?? false,
      <String, String>{
        'hera': prefs.getString('xera.voice.hera') ?? 'lessac',
        'xeno': prefs.getString('xera.voice.xeno') ?? 'ryan',
      },
      prefs.getString(_kToken),
    );
  }

  final SharedPreferences _prefs;
  late final ApiClient api;
  final AudioRecorder _recorder = AudioRecorder();

  String? _token;

  AudioPlayer? _player;

  /// One voice, one owner. `_speechToken` invalidates synthesis that was still
  /// in flight, `_speechPlaying` tells the UI the speaker is busy, `_speechFile`
  /// is the WAV being played (each utterance gets its own file, so a second
  /// reply can never overwrite audio the player is still reading), and
  /// `_spokenReplyId` makes sure a finished reply is spoken exactly once.
  bool _speechPlaying = false;
  File? _speechFile;
  String? _spokenReplyId;
  bool _disposed = false;
  int _seq = 0;
  int _speechToken = 0;
  int _turnToken = 0;
  StreamSubscription<SseEvent>? _turnSubscription;
  Completer<void>? _turnCompleter;
  final Set<int> _seenReminders = <int>{};
  String? _lastFailedText;
  String? _lastPrompt;

  String baseUrl;
  String agent;
  final Map<String, String> voiceByAgent;
  String? sessionId;
  String? activeTurnId;
  bool muted;

  bool ready = false;
  bool busy = false;
  String activityStage = 'thinking';
  String? activityLabel;
  bool recording = false;
  bool offline = false;
  String? error;

  /// The backend has `HERA_API_TOKEN` configured.
  bool authRequired = false;

  /// The token on this device was accepted by the backend.
  bool authenticated = true;

  /// Short-lived signed cookie used only by the avatar WebView. Never persisted.
  String? avatarSessionCookie;

  /// True when chat traffic would only produce 401s.
  bool get authBlocked => authRequired && !authenticated;

  bool get hasApiToken => _token != null;

  final List<ChatItem> items = <ChatItem>[];
  final List<SessionSummary> sessions = <SessionSummary>[];

  String get avatarUrl {
    final base = baseUrl.replaceFirst(RegExp(r'/+$'), '');
    final id = sessionId;
    if (id == null || id.isEmpty) return '$base/?avatar=1';
    return '$base/?avatar=1&session_id=${Uri.encodeQueryComponent(id)}'
        '&agent=${Uri.encodeQueryComponent(agent)}';
  }

  bool get hasConversation => items.isNotEmpty;

  bool get canRetry => _lastFailedText != null && !busy;

  /// True while a turn stream is open, so the composer can offer Stop.
  bool get canStop => _turnSubscription != null;

  /// True while her voice owns the speaker. Push-to-talk must be refused here:
  /// a live microphone next to the loudspeaker is how she ends up transcribing
  /// herself.
  bool get speaking => _speechPlaying;

  /// True when a new recording may open the microphone. A live microphone next
  /// to the loudspeaker is how she ends up transcribing herself, so the toggle
  /// is blocked for as long as her voice owns the speaker.
  bool get canStartRecording => !recording && !busy && !_speechPlaying;

  // ------------------------------------------------------------------ drafts

  String get _draftKey => 'xera.draft.${sessionId ?? 'none'}';

  String get draft => _prefs.getString(_draftKey) ?? '';

  Future<void> saveDraft(String value) async {
    if (value.trim().isEmpty) {
      await _prefs.remove(_draftKey);
    } else {
      await _prefs.setString(_draftKey, value);
    }
  }

  Future<void> clearDraft() => _prefs.remove(_draftKey);

  // ------------------------------------------------------- cached transcript

  String _cacheKey(String id) => 'xera.cache.$id';

  void _cacheItems() {
    final sid = sessionId;
    if (sid == null || sid.isEmpty || items.isEmpty) return;
    try {
      final recent =
          items.length > 80 ? items.sublist(items.length - 80) : items;
      final payload = recent
          .map((item) => <String, dynamic>{
                'id': item.id,
                'role': item.role,
                'text': item.text.length > 8000
                    ? item.text.substring(0, 8000)
                    : item.text,
                'imageId': item.imageId,
                'imageUrl': item.imageUrl,
                'imageAlt': item.imageAlt,
              })
          .toList(growable: false);
      unawaited(_prefs.setString(_cacheKey(sid), jsonEncode(payload)));
    } catch (_) {
      // Caching is a convenience; never let it break a turn.
    }
  }

  List<ChatItem> _cachedItems(String sid) {
    try {
      final raw = _prefs.getString(_cacheKey(sid));
      if (raw == null || raw.isEmpty) return const <ChatItem>[];
      final decoded = jsonDecode(raw);
      if (decoded is! List) return const <ChatItem>[];
      final out = <ChatItem>[];
      for (final entry in decoded) {
        if (entry is! Map) continue;
        final id = entry['id'];
        final role = entry['role'];
        if (id is! String || role is! String) continue;
        out.add(ChatItem(
          id: id,
          role: role,
          text: entry['text'] is String ? entry['text'] as String : '',
          imageId: entry['imageId']?.toString(),
          imageUrl: entry['imageUrl']?.toString(),
          imageAlt: entry['imageAlt']?.toString(),
        ));
      }
      return out;
    } catch (_) {
      return const <ChatItem>[];
    }
  }

  static bool _realTitle(String value) {
    final text = value.trim().toLowerCase();
    return text.isNotEmpty &&
        text != 'untitled chat' &&
        text != 'new chat' &&
        text != 'current chat';
  }

  // -------------------------------------------------------- cached sessions

  /// Summaries are cached per server so a different backend never shows the
  /// previous backend's drawer.
  String get _sessionsKey => '$_kSessions.$baseUrl';

  void _cacheSessions() {
    try {
      unawaited(
          _prefs.setString(_sessionsKey, encodeSessionSummaries(sessions)));
    } catch (_) {
      // The drawer cache is a convenience; never let it break a turn.
    }
  }

  List<SessionSummary> _cachedSessions() {
    try {
      final raw = _prefs.getString(_sessionsKey);
      return raw == null
          ? const <SessionSummary>[]
          : decodeSessionSummaries(raw);
    } catch (_) {
      return const <SessionSummary>[];
    }
  }

  // ------------------------------------------------------------------- auth

  /// Ask the backend whether a token is required. Returns true when this
  /// client may use the API.
  Future<bool> refreshAuthStatus() async {
    try {
      final status = await api.authStatus();
      authRequired = status.required;
      authenticated = status.authenticated;
      if (authRequired && !hasApiToken) authenticated = false;
      if (authRequired && authenticated && hasApiToken) {
        try {
          avatarSessionCookie = await api.createSessionCookie();
        } catch (_) {
          // Chat bearer auth still works; only the WebView needs this cookie.
          avatarSessionCookie = null;
        }
      } else {
        avatarSessionCookie = null;
      }
    } catch (error) {
      // No status endpoint (older server) or unreachable: never lock the user
      // out on a guess. A 401 still means a token is required.
      final unauthorized = error is ApiException && error.statusCode == 401;
      authRequired = unauthorized;
      authenticated = !unauthorized;
      avatarSessionCookie = null;
    }
    _notify();
    return !authBlocked;
  }

  /// Persist a token in app-private storage and apply it to requests. The
  /// token itself never reaches an item, an error string or a log.
  Future<void> _applyToken(String value) async {
    final clean = value.trim();
    _token = clean.isEmpty ? null : clean;
    final token = _token;
    if (token == null) {
      api.clearToken();
      await _prefs.remove(_kToken);
    } else {
      api.setToken(token);
      await _prefs.setString(_kToken, token);
    }
  }

  /// Save a token from Settings and verify it against the current server.
  Future<void> setApiToken(String value) async {
    await _applyToken(value);
    _notify();
    final ok = await refreshAuthStatus();
    if (ok) await _resumeAfterAuth();
  }

  /// Forget the token. The next status check says whether one is needed.
  Future<void> clearApiToken() async {
    await _applyToken('');
    avatarSessionCookie = null;
    authenticated = false;
    _notify();
    await refreshAuthStatus();
  }

  /// Settings save. An optional new token is applied before the base URL, so a
  /// first request never goes out with the previous server's token.
  Future<void> saveConnection({
    required String baseUrl,
    String? token,
    bool clearToken = false,
  }) async {
    final clean = _normalize(baseUrl);
    final changingServer = clean.isNotEmpty && clean != this.baseUrl;
    if (clearToken ||
        (changingServer && (token == null || token.trim().isEmpty))) {
      // Never send server A's bearer token to server B. Re-enter it when the
      // owner intentionally wants to reuse the same token on a new server.
      await _applyToken('');
    } else if (token != null && token.trim().isNotEmpty) {
      await _applyToken(token);
    }
    if (changingServer) {
      await setBaseUrl(clean);
      return;
    }
    final ok = await refreshAuthStatus();
    if (ok) await _resumeAfterAuth();
    _notify();
  }

  /// Retry the status check after the user fixes the token.
  Future<void> recheckAuth() async {
    final ok = await refreshAuthStatus();
    if (ok) await _resumeAfterAuth();
  }

  Future<void> _resumeAfterAuth() async {
    await loadSessions();
    if (sessionId == null && items.isEmpty) await newChat(silent: true);
  }

  void _noteAuthFailure() {
    if (authRequired && !authenticated) return;
    authRequired = true;
    authenticated = false;
    _notify();
  }

  // ------------------------------------------------------------- lifecycle

  Future<void> bootstrap() async {
    if (ready) return;
    // Do not open or create a chat that the backend will only answer with 401.
    if (!await refreshAuthStatus()) {
      ready = true;
      offline = false;
      _notify();
      return;
    }
    await loadSessions();
    // The server is the source of truth for which chat was last open. Local
    // storage is only a fallback when the service cannot answer at all.
    String? serverLast;
    var serverReachable = true;
    try {
      serverLast = await api.lastSession();
    } catch (_) {
      serverReachable = false;
      serverLast = null;
    }
    final saved = sessionId;
    if (serverLast != null && serverLast.isNotEmpty) {
      var exists = sessions.any((summary) => summary.id == serverLast);
      if (!exists) {
        try {
          exists = await api.sessionExists(serverLast);
        } catch (_) {
          exists = false;
        }
      }
      if (exists) {
        await openSession(serverLast, silent: true);
      } else {
        await newChat(silent: true);
      }
    } else if (serverReachable) {
      await newChat(silent: true);
    } else if (saved != null && saved.isNotEmpty) {
      // Offline launch: reopen the last local chat from its cached transcript.
      await openSession(saved, silent: true);
    } else {
      await newChat(silent: true);
    }
    ready = true;
    _notify();
    unawaited(checkDueReminders());
  }

  @override
  void dispose() {
    _disposed = true;
    activeTurnId = null;
    _turnToken += 1;
    _speechToken += 1;
    _speechPlaying = false;
    unawaited(_turnSubscription?.cancel());
    _turnSubscription = null;
    final pending = _turnCompleter;
    _turnCompleter = null;
    if (pending != null && !pending.isCompleted) pending.complete();
    unawaited(_recorder.dispose());
    final player = _player;
    _player = null;
    if (player != null) unawaited(player.dispose());
    final speechFile = _speechFile;
    _speechFile = null;
    unawaited(_deleteTemp(speechFile));
    api.close();
    super.dispose();
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  String _nid() => '${DateTime.now().microsecondsSinceEpoch}-${_seq++}';

  // ------------------------------------------------------------ navigation

  Future<void> setBaseUrl(String value) async {
    final clean = _normalize(value);
    if (clean.isEmpty || clean == baseUrl) return;
    _cancelServerTurn(_abortTurn());
    unawaited(stopSpeaking());
    baseUrl = clean;
    api.baseUrl = clean;
    unawaited(_prefs.setString(_kBase, clean));
    // The old transcript belongs to the old server. Never display it while the
    // new server is asked what it can open.
    sessionId = null;
    items.clear();
    error = null;
    _lastFailedText = null;
    offline = false;
    unawaited(_prefs.remove(_kSession));
    _notify();
    if (!await refreshAuthStatus()) {
      // Nothing else can work until the new server's token is supplied.
      sessions.clear();
      _notify();
      return;
    }
    await loadSessions();
    String? last;
    try {
      last = await api.lastSession();
    } catch (_) {
      last = null;
    }
    if (last != null && last.isNotEmpty) {
      await openSession(last, silent: true, force: true, useCache: false);
      if (sessionId == null && !offline) await newChat(silent: true);
    } else if (!offline) {
      await newChat(silent: true);
    }
    _notify();
  }

  Future<void> setAgent(String value) async {
    if (value == agent) return;
    _cancelServerTurn(_abortTurn());
    unawaited(stopSpeaking());
    agent = value;
    unawaited(_prefs.setString(_kAgent, value));
    _notify();
  }

  Future<void> setVoice(String agentName, String voiceId) async {
    voiceByAgent[agentName] = voiceId;
    await _prefs.setString('xera.voice.$agentName', voiceId);
    _notify();
  }

  Future<void> toggleMute() async {
    muted = !muted;
    unawaited(_prefs.setBool(_kMuted, muted));
    if (muted) unawaited(stopSpeaking());
    _notify();
  }

  void clearError() {
    error = null;
    _notify();
  }

  Future<void> newChat({bool silent = false}) async {
    _cancelServerTurn(_abortTurn());
    unawaited(stopSpeaking());
    sessionId = null;
    unawaited(_prefs.remove(_kSession));
    items.clear();
    _lastFailedText = null;
    busy = false;
    activityLabel = null;
    if (authBlocked) {
      // Keep the 401 explanation visible instead of clearing it.
      _notify();
      return;
    }
    error = null;
    try {
      sessionId = await api.createSession();
      await _prefs.setString(_kSession, sessionId!);
      offline = false;
    } catch (e) {
      offline = true;
      // Evaluate even when silent so a 401 still flips the auth state.
      final message = _friendly(e);
      if (!silent) error = message;
    }
    _notify();
  }

  Future<void> loadSessions() async {
    if (authBlocked) {
      _notify();
      return;
    }
    try {
      final raw = await api.listSessions();
      final incoming =
          raw.map(_sessionFrom).whereType<SessionSummary>().toList();
      final previous = {for (final summary in sessions) summary.id: summary};
      sessions
        ..clear()
        ..addAll(incoming.map((entry) {
          final local = previous[entry.id];
          // A locally known title beats a placeholder from the server, so the
          // list does not flicker back to "Untitled chat" after a turn.
          if (local != null &&
              _realTitle(local.title) &&
              !_realTitle(entry.title)) {
            return SessionSummary(
              id: entry.id,
              title: local.title,
              agent: entry.agent ?? local.agent,
              updatedAt: entry.updatedAt,
            );
          }
          return entry;
        }));
      offline = false;
      _cacheSessions();
    } catch (e) {
      offline = true;
      if (sessions.isEmpty) {
        final cached = _cachedSessions();
        if (cached.isNotEmpty) sessions.addAll(cached);
      }
      if (sessions.isEmpty) error = _friendly(e);
    }
    _notify();
  }

  Future<void> openSession(String id,
      {bool silent = false, bool force = false, bool useCache = true}) async {
    if (id.isEmpty) return;
    if (!force && id == sessionId && items.isNotEmpty) return;
    _cancelServerTurn(_abortTurn());
    unawaited(stopSpeaking());
    if (authBlocked) {
      // Serve the cached transcript rather than firing a doomed request.
      final cached = useCache ? _cachedItems(id) : const <ChatItem>[];
      if (cached.isNotEmpty) {
        sessionId = id;
        unawaited(_prefs.setString(_kSession, id));
        items
          ..clear()
          ..addAll(cached);
      }
      _notify();
      return;
    }
    busy = true;
    if (!silent) error = null;
    _notify();
    try {
      final history = await api.sessionHistory(id);
      sessionId = id;
      unawaited(_prefs.setString(_kSession, id));
      items
        ..clear()
        ..addAll(history.map(_historyItem).whereType<ChatItem>());
      offline = false;
      _cacheItems();
      await _restoreApprovals(id);
    } catch (e) {
      // Offline: fall back to the transcript cached on this device, unless the
      // caller is switching servers and the cached copy may belong to another
      // backend.
      final cached = useCache ? _cachedItems(id) : const <ChatItem>[];
      if (cached.isNotEmpty) {
        sessionId = id;
        unawaited(_prefs.setString(_kSession, id));
        items
          ..clear()
          ..addAll(cached);
        offline = true;
      } else {
        // Never leave another chat's transcript on screen after a failed open.
        sessionId = null;
        if (items.isNotEmpty) items.clear();
        unawaited(_prefs.remove(_kSession));
        // Evaluate even when silent so a 401 still flips the auth state.
        final message = _friendly(e);
        if (!silent) error = message;
      }
    } finally {
      busy = false;
      activityLabel = null;
      _notify();
    }
  }

  Future<void> _restoreApprovals(String id) async {
    try {
      final pending = await api.pendingApprovals();
      var added = false;
      for (final raw in pending) {
        if (raw['session_id']?.toString() != id) continue;
        final approvalId = raw['id']?.toString();
        final tool = raw['tool']?.toString();
        if (approvalId == null || tool == null || tool.isEmpty) continue;
        if (items.any((item) => item.approval?.id == approvalId)) continue;
        Map<String, dynamic>? args;
        final subject = raw['subject'];
        if (subject is String) {
          try {
            final decoded = jsonDecode(subject);
            if (decoded is Map) args = decoded.cast<String, dynamic>();
          } catch (_) {
            // The subject is display-only when it is not JSON.
          }
        }
        final expiry = DateTime.tryParse(raw['expires_at']?.toString() ?? '');
        final item = ChatItem(
          id: 'approval-$approvalId',
          role: 'assistant',
          text: 'Approval needed for $tool.',
        );
        item.approval = Approval(
          id: approvalId,
          tool: tool,
          args: args,
          expiresAt: expiry,
        );
        items.add(item);
        added = true;
      }
      if (added) {
        _cacheItems();
        _notify();
      }
    } catch (_) {
      // Approval recovery is best effort while offline.
    }
  }

  // ----------------------------------------------------------------- turns

  Future<void> send(String raw, {bool echoUser = true}) async {
    final text = raw.trim();
    if (text.isEmpty || busy) return;
    // A new turn takes the speaker away from the previous reply immediately,
    // including a synthesis that has not started playing yet.
    await stopSpeaking();
    if (authBlocked) {
      error = 'Authentication required. Add the API token in Settings.';
      _notify();
      return;
    }
    error = null;
    _lastFailedText = null;
    _lastPrompt = text;
    if (echoUser) {
      items.add(ChatItem(id: _nid(), role: 'user', text: text));
    }
    final reply = ChatItem(id: _nid(), role: 'assistant', streaming: true);
    items.add(reply);
    busy = true;
    unawaited(clearDraft());
    _notify();
    await _run(
      () => api.streamTurn(sessionId: sessionId, message: text, agent: agent),
      reply,
      text,
    );
  }

  /// Re-send the last failed message without adding a second user bubble.
  Future<void> retryLast() async {
    final text = _lastFailedText;
    if (text == null || busy) return;
    _lastFailedText = null;
    if (items.isNotEmpty && !items.last.isUser && items.last.failed) {
      items.removeLast();
    }
    await send(text, echoUser: false);
  }

  Future<void> resolveApproval(
      ChatItem item, Approval approval, bool approve) async {
    if (!approval.isPending) {
      if (approval.isExpired) {
        approval.status = ApprovalStatus.expired;
        error = 'That approval has expired.';
        _notify();
      }
      return;
    }
    // Deny only records a decision, so it must work even while another turn is
    // busy. Approve opens a resume stream and needs the idle path.
    if (approve && busy) return;

    if (!approve) {
      approval.status = ApprovalStatus.denied;
      error = null;
      try {
        final status = await api.resolveApproval(approval.id, false);
        approval.status = approvalStatusFrom(status) ?? ApprovalStatus.denied;
        if (approval.status == ApprovalStatus.expired) {
          error = 'That approval has expired.';
        }
      } catch (e) {
        approval.status = ApprovalStatus.failed;
        error = _friendly(e);
      }
      _notify();
      return;
    }

    _notify();
    final reply = ChatItem(id: _nid(), role: 'assistant', streaming: true);
    items.add(reply);
    busy = true;
    _notify();
    final token = _turnToken;

    try {
      final status = await api.resolveApproval(approval.id, true);
      if (token != _turnToken) return;
      if (status != 'approved') {
        // Expired, already denied or already consumed: never resume.
        approval.status = approvalStatusFrom(status) ?? ApprovalStatus.failed;
        final message = approval.status == ApprovalStatus.expired
            ? 'That approval has expired.'
            : 'Approval was not granted.';
        error = message;
        reply.failed = true;
        reply.text = message;
        return;
      }
      approval.status = ApprovalStatus.approved;
      await _consume(token, api.streamResume(approvalId: approval.id), reply);
    } catch (e) {
      if (token != _turnToken) return;
      approval.status = ApprovalStatus.failed;
      reply.failed = true;
      reply.text = reply.text.isEmpty
          ? _friendly(e)
          : '${reply.text}\n\n⚠️ ${_friendly(e)}';
    } finally {
      if (token == _turnToken) {
        activeTurnId = null;
        busy = false;
        activityLabel = null;
        reply.streaming = false;
        _notify();
        _cacheItems();
        unawaited(loadSessions());
        unawaited(checkDueReminders());
        if (!muted && !reply.failed && reply.text.trim().isNotEmpty) {
          unawaited(speak(reply.text, replyId: reply.id));
        }
      }
    }
  }

  Future<void> _run(
      Stream<SseEvent> Function() open, ChatItem reply, String prompt) async {
    final token = _turnToken;
    try {
      await _consume(token, open(), reply);
    } catch (e) {
      if (token != _turnToken) return;
      reply.failed = true;
      _lastFailedText = prompt;
      final message = _friendly(e);
      reply.text =
          reply.text.isEmpty ? message : '${reply.text}\n\n⚠️ $message';
    } finally {
      if (token == _turnToken) {
        activeTurnId = null;
        busy = false;
        activityLabel = null;
        reply.streaming = false;
        _notify();
        _cacheItems();
        unawaited(loadSessions());
        unawaited(checkDueReminders());
        if (!muted && !reply.failed && reply.text.trim().isNotEmpty) {
          unawaited(speak(reply.text, replyId: reply.id));
        }
      }
    }
  }

  /// Stop the turn in flight. Local streaming ends immediately; late events
  /// are ignored because the turn token changes. Returns the server turn id so
  /// the caller can ask the server to stop generating too.
  String? _abortTurn() {
    final turnId = activeTurnId;
    activeTurnId = null;
    _turnToken += 1;
    final subscription = _turnSubscription;
    _turnSubscription = null;
    unawaited(subscription?.cancel());
    final completer = _turnCompleter;
    _turnCompleter = null;
    if (completer != null && !completer.isCompleted) completer.complete();
    for (final item in items) {
      if (item.streaming) item.streaming = false;
    }
    busy = false;
    activityLabel = null;
    return turnId;
  }

  /// Stop button: silence her, abandon the local stream, then cancel on the
  /// server. A cancelled turn is never spoken afterwards.
  Future<void> stop() async {
    final turnId = _abortTurn();
    unawaited(stopSpeaking());
    _cacheItems();
    _notify();
    if (turnId == null || turnId.isEmpty) return;
    try {
      await api.cancelTurn(turnId);
    } catch (_) {
      // The turn may have already ended; local state is settled regardless.
    }
  }

  void _cancelServerTurn(String? turnId) {
    if (turnId == null || turnId.isEmpty) return;
    unawaited(api.cancelTurn(turnId).catchError((_) {}));
  }

  Future<void> _consume(int token, Stream<SseEvent> stream, ChatItem reply) {
    final completer = Completer<void>();
    _turnCompleter = completer;
    late StreamSubscription<SseEvent> subscription;
    subscription = stream.listen(
      (event) {
        if (token != _turnToken) return;
        _handleEvent(event, reply);
      },
      onError: (Object e, StackTrace st) {
        if (!completer.isCompleted) completer.completeError(e, st);
      },
      onDone: () {
        if (!completer.isCompleted) completer.complete();
      },
      cancelOnError: true,
    );
    _turnSubscription = subscription;
    return completer.future.whenComplete(() {
      if (identical(_turnSubscription, subscription)) {
        _turnSubscription = null;
      }
      if (identical(_turnCompleter, completer)) {
        _turnCompleter = null;
      }
      unawaited(subscription.cancel());
    });
  }

  void _handleEvent(SseEvent event, ChatItem reply) {
    final type = event.type;
    final turnId = event.data['turn_id'];
    if (turnId is String && turnId.isNotEmpty) {
      // Normal and resumed streams both carry the server turn id.
      activeTurnId = turnId;
    }
    if (type == 'turn.started' || type == 'started') {
      activityStage = 'thinking';
      activityLabel = null;
      final id = event.data['session_id'] ??
          event.data['sessionId'] ??
          event.data['id'];
      if (id is String && id.isNotEmpty) {
        sessionId = id;
        unawaited(_prefs.setString(_kSession, id));
        final title = event.data['title'];
        if (title is String && title.isNotEmpty) {
          _upsertSession(SessionSummary(id: id, title: title, agent: agent));
        }
      }
      _notify();
    } else if (type == 'turn.status') {
      final stage = event.data['stage']?.toString();
      if (const {
        'thinking',
        'web_search',
        'image_generate',
        'tool_run',
        'speaking',
      }.contains(stage)) {
        activityStage = stage!;
      }
      activityLabel = event.data['label']?.toString();
      _notify();
    } else if (type == 'turn.token' ||
        type == 'token' ||
        type == 'assistant.token' ||
        type == 'delta') {
      reply.text += event.text;
      activityLabel = null;
      _notify();
    } else if (type == 'turn.cleared' || type == 'cleared') {
      reply.text = '';
      _notify();
    } else if (type == 'image.generated') {
      final url = event.data['url']?.toString();
      if (url != null && url.isNotEmpty) {
        reply.imageId = event.data['id']?.toString();
        reply.imageUrl = Uri.parse(baseUrl).resolve(url).toString();
        reply.imageAlt = event.data['alt']?.toString() ?? 'Generated image';
      }
      _notify();
    } else if (type == 'tool.ran' ||
        type == 'tool' ||
        type == 'approval.pending') {
      _applyTool(event, reply);
      _notify();
    } else if (type == 'turn.ended' || type == 'done' || type == 'completed') {
      final finalText =
          event.data['text'] ?? event.data['content'] ?? event.data['message'];
      if (finalText is String && reply.text.isEmpty) reply.text = finalText;
      activityLabel = null;
      activeTurnId = null;
      _notify();
    } else if (type == 'error' || type == 'turn.error') {
      final message =
          event.data['message'] ?? event.data['detail'] ?? 'The turn failed';
      reply.failed = true;
      reply.text = message.toString();
      _lastFailedText = _lastPrompt;
      _notify();
    }
  }

  void _applyTool(SseEvent event, ChatItem reply) {
    final data = event.data;
    final status = (data['status'] ??
            data['approval_status'] ??
            (event.type == 'approval.pending' ? 'pending' : ''))
        .toString()
        .toLowerCase();
    final tool = (data['tool'] ?? data['name'] ?? data['tool_name'] ?? 'tool')
        .toString();

    final approvalMap = data['approval'];
    final rawId = data['approval_id'] ??
        data['approvalId'] ??
        (approvalMap is Map ? approvalMap['id'] : null) ??
        (status == 'pending' ? data['id'] : null);

    final argsSource = data['args'] ?? data['arguments'] ?? data['input'];
    final args = argsSource is Map ? argsSource.cast<String, dynamic>() : null;

    const waiting = {
      'pending',
      'awaiting_approval',
      'requested',
      'awaiting-approval'
    };
    if (rawId != null && waiting.contains(status)) {
      reply.approval = Approval(
        id: rawId.toString(),
        tool: tool,
        args: args,
        expiresAt: DateTime.tryParse(data['expires_at']?.toString() ?? ''),
      );
      return;
    }

    final noteSource =
        data['summary'] ?? data['result'] ?? data['output'] ?? data['message'];
    final note = noteSource is String ? noteSource.trim() : '';
    final label = status.isEmpty ? '$tool ran' : '$tool → $status';
    reply.text += '\n\n· $label${note.isEmpty ? '' : ' — $note'}';
  }

  // --------------------------------------------------------------- reminders

  /// Show and consume reminders that fell due while the phone was away.
  Future<void> checkDueReminders() async {
    try {
      final due = await api.dueReminders();
      var added = false;
      for (final raw in due) {
        final id = int.tryParse(raw['id']?.toString() ?? '');
        final text = raw['text']?.toString().trim() ?? '';
        if (id == null || text.isEmpty || !_seenReminders.add(id)) continue;
        items.add(
          ChatItem(id: _nid(), role: 'system', text: '⏰ Reminder: $text'),
        );
        added = true;
        // Consume it so the same reminder is not delivered twice.
        unawaited(api.completeReminder(id.toString()).catchError((_) {}));
      }
      if (added) {
        _cacheItems();
        _notify();
      }
    } catch (_) {
      // Reminders are best effort when offline.
    }
  }

  /// Called when Android backgrounds the app: stop the microphone and audio.
  Future<void> handleLifecycleStop() async {
    unawaited(stopSpeaking());
    if (!recording) return;
    recording = false;
    _notify();
    try {
      final path = await _recorder.stop();
      if (path != null) {
        final file = File(path);
        if (await file.exists()) unawaited(file.delete());
      }
    } catch (_) {
      // The recorder may already be idle.
    }
  }

  // ----------------------------------------------------------------- speech

  /// Stop her voice and invalidate any synthesis still in flight.
  ///
  /// Every other owner of the speaker (a new turn, the Stop button, chat
  /// switching, mute, push-to-talk and the Android lifecycle) calls this first,
  /// so a late `/speech/synthesize` reply can never start playing over whatever
  /// is current. It is safe to call with no player.
  Future<void> stopSpeaking() async {
    _speechToken += 1;
    _speechPlaying = false;
    final player = _player;
    if (player != null) {
      try {
        await player.stop();
      } catch (_) {
        // An idle or already-released player is not an error.
      }
    }
    final file = _speechFile;
    _speechFile = null;
    await _deleteTemp(file);
    _notify();
  }

  /// Speak one finished reply. [replyId] makes this idempotent: the same chat
  /// bubble is never synthesized and played twice after a retry, a resumed
  /// stream or a duplicated completion path.
  Future<void> speak(String text, {String? replyId}) async {
    if (muted || recording) return;
    if (replyId != null && replyId == _spokenReplyId) return;
    final body = spokenText(text);
    if (body.isEmpty) return;
    if (replyId != null) _spokenReplyId = replyId;
    final token = ++_speechToken;
    var started = false;
    try {
      final bytes =
          await api.synthesize(body, voice: voiceByAgent[agent] ?? agent);
      // Muted, recording, or a newer line started rendering while this one was
      // in flight: drop the audio instead of stacking a second voice.
      if (bytes.isEmpty || muted || recording || token != _speechToken) return;
      final dir = await getTemporaryDirectory();
      // A unique file per utterance: reusing one path lets a new reply rewrite
      // the WAV while the player is still reading it.
      final file = File(
        '${dir.path}/xera_tts_${DateTime.now().microsecondsSinceEpoch}.wav',
      );
      await file.writeAsBytes(bytes, flush: true);
      if (muted || recording || token != _speechToken) {
        await _deleteTemp(file);
        return;
      }
      final player = _player ??= AudioPlayer();
      await player.stop();
      // A newer line may have claimed the player while stop() was pending.
      if (token != _speechToken) {
        await _deleteTemp(file);
        return;
      }
      await player.setFilePath(file.path);
      if (muted || recording || token != _speechToken) {
        await _deleteTemp(file);
        return;
      }
      final previous = _speechFile;
      _speechFile = file;
      if (previous != null && previous.path != file.path) {
        unawaited(_deleteTemp(previous));
      }
      started = true;
      _speechPlaying = true;
      _notify();
      final sid = sessionId;
      if (sid != null) {
        unawaited(api
            .behaviorFact(sid, 'speech_started', agent: agent)
            .catchError((_) {}));
      }
      final playback = player.play();
      unawaited(playback.then((_) async {
        if (token != _speechToken) return;
        _speechPlaying = false;
        _notify();
        if (muted) return;
        if (sid != null) {
          await api
              .behaviorFact(sid, 'speech_ended', agent: agent)
              .catchError((_) {});
        }
      }).catchError((Object _) {
        if (token != _speechToken) return;
        _speechPlaying = false;
        _notify();
      }));
    } catch (_) {
      // Voice output is best-effort; never block the conversation.
      if (token == _speechToken) {
        _speechPlaying = false;
        // Let a retry of this reply try again.
        if (!started && replyId != null && replyId == _spokenReplyId) {
          _spokenReplyId = null;
        }
        _notify();
      }
    }
  }

  Future<void> startRecording() async {
    if (recording || busy) return;
    // Never open the microphone over her own voice: that is the echo loop.
    // Dropping the pending line first also covers a synthesis still in flight.
    await stopSpeaking();
    if (authBlocked) {
      error = 'Authentication required. Add the API token in Settings.';
      _notify();
      return;
    }
    String? path;
    try {
      if (!await _recorder.hasPermission()) {
        error = 'Microphone permission denied. Grant it in Android settings.';
        _notify();
        return;
      }
      final dir = await getTemporaryDirectory();
      path =
          '${dir.path}/xera_ptt_${DateTime.now().millisecondsSinceEpoch}.wav';
      await _recorder.start(
        const RecordConfig(
          encoder: AudioEncoder.wav,
          sampleRate: 16000,
          numChannels: 1,
          // Android: suppress speaker echo and room noise so her own voice
          // and background hum are less likely to be transcribed back.
          echoCancel: true,
          noiseSuppress: true,
          autoGain: true,
          // The effects above are only effective on the "communication" capture
          // path. With the default source Android still creates the AEC/NS/AGC
          // handles but the hardware does not apply them, which is why her
          // speaker output came back through the microphone.
          androidConfig: AndroidRecordConfig(
            audioSource: AndroidAudioSource.voiceCommunication,
            audioManagerMode: AudioManagerMode.modeInCommunication,
          ),
        ),
        path: path,
      );
      recording = true;
      error = null;
      final sid = sessionId;
      if (sid != null) {
        unawaited(api
            .behaviorFact(sid, 'listening', agent: agent)
            .catchError((_) {}));
      }
      _notify();
    } catch (e) {
      recording = false;
      error = 'Could not start recording: ${_friendly(e)}';
      _notify();
      if (path != null) await _deleteTemp(File(path));
    }
  }

  Future<void> stopRecordingAndTranscribe() async {
    if (!recording) return;
    recording = false;
    final sid = sessionId;
    if (sid != null) {
      unawaited(api
          .behaviorFact(sid, 'not_listening', agent: agent)
          .catchError((_) {}));
    }
    _notify();
    File? temp;
    try {
      final path = await _recorder.stop();
      if (path == null) return;
      temp = File(path);
      if (!await temp.exists()) return;
      final bytes = await temp.readAsBytes();
      if (bytes.lengthInBytes < 1200) return; // too short, ignore
      busy = true;
      if (sid != null) {
        unawaited(api
            .behaviorFact(sid, 'transcribing', agent: agent)
            .catchError((_) {}));
      }
      _notify();
      final text = await api.transcribe(bytes);
      busy = false;
      _notify();
      await _deleteTemp(temp);
      temp = null;
      if (text.trim().isNotEmpty) await send(text);
    } catch (e) {
      busy = false;
      error = 'Transcription failed: ${_friendly(e)}';
      _notify();
    } finally {
      // Short clips, ASR failures and empty transcripts all leave a temp file
      // behind unless it is deleted here.
      await _deleteTemp(temp);
    }
  }

  Future<void> _deleteTemp(File? file) async {
    if (file == null) return;
    try {
      if (await file.exists()) await file.delete();
    } catch (_) {
      // A missing or locked temp file is harmless.
    }
  }

  // -------------------------------------------------------------- internals

  void _upsertSession(SessionSummary summary) {
    final index = sessions.indexWhere((s) => s.id == summary.id);
    if (index >= 0) {
      sessions[index] = summary;
    } else {
      sessions.insert(0, summary);
    }
    _cacheSessions();
    _notify();
  }

  SessionSummary? _sessionFrom(Map<String, dynamic> raw) {
    final id = raw['id'] ?? raw['session_id'] ?? raw['sessionId'];
    if (id == null || id.toString().isEmpty) return null;
    final titleRaw = raw['title'] ?? raw['name'] ?? raw['summary'] ?? '';
    final title = titleRaw.toString().trim();
    return SessionSummary(
      id: id.toString(),
      title: title.isEmpty ? 'Untitled chat' : title,
      agent: raw['agent']?.toString(),
      updatedAt: (raw['updated_at'] ?? raw['updatedAt'] ?? raw['created_at'])
          ?.toString(),
    );
  }

  ChatItem? _historyItem(Map<String, dynamic> raw) {
    final role = (raw['role'] ?? raw['sender'] ?? raw['type'] ?? '')
        .toString()
        .toLowerCase();
    final contentRaw = raw['content'] ?? raw['text'] ?? raw['message'] ?? '';
    final content = contentRaw is String ? contentRaw : contentRaw.toString();
    switch (role) {
      case 'user':
      case 'human':
        if (content.isEmpty) return null;
        return ChatItem(id: _nid(), role: 'user', text: content);
      case 'assistant':
      case 'bot':
      case 'hera':
      case 'xeno':
        final mediaId = raw['media_id']?.toString();
        final mediaPath = raw['media_url']?.toString() ??
            (mediaId != null && mediaId.isNotEmpty
                ? '/api/v1/media/$mediaId'
                : null);
        if (content.isEmpty && mediaPath == null) return null;
        return ChatItem(
          id: _nid(),
          role: 'assistant',
          text: content,
          imageId: mediaId,
          imageUrl: mediaPath == null
              ? null
              : Uri.parse(baseUrl).resolve(mediaPath).toString(),
          imageAlt: raw['media_alt']?.toString() ?? 'Generated image',
        );
      case 'tool':
        final name = raw['tool'] ?? raw['name'] ?? 'tool';
        return ChatItem(
          id: _nid(),
          role: 'tool',
          text: content.isEmpty ? 'Tool: $name' : content,
        );
      default:
        return null;
    }
  }

  String _friendly(Object error) {
    if (error is ApiException) {
      if (error.statusCode == 401) _noteAuthFailure();
      return error.toString();
    }
    final text = error.toString();
    return text.replaceFirst('Exception: ', '');
  }

  static String _normalize(String value) =>
      value.trim().replaceFirst(RegExp(r'/+$'), '');
}
