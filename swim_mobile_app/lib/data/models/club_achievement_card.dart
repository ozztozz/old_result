/// Adil Kulüp Başarı Kartı Motoru (Fair Club Achievement Engine) veri modelleri.
class ClubLeagueInfo {
  final String code;
  final String name;
  final String shortName;
  final String rangeLabel;

  const ClubLeagueInfo({
    required this.code,
    required this.name,
    required this.shortName,
    required this.rangeLabel,
  });

  factory ClubLeagueInfo.fromJson(Map<String, dynamic> json) {
    return ClubLeagueInfo(
      code: (json['code'] as String? ?? 'gelisim').trim(),
      name: (json['name'] as String? ?? 'Gelişim Ligi').trim(),
      shortName: (json['short_name'] as String? ?? 'Gelişim').trim(),
      rangeLabel: (json['range_label'] as String? ?? '').trim(),
    );
  }
}

class ScopeRankInfo {
  final bool rankAvailable;
  final String? reason;
  final int? rank;
  final int totalClubs;
  final double? percentile;
  final String? scope;
  final String? scopeLabel;

  const ScopeRankInfo({
    required this.rankAvailable,
    this.reason,
    this.rank,
    required this.totalClubs,
    this.percentile,
    this.scope,
    this.scopeLabel,
  });

  factory ScopeRankInfo.fromJson(Map<String, dynamic> json) {
    return ScopeRankInfo(
      rankAvailable: json['rank_available'] == true,
      reason: json['reason'] as String?,
      rank: (json['rank'] as num?)?.toInt(),
      totalClubs: (json['total_clubs'] as num?)?.toInt() ?? 0,
      percentile: (json['percentile'] as num?)?.toDouble(),
      scope: json['scope'] as String?,
      scopeLabel: json['scope_label'] as String?,
    );
  }
}

class ClubCardHeroMetric {
  final String label;
  final String value;
  final String ciDisplay;
  final String subtitle;

  const ClubCardHeroMetric({
    required this.label,
    required this.value,
    required this.ciDisplay,
    required this.subtitle,
  });

  factory ClubCardHeroMetric.fromJson(Map<String, dynamic> json) {
    return ClubCardHeroMetric(
      label: (json['label'] as String? ?? '').trim(),
      value: (json['value'] as String? ?? '—').trim(),
      ciDisplay: (json['ci_display'] as String? ?? '').trim(),
      subtitle: (json['subtitle'] as String? ?? '').trim(),
    );
  }
}

class ClubCardTransparency {
  final double? percentile;
  final int n;
  final String nLabel;
  final int validStarts;
  final String scope;
  final String scopeLabel;
  final double? rawValue;
  final double? ciLowerBound;
  final String adjustmentMethod;
  final String leagueBasis;
  final String computedAt;
  final bool modelCApplied;
  final double? meanReliability;
  final double? cal1PredMean;
  final List<double>? clubEngineCi;

  const ClubCardTransparency({
    required this.percentile,
    required this.n,
    required this.nLabel,
    required this.validStarts,
    required this.scope,
    required this.scopeLabel,
    required this.rawValue,
    required this.ciLowerBound,
    required this.adjustmentMethod,
    required this.leagueBasis,
    required this.computedAt,
    this.modelCApplied = false,
    this.meanReliability,
    this.cal1PredMean,
    this.clubEngineCi,
  });

  factory ClubCardTransparency.fromJson(Map<String, dynamic> json) {
    final rawCi = json['club_engine_ci'];
    List<double>? parsedCi;
    if (rawCi is List && rawCi.length == 2) {
      final lo = (rawCi[0] as num?)?.toDouble();
      final hi = (rawCi[1] as num?)?.toDouble();
      if (lo != null && hi != null) {
        parsedCi = [lo, hi];
      }
    }
    return ClubCardTransparency(
      percentile: (json['percentile'] as num?)?.toDouble(),
      n: (json['n'] as num?)?.toInt() ?? 0,
      nLabel: (json['n_label'] as String? ?? '').trim(),
      validStarts: (json['valid_starts'] as num?)?.toInt() ?? 0,
      scope: (json['scope'] as String? ?? '').trim(),
      scopeLabel: (json['scope_label'] as String? ?? '').trim(),
      rawValue: (json['raw_value'] as num?)?.toDouble(),
      ciLowerBound: (json['ci_lower_bound'] as num?)?.toDouble(),
      adjustmentMethod: (json['adjustment_method'] as String? ?? '').trim(),
      leagueBasis: (json['league_basis'] as String? ?? '').trim(),
      computedAt: (json['computed_at'] as String? ?? '').trim(),
      modelCApplied: json['model_c_applied'] == true,
      meanReliability: (json['mean_reliability'] as num?)?.toDouble(),
      cal1PredMean: (json['cal1_pred_mean'] as num?)?.toDouble(),
      clubEngineCi: parsedCi,
    );
  }
}

class ClubCardSecondaryStat {
  final String label;
  final String value;

  const ClubCardSecondaryStat({
    required this.label,
    required this.value,
  });

  factory ClubCardSecondaryStat.fromJson(Map<String, dynamic> json) {
    return ClubCardSecondaryStat(
      label: (json['label'] as String? ?? '').trim(),
      value: (json['value'] as String? ?? '—').trim(),
    );
  }
}

class ClubCardMeetSnippet {
  final int id;
  final String name;
  final String city;
  final String startDate;
  final String course;
  final String courseLabel;

  const ClubCardMeetSnippet({
    required this.id,
    required this.name,
    required this.city,
    required this.startDate,
    required this.course,
    required this.courseLabel,
  });

  factory ClubCardMeetSnippet.fromJson(Map<String, dynamic> json) {
    return ClubCardMeetSnippet(
      id: (json['id'] as num?)?.toInt() ?? 0,
      name: (json['name'] as String? ?? '').trim(),
      city: (json['city'] as String? ?? '').trim(),
      startDate: (json['start_date'] as String? ?? '').trim(),
      course: (json['course'] as String? ?? 'LC').trim(),
      courseLabel: (json['course_label'] as String? ?? '').trim(),
    );
  }
}

class ClubMedalsInfo {
  final int gold;
  final int silver;
  final int bronze;
  final int total;

  const ClubMedalsInfo({
    required this.gold,
    required this.silver,
    required this.bronze,
    required this.total,
  });

  factory ClubMedalsInfo.fromJson(Map<String, dynamic> json) {
    return ClubMedalsInfo(
      gold: (json['gold'] as num?)?.toInt() ?? 0,
      silver: (json['silver'] as num?)?.toInt() ?? 0,
      bronze: (json['bronze'] as num?)?.toInt() ?? 0,
      total: (json['total'] as num?)?.toInt() ?? 0,
    );
  }
}

class ClubAchievementCardModel {
  final String cardType; // "achievement" | "club_summary"
  final String category;
  final String categoryCode;
  final String badge;
  final String title;
  final String subtitle;
  final String plainExplanation;
  final int clubId;
  final String clubName;
  final String province;
  final ClubLeagueInfo league;
  final String leagueBasis;
  final ClubCardMeetSnippet meet;
  final ClubCardHeroMetric heroMetric;
  final ClubCardTransparency? transparency;
  final ScopeRankInfo? highlightRank;
  final Map<String, ScopeRankInfo>? rankings;
  final List<ClubCardSecondaryStat> secondaryStats;
  final ClubMedalsInfo? medalsInfo;
  final String methodologyFootnote;
  final String footnoteLine1;
  final String footnoteLine2;
  final String? postImageUrl;
  final String? storyImageUrl;

  const ClubAchievementCardModel({
    required this.cardType,
    required this.category,
    required this.categoryCode,
    required this.badge,
    required this.title,
    required this.subtitle,
    this.plainExplanation = '',
    required this.clubId,
    required this.clubName,
    required this.province,
    required this.league,
    required this.leagueBasis,
    required this.meet,
    required this.heroMetric,
    this.transparency,
    this.highlightRank,
    this.rankings,
    required this.secondaryStats,
    this.medalsInfo,
    required this.methodologyFootnote,
    required this.footnoteLine1,
    required this.footnoteLine2,
    this.postImageUrl,
    this.storyImageUrl,
  });

  bool get isSummary => cardType == 'club_summary';

  /// Sunucudan gelen veya kategoriye göre yerleşik basit Türkçe açıklama.
  String get resolvedExplanation {
    if (plainExplanation.trim().isNotEmpty) return plainExplanation.trim();
    switch (category) {
      case 'category_a':
        return 'Yarışa katılan sporcular ortalama hangi oranda best time yaptı?';
      case 'category_b':
        return 'Sporcuların puanı son 1 yıldaki kendi ortalamasına göre kaç puan arttı?';
      case 'category_c':
        return 'Sporcular beklenen sürelerinden çok daha hızlı ne kadar yarıştı?';
      case 'category_d':
        return 'Başarı tek bir sporcuda mı, yoksa tüm takıma dengeli mi dağılmış?';
      case 'category_e':
        return 'Yarışların yüzde kaçında baraj geçildi veya finale kalındı?';
      case 'category_h':
        return 'Küçük yaş grubu ve ilk kez yarışan sporcular takıma ne kadar katkı verdi?';
      case 'club_summary':
      default:
        return 'Bu kulüp 8 geçerli yarışın altında kaldığı için sıralamaya girmez; sadece yarış özeti gösterilir.';
    }
  }

  /// Küçük örneklem düzeltmesinin herkesin anlayacağı 1 cümlelik açıklaması.
  String get adjustmentPlainExplanation {
    if (category == 'category_a' || category == 'category_b' || category == 'category_h') {
      return 'Az sporcusu olan takımlarda tek bir yarışın sonucu bozmaması için puan lig ortalamasıyla dengelenir.';
    }
    return 'Az yarışla çıkan yüksek oranların büyük takımları haksız yere geçmemesi için sıralama adil taban puanla yapılır.';
  }

  factory ClubAchievementCardModel.fromJson(Map<String, dynamic> json) {
    final rankingsRaw = json['rankings'] as Map<String, dynamic>?;
    Map<String, ScopeRankInfo>? parsedRankings;
    if (rankingsRaw != null) {
      parsedRankings = {};
      rankingsRaw.forEach((key, value) {
        if (value is Map<String, dynamic>) {
          parsedRankings![key] = ScopeRankInfo.fromJson(value);
        }
      });
    }

    final fnLines = json['methodology_footnote_lines'] as Map<String, dynamic>?;
    final imgUrls = json['image_urls'] as Map<String, dynamic>?;
    final secList = json['secondary_stats'] as List<dynamic>? ?? const [];

    return ClubAchievementCardModel(
      cardType: (json['card_type'] as String? ?? 'club_summary').trim(),
      category: (json['category'] as String? ?? 'club_summary').trim(),
      categoryCode: (json['category_code'] as String? ?? 'S').trim(),
      badge: (json['badge'] as String? ?? '').trim(),
      title: (json['title'] as String? ?? '').trim(),
      subtitle: (json['subtitle'] as String? ?? '').trim(),
      plainExplanation: (json['plain_explanation'] as String? ?? '').trim(),
      clubId: (json['club_id'] as num?)?.toInt() ?? 0,
      clubName: (json['club_name'] as String? ?? '').trim(),
      province: (json['province'] as String? ?? '').trim(),
      league: ClubLeagueInfo.fromJson(
        json['league'] as Map<String, dynamic>? ?? const {},
      ),
      leagueBasis: (json['league_basis'] as String? ?? '').trim(),
      meet: ClubCardMeetSnippet.fromJson(
        json['meet'] as Map<String, dynamic>? ?? const {},
      ),
      heroMetric: ClubCardHeroMetric.fromJson(
        json['hero_metric'] as Map<String, dynamic>? ?? const {},
      ),
      transparency: json['transparency'] is Map<String, dynamic>
          ? ClubCardTransparency.fromJson(
              json['transparency'] as Map<String, dynamic>,
            )
          : null,
      highlightRank: json['highlight_rank'] is Map<String, dynamic>
          ? ScopeRankInfo.fromJson(
              json['highlight_rank'] as Map<String, dynamic>,
            )
          : null,
      rankings: parsedRankings,
      secondaryStats: secList
          .whereType<Map<String, dynamic>>()
          .map(ClubCardSecondaryStat.fromJson)
          .toList(),
      medalsInfo: json['medals_info'] is Map<String, dynamic>
          ? ClubMedalsInfo.fromJson(json['medals_info'] as Map<String, dynamic>)
          : null,
      methodologyFootnote: (json['methodology_footnote'] as String? ?? '').trim(),
      footnoteLine1: (fnLines?['line1'] as String? ??
              json['methodology_footnote'] as String? ??
              '')
          .trim(),
      footnoteLine2: (fnLines?['line2'] as String? ?? '').trim(),
      postImageUrl: imgUrls?['post'] as String?,
      storyImageUrl: imgUrls?['story'] as String?,
    );
  }
}

class ClubUnifiedMetricRow {
  final String category;
  final String code;
  final String title;
  final String plainExplanation;
  final String valueDisplay;
  final String detailDisplay;
  final String adjustedDisplay;
  final int n;
  final double? rawValue;
  final double? ciLowerBound;
  final bool isPrimary;
  final bool isFeatured;
  final ScopeRankInfo activeRank;
  final Map<String, ScopeRankInfo> rankings;

  const ClubUnifiedMetricRow({
    required this.category,
    required this.code,
    required this.title,
    required this.plainExplanation,
    required this.valueDisplay,
    required this.detailDisplay,
    required this.adjustedDisplay,
    required this.n,
    this.rawValue,
    this.ciLowerBound,
    required this.isPrimary,
    required this.isFeatured,
    required this.activeRank,
    required this.rankings,
  });

  factory ClubUnifiedMetricRow.fromJson(Map<String, dynamic> json) {
    final rkMap = <String, ScopeRankInfo>{};
    final rawRk = json['rankings'] as Map<String, dynamic>? ?? const {};
    rawRk.forEach((k, v) {
      if (v is Map<String, dynamic>) {
        rkMap[k] = ScopeRankInfo.fromJson(v);
      }
    });
    return ClubUnifiedMetricRow(
      category: (json['category'] as String? ?? '').trim(),
      code: (json['code'] as String? ?? '').trim(),
      title: (json['title'] as String? ?? '').trim(),
      plainExplanation: (json['plain_explanation'] as String? ?? '').trim(),
      valueDisplay: (json['value_display'] as String? ?? '—').trim(),
      detailDisplay: (json['detail_display'] as String? ?? '').trim(),
      adjustedDisplay: (json['adjusted_display'] as String? ?? '').trim(),
      n: (json['n'] as num?)?.toInt() ?? 0,
      rawValue: (json['raw_value'] as num?)?.toDouble(),
      ciLowerBound: (json['ci_lower_bound'] as num?)?.toDouble(),
      isPrimary: json['is_primary'] == true,
      isFeatured: json['is_featured'] == true,
      activeRank: ScopeRankInfo.fromJson(
        json['active_rank'] as Map<String, dynamic>? ?? const {},
      ),
      rankings: rkMap,
    );
  }
}

class MeetMetricLeader {
  final int clubId;
  final String clubName;
  final String league;
  final String valueDisplay;
  final String detailDisplay;

  const MeetMetricLeader({
    required this.clubId,
    required this.clubName,
    required this.league,
    required this.valueDisplay,
    required this.detailDisplay,
  });

  factory MeetMetricLeader.fromJson(Map<String, dynamic> json) {
    return MeetMetricLeader(
      clubId: (json['club_id'] as num?)?.toInt() ?? 0,
      clubName: (json['club_name'] as String? ?? '').trim(),
      league: (json['league'] as String? ?? '').trim(),
      valueDisplay: (json['value_display'] as String? ?? '—').trim(),
      detailDisplay: (json['detail_display'] as String? ?? '').trim(),
    );
  }
}

class MeetMetricSummary {
  final String category;
  final String code;
  final String title;
  final String plainExplanation;
  final int eligibleClubs;
  final String headlineValue;
  final String summaryText;
  final MeetMetricLeader? leader;

  const MeetMetricSummary({
    required this.category,
    required this.code,
    required this.title,
    required this.plainExplanation,
    required this.eligibleClubs,
    required this.headlineValue,
    required this.summaryText,
    this.leader,
  });

  factory MeetMetricSummary.fromJson(Map<String, dynamic> json) {
    return MeetMetricSummary(
      category: (json['category'] as String? ?? '').trim(),
      code: (json['code'] as String? ?? '').trim(),
      title: (json['title'] as String? ?? '').trim(),
      plainExplanation: (json['plain_explanation'] as String? ?? '').trim(),
      eligibleClubs: (json['eligible_clubs'] as num?)?.toInt() ?? 0,
      headlineValue: (json['headline_value'] as String? ?? '—').trim(),
      summaryText: (json['summary_text'] as String? ?? '').trim(),
      leader: json['leader'] is Map<String, dynamic>
          ? MeetMetricLeader.fromJson(json['leader'] as Map<String, dynamic>)
          : null,
    );
  }
}

class MeetRaceComparison {
  final String eventLabel;
  final String? entryTime;
  final String actualTime;
  final String? predictedTime;
  final String? prevPbTime;
  final double? deltaSec;
  final double? deltaPct;
  final double? zScore;
  final bool isPbImproved;
  final String? rank;

  const MeetRaceComparison({
    required this.eventLabel,
    this.entryTime,
    required this.actualTime,
    this.predictedTime,
    this.prevPbTime,
    this.deltaSec,
    this.deltaPct,
    this.zScore,
    this.isPbImproved = false,
    this.rank,
  });

  factory MeetRaceComparison.fromJson(Map<String, dynamic> json) {
    return MeetRaceComparison(
      eventLabel: (json['event_label'] as String? ?? '').trim(),
      entryTime: (json['entry_time'] as String?)?.trim(),
      actualTime: (json['actual_time'] as String? ?? '—').trim(),
      predictedTime: (json['predicted_time'] as String?)?.trim(),
      prevPbTime: (json['prev_pb_time'] as String?)?.trim(),
      deltaSec: (json['delta_sec'] as num?)?.toDouble(),
      deltaPct: (json['delta_pct'] as num?)?.toDouble(),
      zScore: (json['z_score'] as num?)?.toDouble(),
      isPbImproved: json['is_pb_improved'] == true,
      rank: (json['rank'] as String?)?.trim(),
    );
  }
}

class AthleteDevStatus {
  final String label;
  final String description;
  final int tone; // 2: çok iyi, 1: iyi, 0: nötr, -1: takip, -2: öncelikli takip

  const AthleteDevStatus({
    required this.label,
    required this.description,
    required this.tone,
  });

  static AthleteDevStatus resolve(double? devScore) {
    if (devScore == null) {
      return const AthleteDevStatus(
        label: 'Yetersiz Veri',
        description:
            'Gelişim hızı hesaplamak için en az 2 farklı tarihte resmi yarış gerekiyor.',
        tone: 0,
      );
    }
    if (devScore >= 0.50) {
      return const AthleteDevStatus(
        label: 'Olağanüstü Sıçrama',
        description:
            'Yaşıtlarına göre olağanüstü bir hızlanma ve sıçrama gösteriyor.',
        tone: 2,
      );
    }
    if (devScore >= 0.25) {
      return const AthleteDevStatus(
        label: 'Çok İyi Gelişim',
        description:
            'Yaşıtlarına göre beklenenin oldukça üzerinde hızlanma gösteriyor.',
        tone: 2,
      );
    }
    if (devScore >= 0.12) {
      return const AthleteDevStatus(
        label: 'Belirgin Gelişim',
        description:
            'Yaşıtlarına göre belirgin ve istikrarlı bir gelişim çizgisinde.',
        tone: 1,
      );
    }
    if (devScore >= 0.04) {
      return const AthleteDevStatus(
        label: 'Hafif Gelişim',
        description: 'Beklenen gelişimin biraz üzerinde olumlu yönde ilerliyor.',
        tone: 1,
      );
    }
    if (devScore >= -0.04) {
      return const AthleteDevStatus(
        label: 'Beklenen Seyir',
        description:
            'Yaşıtlarıyla uyumlu, beklenen normal gelişim hızında ilerliyor.',
        tone: 0,
      );
    }
    if (devScore >= -0.15) {
      return const AthleteDevStatus(
        label: 'Takip Gerekli',
        description:
            'Son dönemde gelişim hızı yaşıtlarının biraz gerisinde; takip önerilir.',
        tone: -1,
      );
    }
    return const AthleteDevStatus(
      label: 'Öncelikli Takip',
      description:
          'Gelişim hızında belirgin yavaşlama var; antrenman ve yükleme gözden geçirilmeli.',
      tone: -2,
    );
  }
}

class QuarterlyDevelopmentPoint {
  final String quarter;
  final int nRaces;
  final double index50;
  final double levelPercentile;
  final String levelTier;
  final double? deltaZ;
  final double? adjDeltaZ;
  final bool tierJumped;
  final String tierChangeLabel;

  const QuarterlyDevelopmentPoint({
    required this.quarter,
    required this.nRaces,
    required this.index50,
    required this.levelPercentile,
    required this.levelTier,
    this.deltaZ,
    this.adjDeltaZ,
    this.tierJumped = false,
    this.tierChangeLabel = '',
  });

  factory QuarterlyDevelopmentPoint.fromJson(Map<String, dynamic> json) {
    return QuarterlyDevelopmentPoint(
      quarter: (json['quarter'] as String? ?? '').trim(),
      nRaces: (json['n_races'] as num?)?.toInt() ?? 0,
      index50: (json['index_50'] as num?)?.toDouble() ?? 50.0,
      levelPercentile: (json['level_percentile'] as num?)?.toDouble() ?? 50.0,
      levelTier: (json['level_tier'] as String? ?? '').trim(),
      deltaZ: (json['delta_z'] as num?)?.toDouble(),
      adjDeltaZ: (json['adj_delta_z'] as num?)?.toDouble(),
      tierJumped: json['tier_jumped'] == true,
      tierChangeLabel: (json['tier_change_label'] as String? ?? '').trim(),
    );
  }
}

class MeetClubAthleteDetail {
  final int athleteId;
  final String athleteName;
  final int? age;
  final String gender;
  final int startsInMeet;
  final String bestEvent;
  final String? bestTime;
  final double? devScore;
  final double? devIndex50;
  final double? devPercentile;
  final double? cal1Pred;
  final double? devSe;
  final double? ciLow;
  final double? ciHigh;
  final double? reliabilityScore;
  final String reliabilityLabel;
  final bool rankEligible;
  final double? levelPercentile;
  final String? levelTier;
  final double? peerDevPercentile;
  final bool tierJumped;
  final String tierChangeLabel;
  final double? latestAdjDeltaZ;
  final List<QuarterlyDevelopmentPoint> quarterlyTrend;
  final List<MeetRaceComparison> meetRaces;

  const MeetClubAthleteDetail({
    required this.athleteId,
    required this.athleteName,
    this.age,
    required this.gender,
    required this.startsInMeet,
    required this.bestEvent,
    this.bestTime,
    this.devScore,
    this.devIndex50,
    this.devPercentile,
    this.cal1Pred,
    this.devSe,
    this.ciLow,
    this.ciHigh,
    this.reliabilityScore,
    this.reliabilityLabel = 'insufficient',
    this.rankEligible = false,
    this.levelPercentile,
    this.levelTier,
    this.peerDevPercentile,
    this.tierJumped = false,
    this.tierChangeLabel = '',
    this.latestAdjDeltaZ,
    this.quarterlyTrend = const [],
    this.meetRaces = const [],
  });

  factory MeetClubAthleteDetail.fromJson(Map<String, dynamic> json) {
    final racesRaw = json['meet_races'] as List<dynamic>? ?? const [];
    final qRaw = json['quarterly_trend'] as List<dynamic>? ?? const [];
    return MeetClubAthleteDetail(
      athleteId: (json['athlete_id'] as num?)?.toInt() ?? 0,
      athleteName: (json['athlete_name'] as String? ?? '').trim(),
      age: (json['age'] as num?)?.toInt(),
      gender: (json['gender'] as String? ?? '').trim(),
      startsInMeet: (json['starts_in_meet'] as num?)?.toInt() ?? 0,
      bestEvent: (json['best_event'] as String? ?? '').trim(),
      bestTime: (json['best_time'] as String?)?.trim(),
      devScore: (json['dev_score'] as num?)?.toDouble(),
      devIndex50: (json['dev_index_50'] as num?)?.toDouble(),
      devPercentile: (json['dev_percentile'] as num?)?.toDouble(),
      cal1Pred: (json['cal1_pred'] as num?)?.toDouble(),
      devSe: (json['dev_se'] as num?)?.toDouble(),
      ciLow: (json['ci_low'] as num?)?.toDouble(),
      ciHigh: (json['ci_high'] as num?)?.toDouble(),
      reliabilityScore: (json['reliability_score'] as num?)?.toDouble(),
      reliabilityLabel: (json['reliability_label'] as String? ?? 'insufficient').trim(),
      rankEligible: json['rank_eligible'] == true,
      levelPercentile: (json['level_percentile'] as num?)?.toDouble(),
      levelTier: (json['level_tier'] as String?)?.trim(),
      peerDevPercentile: (json['peer_dev_percentile'] as num?)?.toDouble(),
      tierJumped: json['tier_jumped'] == true,
      tierChangeLabel: (json['tier_change_label'] as String? ?? '').trim(),
      latestAdjDeltaZ: (json['latest_adj_delta_z'] as num?)?.toDouble(),
      quarterlyTrend: qRaw
          .whereType<Map<String, dynamic>>()
          .map(QuarterlyDevelopmentPoint.fromJson)
          .toList(),
      meetRaces: racesRaw
          .whereType<Map<String, dynamic>>()
          .map(MeetRaceComparison.fromJson)
          .toList(),
    );
  }
}

class ClubCardsEntry {
  final int clubId;
  final String clubName;
  final String province;
  final ClubLeagueInfo league;
  final int activeAthletes180d;
  final int eligibleActiveAthletes180d;
  final int meetAthletes;
  final int validStarts;
  final int dsqCount;
  final int debutantStarts;
  final bool eligibleForRanking;
  final ClubAchievementCardModel? primaryCard;
  final List<ClubAchievementCardModel> achievementCards;
  final List<ClubUnifiedMetricRow> unifiedMetrics;
  final List<MeetClubAthleteDetail> athletes;

  const ClubCardsEntry({
    required this.clubId,
    required this.clubName,
    required this.province,
    required this.league,
    required this.activeAthletes180d,
    this.eligibleActiveAthletes180d = 0,
    required this.meetAthletes,
    required this.validStarts,
    required this.dsqCount,
    required this.debutantStarts,
    required this.eligibleForRanking,
    this.primaryCard,
    required this.achievementCards,
    this.unifiedMetrics = const [],
    this.athletes = const [],
  });

  ClubUnifiedMetricRow? metricByCategory(String category) {
    for (final row in unifiedMetrics) {
      if (row.category == category) return row;
    }
    return null;
  }

  factory ClubCardsEntry.fromJson(Map<String, dynamic> json) {
    final cardsRaw = json['achievement_cards'] as List<dynamic>? ?? const [];
    final cards = cardsRaw
        .whereType<Map<String, dynamic>>()
        .map(ClubAchievementCardModel.fromJson)
        .toList();
    final primaryRaw = json['primary_card'] as Map<String, dynamic>?;
    final unifiedRaw = json['unified_metrics'] as List<dynamic>? ?? const [];
    final athletesRaw = json['athletes'] as List<dynamic>? ?? const [];
    final activeAll = (json['active_athletes_180d'] as num?)?.toInt() ?? 0;
    final activeElig =
        (json['eligible_active_athletes_180d'] as num?)?.toInt() ?? activeAll;
    return ClubCardsEntry(
      clubId: (json['club_id'] as num?)?.toInt() ?? 0,
      clubName: (json['club_name'] as String? ?? '').trim(),
      province: (json['province'] as String? ?? '').trim(),
      league: ClubLeagueInfo.fromJson(
        json['league'] as Map<String, dynamic>? ?? const {},
      ),
      activeAthletes180d: activeAll,
      eligibleActiveAthletes180d: activeElig,
      meetAthletes: (json['meet_athletes'] as num?)?.toInt() ?? 0,
      validStarts: (json['valid_starts'] as num?)?.toInt() ?? 0,
      dsqCount: (json['dsq_count'] as num?)?.toInt() ?? 0,
      debutantStarts: (json['debutant_starts'] as num?)?.toInt() ?? 0,
      eligibleForRanking: json['eligible_for_ranking'] == true,
      primaryCard: primaryRaw != null
          ? ClubAchievementCardModel.fromJson(primaryRaw)
          : (cards.isNotEmpty ? cards.first : null),
      achievementCards: cards,
      unifiedMetrics: unifiedRaw
          .whereType<Map<String, dynamic>>()
          .map(ClubUnifiedMetricRow.fromJson)
          .toList(),
      athletes: athletesRaw
          .whereType<Map<String, dynamic>>()
          .map(MeetClubAthleteDetail.fromJson)
          .toList(),
    );
  }
}

class LeagueBucketSummary {
  final String code;
  final String name;
  final String shortName;
  final String rangeLabel;
  final int totalClubs;
  final int eligibleClubs;
  final int summaryOnlyClubs;

  const LeagueBucketSummary({
    required this.code,
    required this.name,
    this.shortName = '',
    required this.rangeLabel,
    required this.totalClubs,
    required this.eligibleClubs,
    required this.summaryOnlyClubs,
  });

  String get displayShortName =>
      shortName.trim().isNotEmpty ? shortName.trim() : name;

  factory LeagueBucketSummary.fromJson(String code, Map<String, dynamic> json) {
    final name = (json['name'] as String? ?? code).trim();
    return LeagueBucketSummary(
      code: code,
      name: name,
      shortName: (json['short_name'] as String? ?? name).trim(),
      rangeLabel: (json['range_label'] as String? ?? '').trim(),
      totalClubs: (json['total_clubs'] as num?)?.toInt() ?? 0,
      eligibleClubs: (json['eligible_clubs'] as num?)?.toInt() ?? 0,
      summaryOnlyClubs: (json['summary_only_clubs'] as num?)?.toInt() ?? 0,
    );
  }
}

class ClubCardsMeetMeta {
  final int id;
  final String name;
  final String city;
  final String startDate;
  final String course;
  final String courseLabel;
  final String ageScopeLabel;
  final String ageScopeNote;
  final bool isAgeRestricted;
  final String scoreSystem;
  final String leagueBasis;
  final String computedAt;
  final int validStarts;
  final int totalClubs;
  final int eligibleClubs;
  final int summaryOnlyClubs;
  final int madOutlierExcludedCount;

  const ClubCardsMeetMeta({
    required this.id,
    required this.name,
    required this.city,
    required this.startDate,
    required this.course,
    required this.courseLabel,
    this.ageScopeLabel = '',
    this.ageScopeNote = '',
    this.isAgeRestricted = false,
    required this.scoreSystem,
    required this.leagueBasis,
    required this.computedAt,
    required this.validStarts,
    required this.totalClubs,
    required this.eligibleClubs,
    required this.summaryOnlyClubs,
    required this.madOutlierExcludedCount,
  });

  factory ClubCardsMeetMeta.fromJson(Map<String, dynamic> json) {
    final ageScope = json['age_scope'] as Map<String, dynamic>?;
    return ClubCardsMeetMeta(
      id: (json['id'] as num?)?.toInt() ?? 0,
      name: (json['name'] as String? ?? '').trim(),
      city: (json['city'] as String? ?? '').trim(),
      startDate: (json['start_date'] as String? ?? '').trim(),
      course: (json['course'] as String? ?? 'LC').trim(),
      courseLabel: (json['course_label'] as String? ?? '').trim(),
      ageScopeLabel: (ageScope?['label'] as String? ?? '').trim(),
      ageScopeNote: (ageScope?['note'] as String? ?? '').trim(),
      isAgeRestricted: ageScope?['is_age_restricted'] == true,
      scoreSystem: (json['score_system'] as String? ?? 'TR-Rudolph (0-100)').trim(),
      leagueBasis: (json['league_basis'] as String? ?? '').trim(),
      computedAt: (json['computed_at'] as String? ?? '').trim(),
      validStarts: (json['valid_starts'] as num?)?.toInt() ?? 0,
      totalClubs: (json['total_clubs'] as num?)?.toInt() ?? 0,
      eligibleClubs: (json['eligible_clubs'] as num?)?.toInt() ?? 0,
      summaryOnlyClubs: (json['summary_only_clubs'] as num?)?.toInt() ?? 0,
      madOutlierExcludedCount:
          (json['mad_outlier_excluded_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class MeetClubCardsReport {
  final ClubCardsMeetMeta meet;
  final Map<String, LeagueBucketSummary> leagueSummary;
  final List<MeetMetricSummary> metricSummaries;
  final List<ClubCardsEntry> clubs;

  const MeetClubCardsReport({
    required this.meet,
    required this.leagueSummary,
    this.metricSummaries = const [],
    required this.clubs,
  });

  factory MeetClubCardsReport.fromJson(Map<String, dynamic> json) {
    final lgRaw = json['league_summary'] as Map<String, dynamic>? ?? const {};
    final lgMap = <String, LeagueBucketSummary>{};
    lgRaw.forEach((k, v) {
      if (v is Map<String, dynamic>) {
        lgMap[k] = LeagueBucketSummary.fromJson(k, v);
      }
    });

    final metricSumsRaw = json['metric_summaries'] as List<dynamic>? ?? const [];
    final clubsRaw = json['clubs'] as List<dynamic>? ?? const [];
    return MeetClubCardsReport(
      meet: ClubCardsMeetMeta.fromJson(
        json['meet'] as Map<String, dynamic>? ?? const {},
      ),
      leagueSummary: lgMap,
      metricSummaries: metricSumsRaw
          .whereType<Map<String, dynamic>>()
          .map(MeetMetricSummary.fromJson)
          .toList(),
      clubs: clubsRaw
          .whereType<Map<String, dynamic>>()
          .map(ClubCardsEntry.fromJson)
          .toList(),
    );
  }
}
