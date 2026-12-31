import '../../core/utils/swim_time_formatter.dart';

String formatSwimBranchTr(String branch) {
  final parts = branch.trim().toLowerCase().split('_');
  if (parts.length != 2) return branch;
  final dist = parts[1];
  const strokeNames = {
    'free': 'Serbest',
    'back': 'Sırtüstü',
    'breast': 'Kurbağalama',
    'fly': 'Kelebek',
    'medley': 'Karışık',
  };
  final stroke = strokeNames[parts[0]] ?? parts[0];
  return '${dist}m $stroke';
}

/// Sporcu Profili Performans Tahmini & Hedef Merdiveni API Modeli
class AthleteProfileCard {
  final AthleteProfileInfo profile;
  final double currentBestSeconds;
  final BranchAnalysis? branchAnalysis;
  final List<GoalStep> goalLadder;
  final RacePrediction nextRacePrediction;
  final BranchPowerProfile? branchPowerProfile;
  final PeerComparisonChart? peerComparisonChart;

  const AthleteProfileCard({
    required this.profile,
    required this.currentBestSeconds,
    this.branchAnalysis,
    required this.goalLadder,
    required this.nextRacePrediction,
    this.branchPowerProfile,
    this.peerComparisonChart,
  });

  factory AthleteProfileCard.fromJson(Map<String, dynamic> json) {
    final rawLadder = (json['goal_ladder'] as List<dynamic>? ?? const [])
        .map((e) => GoalStep.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();

    // İstemci tarafında da garanti amaçlı targetSeconds azalan (yavaştan -> hızlıya) sırala
    rawLadder.sort((a, b) => b.targetSeconds.compareTo(a.targetSeconds));

    final rawBranchAnalysis = json['branch_analysis'];
    final rawPowerProfile = json['branch_power_profile'];
    final rawPeerChart = json['peer_comparison_chart'];
    return AthleteProfileCard(
      profile: AthleteProfileInfo.fromJson(
        Map<String, dynamic>.from(json['profile'] as Map? ?? const {}),
      ),
      currentBestSeconds:
          (json['current_best_seconds'] as num?)?.toDouble() ?? 0.0,
      branchAnalysis: rawBranchAnalysis is Map
          ? BranchAnalysis.fromJson(
              Map<String, dynamic>.from(rawBranchAnalysis),
            )
          : null,
      goalLadder: rawLadder,
      nextRacePrediction: RacePrediction.fromJson(
        Map<String, dynamic>.from(
          json['next_race_prediction'] as Map? ?? const {},
        ),
      ),
      branchPowerProfile: rawPowerProfile is Map
          ? BranchPowerProfile.fromJson(
              Map<String, dynamic>.from(rawPowerProfile),
            )
          : null,
      peerComparisonChart: rawPeerChart is Map
          ? PeerComparisonChart.fromJson(
              Map<String, dynamic>.from(rawPeerChart),
            )
          : null,
    );
  }

  /// Üst Blok (Sabit): Branş seçimine göre değişmeyen genel sporcu profili özeti.
  String buildGeneralProfileSummaryTr() {
    final p = profile;
    final score =
        p.enduranceProfileRecent?.score ??
        p.enduranceProfileCareer?.score ??
        p.sprinterEnduranceScore;
    final String endurancePhrase;
    String? tendencySentence;

    if (score == null) {
      endurancePhrase = '';
    } else if (score > 0.15) {
      endurancePhrase = ' ve sprinter eğilimli bir mesafe profiline sahip';
      tendencySentence =
          'Genel yapısında patlayıcı güç ve kısa mesafe hızlanma avantajı öne çıkıyor.';
    } else if (score < -0.15) {
      endurancePhrase = ' ve dayanıklılık eğilimli bir mesafe profiline sahip';
      tendencySentence =
          'Genel yapısında tempo koruma ve aerobik dayanıklılık avantajı öne çıkıyor.';
    } else {
      endurancePhrase = ' ve dengeli bir mesafe profiline sahip';
      tendencySentence =
          'Hem sürat hem dayanıklılık branşlarına uyum sağlayabilen çok yönlü bir gelişim çizgisi gösteriyor.';
    }

    final domTr =
        p.dominantBranchRecentTr ??
        p.dominantBranchCareerTr ??
        p.dominantBranchTr;
    final tierPhrase = p.tierLabelTr.toLowerCase().contains('seviye')
        ? '${p.tierLabelTr} kategorisinde'
        : '${p.tierLabelTr} seviyesinde';
    final s1 =
        '${p.ageExact.toStringAsFixed(1)} yaşında, $tierPhrase'
        '$endurancePhrase olan sporcunun baskın branşı $domTr.';

    final parts = <String>[s1];
    if (tendencySentence != null) {
      parts.add(tendencySentence);
    }
    if (p.isHistoryLeftCensored) {
      parts.add(
        'Eski yarış geçmişi sınırlı olduğu için uzun vadeli değerlendirmelerde güncel sezon verileri öne çıkıyor.',
      );
    }
    return parts.join(' ');
  }

  /// Alt Blok (Dinamik): Seçili branşa, PB tazeliğine, 12 ay eğime ve mesafeye göre değerlendirme.
  String buildBranchInsightTr() {
    final p = profile;
    final pred = nextRacePrediction;
    final selTr = formatSwimBranchTr(p.selectedBranch);
    final domTr = formatSwimBranchTr(p.dominantBranch);

    // 1 & 2. Ana/Yan branş bağlamı + PB tazeliği + 12 ay eğim
    final ctx = p.isSelectedDominant
        ? 'Sporcunun ana branşı olan $selTr performansında '
        : 'Ana branşı $domTr olan sporcu için $selTr destekleyici bir branş niteliğinde; ';

    String pbPart = '';
    if (p.daysSincePb != null) {
      pbPart = p.daysSincePb! >= 300
          ? 'son PB\'sinin üzerinden ${p.daysSincePb} gün geçmiş'
          : 'güncel PB\'si ${p.daysSincePb} gün önce kaydedilmiş';
    }

    String trendPart = '';
    final slope = p.slopeZ12m;
    if (slope != null) {
      if (slope > 0.10) {
        trendPart =
            '12 aylık eğilim rakiplerine göre yukarı yönlü (+${slope.toStringAsFixed(2)} SD/yıl)';
      } else if (slope < -0.10) {
        trendPart =
            '12 aylık eğilim toparlanma aşamasında (${slope.toStringAsFixed(2)} SD/yıl)';
      } else {
        trendPart = '12 aylık eğilim yaşıtlarıyla paralel seyrediyor';
      }
    }

    final String s12;
    if (pbPart.isNotEmpty && trendPart.isNotEmpty) {
      s12 = '$ctx$pbPart ve $trendPart.';
    } else if (pbPart.isNotEmpty) {
      s12 = '$ctx$pbPart.';
    } else if (trendPart.isNotEmpty) {
      s12 = '$ctx$trendPart.';
    } else {
      s12 = '${ctx}henüz yeterli 12 aylık trend verisi oluşmamış.';
    }

    // 3. Model beklentisi vs PB & güven bağlamı
    final String s3;
    if (!pred.showWideUncertaintyBadge && pred.expectedSecondsP50 != null) {
      final p50Sec = pred.expectedSecondsP50!;
      final p50Fmt = SwimTimeFormatter.formatCs((p50Sec * 100).round());
      if (currentBestSeconds > 0 && p50Sec < currentBestSeconds) {
        final pbFmt =
            SwimTimeFormatter.formatCs((currentBestSeconds * 100).round());
        final diff = (currentBestSeconds - p50Sec).toStringAsFixed(2);
        s3 =
            'Buna rağmen model, $pbFmt\'luk en iyi derecesinin $diff sn altına ($p50Fmt) inme potansiyeli öngörüyor.';
      } else {
        s3 =
            'Model, sıradaki yarışta $p50Fmt civarında istikrarlı bir performans öngörüyor.';
      }
    } else {
      s3 =
          'Mevcut veri yoğunluğu nedeniyle tahmin aralığı geniş tutuluyor; düzenli yarışlarla birlikte beklenti bandı daralacaktır.';
    }

    // 4. Mesafe tipine göre gelişim notu + en yakın hedef
    final partsBr = p.selectedBranch.trim().split('_');
    final dist = partsBr.length == 2 ? (int.tryParse(partsBr[1]) ?? 100) : 100;
    final String distNote;
    if (dist <= 100) {
      distNote =
          'Sürat branşlarında çıkış, dönüş ve patlayıcı güçteki küçük iyileştirmeler bile ';
    } else if (dist <= 400) {
      distNote =
          'Orta mesafede hız–dayanıklılık dengesi ve tempo kontrolü belirleyicidir; ';
    } else {
      distNote =
          'Uzun mesafede aerobik kapasite ve dönüş istikrarı ön plandadır; ';
    }

    final unreached = goalLadder.where((g) => !g.reached).toList();
    final String goalNote = unreached.isNotEmpty
        ? '${unreached.first.displayLabel} hedefine (${unreached.first.gapSeconds.abs().toStringAsFixed(2)} sn) yaklaşmayı hızlandırabilir.'
        : 'mevcut tüm hedef basamaklarının korunmasını destekler.';

    return '$s12 $s3 $distNote$goalNote';
  }
}

class AthleteProfileInfo {
  final int sporcuId;
  final String selectedBranch;
  final double ageExact;
  final String cinsiyet;
  final String athleteTier;
  final String dominantBranch;
  final String dominantBranchTr;
  final String? dominantBranchRecentTr;
  final String? dominantBranchCareerTr;
  final String? branchShiftNoteTr;
  final bool isHistoryLeftCensored;
  final double? sprinterEnduranceScore;
  final EnduranceWindowProfile? enduranceProfileRecent;
  final EnduranceWindowProfile? enduranceProfileCareer;
  final String? enduranceShiftNoteTr;
  final int? daysSincePb;
  final double? slopeZ12m;
  final int? totalRacesCount;
  final int? recentRaceCount;
  final int? recentPbCount;
  final String? consistencyLabel;
  final String? recentFormStatus;
  final String? recentFormLabel;
  final int? profileWindowMonths;
  final int? formWindowMonths;
  final int? tierWindowMonths;
  final String? tierLabelTrApi;
  final String? tierDescTr;
  final int? tierIndex;
  final int? tierBarLevel;
  final int? tierTotal;
  final int? percentile;
  final String? peerPercentileLabel;
  final List<FormTimelinePoint> formTimeline;
  final DevelopmentSignals? developmentSignals;

  const AthleteProfileInfo({
    required this.sporcuId,
    required this.selectedBranch,
    required this.ageExact,
    required this.cinsiyet,
    required this.athleteTier,
    required this.dominantBranch,
    this.dominantBranchTr = '',
    this.dominantBranchRecentTr,
    this.dominantBranchCareerTr,
    this.branchShiftNoteTr,
    required this.isHistoryLeftCensored,
    this.sprinterEnduranceScore,
    this.enduranceProfileRecent,
    this.enduranceProfileCareer,
    this.enduranceShiftNoteTr,
    this.daysSincePb,
    this.slopeZ12m,
    this.totalRacesCount,
    this.recentRaceCount,
    this.recentPbCount,
    this.consistencyLabel,
    this.recentFormStatus,
    this.recentFormLabel,
    this.profileWindowMonths,
    this.formWindowMonths,
    this.tierWindowMonths,
    this.tierLabelTrApi,
    this.tierDescTr,
    this.tierIndex,
    this.tierBarLevel,
    this.tierTotal,
    this.percentile,
    this.peerPercentileLabel,
    this.formTimeline = const [],
    this.developmentSignals,
  });

  String get tierLabelTr {
    if (tierLabelTrApi != null && tierLabelTrApi!.isNotEmpty) {
      return tierLabelTrApi!;
    }
    switch (athleteTier) {
      case 'tier_elit':
      case 'tier_1_elit':
        return 'Elit Seviye';
      case 'tier_ust_duzey':
        return 'Üst Düzey';
      case 'tier_yuksek_rekabetci':
        return 'Yüksek Rekabetçi';
      case 'tier_ileri_rekabetci':
        return 'İleri Rekabetçi';
      case 'tier_gelisen_rekabetci':
      case 'tier_2_gelisen_rekabetci':
        return 'Gelişen Rekabetçi';
      case 'tier_guclu_gelisim':
        return 'Güçlü Gelişim';
      case 'tier_dengeli':
        return 'Dengeli Gelişim';
      case 'tier_yukselen_potansiyel':
        return 'Yükselen Potansiyel';
      case 'tier_aktif_gelisim':
        return 'Aktif Gelişim';
      case 'tier_teknik_guclenme':
        return 'Teknik Güçlenme';
      case 'tier_saglam_baslangic':
        return 'Sağlam Başlangıç';
      case 'tier_gelisim_yolculugu':
      case 'tier_3_taban':
        return 'Gelişim Yolculuğu';
      default:
        return athleteTier;
    }
  }

  String get genderLabelTr {
    final g = cinsiyet.trim().toUpperCase();
    if (g == 'M' || g == 'E') return 'Erkek';
    if (g == 'F' || g == 'K') return 'Kız';
    return cinsiyet;
  }

  bool get isSelectedDominant =>
      selectedBranch.isNotEmpty && selectedBranch == dominantBranch;

  String? get enduranceProfileLabel {
    final score =
        enduranceProfileRecent?.score ??
        enduranceProfileCareer?.score ??
        sprinterEnduranceScore;
    if (score == null) return null;
    if (score > 0.15) return 'Sprinter Eğilimli';
    if (score < -0.15) return 'Dayanıklılık Eğilimli';
    return 'Dengeli Profil';
  }

  String? get trendLabelTr {
    final s = slopeZ12m;
    if (s == null) return null;
    if (s > 0.05) return '↑ Yükselen';
    if (s < -0.05) return '↓ Toparlanma';
    return '→ Sabit';
  }

  String? get daysSincePbLabel {
    final d = daysSincePb;
    if (d == null) return null;
    return '$d gün önce';
  }

  factory AthleteProfileInfo.fromJson(Map<String, dynamic> json) {
    return AthleteProfileInfo(
      sporcuId: (json['sporcu_id'] as num?)?.toInt() ?? 0,
      selectedBranch: (json['selected_branch'] ?? '').toString(),
      ageExact: (json['age_exact'] as num?)?.toDouble() ?? 0.0,
      cinsiyet: (json['cinsiyet'] ?? '').toString(),
      athleteTier: (json['athlete_tier'] ?? 'tier_3_taban').toString(),
      dominantBranch: (json['dominant_branch'] ?? '').toString(),
      dominantBranchTr: (json['dominant_branch_tr'] ?? '').toString().isNotEmpty
          ? json['dominant_branch_tr'].toString()
          : formatSwimBranchTr((json['dominant_branch'] ?? '').toString()),
      dominantBranchRecentTr: json['dominant_branch_recent_tr']?.toString(),
      dominantBranchCareerTr: json['dominant_branch_career_tr']?.toString(),
      branchShiftNoteTr: json['branch_shift_note_tr']?.toString(),
      isHistoryLeftCensored: json['is_history_left_censored'] == true,
      sprinterEnduranceScore:
          (json['sprinter_endurance_score'] as num?)?.toDouble(),
      enduranceProfileRecent: json['endurance_profile_recent'] is Map
          ? EnduranceWindowProfile.fromJson(
              Map<String, dynamic>.from(
                json['endurance_profile_recent'] as Map,
              ),
            )
          : null,
      enduranceProfileCareer: json['endurance_profile_career'] is Map
          ? EnduranceWindowProfile.fromJson(
              Map<String, dynamic>.from(
                json['endurance_profile_career'] as Map,
              ),
            )
          : null,
      enduranceShiftNoteTr: json['endurance_shift_note_tr']?.toString(),
      daysSincePb: (json['days_since_pb'] as num?)?.toInt(),
      slopeZ12m: (json['slope_z_12m'] as num?)?.toDouble(),
      totalRacesCount: (json['total_races_count'] as num?)?.toInt(),
      recentRaceCount: (json['recent_race_count'] as num?)?.toInt(),
      recentPbCount: (json['recent_pb_count'] as num?)?.toInt(),
      consistencyLabel: json['consistency_label']?.toString(),
      recentFormStatus: json['recent_form_status']?.toString(),
      recentFormLabel: json['recent_form_label']?.toString(),
      profileWindowMonths: (json['profile_window_months'] as num?)?.toInt(),
      formWindowMonths: (json['form_window_months'] as num?)?.toInt(),
      tierWindowMonths: (json['tier_window_months'] as num?)?.toInt(),
      tierLabelTrApi: json['tier_label_tr']?.toString(),
      tierDescTr: json['tier_desc_tr']?.toString(),
      tierIndex: (json['tier_index'] as num?)?.toInt(),
      tierBarLevel: (json['tier_bar_level'] as num?)?.toInt(),
      tierTotal: (json['tier_total'] as num?)?.toInt(),
      percentile: (json['percentile'] as num?)?.toInt(),
      peerPercentileLabel: json['peer_percentile_label']?.toString(),
      formTimeline: (json['form_timeline'] as List<dynamic>? ?? const [])
          .whereType<Map>()
          .map((e) => FormTimelinePoint.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      developmentSignals: json['development_signals'] is Map
          ? DevelopmentSignals.fromJson(
              Map<String, dynamic>.from(json['development_signals'] as Map),
            )
          : null,
    );
  }
}

class FormTimelinePoint {
  final String date;
  final double zRelMean;
  final int raceCount;
  final bool inFormWindow;

  const FormTimelinePoint({
    required this.date,
    required this.zRelMean,
    required this.raceCount,
    required this.inFormWindow,
  });

  factory FormTimelinePoint.fromJson(Map<String, dynamic> json) {
    return FormTimelinePoint(
      date: (json['date'] ?? '').toString(),
      zRelMean: (json['z_rel_mean'] as num?)?.toDouble() ?? 0.0,
      raceCount: (json['race_count'] as num?)?.toInt() ?? 0,
      inFormWindow: json['in_form_window'] == true,
    );
  }
}

class EnduranceWindowProfile {
  final double score;
  final String labelTr;
  final int sprintN;
  final int enduranceN;
  final double sprintMedianZ;
  final double enduranceMedianZ;
  final int? windowDays;

  const EnduranceWindowProfile({
    required this.score,
    required this.labelTr,
    required this.sprintN,
    required this.enduranceN,
    required this.sprintMedianZ,
    required this.enduranceMedianZ,
    this.windowDays,
  });

  factory EnduranceWindowProfile.fromJson(Map<String, dynamic> json) {
    final s = (json['score'] as num?)?.toDouble() ?? 0.0;
    final rawLabel = json['label_tr']?.toString();
    final derivedLabel = (rawLabel != null && rawLabel.isNotEmpty)
        ? rawLabel
        : (s > 0.15
            ? 'Sprinter Eğilimli'
            : (s < -0.15 ? 'Dayanıklılık Eğilimli' : 'Dengeli Profil'));
    return EnduranceWindowProfile(
      score: s,
      labelTr: derivedLabel,
      sprintN: (json['sprint_n'] as num?)?.toInt() ?? 0,
      enduranceN: (json['endurance_n'] as num?)?.toInt() ?? 0,
      sprintMedianZ: (json['sprint_median_z'] as num?)?.toDouble() ?? 0.0,
      enduranceMedianZ: (json['endurance_median_z'] as num?)?.toDouble() ?? 0.0,
      windowDays: (json['window_days'] as num?)?.toInt(),
    );
  }
}

class GoalStep {
  final String step;
  final double targetSeconds;
  final double gapSeconds;
  final bool reached;
  final String source;
  final String? barajEvent;
  final bool isNextTarget;

  const GoalStep({
    required this.step,
    required this.targetSeconds,
    required this.gapSeconds,
    required this.reached,
    required this.source,
    this.barajEvent,
    this.isNextTarget = false,
  });

  factory GoalStep.fromJson(Map<String, dynamic> json) {
    return GoalStep(
      step: (json['step'] ?? '').toString(),
      targetSeconds: (json['target_seconds'] as num?)?.toDouble() ?? 0.0,
      gapSeconds: (json['gap_seconds'] as num?)?.toDouble() ?? 0.0,
      reached: json['reached'] == true,
      source: (json['source'] ?? '').toString(),
      barajEvent: json['baraj_event']?.toString(),
      isNextTarget: json['is_next_target'] == true,
    );
  }

  String get displayLabel {
    switch (step) {
      case 'p25':
        return 'İlk %25';
      case 'p10':
        return 'İlk %10';
      case 'p05':
        return 'İlk %5';
      case 'p01':
        return 'İlk %1';
      case 'milli_takim':
        return source == 'official_katilim'
            ? 'Milli Takım Seçme (Katılım Barajı)'
            : 'Milli Takım Bandı';
      default:
        return step;
    }
  }
}

class FactorBreakdownItem {
  final String label;
  final double deltaSeconds;
  final String direction;
  final String detailTr;

  const FactorBreakdownItem({
    required this.label,
    required this.deltaSeconds,
    required this.direction,
    required this.detailTr,
  });

  factory FactorBreakdownItem.fromJson(Map<String, dynamic> json) {
    return FactorBreakdownItem(
      label: (json['label'] ?? '').toString(),
      deltaSeconds: (json['delta_seconds'] as num?)?.toDouble() ?? 0.0,
      direction: (json['direction'] ?? 'neutral').toString(),
      detailTr: (json['detail_tr'] ?? '').toString(),
    );
  }
}

class TopShapFactor {
  final String feature;
  final String label;
  final double shapZ;
  final String direction;

  const TopShapFactor({
    required this.feature,
    required this.label,
    required this.shapZ,
    required this.direction,
  });

  factory TopShapFactor.fromJson(Map<String, dynamic> json) {
    return TopShapFactor(
      feature: (json['feature'] ?? '').toString(),
      label: (json['label'] ?? '').toString(),
      shapZ: (json['shap_z'] as num?)?.toDouble() ?? 0.0,
      direction: (json['direction'] ?? 'faster').toString(),
    );
  }
}

class RacePrediction {
  final double zHuber;
  final double zP50;
  final double zCqrLow;
  final double zCqrHigh;
  final double? baseReferenceSeconds;
  final double? expectedSecondsP50;
  final double? cqrLowSecondsP10;
  final double? cqrHighSecondsP90;
  final double? bandWidthSeconds;
  final String confidenceLabel;
  final bool showWideUncertaintyBadge;
  final List<String> uiExplanationsTr;
  final List<TopShapFactor> topShapFactors;
  final List<FactorBreakdownItem> factorBreakdownSeconds;
  final bool imHybridApplied;
  final double? imCompositeRefSeconds;
  final double? imV3RawP50;
  final String? imHybridNoteTr;

  const RacePrediction({
    required this.zHuber,
    required this.zP50,
    required this.zCqrLow,
    required this.zCqrHigh,
    this.baseReferenceSeconds,
    this.expectedSecondsP50,
    this.cqrLowSecondsP10,
    this.cqrHighSecondsP90,
    this.bandWidthSeconds,
    required this.confidenceLabel,
    required this.showWideUncertaintyBadge,
    required this.uiExplanationsTr,
    this.topShapFactors = const [],
    this.factorBreakdownSeconds = const [],
    this.imHybridApplied = false,
    this.imCompositeRefSeconds,
    this.imV3RawP50,
    this.imHybridNoteTr,
  });

  factory RacePrediction.fromJson(Map<String, dynamic> json) {
    final method = (json['prediction_method'] ?? '').toString();
    final hybridApplied =
        json['im_hybrid_applied'] == true || method == 'hybrid_50_50_im400';
    final compRef =
        (json['im_composite_ref_seconds'] as num?)?.toDouble() ??
        (json['composite_im_seconds'] as num?)?.toDouble();
    final v3Raw =
        (json['im_v3_raw_p50'] as num?)?.toDouble() ??
        (json['v3_p50_seconds'] as num?)?.toDouble();

    return RacePrediction(
      zHuber: (json['z_huber'] as num?)?.toDouble() ?? 0.0,
      zP50: (json['z_p50'] as num?)?.toDouble() ?? 0.0,
      zCqrLow: (json['z_cqr_low'] as num?)?.toDouble() ?? 0.0,
      zCqrHigh: (json['z_cqr_high'] as num?)?.toDouble() ?? 0.0,
      baseReferenceSeconds:
          (json['base_reference_seconds'] as num?)?.toDouble(),
      expectedSecondsP50: (json['expected_seconds_p50'] as num?)?.toDouble(),
      cqrLowSecondsP10: (json['cqr_low_seconds_p10'] as num?)?.toDouble(),
      cqrHighSecondsP90: (json['cqr_high_seconds_p90'] as num?)?.toDouble(),
      bandWidthSeconds: (json['band_width_seconds'] as num?)?.toDouble(),
      confidenceLabel: (json['confidence_label'] ?? '').toString(),
      showWideUncertaintyBadge: json['show_wide_uncertainty_badge'] == true,
      uiExplanationsTr: (json['ui_explanations_tr'] as List<dynamic>? ?? const [])
          .map((e) => e.toString())
          .toList(),
      topShapFactors: (json['top_shap_factors'] as List<dynamic>? ?? const [])
          .whereType<Map>()
          .map((e) => TopShapFactor.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      factorBreakdownSeconds:
          (json['factor_breakdown_seconds'] as List<dynamic>? ?? const [])
              .map(
                (e) => FactorBreakdownItem.fromJson(
                  Map<String, dynamic>.from(e as Map),
                ),
              )
              .toList(),
      imHybridApplied: hybridApplied,
      imCompositeRefSeconds: compRef,
      imV3RawP50: v3Raw,
      imHybridNoteTr: json['im_hybrid_note_tr']?.toString(),
    );
  }
}

class DevelopmentSignals {
  final bool growthPhaseWindow;
  final String? growthPhaseNoteTr;
  final double? enduranceRatio10050;
  final double? enduranceRatio200100;
  final double? clubEnvironmentZ;
  final int total50mRacesAllBranches;

  const DevelopmentSignals({
    required this.growthPhaseWindow,
    this.growthPhaseNoteTr,
    this.enduranceRatio10050,
    this.enduranceRatio200100,
    this.clubEnvironmentZ,
    required this.total50mRacesAllBranches,
  });

  factory DevelopmentSignals.fromJson(Map<String, dynamic> json) {
    return DevelopmentSignals(
      growthPhaseWindow: json['growth_phase_window'] == true,
      growthPhaseNoteTr: json['growth_phase_note_tr']?.toString(),
      enduranceRatio10050: (json['endurance_ratio_100_50'] as num?)?.toDouble(),
      enduranceRatio200100:
          (json['endurance_ratio_200_100'] as num?)?.toDouble(),
      clubEnvironmentZ: (json['club_environment_z'] as num?)?.toDouble(),
      total50mRacesAllBranches:
          (json['total_50m_races_all_branches'] as num?)?.toInt() ?? 0,
    );
  }
}

class ConsistencyInfo {
  final double? spreadSecLast5;
  final String? level;
  final String? labelTr;
  final String? noteTr;

  const ConsistencyInfo({
    this.spreadSecLast5,
    this.level,
    this.labelTr,
    this.noteTr,
  });

  factory ConsistencyInfo.fromJson(Map<String, dynamic> json) {
    return ConsistencyInfo(
      spreadSecLast5: (json['spread_sec_last5'] as num?)?.toDouble(),
      level: json['level']?.toString(),
      labelTr: json['label_tr']?.toString(),
      noteTr: json['note_tr']?.toString(),
    );
  }
}

class BigMeetResponseInfo {
  final double? deltaVsNormalZ;
  final String? labelTr;

  const BigMeetResponseInfo({
    this.deltaVsNormalZ,
    this.labelTr,
  });

  factory BigMeetResponseInfo.fromJson(Map<String, dynamic> json) {
    return BigMeetResponseInfo(
      deltaVsNormalZ: (json['delta_vs_normal_z'] as num?)?.toDouble(),
      labelTr: json['label_tr']?.toString(),
    );
  }
}

class BranchAnalysis {
  final int? daysSincePb;
  final double? slopeZ12m;
  final double? trendR2;
  final double? last3MedianSeconds;
  final int branchRacesCount;
  final ConsistencyInfo? consistency;
  final BigMeetResponseInfo? bigMeetResponse;
  final double? dqRatePct;
  final double? fieldStrengthZ;
  final String? nextTierGoalTr;
  final double? lastRaceSec;
  final String? lastRaceDate;
  final double? slopeVal;
  final String? slopeWindow;
  final int? branchPercentile;

  const BranchAnalysis({
    this.daysSincePb,
    this.slopeZ12m,
    this.trendR2,
    this.last3MedianSeconds,
    required this.branchRacesCount,
    this.consistency,
    this.bigMeetResponse,
    this.dqRatePct,
    this.fieldStrengthZ,
    this.nextTierGoalTr,
    this.lastRaceSec,
    this.lastRaceDate,
    this.slopeVal,
    this.slopeWindow,
    this.branchPercentile,
  });

  factory BranchAnalysis.fromJson(Map<String, dynamic> json) {
    return BranchAnalysis(
      daysSincePb: (json['days_since_pb'] as num?)?.toInt(),
      slopeZ12m: (json['slope_z_12m'] as num?)?.toDouble(),
      trendR2: (json['trend_r2'] as num?)?.toDouble(),
      last3MedianSeconds:
          (json['last_3_median_seconds'] as num?)?.toDouble(),
      branchRacesCount: (json['branch_races_count'] as num?)?.toInt() ?? 0,
      consistency: json['consistency'] is Map
          ? ConsistencyInfo.fromJson(
              Map<String, dynamic>.from(json['consistency'] as Map),
            )
          : null,
      bigMeetResponse: json['big_meet_response'] is Map
          ? BigMeetResponseInfo.fromJson(
              Map<String, dynamic>.from(json['big_meet_response'] as Map),
            )
          : null,
      dqRatePct: (json['dq_rate_pct'] as num?)?.toDouble(),
      fieldStrengthZ: (json['field_strength_z'] as num?)?.toDouble(),
      nextTierGoalTr: json['next_tier_goal_tr']?.toString(),
      lastRaceSec: (json['last_race_sec'] as num?)?.toDouble(),
      lastRaceDate: json['last_race_date']?.toString(),
      slopeVal: (json['slope_val'] as num?)?.toDouble(),
      slopeWindow: json['slope_window']?.toString(),
      branchPercentile: (json['branch_percentile'] as num?)?.toInt(),
    );
  }
}

class PeerAthletePoint {
  final String date;
  final double sec;
  final bool isPb;

  const PeerAthletePoint({
    required this.date,
    required this.sec,
    required this.isPb,
  });

  factory PeerAthletePoint.fromJson(Map<String, dynamic> json) {
    return PeerAthletePoint(
      date: json['date']?.toString() ?? '',
      sec: (json['sec'] as num?)?.toDouble() ?? 0.0,
      isPb: json['is_pb'] == true,
    );
  }
}

class PeerBandPoint {
  final String date;
  final double lowSec;
  final double medSec;
  final double highSec;

  const PeerBandPoint({
    required this.date,
    required this.lowSec,
    required this.medSec,
    required this.highSec,
  });

  factory PeerBandPoint.fromJson(Map<String, dynamic> json) {
    return PeerBandPoint(
      date: json['date']?.toString() ?? '',
      lowSec: (json['low_sec'] as num?)?.toDouble() ?? 0.0,
      medSec: (json['med_sec'] as num?)?.toDouble() ?? 0.0,
      highSec: (json['high_sec'] as num?)?.toDouble() ?? 0.0,
    );
  }
}

class PeerForecastPoint {
  final double? p50Sec;
  final double? cqrLowSec;
  final double? cqrHighSec;

  const PeerForecastPoint({
    this.p50Sec,
    this.cqrLowSec,
    this.cqrHighSec,
  });

  factory PeerForecastPoint.fromJson(Map<String, dynamic> json) {
    return PeerForecastPoint(
      p50Sec: (json['p50_sec'] as num?)?.toDouble(),
      cqrLowSec: (json['cqr_low_sec'] as num?)?.toDouble(),
      cqrHighSec: (json['cqr_high_sec'] as num?)?.toDouble(),
    );
  }
}

class PeerComparisonChart {
  final String branch;
  final String cohortLabel;
  final List<int> cohortPctRange;
  final double usedHalfWidth;
  final int cohortN;
  final bool lowSample;
  final List<PeerAthletePoint> athleteSeries;
  final List<PeerBandPoint> peerBandSeries;
  final PeerForecastPoint? forecastPoint;

  const PeerComparisonChart({
    required this.branch,
    required this.cohortLabel,
    required this.cohortPctRange,
    required this.usedHalfWidth,
    required this.cohortN,
    required this.lowSample,
    required this.athleteSeries,
    required this.peerBandSeries,
    this.forecastPoint,
  });

  factory PeerComparisonChart.fromJson(Map<String, dynamic> json) {
    final rawRange = (json['cohort_pct_range'] as List<dynamic>? ?? const [])
        .map((e) => (e as num).toInt())
        .toList();
    final rawAth = (json['athlete_series'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .map((e) => PeerAthletePoint.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final rawBand = (json['peer_band_series'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .map((e) => PeerBandPoint.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final rawForecast = json['forecast_point'];
    return PeerComparisonChart(
      branch: json['branch']?.toString() ?? '',
      cohortLabel: json['cohort_label']?.toString() ?? '',
      cohortPctRange: rawRange,
      usedHalfWidth: (json['used_half_width'] as num?)?.toDouble() ?? 10.0,
      cohortN: (json['cohort_n'] as num?)?.toInt() ?? 0,
      lowSample: json['low_sample'] == true,
      athleteSeries: rawAth,
      peerBandSeries: rawBand,
      forecastPoint: rawForecast is Map
          ? PeerForecastPoint.fromJson(Map<String, dynamic>.from(rawForecast))
          : null,
    );
  }
}

class StrokePowerItem {
  final String stroke;
  final String label;
  final int? percentile;
  final bool isBest;

  const StrokePowerItem({
    required this.stroke,
    required this.label,
    this.percentile,
    required this.isBest,
  });

  factory StrokePowerItem.fromJson(Map<String, dynamic> json) {
    return StrokePowerItem(
      stroke: json['stroke']?.toString() ?? '',
      label: json['label']?.toString() ?? '',
      percentile: (json['percentile'] as num?)?.toInt(),
      isBest: json['is_best'] == true,
    );
  }
}

class DistanceGroupPowerItem {
  final String key;
  final String label;
  final int? percentile;
  final bool isBest;

  const DistanceGroupPowerItem({
    required this.key,
    required this.label,
    this.percentile,
    required this.isBest,
  });

  factory DistanceGroupPowerItem.fromJson(Map<String, dynamic> json) {
    return DistanceGroupPowerItem(
      key: json['key']?.toString() ?? '',
      label: json['label']?.toString() ?? '',
      percentile: (json['percentile'] as num?)?.toInt(),
      isBest: json['is_best'] == true,
    );
  }
}

class BranchPowerProfile {
  final String? bestStroke;
  final List<StrokePowerItem> strokes;
  final List<DistanceGroupPowerItem> distanceGroups;

  const BranchPowerProfile({
    this.bestStroke,
    required this.strokes,
    required this.distanceGroups,
  });

  factory BranchPowerProfile.fromJson(Map<String, dynamic> json) {
    final rawStrokes = (json['strokes'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .map((e) => StrokePowerItem.fromJson(Map<String, dynamic>.from(e)))
        .toList();
    final rawDgs = (json['distance_groups'] as List<dynamic>? ?? const [])
        .whereType<Map>()
        .map(
          (e) => DistanceGroupPowerItem.fromJson(Map<String, dynamic>.from(e)),
        )
        .toList();
    return BranchPowerProfile(
      bestStroke: json['best_stroke']?.toString(),
      strokes: rawStrokes,
      distanceGroups: rawDgs,
    );
  }
}
