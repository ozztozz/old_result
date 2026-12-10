// Sporcu ve PB (Kişisel En İyi) Modelleri

import 'club_achievement_card.dart';
import 'race_result.dart';

class PersonalBest {
  final int distance;
  final String stroke;
  final String strokeLabel;
  final String time;
  final int? timeCs;
  final int? points;
  final int? rudolphPoints;
  final int? trPoints;
  final String trPointsStatus;
  final bool trPointsLowConfidence;
  final String? trPointsNote;
  final String date;
  final String meetName;
  final String course; // 'SC' veya 'LC'

  PersonalBest({
    required this.distance,
    required this.stroke,
    required this.strokeLabel,
    required this.time,
    this.timeCs,
    this.points,
    this.rudolphPoints,
    this.trPoints,
    this.trPointsStatus = 'veri_yok',
    this.trPointsLowConfidence = false,
    this.trPointsNote,
    required this.date,
    required this.meetName,
    required this.course,
  });

  factory PersonalBest.fromJson(Map<String, dynamic> json) {
    return PersonalBest(
      distance: json['distance'] as int? ?? 0,
      stroke: json['stroke'] as String? ?? '',
      strokeLabel: json['stroke_label'] as String? ?? '',
      time: json['time'] as String? ?? '',
      timeCs: json['time_cs'] as int?,
      points: json['points'] as int?,
      rudolphPoints: json['rudolph_points'] as int?,
      trPoints: json['tr_points'] as int?,
      trPointsStatus: json['tr_points_status'] as String? ??
          (json['tr_points'] != null ? 'ok' : 'veri_yok'),
      trPointsLowConfidence: json['tr_points_low_confidence'] as bool? ?? false,
      trPointsNote: json['tr_points_note'] as String?,
      date: json['date'] as String? ?? '',
      meetName: json['meet_name'] as String? ?? '',
      course: json['course'] as String? ?? 'LC',
    );
  }
}

class AthleteStats {
  final int totalRaces;
  final int podiumCount;
  final double podiumRate;
  final int standardsPassed;

  AthleteStats({
    required this.totalRaces,
    required this.podiumCount,
    required this.podiumRate,
    required this.standardsPassed,
  });

  factory AthleteStats.fromJson(Map<String, dynamic> json) {
    return AthleteStats(
      totalRaces: json['total_races'] as int? ?? 0,
      podiumCount: json['podium_count'] as int? ?? 0,
      podiumRate: (json['podium_rate'] as num?)?.toDouble() ?? 0.0,
      standardsPassed: json['standards_passed'] as int? ?? 0,
    );
  }
}

class AthleteCoachSummary {
  final double? devIndex50;
  final double? devPercentile;
  final double? levelPercentile;
  final String? levelTier;
  final double? peerDevPercentile;
  final bool tierJumped;
  final String tierChangeLabel;
  final double? latestAdjDeltaZ;

  const AthleteCoachSummary({
    this.devIndex50,
    this.devPercentile,
    this.levelPercentile,
    this.levelTier,
    this.peerDevPercentile,
    this.tierJumped = false,
    this.tierChangeLabel = '',
    this.latestAdjDeltaZ,
  });

  factory AthleteCoachSummary.fromJson(Map<String, dynamic> json) {
    return AthleteCoachSummary(
      devIndex50: (json['dev_index_50'] as num?)?.toDouble(),
      devPercentile: (json['dev_percentile'] as num?)?.toDouble(),
      levelPercentile: (json['level_percentile'] as num?)?.toDouble(),
      levelTier: (json['level_tier'] as String?)?.trim(),
      peerDevPercentile: (json['peer_dev_percentile'] as num?)?.toDouble(),
      tierJumped: json['tier_jumped'] == true,
      tierChangeLabel: (json['tier_change_label'] as String? ?? '').trim(),
      latestAdjDeltaZ: (json['latest_adj_delta_z'] as num?)?.toDouble(),
    );
  }
}

class AthleteDetail {
  final int id;
  final String name;
  final int? birthYear;
  final int? age;
  final String gender;
  final String? clubName;
  final int? clubId;
  final String? school;
  final AthleteStats stats;
  final String scoutNote;
  final AthleteCoachSummary? coachSummary;
  final List<QuarterlyDevelopmentPoint> quarterlyTrend;
  final List<PersonalBest> pbs50m;
  final List<PersonalBest> pbs25m;

  AthleteDetail({
    required this.id,
    required this.name,
    this.birthYear,
    this.age,
    required this.gender,
    this.clubName,
    this.clubId,
    this.school,
    required this.stats,
    required this.scoutNote,
    this.coachSummary,
    this.quarterlyTrend = const [],
    required this.pbs50m,
    required this.pbs25m,
  });

  factory AthleteDetail.fromJson(Map<String, dynamic> json) {
    final clubObj = json['current_club'] as Map<String, dynamic>?;
    final statsObj = json['stats'] as Map<String, dynamic>? ?? {};
    final pbsObj = json['personal_bests'] as Map<String, dynamic>? ?? {};
    final coachObj = json['coach_summary'] as Map<String, dynamic>?;
    final qRaw = json['quarterly_trend'] as List<dynamic>? ?? const [];

    final raw50m = pbsObj['course_50m'] as List<dynamic>? ?? [];
    final raw25m = pbsObj['course_25m'] as List<dynamic>? ?? [];

    return AthleteDetail(
      id: json['id'] as int,
      name: json['name'] as String? ?? '',
      birthYear: json['birth_year'] as int?,
      age: json['age'] as int?,
      gender: json['gender'] as String? ?? '',
      clubId: clubObj?['id'] as int?,
      clubName: clubObj?['name'] as String?,
      school: json['school'] as String?,
      stats: AthleteStats.fromJson(statsObj),
      scoutNote: json['scout_note'] as String? ?? '',
      coachSummary:
          coachObj != null ? AthleteCoachSummary.fromJson(coachObj) : null,
      quarterlyTrend: qRaw
          .whereType<Map<String, dynamic>>()
          .map(QuarterlyDevelopmentPoint.fromJson)
          .toList(),
      pbs50m: raw50m.map((e) => PersonalBest.fromJson(e as Map<String, dynamic>)).toList(),
      pbs25m: raw25m.map((e) => PersonalBest.fromJson(e as Map<String, dynamic>)).toList(),
    );
  }
}

class AthleteRaceHistoryItem {
  final RaceResult raceResult;
  final int meetId;
  final String meetName;
  final String date;
  final String course;
  final int? rudolphPoints;
  final int? trPoints;
  final String trPointsStatus;
  final bool trPointsLowConfidence;
  final String? trPointsNote;

  int get id => raceResult.id;
  String get eventNo => raceResult.eventNo;
  int? get day => raceResult.day;
  int? get distance => raceResult.distance;
  String get stroke => raceResult.stroke;
  String get strokeLabel => raceResult.strokeLabel;
  String get heat => raceResult.heat;
  int? get lane => raceResult.lane;
  String get rank => raceResult.rank;
  String? get time => raceResult.time;
  int? get timeCs => raceResult.timeCs;
  String? get seedTime => raceResult.seedTime;
  int? get seedTimeCs => raceResult.seedTimeCs;
  String? get pbTime => raceResult.pbTime;
  int? get pbTimeCs => raceResult.pbTimeCs;
  String get resultStatus => raceResult.resultStatus;
  int? get points => raceResult.points;
  QualifyingStandard? get qualifyingStandard => raceResult.qualifyingStandard;
  Map<String, String>? get splitTimes => raceResult.splitTimes;
  String get clubName => raceResult.clubName;

  AthleteRaceHistoryItem({
    RaceResult? raceResult,
    int? id,
    required this.meetId,
    required this.meetName,
    required this.date,
    required this.course,
    String eventNo = '',
    int? day,
    int? distance,
    String stroke = '',
    String strokeLabel = '',
    String heat = '',
    int? lane,
    String rank = '',
    String? time,
    int? timeCs,
    String? seedTime,
    int? seedTimeCs,
    String? pbTime,
    int? pbTimeCs,
    String resultStatus = 'OK',
    int? points,
    this.rudolphPoints,
    this.trPoints,
    this.trPointsStatus = 'veri_yok',
    this.trPointsLowConfidence = false,
    this.trPointsNote,
    QualifyingStandard? qualifyingStandard,
    Map<String, String>? splitTimes,
    String clubName = '',
  }) : raceResult = raceResult ??
            RaceResult(
              id: id ?? 0,
              eventNo: eventNo,
              day: day,
              distance: distance,
              stroke: stroke,
              strokeLabel: strokeLabel,
              heat: heat,
              lane: lane,
              rank: rank,
              time: time,
              timeCs: timeCs,
              seedTime: seedTime,
              seedTimeCs: seedTimeCs,
              pbTime: pbTime,
              pbTimeCs: pbTimeCs,
              resultStatus: resultStatus,
              points: points,
              qualifyingStandard: qualifyingStandard,
              source: 'official',
              athleteId: 0,
              athleteName: '',
              clubName: clubName,
              splitTimes: splitTimes,
            );

  factory AthleteRaceHistoryItem.fromJson(Map<String, dynamic> json) {
    final parsedResult = RaceResult.fromJson(json);
    final rawClubName = json['club_name'] as String?;
    final resolvedResult =
        (parsedResult.clubName == 'Ferdi' &&
                rawClubName != null &&
                rawClubName.isNotEmpty)
            ? RaceResult(
                id: parsedResult.id,
                eventNo: parsedResult.eventNo,
                day: parsedResult.day,
                estimatedTime: parsedResult.estimatedTime,
                distance: parsedResult.distance,
                stroke: parsedResult.stroke,
                strokeLabel: parsedResult.strokeLabel,
                heat: parsedResult.heat,
                lane: parsedResult.lane,
                rank: parsedResult.rank,
                time: parsedResult.time,
                timeCs: parsedResult.timeCs,
                seedTime: parsedResult.seedTime,
                seedTimeCs: parsedResult.seedTimeCs,
                pbTime: parsedResult.pbTime,
                pbTimeCs: parsedResult.pbTimeCs,
                resultStatus: parsedResult.resultStatus,
                warningNote: parsedResult.warningNote,
                points: parsedResult.points,
                qualifyingStandard: parsedResult.qualifyingStandard,
                source: parsedResult.source,
                athleteId: parsedResult.athleteId,
                athleteName: parsedResult.athleteName,
                birthYear: parsedResult.birthYear,
                age: parsedResult.age,
                clubId: parsedResult.clubId,
                clubName: rawClubName,
                splitTimes: parsedResult.splitTimes,
                ageGroup: parsedResult.ageGroup,
                ageGroupOrder: parsedResult.ageGroupOrder,
              )
            : parsedResult;

    return AthleteRaceHistoryItem(
      raceResult: resolvedResult,
      meetId: json['meet_id'] as int? ?? 0,
      meetName: json['meet_name'] as String? ?? '',
      date: json['date'] as String? ?? '',
      course: json['course'] as String? ?? 'LC',
      rudolphPoints: json['rudolph_points'] as int?,
      trPoints: json['tr_points'] as int?,
      trPointsStatus: json['tr_points_status'] as String? ??
          (json['tr_points'] != null ? 'ok' : 'veri_yok'),
      trPointsLowConfidence: json['tr_points_low_confidence'] as bool? ?? false,
      trPointsNote: json['tr_points_note'] as String?,
    );
  }
}

class AthleteRaceBrief {
  final int distance;
  final String stroke;
  final String time;
  final int? points;

  AthleteRaceBrief({
    required this.distance,
    required this.stroke,
    required this.time,
    this.points,
  });

  factory AthleteRaceBrief.fromJson(Map<String, dynamic> json) {
    return AthleteRaceBrief(
      distance: json['distance'] as int? ?? 0,
      stroke: json['stroke'] as String? ?? '',
      time: json['time'] as String? ?? '-',
      points: json['points'] as int?,
    );
  }
}

class AthleteSummaryItem {
  final int id;
  final String name;
  final int? birthYear;
  final String clubName;
  final AthleteRaceBrief? latestRace;
  final AthleteRaceBrief? topPerformance;

  AthleteSummaryItem({
    required this.id,
    required this.name,
    this.birthYear,
    required this.clubName,
    this.latestRace,
    this.topPerformance,
  });

  factory AthleteSummaryItem.fromJson(Map<String, dynamic> json) {
    final latestRaw = json['latest_race'] as Map<String, dynamic>?;
    final topRaw = json['top_performance'] as Map<String, dynamic>?;
    return AthleteSummaryItem(
      id: json['id'] as int,
      name: json['name'] as String? ?? '',
      birthYear: json['birth_year'] as int?,
      clubName: json['club_name'] as String? ?? 'Ferdi',
      latestRace: latestRaw != null ? AthleteRaceBrief.fromJson(latestRaw) : null,
      topPerformance: topRaw != null ? AthleteRaceBrief.fromJson(topRaw) : null,
    );
  }
}

class AthleteSearchItem {
  final int id;
  final String name;
  final int? birthYear;
  final String clubName;

  AthleteSearchItem({
    required this.id,
    required this.name,
    this.birthYear,
    required this.clubName,
  });

  factory AthleteSearchItem.fromJson(Map<String, dynamic> json) {
    return AthleteSearchItem(
      id: json['id'] as int,
      name: json['name'] as String? ?? '',
      birthYear: json['birth_year'] as int?,
      clubName: json['club_name'] as String? ?? 'Ferdi',
    );
  }
}

class ClubSearchItem {
  final int? id;
  final String name;
  final String? city;
  final bool isSchool;
  final int athleteCount;
  final double? distanceKm;
  final double? latitude;
  final double? longitude;

  ClubSearchItem({
    this.id,
    required this.name,
    this.city,
    this.isSchool = false,
    required this.athleteCount,
    this.distanceKm,
    this.latitude,
    this.longitude,
  });

  factory ClubSearchItem.fromJson(Map<String, dynamic> json) {
    final rawCity = (json['city'] ?? json['il'])?.toString().trim();
    final rawDist = json['distance_km'];
    return ClubSearchItem(
      id: json['id'] as int?,
      name: json['name'] as String? ?? '',
      city: (rawCity != null && rawCity.isNotEmpty) ? rawCity : null,
      isSchool: json['is_school'] as bool? ?? (json['okul_mu'] == 1),
      athleteCount: json['athlete_count'] as int? ?? 0,
      distanceKm: rawDist is num ? rawDist.toDouble() : null,
      latitude: (json['latitude'] is num) ? (json['latitude'] as num).toDouble() : null,
      longitude: (json['longitude'] is num) ? (json['longitude'] as num).toDouble() : null,
    );
  }
}

class ClubAgeGroupStat {
  final String label;
  final int count;
  final int male;
  final int female;
  final int pct;

  ClubAgeGroupStat({
    required this.label,
    required this.count,
    this.male = 0,
    this.female = 0,
    required this.pct,
  });

  factory ClubAgeGroupStat.fromJson(Map<String, dynamic> json) {
    return ClubAgeGroupStat(
      label: json['label'] as String? ?? '',
      count: json['count'] as int? ?? 0,
      male: json['male'] as int? ?? 0,
      female: json['female'] as int? ?? 0,
      pct: json['pct'] as int? ?? 0,
    );
  }
}

class ClubSummaryModel {
  final int activeAthletes;
  final int pastAthletes;
  final int maleAthletes;
  final int femaleAthletes;
  final int meetCount;
  final int cityCount;
  final int? maxFina;
  final int? avgFina;
  final int gold;
  final int silver;
  final int bronze;
  final int totalMedals;
  final List<ClubAgeGroupStat> ageGroups;

  ClubSummaryModel({
    this.activeAthletes = 0,
    this.pastAthletes = 0,
    this.maleAthletes = 0,
    this.femaleAthletes = 0,
    this.meetCount = 0,
    this.cityCount = 0,
    this.maxFina,
    this.avgFina,
    this.gold = 0,
    this.silver = 0,
    this.bronze = 0,
    this.totalMedals = 0,
    this.ageGroups = const [],
  });

  factory ClubSummaryModel.fromJson(Map<String, dynamic> json) {
    return ClubSummaryModel(
      activeAthletes: json['active_athletes'] as int? ?? 0,
      pastAthletes: json['past_athletes'] as int? ?? 0,
      maleAthletes: json['male_athletes'] as int? ?? 0,
      femaleAthletes: json['female_athletes'] as int? ?? 0,
      meetCount: json['meet_count'] as int? ?? 0,
      cityCount: json['city_count'] as int? ?? 0,
      maxFina: json['max_fina'] as int?,
      avgFina: json['avg_fina'] as int?,
      gold: json['gold'] as int? ?? 0,
      silver: json['silver'] as int? ?? 0,
      bronze: json['bronze'] as int? ?? 0,
      totalMedals: json['total_medals'] as int? ?? 0,
      ageGroups: (json['age_groups'] as List<dynamic>? ?? [])
          .map((e) => ClubAgeGroupStat.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}

class ClubDetailModel {
  final int id;
  final String name;
  final String? city;
  final bool isSchool;
  final int athleteCount;
  final int raceCount;
  final String? firstRaceDate;
  final String? lastRaceDate;
  final String? address;
  final String? phone;
  final String? website;
  final String? googleMapsUrl;
  final String? instagram;
  final String? facebook;
  final double? latitude;
  final double? longitude;
  final String? contactUpdatedAt;
  final ClubSummaryModel summary;

  ClubDetailModel({
    required this.id,
    required this.name,
    this.city,
    this.isSchool = false,
    required this.athleteCount,
    required this.raceCount,
    this.firstRaceDate,
    this.lastRaceDate,
    this.address,
    this.phone,
    this.website,
    this.googleMapsUrl,
    this.instagram,
    this.facebook,
    this.latitude,
    this.longitude,
    this.contactUpdatedAt,
    required this.summary,
  });

  bool get hasContactInfo =>
      (address != null && address!.isNotEmpty) ||
      (phone != null && phone!.isNotEmpty) ||
      (website != null && website!.isNotEmpty) ||
      (googleMapsUrl != null && googleMapsUrl!.isNotEmpty) ||
      (instagram != null && instagram!.isNotEmpty) ||
      (facebook != null && facebook!.isNotEmpty);

  static String? _nonEmpty(dynamic val) {
    final s = val?.toString().trim();
    return (s != null && s.isNotEmpty) ? s : null;
  }

  factory ClubDetailModel.fromJson(Map<String, dynamic> json) {
    final summaryRaw = json['summary'] as Map<String, dynamic>? ?? {};
    return ClubDetailModel(
      id: json['id'] as int,
      name: json['name'] as String? ?? '',
      city: _nonEmpty(json['city'] ?? json['il']),
      isSchool: json['is_school'] as bool? ?? (json['okul_mu'] == 1),
      athleteCount: json['athlete_count'] as int? ?? 0,
      raceCount: json['race_count'] as int? ?? 0,
      firstRaceDate: _nonEmpty(json['first_race_date']),
      lastRaceDate: _nonEmpty(json['last_race_date']),
      address: _nonEmpty(json['address']),
      phone: _nonEmpty(json['phone']),
      website: _nonEmpty(json['website']),
      googleMapsUrl: _nonEmpty(json['google_maps_url']),
      instagram: _nonEmpty(json['instagram']),
      facebook: _nonEmpty(json['facebook']),
      latitude: (json['latitude'] is num) ? (json['latitude'] as num).toDouble() : null,
      longitude: (json['longitude'] is num) ? (json['longitude'] as num).toDouble() : null,
      contactUpdatedAt: _nonEmpty(json['contact_updated_at']),
      summary: ClubSummaryModel.fromJson(summaryRaw),
    );
  }
}

class GlobalSearchResult {
  final List<AthleteSearchItem> athletes;
  final List<ClubSearchItem> clubs;

  GlobalSearchResult({
    required this.athletes,
    required this.clubs,
  });

  factory GlobalSearchResult.fromJson(Map<String, dynamic> json) {
    final athletesRaw = json['athletes'] as List<dynamic>? ?? [];
    final clubsRaw = json['clubs'] as List<dynamic>? ?? [];
    return GlobalSearchResult(
      athletes: athletesRaw
          .map((e) => AthleteSearchItem.fromJson(e as Map<String, dynamic>))
          .toList(),
      clubs: clubsRaw
          .map((e) => ClubSearchItem.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}

