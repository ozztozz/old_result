import 'meet.dart';
import 'race_result.dart';

/// Canlı Yarış Takip Modelleri

class LiveProgress {
  final int processed;
  final int total;

  LiveProgress({required this.processed, required this.total});

  factory LiveProgress.fromJson(Map<String, dynamic> json) {
    return LiveProgress(
      processed: json['processed'] as int? ?? 0,
      total: json['total'] as int? ?? 0,
    );
  }
}

class LiveMeetSummary {
  final int id;
  final int? meetId;
  final String name;
  final String city;
  final String date;
  final String status;
  final int totalAthletes;
  final LiveProgress startListProgress;
  final LiveProgress resultListProgress;
  final String? lastActivity;
  final String? ageRange;

  LiveMeetSummary({
    required this.id,
    this.meetId,
    required this.name,
    required this.city,
    required this.date,
    required this.status,
    required this.totalAthletes,
    required this.startListProgress,
    required this.resultListProgress,
    this.lastActivity,
    this.ageRange,
  });

  factory LiveMeetSummary.fromJson(Map<String, dynamic> json) {
    final startProg = json['start_list_progress'] as Map<String, dynamic>? ?? {};
    final resultProg = json['result_list_progress'] as Map<String, dynamic>? ?? {};

    return LiveMeetSummary(
      id: json['id'] as int,
      meetId: json['meet_id'] as int?,
      name: json['name'] as String? ?? 'Canlı Yarış',
      city: json['city'] as String? ?? '',
      date: json['date'] as String? ?? '',
      status: json['status'] as String? ?? 'BEKLIYOR',
      totalAthletes: json['total_athletes'] as int? ?? 0,
      startListProgress: LiveProgress.fromJson(startProg),
      resultListProgress: LiveProgress.fromJson(resultProg),
      lastActivity: json['last_activity'] as String?,
      ageRange: json['age_range'] as String?,
    );
  }

  /// Arşiv / arama müsabakasını canlı sekmesinde veya detay ekranında açmak için dönüştürür.
  factory LiveMeetSummary.fromMeetSummary(MeetSummary meet) {
    return LiveMeetSummary(
      id: meet.id > 0 ? -meet.id : 0,
      meetId: meet.id,
      name: meet.name,
      city: meet.city,
      date: meet.startDate,
      status: 'TAMAMLANDI',
      totalAthletes: meet.totalAthletes,
      startListProgress: LiveProgress(
        processed: meet.totalRaces,
        total: meet.totalRaces,
      ),
      resultListProgress: LiveProgress(
        processed: meet.totalRaces,
        total: meet.totalRaces,
      ),
    );
  }
}

class LiveEventProgramItem {
  final String eventNo;
  final String? round;
  final int? day;
  final String? estimatedTime;
  final String name;
  final int? distance;
  final String stroke;
  final String strokeLabel;
  final String? gender;
  final String? ageGroup;
  final bool isPending;
  final String status;
  final int totalAthletes;

  LiveEventProgramItem({
    required this.eventNo,
    this.round,
    this.day,
    this.estimatedTime,
    required this.name,
    this.distance,
    required this.stroke,
    required this.strokeLabel,
    this.gender,
    this.ageGroup,
    this.isPending = true,
    this.status = 'Bekliyor',
    this.totalAthletes = 0,
  });

  factory LiveEventProgramItem.fromJson(Map<String, dynamic> json) {
    final dist = json['distance'] as int?;
    final sLabel = json['stroke_label'] as String? ?? '';
    final defaultName = dist != null && dist > 0 ? '$dist m $sLabel'.trim() : sLabel;

    return LiveEventProgramItem(
      eventNo: json['event_no'] as String? ?? '',
      round: json['round'] as String?,
      day: (json['day'] as num?)?.toInt(),
      estimatedTime: json['estimated_time'] as String?,
      name: json['name'] as String? ?? (defaultName.isNotEmpty ? defaultName : 'Yarış'),
      distance: dist,
      stroke: json['stroke'] as String? ?? '',
      strokeLabel: sLabel,
      gender: json['gender'] as String?,
      ageGroup: json['age_group'] as String?,
      isPending: json['is_pending'] as bool? ?? (json['status'] != 'Sonuçlandı'),
      status: json['status'] as String? ?? 'Bekliyor',
      totalAthletes: json['total_athletes'] as int? ?? 0,
    );
  }

  /// Temiz yarış başlığı (Mesafe + Stil + varsa Tur, örn: "50m Serbest (Final)")
  String get displayTitle {
    final parts = <String>[];
    if (distance != null && distance! > 0) parts.add('${distance}m');
    if (strokeLabel.isNotEmpty) parts.add(strokeLabel);
    final base = parts.isNotEmpty ? parts.join(' ') : name;
    if (round != null && round!.isNotEmpty && !base.contains(round!)) {
      return '$base ($round)';
    }
    return base;
  }

  /// Cinsiyet Etiketi (Erkekler / Kadınlar)
  String get genderLabel {
    if (gender == null || gender!.isEmpty) return '';
    final g = gender!.toLowerCase();
    if (g.contains('kad') || g.contains('bayan')) return 'Kadınlar';
    if (g.contains('erkek')) return 'Erkekler';
    return gender!;
  }
}

class LiveFeedResponse {
  final int liveId;
  final String status;
  final List<LiveEventProgramItem> events;
  final List<RaceResult> data;

  List<RaceResult> get results => data;

  LiveFeedResponse({
    required this.liveId,
    required this.status,
    required this.events,
    required this.data,
  });

  factory LiveFeedResponse.fromJson(Map<String, dynamic> json) {
    final eventsRaw = json['events'] as List<dynamic>? ?? [];
    final dataRaw = json['data'] as List<dynamic>? ?? [];

    return LiveFeedResponse(
      liveId: json['live_id'] as int? ?? 0,
      status: json['status'] as String? ?? 'BEKLIYOR',
      events: eventsRaw
          .map((e) => LiveEventProgramItem.fromJson(e as Map<String, dynamic>))
          .toList(),
      data: dataRaw
          .map((e) => RaceResult.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}
