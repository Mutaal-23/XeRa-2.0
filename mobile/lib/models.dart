/// Lightweight data models shared by the UI and [AppState].

class SessionSummary {
  SessionSummary({
    required this.id,
    required this.title,
    this.agent,
    this.updatedAt,
  });

  final String id;
  final String title;
  final String? agent;
  final String? updatedAt;
}

enum ApprovalStatus { pending, approved, denied, expired, failed }

class Approval {
  Approval({
    required this.id,
    required this.tool,
    this.args,
    this.status = ApprovalStatus.pending,
    this.expiresAt,
  });

  final String id;
  final String tool;
  final Map<String, dynamic>? args;
  final DateTime? expiresAt;
  ApprovalStatus status;

  bool get isExpired =>
      status == ApprovalStatus.expired ||
      (expiresAt != null && !expiresAt!.isAfter(DateTime.now()));
  bool get isPending => status == ApprovalStatus.pending && !isExpired;
}

class ChatItem {
  ChatItem({
    required this.id,
    required this.role,
    this.text = '',
    this.streaming = false,
    this.imageId,
    this.imageUrl,
    this.imageAlt,
  });

  final String id;

  /// One of: `user`, `assistant`, `tool`, `system`.
  final String role;

  String text;
  bool streaming;
  bool failed = false;
  Approval? approval;
  String? imageId;
  String? imageUrl;
  String? imageAlt;

  bool get isUser => role == 'user';
  bool get isTool => role == 'tool';
}
