import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:xera/app_state.dart';
import 'package:xera/chat_screen.dart';

/// One playback owner: her reply is synthesized and played at most once, the
/// microphone is never opened over her own voice, and a cancelled or stale
/// synthesis never reaches the speaker.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    // The recorder plugin has no test implementation.
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
      const MethodChannel('com.llfbandit.record/messages'),
      (call) async => null,
    );
    HttpOverrides.global = null;
  });

  /// A backend that records every path it is asked for.
  Future<HttpServer> backend(
    List<String> seen, {
    Duration synthDelay = Duration.zero,
    int synthBytes = 0,
  }) async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      seen.add(request.uri.path);
      await request.drain<void>();
      if (request.uri.path == '/api/v1/speech/synthesize') {
        if (synthDelay > Duration.zero) {
          await Future<void>.delayed(synthDelay);
        }
        request.response.headers.contentType = ContentType('audio', 'wav');
        request.response.add(Uint8List(synthBytes));
      } else {
        request.response.headers.contentType = ContentType.json;
        request.response.write(jsonEncode(<String, dynamic>{}));
      }
      await request.response.close();
    });
    return server;
  }

  Future<AppState> stateFor(HttpServer server, {bool muted = false}) async {
    SharedPreferences.setMockInitialValues(<String, Object>{
      'xera.base_url': 'http://127.0.0.1:${server.port}',
      'xera.muted': muted,
    });
    return AppState.create();
  }

  test('muting her voice never synthesizes anything', () async {
    final seen = <String>[];
    final server = await backend(seen);
    final state = await stateFor(server, muted: true);
    try {
      expect(state.muted, isTrue);
      await state.speak('I missed you too.', replyId: 'r1');
      expect(seen.where((path) => path.endsWith('/synthesize')), isEmpty);
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('one reply is synthesized once even if completion fires twice',
      () async {
    final seen = <String>[];
    final server = await backend(seen);
    final state = await stateFor(server);
    try {
      await Future.wait([
        state.speak('Still here.', replyId: 'reply-1'),
        state.speak('Still here.', replyId: 'reply-1'),
      ]);
      expect(seen.where((path) => path.endsWith('/synthesize')), hasLength(1));
      // A different reply is a different utterance and may speak.
      await state.speak('Different line.', replyId: 'reply-2');
      expect(seen.where((path) => path.endsWith('/synthesize')), hasLength(2));
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('stopping the voice drops a synthesis that is still in flight',
      () async {
    final seen = <String>[];
    final server = await backend(
      seen,
      synthDelay: const Duration(milliseconds: 150),
      synthBytes: 4,
    );
    final state = await stateFor(server);
    state.sessionId = 's1';
    try {
      final pending = state.speak('A long answer.', replyId: 'r9');
      await Future<void>.delayed(const Duration(milliseconds: 20));
      await state.stopSpeaking();
      await pending;
      expect(state.speaking, isFalse);
      // The stale render must not be announced or played.
      expect(
        seen.where((path) => path.endsWith('/behavior')),
        isEmpty,
      );
      expect(state.canStartRecording, isTrue);
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('stopSpeaking is safe before any player exists', () async {
    final seen = <String>[];
    final server = await backend(seen);
    final state = await stateFor(server);
    try {
      await state.stopSpeaking();
      expect(state.speaking, isFalse);
      expect(state.canStartRecording, isTrue);
      state.busy = true;
      expect(state.canStartRecording, isFalse);
    } finally {
      state.api.close();
      await server.close(force: true);
    }
  });

  test('the avatar web view is silenced so only the app can speak', () {
    // Muting the page is what stops a second, independent audio route.
    expect(kAvatarSilenceScript, contains("localStorage.setItem('xera-muted'"));
    expect(kAvatarSilenceScript, contains('HTMLMediaElement'));
    expect(kAvatarSilenceScript, contains('pause()'));
    expect(kAvatarSilenceScript, contains('Promise.reject'));
  });
}
