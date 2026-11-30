import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

import 'api.dart';
import 'app_state.dart';
import 'models.dart';
import 'settings_screen.dart';

/// Injected into the avatar WebView on every navigation. It mutes the page's
/// own speech path (`localStorage` is what the web client reads at start-up)
/// and refuses any media playback, so the native player stays the only owner
/// of the speaker. Rejection is deliberate: the page's speech code treats a
/// failed `play()` as "drop this chunk", which is exactly what we want.
const String kAvatarSilenceScript = r"""
(function () {
  try { localStorage.setItem('xera-muted', '1'); } catch (e) {}
  try {
    var nodes = document.querySelectorAll('audio,video');
    for (var i = 0; i < nodes.length; i += 1) {
      try {
        nodes[i].pause();
        nodes[i].muted = true;
        nodes[i].removeAttribute('src');
        nodes[i].load();
      } catch (e) {}
    }
  } catch (e) {}
  try {
    var proto = window.HTMLMediaElement && window.HTMLMediaElement.prototype;
    if (proto && !proto.__xeraSilenced) {
      proto.__xeraSilenced = true;
      proto.play = function () {
        try { this.pause(); } catch (e) {}
        return Promise.reject(new Error('xera: avatar audio is owned by the app'));
      };
    }
  } catch (e) {}
})();
""";

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.state});

  final AppState state;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final TextEditingController _input = TextEditingController();
  final ScrollController _scroll = ScrollController();

  WebViewController? _web;
  bool _avatarCreated = false;
  bool _avatarOpen = false;
  String _webUrl = '';
  String? _avatarCookie;
  String? _draftSession;

  @override
  void initState() {
    super.initState();
    _draftSession = widget.state.sessionId;
    _input.text = widget.state.draft;
    widget.state.addListener(_onStateChanged);
  }

  @override
  void dispose() {
    widget.state.removeListener(_onStateChanged);
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _onStateChanged() {
    if (!mounted) return;
    final session = widget.state.sessionId;
    if (session != _draftSession) {
      _draftSession = session;
      final draft = widget.state.draft;
      if (_input.text != draft) {
        _input.text = draft;
        _input.selection = TextSelection.collapsed(offset: draft.length);
      }
    }
    WidgetsBinding.instance.addPostFrameCallback((_) => _autoscroll());
  }

  void _autoscroll() {
    if (!_scroll.hasClients) return;
    final position = _scroll.position;
    if (position.maxScrollExtent - position.pixels < 400) {
      _scroll.animateTo(
        position.maxScrollExtent,
        duration: const Duration(milliseconds: 180),
        curve: Curves.easeOut,
      );
    }
  }

  void _submit() {
    final text = _input.text;
    if (text.trim().isEmpty) return;
    _input.clear();
    unawaited(widget.state.clearDraft());
    FocusScope.of(context).unfocus();
    widget.state.send(text);
  }

  Future<void> _toggleAvatar() async {
    final state = widget.state;
    if (_avatarOpen) {
      setState(() => _avatarOpen = false);
      return;
    }
    try {
      final url = state.avatarUrl;
      final cookie = state.avatarSessionCookie;
      final cookieChanged = _avatarCookie != cookie;
      final cookies = WebViewCookieManager();
      if (cookie != null) {
        await cookies.setCookie(WebViewCookie(
          name: xeraSessionCookieName,
          value: cookie,
          domain: Uri.parse(state.baseUrl).host,
          path: '/',
        ));
      } else if (state.authRequired) {
        await cookies.clearCookies();
      }
      if (!_avatarCreated) {
        _web = WebViewController()
          ..setJavaScriptMode(JavaScriptMode.unrestricted)
          ..setBackgroundColor(const Color(0xFF10121B))
          ..setNavigationDelegate(NavigationDelegate(
            // Silence the page on every load, not just the first one: the
            // avatar view may never own the speaker.
            onPageStarted: (_) => _silenceAvatar(),
            onPageFinished: (_) => _silenceAvatar(),
          ))
          ..loadRequest(Uri.parse(url));
        _avatarCreated = true;
        _webUrl = url;
      } else if (_webUrl != url || cookieChanged) {
        _webUrl = url;
        await _web?.loadRequest(Uri.parse(url));
      }
      _avatarCookie = cookie;
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Avatar unavailable: $e')),
        );
      }
      return;
    }
    if (!mounted) return;
    setState(() => _avatarOpen = true);
  }

  /// The avatar WebView is a visual surface on mobile. Speech belongs to the
  /// native just_audio player, so the page is muted and its media element is
  /// neutralised before it can open a second audio route: that route ignored
  /// the app's mute switch and made every line sound doubled.
  void _silenceAvatar() {
    final web = _web;
    if (web == null) return;
    unawaited(web.runJavaScript(kAvatarSilenceScript).catchError((_) {}));
  }

  @override
  Widget build(BuildContext context) {
    final state = widget.state;
    return AnimatedBuilder(
      animation: state,
      builder: (context, _) {
        return Scaffold(
          drawer: _buildDrawer(context, state),
          appBar: _buildAppBar(context, state),
          body: Column(
            children: [
              if (state.error != null)
                _ErrorBanner(
                    message: state.error!, onDismiss: state.clearError),
              if (state.authBlocked) _AuthBanner(onOpenSettings: _openSettings),
              _buildAvatarPanel(),
              Expanded(child: _buildMessages(state)),
              if (state.canRetry) _RetryBar(onRetry: state.retryLast),
              _buildComposer(context, state),
            ],
          ),
        );
      },
    );
  }

  void _openSettings() {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => SettingsScreen(state: widget.state),
      ),
    );
  }

  // -------------------------------------------------------------- app chrome

  PreferredSizeWidget _buildAppBar(BuildContext context, AppState state) {
    return AppBar(
      leading: Builder(
        builder: (context) => IconButton(
          tooltip: 'Menu',
          icon: const Icon(Icons.menu_rounded),
          onPressed: () {
            unawaited(widget.state.loadSessions());
            final id = widget.state.sessionId;
            if (id != null && !widget.state.busy) {
              unawaited(
                  widget.state.openSession(id, silent: true, force: true));
            }
            Scaffold.of(context).openDrawer();
          },
        ),
      ),
      titleSpacing: 0,
      title: Row(
        children: [
          const _Logo(size: 26),
          const SizedBox(width: 10),
          Flexible(
            child: _AgentSwitch(
              agent: state.agent,
              onChanged: state.setAgent,
            ),
          ),
        ],
      ),
      actions: [
        IconButton(
          tooltip: state.muted ? 'Unmute voice replies' : 'Mute voice replies',
          icon: Icon(
            state.muted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
            size: 21,
          ),
          onPressed: state.toggleMute,
        ),
        IconButton(
          tooltip: _avatarOpen ? 'Hide avatar' : 'Show avatar',
          icon: Icon(
            _avatarOpen ? Icons.expand_less_rounded : Icons.face_outlined,
            size: 22,
          ),
          onPressed: _toggleAvatar,
        ),
      ],
    );
  }

  Widget _buildAvatarPanel() {
    if (!_avatarCreated || _web == null) return const SizedBox.shrink();
    return AnimatedSize(
      duration: const Duration(milliseconds: 220),
      curve: Curves.easeOutCubic,
      alignment: Alignment.topCenter,
      child: Offstage(
        offstage: !_avatarOpen,
        child: Container(
          height: 190,
          width: double.infinity,
          margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          clipBehavior: Clip.antiAlias,
          decoration: BoxDecoration(
            color: const Color(0xFF10121B),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: Colors.white.withOpacity(0.07)),
          ),
          child: WebViewWidget(controller: _web!),
        ),
      ),
    );
  }

  Widget _buildDrawer(BuildContext context, AppState state) {
    return Drawer(
      backgroundColor: const Color(0xFF0E1018),
      child: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 20, 20, 10),
              child: Row(
                children: [
                  const _Logo(size: 34),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'XeRa',
                          style: TextStyle(
                              fontSize: 18, fontWeight: FontWeight.w700),
                        ),
                        Text(
                          state.offline
                              ? 'offline · ${state.baseUrl}'
                              : 'connected · ${state.baseUrl}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            fontSize: 11,
                            color: state.offline
                                ? Colors.orangeAccent
                                : Colors.greenAccent.withOpacity(0.8),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
              child: FilledButton.tonalIcon(
                onPressed: () {
                  Navigator.of(context).pop();
                  state.newChat();
                },
                icon: const Icon(Icons.add_comment_outlined, size: 18),
                label: const Text('New chat'),
                style: FilledButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                ),
              ),
            ),
            const Divider(height: 1, color: Colors.white12),
            const Padding(
              padding: EdgeInsets.fromLTRB(20, 12, 20, 4),
              child: Text(
                'CHATS',
                style: TextStyle(
                    fontSize: 10, letterSpacing: 1.6, color: Colors.white38),
              ),
            ),
            Expanded(
              child: state.sessions.isEmpty
                  ? const Center(
                      child: Padding(
                        padding: EdgeInsets.all(24),
                        child: Text(
                          'No saved chats yet.\nStart one below.',
                          textAlign: TextAlign.center,
                          style:
                              TextStyle(fontSize: 12.5, color: Colors.white38),
                        ),
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.only(bottom: 8),
                      itemCount: state.sessions.length,
                      itemBuilder: (context, index) {
                        final session = state.sessions[index];
                        final selected = session.id == state.sessionId;
                        return ListTile(
                          dense: true,
                          selected: selected,
                          selectedTileColor: Colors.white.withOpacity(0.05),
                          leading: Icon(
                            Icons.chat_bubble_outline_rounded,
                            size: 17,
                            color: selected ? Colors.white70 : Colors.white38,
                          ),
                          title: Text(
                            session.title,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 13.5),
                          ),
                          subtitle: session.agent == null
                              ? null
                              : Text(
                                  session.agent!,
                                  style: const TextStyle(
                                      fontSize: 11, color: Colors.white38),
                                ),
                          onTap: () {
                            Navigator.of(context).pop();
                            state.openSession(session.id);
                          },
                        );
                      },
                    ),
            ),
            const Divider(height: 1, color: Colors.white12),
            ListTile(
              leading: const Icon(Icons.settings_outlined, size: 19),
              title: const Text('Settings', style: TextStyle(fontSize: 14)),
              onTap: () {
                final navigator = Navigator.of(context);
                navigator.pop();
                navigator.push(
                  MaterialPageRoute<void>(
                    builder: (_) => SettingsScreen(state: state),
                  ),
                );
              },
            ),
          ],
        ),
      ),
    );
  }

  // --------------------------------------------------------------- messages

  Widget _buildMessages(AppState state) {
    final items = state.items;
    if (items.isEmpty) {
      if (state.authBlocked) {
        return _AuthRequired(
          onOpenSettings: _openSettings,
          onRecheck: state.recheckAuth,
        );
      }
      return _EmptyState(
        onPrompt: (text) {
          _input.text = text;
          _submit();
        },
      );
    }
    return ListView.builder(
      controller: _scroll,
      padding: const EdgeInsets.fromLTRB(12, 14, 12, 8),
      itemCount: items.length,
      itemBuilder: (context, index) {
        final item = items[index];
        return _MessageBubble(
          item: item,
          activityStage: state.activityStage,
          activityLabel: state.activityLabel,
          onResolve: state.resolveApproval,
          imageHeaders: state.api.authHeaders,
        );
      },
    );
  }

  // ---------------------------------------------------------------- composer

  Widget _buildComposer(BuildContext context, AppState state) {
    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
        decoration: BoxDecoration(
          color: const Color(0xFF10121B),
          border:
              Border(top: BorderSide(color: Colors.white.withOpacity(0.06))),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            _MicButton(
              recording: state.recording,
              // A live recording must always be stoppable; starting one is
              // blocked while she is thinking or speaking.
              enabled: state.recording || state.canStartRecording,
              onStart: state.startRecording,
              onStop: state.stopRecordingAndTranscribe,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: TextField(
                controller: _input,
                minLines: 1,
                maxLines: 5,
                onChanged: state.saveDraft,
                textInputAction: TextInputAction.newline,
                keyboardType: TextInputType.multiline,
                style: const TextStyle(fontSize: 15, height: 1.3),
                decoration: InputDecoration(
                  isDense: true,
                  hintText: state.recording ? 'Listening…' : 'Message XeRa',
                  filled: true,
                  fillColor: const Color(0xFF171A26),
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 16, vertical: 13),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(22),
                    borderSide: BorderSide.none,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            state.canStop
                ? _StopButton(onPressed: state.stop)
                : _SendButton(busy: state.busy, onPressed: _submit),
          ],
        ),
      ),
    );
  }
}

// --------------------------------------------------------------------- pieces

class _Logo extends StatelessWidget {
  const _Logo({required this.size});

  final double size;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: const BoxDecoration(
        shape: BoxShape.circle,
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0xFF7C5CFF), Color(0xFF3FB8FF)],
        ),
      ),
      child: Text(
        'X',
        style: TextStyle(
          fontSize: size * 0.52,
          fontWeight: FontWeight.w800,
          color: Colors.white,
        ),
      ),
    );
  }
}

class _AgentSwitch extends StatelessWidget {
  const _AgentSwitch({required this.agent, required this.onChanged});

  final String agent;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    const agents = <String>['hera', 'xeno'];
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: const Color(0xFF171A26),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withOpacity(0.06)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final option in agents)
            GestureDetector(
              onTap: () => onChanged(option),
              behavior: HitTestBehavior.opaque,
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 160),
                padding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 5),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(999),
                  gradient: option == agent
                      ? const LinearGradient(
                          colors: [Color(0xFF7C5CFF), Color(0xFF3FB8FF)],
                        )
                      : null,
                ),
                child: Text(
                  '${option[0].toUpperCase()}${option.substring(1)}',
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                    color: option == agent ? Colors.white : Colors.white54,
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _MessageBody extends StatelessWidget {
  const _MessageBody(this.text, this.textColor);

  final String text;
  final Color textColor;

  @override
  Widget build(BuildContext context) {
    final match = RegExp(
      r'^\s*(\([^()\n]{1,160}\)|\*[^*\n]{1,160}\*)\s*(?:\n+|$)',
    ).firstMatch(text);
    if (match == null) {
      return Text(text,
          style: TextStyle(fontSize: 15, height: 1.35, color: textColor));
    }
    final rest = text.substring(match.end);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          match.group(1) ?? '',
          style: const TextStyle(
            fontSize: 13,
            height: 1.3,
            fontStyle: FontStyle.italic,
            color: Colors.white54,
          ),
        ),
        if (rest.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(rest,
              style: TextStyle(fontSize: 15, height: 1.35, color: textColor)),
        ],
      ],
    );
  }
}

class _GeneratedImage extends StatelessWidget {
  const _GeneratedImage(this.url, this.alt, this.headers);

  final String url;
  final String alt;
  final Map<String, String> headers;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 10),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(12),
            child: Image.network(
              url,
              headers: headers,
              fit: BoxFit.cover,
              loadingBuilder: (context, child, progress) {
                if (progress == null) return child;
                return const SizedBox(
                  height: 120,
                  child:
                      Center(child: CircularProgressIndicator(strokeWidth: 2)),
                );
              },
              errorBuilder: (context, error, stack) => const SizedBox(
                height: 80,
                child: Center(
                  child: Text('Image unavailable',
                      style: TextStyle(color: Colors.white54)),
                ),
              ),
            ),
          ),
          if (alt.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(alt,
                style: const TextStyle(fontSize: 11, color: Colors.white54)),
          ],
        ],
      ),
    );
  }
}

class _ThinkingDots extends StatefulWidget {
  const _ThinkingDots();

  @override
  State<_ThinkingDots> createState() => _ThinkingDotsState();
}

class _ThinkingDotsState extends State<_ThinkingDots>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..repeat();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: _controller,
      builder: (context, _) => Row(
        mainAxisSize: MainAxisSize.min,
        children: List.generate(3, (index) {
          final phase = (_controller.value + 1 - index * 0.16) % 1;
          final pulse = (math.sin(phase * 2 * math.pi) + 1) / 2;
          return Opacity(
            opacity: 0.25 + pulse * 0.75,
            child: Transform.translate(
              offset: Offset(0, -2 * pulse),
              child: Container(
                width: 5,
                height: 5,
                margin: EdgeInsets.only(right: index == 2 ? 0 : 4),
                decoration: const BoxDecoration(
                  color: Colors.white54,
                  shape: BoxShape.circle,
                ),
              ),
            ),
          );
        }),
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  const _MessageBubble({
    required this.item,
    required this.activityStage,
    required this.activityLabel,
    required this.onResolve,
    this.imageHeaders = const <String, String>{},
  });

  final ChatItem item;
  final String activityStage;
  final String? activityLabel;
  final Map<String, String> imageHeaders;
  final void Function(ChatItem item, Approval approval, bool approve) onResolve;

  @override
  Widget build(BuildContext context) {
    final isUser = item.isUser;
    final textColor = item.failed
        ? const Color(0xFFFF9EA3)
        : (isUser ? Colors.white : Colors.white.withOpacity(0.92));

    if (!isUser && item.streaming && item.text.isEmpty) {
      return Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const _ThinkingDots(),
            if (activityStage != 'thinking' && activityLabel != null) ...[
              const SizedBox(width: 8),
              Text(
                activityLabel!,
                style: const TextStyle(fontSize: 12, color: Colors.white54),
              ),
            ],
          ],
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Align(
        alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
        child: Container(
          constraints: BoxConstraints(
            maxWidth: MediaQuery.of(context).size.width * 0.84,
          ),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: isUser ? null : const Color(0xFF14161F),
            gradient: isUser
                ? const LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [Color(0xFF6C4CFF), Color(0xFF4A7BFF)],
                  )
                : null,
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(16),
              topRight: const Radius.circular(16),
              bottomLeft: Radius.circular(isUser ? 16 : 4),
              bottomRight: Radius.circular(isUser ? 4 : 16),
            ),
            border: isUser
                ? null
                : Border.all(color: Colors.white.withOpacity(0.06)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              if (item.isTool)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: const [
                      Icon(Icons.build_outlined,
                          size: 12, color: Colors.amberAccent),
                      SizedBox(width: 6),
                      Text(
                        'tool',
                        style: TextStyle(
                          fontSize: 10,
                          letterSpacing: 1.2,
                          color: Colors.amberAccent,
                        ),
                      ),
                    ],
                  ),
                ),
              if (item.text.isNotEmpty) _MessageBody(item.text, textColor),
              if (item.imageUrl != null)
                _GeneratedImage(
                  item.imageUrl!,
                  item.imageAlt ?? 'Generated image',
                  imageHeaders,
                ),
              if (item.approval != null)
                Padding(
                  padding: const EdgeInsets.only(top: 10),
                  child: _ApprovalCard(
                    approval: item.approval!,
                    onResolve: (approval, approve) =>
                        onResolve(item, approval, approve),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ApprovalCard extends StatelessWidget {
  const _ApprovalCard({required this.approval, required this.onResolve});

  final Approval approval;
  final void Function(Approval approval, bool approve) onResolve;

  @override
  Widget build(BuildContext context) {
    final pending = approval.isPending;
    final args = approval.args;
    var argsText = '';
    if (args != null && args.isNotEmpty) {
      try {
        argsText = const JsonEncoder.withIndent('  ').convert(args);
      } catch (_) {
        argsText = args.toString();
      }
      if (argsText.length > 600) argsText = '${argsText.substring(0, 600)}…';
    }

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Colors.amber.withOpacity(0.06),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: Colors.amber.withOpacity(0.3)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              const Icon(Icons.gpp_maybe_outlined,
                  size: 16, color: Colors.amberAccent),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  'Approval needed · ${approval.tool}',
                  style: const TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                    color: Colors.amberAccent,
                  ),
                ),
              ),
            ],
          ),
          if (argsText.isNotEmpty)
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(top: 8),
              padding: const EdgeInsets.all(8),
              decoration: BoxDecoration(
                color: Colors.black.withOpacity(0.3),
                borderRadius: BorderRadius.circular(8),
              ),
              child: Text(
                argsText,
                style: const TextStyle(
                  fontFamily: 'monospace',
                  fontSize: 11,
                  height: 1.3,
                  color: Colors.white70,
                ),
              ),
            ),
          if (pending)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => onResolve(approval, false),
                      style: OutlinedButton.styleFrom(
                        foregroundColor: Colors.white70,
                        padding: const EdgeInsets.symmetric(vertical: 9),
                      ),
                      child: const Text('Deny'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: FilledButton(
                      onPressed: () => onResolve(approval, true),
                      style: FilledButton.styleFrom(
                        backgroundColor: Colors.amber,
                        foregroundColor: Colors.black,
                        padding: const EdgeInsets.symmetric(vertical: 9),
                      ),
                      child: const Text('Approve'),
                    ),
                  ),
                ],
              ),
            )
          else
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                switch (approval.status) {
                  ApprovalStatus.approved => 'Approved — resuming…',
                  ApprovalStatus.denied => 'Denied',
                  ApprovalStatus.expired => 'Expired',
                  ApprovalStatus.failed => 'Could not resolve approval',
                  ApprovalStatus.pending => '',
                },
                style: const TextStyle(fontSize: 12, color: Colors.white54),
              ),
            ),
        ],
      ),
    );
  }
}

class _MicButton extends StatelessWidget {
  const _MicButton({
    required this.recording,
    required this.enabled,
    required this.onStart,
    required this.onStop,
  });

  final bool recording;
  final bool enabled;
  final Future<void> Function() onStart;
  final Future<void> Function() onStop;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: 'Push to talk',
      child: GestureDetector(
        onTapDown: enabled ? (_) => onStart() : null,
        onTapUp: enabled ? (_) => onStop() : null,
        onTapCancel: enabled ? () => onStop() : null,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          width: 46,
          height: 46,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color:
                recording ? const Color(0xFFE5484D) : const Color(0xFF171A26),
            border: Border.all(
              color: recording
                  ? const Color(0xFFFF8A8F)
                  : Colors.white.withOpacity(0.08),
            ),
          ),
          child: Opacity(
            // Speaking or thinking blocks the start of a take; show it.
            opacity: enabled ? 1 : 0.45,
            child: Icon(
              recording ? Icons.mic_rounded : Icons.mic_none_rounded,
              color: recording ? Colors.white : Colors.white70,
              size: 22,
            ),
          ),
        ),
      ),
    );
  }
}

class _SendButton extends StatelessWidget {
  const _SendButton({required this.busy, required this.onPressed});

  final bool busy;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 46,
      height: 46,
      child: Material(
        shape: const CircleBorder(),
        clipBehavior: Clip.antiAlias,
        color: Colors.transparent,
        child: Ink(
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            gradient: busy
                ? null
                : const LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [Color(0xFF7C5CFF), Color(0xFF3FB8FF)],
                  ),
            color: busy ? const Color(0xFF232634) : null,
          ),
          child: InkWell(
            onTap: busy ? null : onPressed,
            child: Center(
              child: busy
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(
                          strokeWidth: 2, color: Colors.white70),
                    )
                  : const Icon(Icons.arrow_upward_rounded,
                      size: 20, color: Colors.white),
            ),
          ),
        ),
      ),
    );
  }
}

class _StopButton extends StatelessWidget {
  const _StopButton({required this.onPressed});

  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 46,
      height: 46,
      child: Tooltip(
        message: 'Stop generating',
        child: Material(
          shape: const CircleBorder(),
          clipBehavior: Clip.antiAlias,
          color: const Color(0xFFE5484D),
          child: InkWell(
            onTap: onPressed,
            child: const Center(
              child: Icon(Icons.stop_rounded, size: 22, color: Colors.white),
            ),
          ),
        ),
      ),
    );
  }
}

class _RetryBar extends StatelessWidget {
  const _RetryBar({required this.onRetry});

  final Future<void> Function() onRetry;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFF221420),
      child: InkWell(
        onTap: () => onRetry(),
        child: const Padding(
          padding: EdgeInsets.fromLTRB(14, 9, 14, 9),
          child: Row(
            children: [
              Icon(Icons.refresh_rounded, size: 16, color: Color(0xFFFF9EA3)),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  'The last message failed. Tap to retry.',
                  style: TextStyle(fontSize: 12, color: Color(0xFFFFC7CA)),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message, required this.onDismiss});

  final String message;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFF2A1218),
      child: InkWell(
        onTap: onDismiss,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 10, 8, 10),
          child: Row(
            children: [
              const Icon(Icons.error_outline,
                  size: 16, color: Color(0xFFFF9EA3)),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  message,
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style:
                      const TextStyle(fontSize: 12, color: Color(0xFFFFC7CA)),
                ),
              ),
              IconButton(
                onPressed: onDismiss,
                icon: const Icon(Icons.close_rounded,
                    size: 16, color: Color(0xFFFF9EA3)),
                tooltip: 'Dismiss',
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _EmptyState extends StatelessWidget {
  const _EmptyState({required this.onPrompt});

  final ValueChanged<String> onPrompt;

  static const List<String> _prompts = <String>[
    'What can you do?',
    'Give me a quick status summary',
    'Walk me through the last turn',
  ];

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const _Logo(size: 64),
            const SizedBox(height: 18),
            const Text(
              'XeRa',
              style: TextStyle(
                  fontSize: 22,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.4),
            ),
            const SizedBox(height: 6),
            const Text(
              'Hera thinks, Xeno acts. Hold the mic to talk,\nthe reply is read back automatically.',
              textAlign: TextAlign.center,
              style:
                  TextStyle(fontSize: 13, height: 1.4, color: Colors.white38),
            ),
            const SizedBox(height: 22),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              alignment: WrapAlignment.center,
              children: [
                for (final prompt in _prompts)
                  ActionChip(
                    label: Text(prompt, style: const TextStyle(fontSize: 12)),
                    backgroundColor: const Color(0xFF171A26),
                    side: BorderSide(color: Colors.white.withOpacity(0.08)),
                    onPressed: () => onPrompt(prompt),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Persistent strip shown whenever the backend wants a token we do not have.
class _AuthBanner extends StatelessWidget {
  const _AuthBanner({required this.onOpenSettings});

  final VoidCallback onOpenSettings;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFF2A1B12),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 6, 6, 6),
        child: Row(
          children: [
            const Icon(Icons.lock_outline_rounded,
                size: 17, color: Colors.orangeAccent),
            const SizedBox(width: 10),
            const Expanded(
              child: Text(
                'Authentication required. Add the API token in Settings.',
                style: TextStyle(fontSize: 12.5, color: Colors.orangeAccent),
              ),
            ),
            TextButton(
              onPressed: onOpenSettings,
              child: const Text('Settings'),
            ),
          ],
        ),
      ),
    );
  }
}

/// Full-screen honest state used when no transcript is available yet.
class _AuthRequired extends StatelessWidget {
  const _AuthRequired({
    required this.onOpenSettings,
    required this.onRecheck,
  });

  final VoidCallback onOpenSettings;
  final Future<void> Function() onRecheck;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.lock_outline_rounded,
                size: 48, color: Colors.orangeAccent),
            const SizedBox(height: 16),
            const Text(
              'This server needs a token',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 8),
            const Text(
              'The backend has authentication enabled. Open Settings and paste '
              'the API token to start chatting.',
              textAlign: TextAlign.center,
              style:
                  TextStyle(fontSize: 13, height: 1.4, color: Colors.white38),
            ),
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: onOpenSettings,
              icon: const Icon(Icons.settings_outlined, size: 18),
              label: const Text('Open Settings'),
            ),
            const SizedBox(height: 6),
            TextButton(
              onPressed: () => onRecheck(),
              child: const Text('Check again'),
            ),
          ],
        ),
      ),
    );
  }
}
