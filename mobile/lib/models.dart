/// Lightweight data models shared by the UI and [AppState].
library;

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

/// Map the server's approval status text onto the client enum.
ApprovalStatus? approvalStatusFrom(String raw) {
  switch (raw.trim().toLowerCase()) {
    case 'pending':
      return ApprovalStatus.pending;
    case 'approved':
    case 'approve':
      return ApprovalStatus.approved;
    case 'denied':
    case 'deny':
      return ApprovalStatus.denied;
    case 'expired':
      return ApprovalStatus.expired;
    case 'failed':
    case 'error':
      return ApprovalStatus.failed;
  }
  return null;
}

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
