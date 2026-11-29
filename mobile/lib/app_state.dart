import 'dart:async';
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
      this.voiceByAgent) {
    api = ApiClient(baseUrl);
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
    );
  }

  final SharedPreferences _prefs;
  late final ApiClient api;
  final AudioRecorder _recorder = AudioRecorder();

  AudioPlayer? _player;
  bool _disposed = false;
  int _seq = 0;

  String baseUrl;
  String agent;
  final Map<String, String> voiceByAgent;
  String? sessionId;
  bool muted;

  bool ready = false;
  bool busy = false;
  String activityStage = 'thinking';
  String? activityLabel;
  bool recording = false;
  bool offline = false;
  String? error;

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

  // ------------------------------------------------------------- lifecycle

  Future<void> bootstrap() async {
    if (ready) return;
    await loadSessions();
    final saved = sessionId;
    if (saved != null && saved.isNotEmpty) {
      await openSession(saved, silent: true);
    } else {
      String? last;
      try {
        last = await api.lastSession();
      } catch (_) {
        last = null;
      }
      if (last != null && last.isNotEmpty) {
        await openSession(last, silent: true);
      } else {
        await newChat(silent: true);
      }
    }
    ready = true;
    _notify();
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(_recorder.dispose());
    final player = _player;
    _player = null;
    if (player != null) unawaited(player.dispose());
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
    baseUrl = clean;
    api.baseUrl = clean;
    unawaited(_prefs.setString(_kBase, clean));
    offline = false;
    _notify();
    await loadSessions();
    final saved = sessionId;
    if (saved != null) await openSession(saved, silent: true);
    _notify();
  }

  Future<void> setAgent(String value) async {
    if (value == agent) return;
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
    if (muted) {
      final player = _player;
      if (player != null) unawaited(player.stop());
    }
    _notify();
  }

  void clearError() {
    error = null;
    _notify();
  }

  Future<void> newChat({bool silent = false}) async {
    sessionId = null;
    unawaited(_prefs.remove(_kSession));
    items.clear();
    error = null;
    busy = false;
    activityLabel = null;
    try {
      sessionId = await api.createSession();
      await _prefs.setString(_kSession, sessionId!);
      offline = false;
    } catch (e) {
      offline = true;
      if (!silent) error = _friendly(e);
    }
    _notify();
  }

  Future<void> loadSessions() async {
    try {
      final raw = await api.listSessions();
      sessions
        ..clear()
        ..addAll(raw.map(_sessionFrom).whereType<SessionSummary>());
      offline = false;
    } catch (e) {
      offline = true;
      if (sessions.isEmpty) error = _friendly(e);
    }
    _notify();
  }

  Future<void> openSession(String id, {bool silent = false}) async {
    if (id.isEmpty || id == sessionId && items.isNotEmpty) return;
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
    } catch (e) {
      if (!silent) error = _friendly(e);
    } finally {
      busy = false;
      activityLabel = null;
      _notify();
    }
  }

  // ----------------------------------------------------------------- turns

  Future<void> send(String raw) async {
    final text = raw.trim();
    if (text.isEmpty || busy) return;
    error = null;
    items.add(ChatItem(id: _nid(), role: 'user', text: text));
    final reply = ChatItem(id: _nid(), role: 'assistant', streaming: true);
    items.add(reply);
    busy = true;
    _notify();
    await _run(
        () => api.streamTurn(sessionId: sessionId, message: text, agent: agent),
        reply);
  }

  Future<void> resolveApproval(
      ChatItem item, Approval approval, bool approve) async {
    if (busy || !approval.isPending) return;
    approval.status = approve ? ApprovalStatus.approved : ApprovalStatus.denied;
    _notify();

    final reply = ChatItem(id: _nid(), role: 'assistant', streaming: true);
    items.add(reply);
    busy = true;
    _notify();

    try {
      await api.resolveApproval(approval.id, approve);
      final sid = sessionId;
      if (sid == null) throw ApiException(0, 'No active session to resume');
      await _consume(api.streamResume(approvalId: approval.id), reply);
    } catch (e) {
      approval.status = ApprovalStatus.failed;
      reply.failed = true;
      reply.text = reply.text.isEmpty
          ? _friendly(e)
          : '${reply.text}\n\n⚠️ ${_friendly(e)}';
    } finally {
      busy = false;
      activityLabel = null;
      reply.streaming = false;
      _notify();
      if (!muted && !reply.failed && reply.text.trim().isNotEmpty) {
        unawaited(speak(reply.text));
      }
    }
  }

  Future<void> _run(Stream<SseEvent> Function() open, ChatItem reply) async {
    try {
      await _consume(open(), reply);
    } catch (e) {
      reply.failed = true;
      final message = _friendly(e);
      reply.text =
          reply.text.isEmpty ? message : '${reply.text}\n\n⚠️ $message';
    } finally {
      busy = false;
      activityLabel = null;
      reply.streaming = false;
      _notify();
      unawaited(loadSessions());
      if (!muted && !reply.failed && reply.text.trim().isNotEmpty) {
        unawaited(speak(reply.text));
      }
    }
  }

  Future<void> _consume(Stream<SseEvent> stream, ChatItem reply) async {
    await for (final event in stream) {
      final type = event.type;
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
      } else if (type == 'turn.ended' ||
          type == 'done' ||
          type == 'completed') {
        final finalText = event.data['text'] ??
            event.data['content'] ??
            event.data['message'];
        if (finalText is String && reply.text.isEmpty) reply.text = finalText;
        activityLabel = null;
        _notify();
      } else if (type == 'error' || type == 'turn.error') {
        final message =
            event.data['message'] ?? event.data['detail'] ?? 'The turn failed';
        reply.failed = true;
        reply.text = message.toString();
        _notify();
      }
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
      reply.approval = Approval(id: rawId.toString(), tool: tool, args: args);
      return;
    }

    final noteSource =
        data['summary'] ?? data['result'] ?? data['output'] ?? data['message'];
    final note = noteSource is String ? noteSource.trim() : '';
    final label = status.isEmpty ? '$tool ran' : '$tool → $status';
    reply.text += '\n\n· $label${note.isEmpty ? '' : ' — $note'}';
  }

  // ----------------------------------------------------------------- speech

  Future<void> speak(String text) async {
    if (muted) return;
    final body = spokenText(text);
    if (body.isEmpty) return;
    try {
      final bytes =
          await api.synthesize(body, voice: voiceByAgent[agent] ?? agent);
      if (bytes.isEmpty) return;
      final dir = await getTemporaryDirectory();
      final file = File('${dir.path}/xera_tts.wav');
      await file.writeAsBytes(bytes, flush: true);
      final player = _player ??= AudioPlayer();
      await player.stop();
      await player.setFilePath(file.path);
      final sid = sessionId;
      if (sid != null) {
        unawaited(api
            .behaviorFact(sid, 'speech_started', agent: agent)
            .catchError((_) {}));
      }
      unawaited(player.play().then((_) async {
        if (sid != null) {
          await api
              .behaviorFact(sid, 'speech_ended', agent: agent)
              .catchError((_) {});
        }
      }));
    } catch (_) {
      // Voice output is best-effort; never block the conversation.
    }
  }

  Future<void> startRecording() async {
    if (recording || busy) return;
    try {
      if (!await _recorder.hasPermission()) {
        error = 'Microphone permission denied. Grant it in Android settings.';
        _notify();
        return;
      }
      final dir = await getTemporaryDirectory();
      final path =
          '${dir.path}/xera_ptt_${DateTime.now().millisecondsSinceEpoch}.wav';
      await _recorder.start(
        const RecordConfig(
          encoder: AudioEncoder.wav,
          sampleRate: 16000,
          numChannels: 1,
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
    try {
      final path = await _recorder.stop();
      if (path == null) return;
      final file = File(path);
      if (!await file.exists()) return;
      final bytes = await file.readAsBytes();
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
      unawaited(file.delete());
      if (text.trim().isNotEmpty) await send(text);
    } catch (e) {
      busy = false;
      error = 'Transcription failed: ${_friendly(e)}';
      _notify();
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
    if (error is ApiException) return error.toString();
    final text = error.toString();
    return text.replaceFirst('Exception: ', '');
  }

  static String _normalize(String value) =>
      value.trim().replaceFirst(RegExp(r'/+$'), '');
}
