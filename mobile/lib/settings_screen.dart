import 'package:flutter/material.dart';

import 'app_state.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key, required this.state});

  final AppState state;

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late final TextEditingController _base;
  late final TextEditingController _token;
  bool _saving = false;
  bool _tokenVisible = false;
  List<Map<String, dynamic>> _voices = const [];

  @override
  void initState() {
    super.initState();
    _base = TextEditingController(text: widget.state.baseUrl);
    // Never prefill the stored token: keep it out of the widget tree.
    _token = TextEditingController();
    _loadVoices();
  }

  Future<void> _loadVoices() async {
    try {
      final rows = await widget.state.api.voices();
      if (mounted) setState(() => _voices = rows);
    } catch (_) {
      // Voice selection is optional; chat still works without it.
    }
  }

  @override
  void dispose() {
    _base.dispose();
    _token.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    FocusScope.of(context).unfocus();
    setState(() => _saving = true);
    final token = _token.text.trim();
    await widget.state.saveConnection(
      baseUrl: _base.text,
      token: token.isEmpty ? null : token,
    );
    if (!mounted) return;
    setState(() {
      _saving = false;
      _base.text = widget.state.baseUrl;
      _token.clear();
    });
    final state = widget.state;
    final message = state.authBlocked
        ? 'Authentication required — check the API token.'
        : state.offline
            ? 'Saved ${state.baseUrl} — server not reachable.'
            : 'Using ${state.baseUrl}';
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _clearToken() async {
    FocusScope.of(context).unfocus();
    setState(() => _saving = true);
    await widget.state.clearApiToken();
    if (!mounted) return;
    setState(() {
      _saving = false;
      _token.clear();
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('API token cleared.')),
    );
  }

  @override
  Widget build(BuildContext context) {
    final state = widget.state;
    return AnimatedBuilder(
      animation: state,
      builder: (context, _) {
        return Scaffold(
          appBar: AppBar(title: const Text('Settings')),
          body: ListView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
            children: [
              _sectionLabel('SERVER'),
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFF14161F),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: Colors.white.withOpacity(0.06)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    TextField(
                      controller: _base,
                      autocorrect: false,
                      keyboardType: TextInputType.url,
                      textInputAction: TextInputAction.next,
                      decoration: const InputDecoration(
                        labelText: 'Backend URL',
                        hintText: 'https://your-tailnet-host.ts.net',
                        border: OutlineInputBorder(),
                        isDense: true,
                      ),
                    ),
                    const SizedBox(height: 10),
                    TextField(
                      controller: _token,
                      autocorrect: false,
                      enableSuggestions: false,
                      obscureText: !_tokenVisible,
                      keyboardType: TextInputType.visiblePassword,
                      textInputAction: TextInputAction.done,
                      onSubmitted: (_) => _save(),
                      decoration: InputDecoration(
                        labelText: 'API token',
                        hintText: state.hasApiToken
                            ? 'Saved — leave blank to keep on this server'
                            : 'Only if the server has HERA_API_TOKEN',
                        border: const OutlineInputBorder(),
                        isDense: true,
                        suffixIcon: IconButton(
                          tooltip: _tokenVisible ? 'Hide token' : 'Show token',
                          icon: Icon(
                            _tokenVisible
                                ? Icons.visibility_off_outlined
                                : Icons.visibility_outlined,
                            size: 19,
                          ),
                          onPressed: () =>
                              setState(() => _tokenVisible = !_tokenVisible),
                        ),
                      ),
                    ),
                    if (state.hasApiToken)
                      Align(
                        alignment: Alignment.centerRight,
                        child: TextButton(
                          onPressed: _saving ? null : _clearToken,
                          child: const Text('Clear token'),
                        ),
                      ),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            state.authBlocked
                                ? 'Authentication required — token missing or rejected.'
                                : state.offline
                                    ? 'Offline — could not reach the last saved server.'
                                    : 'Connected · ${state.sessions.length} chat(s) loaded',
                            style: TextStyle(
                              fontSize: 11.5,
                              color: state.authBlocked
                                  ? Colors.orangeAccent
                                  : state.offline
                                      ? Colors.orangeAccent
                                      : Colors.white38,
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        FilledButton(
                          onPressed: _saving ? null : _save,
                          child: _saving
                              ? const SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                    color: Colors.white,
                                  ),
                                )
                              : const Text('Save'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              _sectionLabel('AGENT'),
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Wrap(
                  spacing: 8,
                  children: [
                    for (final option in const <String>['hera', 'xeno'])
                      ChoiceChip(
                        label:
                            Text(option[0].toUpperCase() + option.substring(1)),
                        selected: state.agent == option,
                        onSelected: (_) => state.setAgent(option),
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(
                  state.agent == 'hera'
                      ? 'Hera — thinking, planning and explaining.'
                      : 'Xeno — acting, running tools and executing.',
                  style: const TextStyle(fontSize: 12, color: Colors.white38),
                ),
              ),
              _sectionLabel('VOICE'),
              if (_voices.isNotEmpty)
                DropdownButtonFormField<String>(
                  key: ValueKey('voice-${widget.state.agent}'),
                  initialValue: _voices.any((v) =>
                          v['agent'] == widget.state.agent &&
                          v['id'] ==
                              widget.state.voiceByAgent[widget.state.agent])
                      ? widget.state.voiceByAgent[widget.state.agent]
                      : null,
                  decoration: const InputDecoration(
                    labelText: 'Piper voice',
                    border: OutlineInputBorder(),
                  ),
                  items: [
                    for (final voice in _voices)
                      if (voice['agent'] == widget.state.agent &&
                          voice['available'] == true)
                        DropdownMenuItem(
                          value: voice['id'].toString(),
                          child: Text(voice['name'].toString()),
                        ),
                  ],
                  onChanged: (value) {
                    if (value != null) {
                      widget.state.setVoice(widget.state.agent, value);
                    }
                  },
                ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: !state.muted,
                onChanged: (_) => state.toggleMute(),
                title: const Text('Speak replies'),
                subtitle: const Text(
                  'Synthesize each finished answer to WAV and play it.',
                  style: TextStyle(fontSize: 12),
                ),
              ),
              _sectionLabel('CONVERSATION'),
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.add_comment_outlined, size: 20),
                title: const Text('Start a new chat'),
                subtitle: Text(
                  state.sessionId == null
                      ? 'No active session'
                      : 'Session ${state.sessionId}',
                  style: const TextStyle(fontSize: 11.5),
                ),
                onTap: () {
                  state.newChat();
                  Navigator.of(context).pop();
                },
              ),
            ],
          ),
        );
      },
    );
  }

  Widget _sectionLabel(String text) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 22, 4, 8),
      child: Text(
        text,
        style: const TextStyle(
          fontSize: 10.5,
          letterSpacing: 1.6,
          fontWeight: FontWeight.w600,
          color: Colors.white38,
        ),
      ),
    );
  }
}
