import 'dart:async';

import 'package:flutter/material.dart';

import 'app_state.dart';
import 'chat_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final state = await AppState.create();
  runApp(XeRaApp(state: state));
}

class XeRaApp extends StatefulWidget {
  const XeRaApp({super.key, required this.state});

  final AppState state;

  @override
  State<XeRaApp> createState() => _XeRaAppState();
}

class _XeRaAppState extends State<XeRaApp> with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.state.bootstrap();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.state.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Android may keep the process alive in the background; neither the mic
    // nor the speaker should keep running there.
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.hidden ||
        state == AppLifecycleState.detached) {
      unawaited(widget.state.handleLifecycleStop());
    }
  }

  @override
  Widget build(BuildContext context) {
    const seed = Color(0xFF7C5CFF);
    final scheme =
        ColorScheme.fromSeed(seedColor: seed, brightness: Brightness.dark);
    return MaterialApp(
      title: 'XeRa',
      debugShowCheckedModeBanner: false,
      themeMode: ThemeMode.dark,
      darkTheme: ThemeData(
        useMaterial3: true,
        brightness: Brightness.dark,
        colorScheme: scheme,
        scaffoldBackgroundColor: const Color(0xFF0B0C12),
        canvasColor: const Color(0xFF0E1018),
        appBarTheme: const AppBarTheme(
          backgroundColor: Color(0xFF0B0C12),
          surfaceTintColor: Colors.transparent,
          elevation: 0,
          centerTitle: false,
        ),
        snackBarTheme: const SnackBarThemeData(
          behavior: SnackBarBehavior.floating,
        ),
        textSelectionTheme: TextSelectionThemeData(
          cursorColor: seed,
          selectionColor: seed.withOpacity(0.35),
        ),
      ),
      home: ChatScreen(state: widget.state),
    );
  }
}
