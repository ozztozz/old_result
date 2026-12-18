// Yarış Sonucu ve Baraj Modelleri

class QualifyingStandardDetail {
  final String meetName;
  final String? date;
  final String? standardTime;
  final String? pool;
  final String? ageLabel;

  QualifyingStandardDetail({
    required this.meetName,
    this.date,
    this.standardTime,
    this.pool,
    this.ageLabel,
  });

  factory QualifyingStandardDetail.fromJson(Map<String, dynamic> json) {
    return QualifyingStandardDetail(
      meetName: json['meet_name'] as String? ?? 'Katılım Barajı',
      date: json['date'] as String?,
      standardTime: json['standard_time'] as String?,
      pool: json['pool'] as String?,
      ageLabel: json['age_label'] as String?,
    );
  }
}

class QualifyingStandard {
  final bool passed;
  final String badge;
  final List<QualifyingStandardDetail> details;

  QualifyingStandard({
    required this.passed,
    required this.badge,
    this.details = const [],
  });

  factory QualifyingStandard.fromJson(Map<String, dynamic> json) {
    final detailsRaw = json['details'] as List<dynamic>? ?? const [];
    return QualifyingStandard(
      passed: json['passed'] as bool? ?? false,
      badge: json['badge'] as String? ?? '',
      details: detailsRaw
          .whereType<Map<String, dynamic>>()
          .map(QualifyingStandardDetail.fromJson)
          .toList(),
    );
  }
}

class RaceResult {
  final int id;
  final String eventNo;
  final String? round;
  final int? day;
  final String? estimatedTime;
  final int? distance;
  final String stroke;
  final String strokeLabel;
  final String heat;
  final int? lane;
  final String rank;
  final String? time;
  final int? timeCs;
  final String? seedTime;
  final int? seedTimeCs;
  final String? pbTime;
  final int? pbTimeCs;
  final String resultStatus; // 'OK', 'DQ', 'DNS', 'DNF', 'WAITING'
  final String? warningNote;
  final int? points;
  final QualifyingStandard? qualifyingStandard;
  final String source; // 'official' veya 'live'
  final int athleteId;
  final String athleteName;
  final int? birthYear;
  final int? age;
  final int? clubId;
  final String clubName;
  final Map<String, String>? splitTimes;
  final String? ageGroup;
  final int? ageGroupOrder;

  RaceResult({
    required this.id,
    required this.eventNo,
    this.round,
    this.day,
    this.estimatedTime,
    this.distance,
    required this.stroke,
    required this.strokeLabel,
    required this.heat,
    this.lane,
    required this.rank,
    this.time,
    this.timeCs,
    this.seedTime,
    this.seedTimeCs,
    this.pbTime,
    this.pbTimeCs,
    required this.resultStatus,
    this.warningNote,
    this.points,
    this.qualifyingStandard,
    required this.source,
    required this.athleteId,
    required this.athleteName,
    this.birthYear,
    this.age,
    this.clubId,
    required this.clubName,
    this.splitTimes,
    this.ageGroup,
    this.ageGroupOrder,
  });

  factory RaceResult.fromJson(Map<String, dynamic> json) {
    final athleteObj = json['athlete'] as Map<String, dynamic>? ?? {};
    final clubObj = json['club'] as Map<String, dynamic>?;
    final standardObj = json['qualifying_standard'] as Map<String, dynamic>?;
    final splitsRaw = json['split_times'] ?? json['ara_dereceler'];
    Map<String, String>? parsedSplits;
    if (splitsRaw is Map && splitsRaw.isNotEmpty) {
      parsedSplits = splitsRaw.map(
        (k, v) => MapEntry(k.toString(), v.toString()),
      );
    }

    return RaceResult(
      id: json['id'] as int,
      eventNo: json['event_no'] as String? ?? '',
      round: json['round'] as String?,
      day: (json['day'] as num?)?.toInt(),
      estimatedTime: json['estimated_time'] as String?,
      distance: json['distance'] as int?,
      stroke: json['stroke'] as String? ?? '',
      strokeLabel: json['stroke_label'] as String? ?? '',
      heat: json['heat'] as String? ?? '',
      lane: json['lane'] as int?,
      rank: json['rank'] as String? ?? '',
      time: json['time'] as String?,
      timeCs: json['time_cs'] as int?,
      seedTime: json['seed_time'] as String?,
      seedTimeCs: json['seed_time_cs'] as int?,
      pbTime: json['pb_time'] as String?,
      pbTimeCs: json['pb_time_cs'] as int?,
      resultStatus: json['result_status'] as String? ?? 'OK',
      warningNote: (json['warning_note'] as String?) ?? (json['uyari_notu'] as String?),
      points: json['points'] as int?,
      qualifyingStandard: standardObj != null ? QualifyingStandard.fromJson(standardObj) : null,
      source: json['source'] as String? ?? 'official',
      athleteId: athleteObj['id'] as int? ?? 0,
      athleteName: athleteObj['name'] as String? ?? '',
      birthYear: athleteObj['birth_year'] as int?,
      age: athleteObj['age'] as int?,
      clubId: clubObj?['id'] as int?,
      clubName: clubObj?['name'] as String? ?? 'Ferdi',
      splitTimes: parsedSplits,
      ageGroup: json['age_group'] as String?,
      ageGroupOrder: json['age_group_order'] as int?,
    );
  }
}

