import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/data/models/athlete_profile_card_model.dart';
import 'package:swim_mobile_app/features/athletes/widgets/athlete_perf_card.dart';

void main() {
  group('AthleteProfileCard.fromJson', () {
    test('sorts goal_ladder descending (slowest -> fastest) for Cagan 1169', () {
      final json1169 = <String, dynamic>{
        'profile': {
          'sporcu_id': 1169,
          'selected_branch': 'free_400',
          'age_exact': 14.92,
          'cinsiyet': 'M',
          'athlete_tier': 'tier_2_gelisen_rekabetci',
          'dominant_branch': 'free_400',
          'is_history_left_censored': true,
          'sprinter_endurance_score': -0.053,
          'days_since_pb': 220,
          'slope_z_12m': -0.18,
          'total_races_count': 97,
        },
        'current_best_seconds': 296.56,
        // İstemci sıralamasını test etmek için karışık sırada verildi
        'goal_ladder': [
          {
            'step': 'p01',
            'target_seconds': 248.02,
            'gap_seconds': 48.54,
            'reached': false,
            'source': 'exact_p01',
            'is_next_target': false,
          },
          {
            'step': 'p25',
            'target_seconds': 268.31,
            'gap_seconds': 28.25,
            'reached': false,
            'source': 'reference_table',
            'is_next_target': false,
          },
          {
            'step': 'milli_takim',
            'target_seconds': 275.06,
            'gap_seconds': 21.5,
            'reached': false,
            'source': 'official_katilim',
            'baraj_event': '14-17 Nisan 2027 Seçmesi',
            'is_next_target': true,
          },
          {
            'step': 'p05',
            'target_seconds': 255.0,
            'gap_seconds': 41.56,
            'reached': false,
            'source': 'reference_table',
            'is_next_target': false,
          },
          {
            'step': 'p10',
            'target_seconds': 259.47,
            'gap_seconds': 37.09,
            'reached': false,
            'source': 'reference_table',
            'is_next_target': false,
          },
        ],
        'next_race_prediction': {
          'z_huber': -0.0329,
          'z_p50': 0.0078,
          'z_cqr_low': -0.4305,
          'z_cqr_high': 0.4048,
          'expected_seconds_p50': 280.19,
          'cqr_low_seconds_p10': 273.05,
          'cqr_high_seconds_p90': 292.11,
          'band_width_seconds': 19.06,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [
            'Tarihsel en iyi derecesi (PB) tahmini yukarı (hızlı yöne) çekiyor (+0.45 SD).',
          ],
        },
      };

      final card = AthleteProfileCard.fromJson(json1169);

      expect(card.profile.sporcuId, 1169);
      expect(card.profile.isHistoryLeftCensored, isTrue);
      expect(card.profile.tierLabelTr, 'Gelişen Rekabetçi');
      expect(card.profile.genderLabelTr, 'Erkek');
      expect(card.profile.isSelectedDominant, isTrue);
      expect(card.profile.enduranceProfileLabel, 'Dengeli Profil');
      expect(card.profile.daysSincePb, 220);
      expect(card.profile.daysSincePbLabel, '220 gün önce');
      expect(card.profile.slopeZ12m, -0.18);
      expect(card.profile.trendLabelTr, '↓ Toparlanma');
      expect(card.profile.totalRacesCount, 97);
      expect(card.nextRacePrediction.showWideUncertaintyBadge, isFalse);
      expect(
        card.goalLadder.map((e) => e.targetSeconds).toList(),
        [275.06, 268.31, 259.47, 255.0, 248.02],
      );
      expect(
        card.goalLadder.first.displayLabel,
        'Milli Takım Seçme (Katılım Barajı)',
      );
      expect(card.goalLadder.first.isNextTarget, isTrue);
    });

    test('parses tier_3_taban with showWideUncertaintyBadge true', () {
      final jsonTier3 = <String, dynamic>{
        'profile': {
          'sporcu_id': 48,
          'selected_branch': 'back_50',
          'age_exact': 8.35,
          'cinsiyet': 'F',
          'athlete_tier': 'tier_3_taban',
          'dominant_branch': 'back_50',
          'is_history_left_censored': false,
          'sprinter_endurance_score': null,
        },
        'current_best_seconds': 63.55,
        'goal_ladder': [
          {
            'step': 'milli_takim',
            'target_seconds': 35.77,
            'gap_seconds': 27.78,
            'reached': false,
            'source': 'top3_proxy',
            'baraj_event': '14-17 Nisan 2027 Seçmesi',
            'is_next_target': false,
          },
        ],
        'next_race_prediction': {
          'z_huber': -0.3918,
          'z_p50': -0.4037,
          'z_cqr_low': -1.7428,
          'z_cqr_high': 0.5478,
          'expected_seconds_p50': 65.89,
          'cqr_low_seconds_p10': 56.59,
          'cqr_high_seconds_p90': 83.54,
          'band_width_seconds': 26.95,
          'confidence_label': 'genis_belirsizlik',
          'show_wide_uncertainty_badge': true,
          'ui_explanations_tr': [
            'Uzun süreli geçmiş veri derinliği tahmini aşağı (yavaş yöne) çekiyor (-0.11 SD).',
          ],
        },
      };

      final card = AthleteProfileCard.fromJson(jsonTier3);
      expect(card.profile.athleteTier, 'tier_3_taban');
      expect(card.nextRacePrediction.showWideUncertaintyBadge, isTrue);
      expect(card.goalLadder.first.displayLabel, 'Milli Takım Bandı');
    });

    testWidgets(
      'renders static profile above branch chips, dynamic analysis below, and hides gender pill',
      (tester) async {
        final card = AthleteProfileCard.fromJson(<String, dynamic>{
          'profile': {
            'sporcu_id': 1169,
            'selected_branch': 'free_400',
            'age_exact': 14.92,
            'cinsiyet': 'M',
            'athlete_tier': 'tier_2_gelisen_rekabetci',
            'dominant_branch': 'free_400',
            'is_history_left_censored': true,
            'sprinter_endurance_score': -0.053,
            'days_since_pb': 220,
            'slope_z_12m': -1.785,
            'total_races_count': 97,
          },
          'current_best_seconds': 296.56,
          'goal_ladder': [
            {
              'step': 'milli_takim',
              'target_seconds': 275.06,
              'gap_seconds': 21.5,
              'reached': false,
              'source': 'official_katilim',
              'baraj_event': '14-17 Nisan 2027 Seçmesi',
              'is_next_target': true,
            },
          ],
          'next_race_prediction': {
            'z_huber': -0.0329,
            'z_p50': 0.0078,
            'z_cqr_low': -0.4305,
            'z_cqr_high': 0.4048,
            'expected_seconds_p50': 280.19,
            'cqr_low_seconds_p10': 273.05,
            'cqr_high_seconds_p90': 292.11,
            'band_width_seconds': 19.06,
            'confidence_label': 'yuksek_tutarlilik',
            'show_wide_uncertainty_badge': false,
            'ui_explanations_tr': [
              'Tarihsel en iyi derecesi (PB) tahmini yukarı (hızlı yöne) çekiyor (+0.45 SD).',
            ],
          },
        });

        await tester.pumpWidget(
          MaterialApp(
            theme: AppTheme.light(),
            home: Scaffold(
              body: SingleChildScrollView(
                child: AthletePerfCard(
                  card: card,
                  availableBranches: const ['free_400', 'free_50'],
                  selectedBranch: 'free_400',
                  onBranchChanged: (_) {},
                ),
              ),
            ),
          ),
        );

        // Cinsiyet rozeti kesinlikle gösterilmemeli
        expect(find.text('Erkek'), findsNothing);
        expect(find.text('Kız'), findsNothing);

        // Üst (sabit) blok elemanları
        expect(find.text('14.9 Yaş'), findsNothing);
        expect(find.text('Kısıtlı Eski Geçmiş'), findsNothing);
        final card01Finder = find.text('01');
        final tierFinder = find.text('Gelişen Rekabetçi');
        final domFinder = find.text('400m Serbest');
        final endFinder = find.text('Dengeli Profil');
        expect(card01Finder, findsOneWidget);
        expect(tierFinder, findsOneWidget);
        expect(domFinder, findsWidgets);
        expect(endFinder, findsOneWidget);
        expect(find.text('02'), findsOneWidget);
        expect(find.text('03'), findsOneWidget);
        expect(find.text('04'), findsOneWidget);

        // Branş çipi
        final chipFinder = find.text('50m Serbest');
        expect(chipFinder, findsOneWidget);

        // Alt (dinamik) blok elemanları
        final dynHeaderFinder = find.text('400m Serbest • Güncel PB: 4:56.56');
        final kpiPbFinder = find.text('220 gün önce');
        final predFinder = find.text('Sıradaki Yarış Tahmini (50m)');
        expect(dynHeaderFinder, findsOneWidget);
        expect(kpiPbFinder, findsOneWidget);
        expect(predFinder, findsOneWidget);

        // Sıra kontrolü: Üst blok < Branş Çipi < Alt blok
        final topBlockY = tester.getTopLeft(card01Finder).dy;
        final enduranceY = tester.getTopLeft(endFinder.first).dy;
        final chipY = tester.getTopLeft(chipFinder).dy;
        final dynY = tester.getTopLeft(dynHeaderFinder).dy;
        final predY = tester.getTopLeft(predFinder).dy;

        expect(topBlockY, lessThan(chipY));
        expect(enduranceY, lessThan(chipY));
        expect(chipY, lessThan(dynY));
        expect(dynY, lessThan(predY));
      },
    );

    test('buildGeneralProfileSummaryTr and buildBranchInsightTr differentiate distances and avoid typos', () {
      Map<String, dynamic> makeJson({
        required String branch,
        required double curBest,
        required double p50,
        double? slope,
        int? daysPb,
        bool wide = false,
      }) =>
          <String, dynamic>{
            'profile': {
              'sporcu_id': 1169,
              'selected_branch': branch,
              'age_exact': 14.92,
              'cinsiyet': 'M',
              'athlete_tier': 'tier_2_gelisen_rekabetci',
              'dominant_branch': 'free_400',
              'is_history_left_censored': true,
              'sprinter_endurance_score': -0.053,
              'days_since_pb': daysPb,
              'slope_z_12m': slope,
              'total_races_count': 97,
            },
            'current_best_seconds': curBest,
            'goal_ladder': [
              {
                'step': 'milli_takim',
                'target_seconds': 275.06,
                'gap_seconds': 21.5,
                'reached': false,
                'source': 'official_katilim',
                'baraj_event': '14-17 Nisan 2027 Seçmesi',
                'is_next_target': true,
              },
            ],
            'next_race_prediction': {
              'z_huber': 0.0,
              'z_p50': 0.0,
              'z_cqr_low': -0.4,
              'z_cqr_high': 0.4,
              'expected_seconds_p50': p50,
              'cqr_low_seconds_p10': p50 - 3.0,
              'cqr_high_seconds_p90': p50 + 3.0,
              'band_width_seconds': 6.0,
              'confidence_label': wide ? 'genis_belirsizlik' : 'yuksek_tutarlilik',
              'show_wide_uncertainty_badge': wide,
              'ui_explanations_tr': [],
            },
          };

      final c400 = AthleteProfileCard.fromJson(
        makeJson(branch: 'free_400', curBest: 296.56, p50: 280.19, slope: 0.42, daysPb: 220),
      );
      final gen = c400.buildGeneralProfileSummaryTr();
      final ins400 = c400.buildBranchInsightTr();

      expect(gen, contains('dengeli bir mesafe profiline sahip'));
      expect(gen.contains('dengeli profil bir profile'), isFalse);
      expect(gen.contains('Erkek'), isFalse);
      expect(ins400, contains('Sporcunun ana branşı olan 400m Serbest'));
      expect(ins400, contains('Orta mesafede hız–dayanıklılık dengesi'));
      expect(ins400, contains('en iyi derecesinin 16.37 sn altına (4:40.19)'));

      final c50 = AthleteProfileCard.fromJson(
        makeJson(branch: 'free_50', curBest: 28.79, p50: 28.70, slope: -0.25, daysPb: 310),
      );
      final ins50 = c50.buildBranchInsightTr();
      expect(ins50, contains('destekleyici bir branş niteliğinde'));
      expect(ins50, contains('Sürat branşlarında çıkış, dönüş'));

      final c800 = AthleteProfileCard.fromJson(
        makeJson(branch: 'free_800', curBest: 603.10, p50: 607.34, slope: 0.0, daysPb: 100, wide: true),
      );
      final ins800 = c800.buildBranchInsightTr();
      expect(ins800, contains('Uzun mesafede aerobik kapasite'));
      expect(ins800, contains('tahmin aralığı geniş tutuluyor'));

      // ignore: avoid_print
      print('GEN_1169: $gen');
      // ignore: avoid_print
      print('INS_400: $ins400');
      // ignore: avoid_print
      print('INS_50: $ins50');
    });

    test('parses development_signals and branch_analysis', () {
      final json = <String, dynamic>{
        'profile': {
          'sporcu_id': 1169,
          'selected_branch': 'free_50',
          'age_exact': 14.92,
          'cinsiyet': 'M',
          'athlete_tier': 'tier_2_gelisen_rekabetci',
          'dominant_branch': 'free_400',
          'is_history_left_censored': true,
          'sprinter_endurance_score': 0.073,
          'days_since_pb': 28,
          'slope_z_12m': -2.634,
          'total_races_count': 97,
          'development_signals': {
            'growth_phase_window': true,
            'growth_phase_note_tr': 'Hızlı fiziksel değişim penceresindedir.',
            'endurance_ratio_100_50': 1.05,
            'endurance_ratio_200_100': 1.151,
            'club_environment_z': -0.204,
            'total_50m_races_all_branches': 97,
          },
        },
        'current_best_seconds': 28.79,
        'branch_analysis': {
          'days_since_pb': 28,
          'slope_z_12m': -2.634,
          'trend_r2': 1.0,
          'last_3_median_seconds': 29.27,
          'branch_races_count': 13,
          'consistency': {
            'spread_sec_last5': 1.45,
            'level': 'high',
            'label_tr': 'Yüksek Tutarlılık',
            'note_tr': 'Son yarışlarında kendi performans bandına çok yakın.',
          },
          'big_meet_response': {
            'delta_vs_normal_z': 0.292,
            'label_tr': 'Kritik Yarışlarda Yükselen',
          },
          'dq_rate_pct': 0.0,
          'field_strength_z': null,
        },
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 0.3732,
          'z_p50': 0.3195,
          'z_cqr_low': -0.002,
          'z_cqr_high': 0.6445,
          'expected_seconds_p50': 28.58,
          'cqr_low_seconds_p10': 27.74,
          'cqr_high_seconds_p90': 29.44,
          'band_width_seconds': 1.7,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [],
        },
      };

      final card = AthleteProfileCard.fromJson(json);
      expect(card.profile.developmentSignals, isNotNull);
      expect(card.profile.developmentSignals!.growthPhaseWindow, isTrue);
      expect(card.profile.developmentSignals!.enduranceRatio10050, 1.05);
      expect(card.profile.developmentSignals!.clubEnvironmentZ, -0.204);
      expect(card.branchAnalysis, isNotNull);
      expect(card.branchAnalysis!.trendR2, 1.0);
      expect(card.branchAnalysis!.last3MedianSeconds, 29.27);
      expect(card.branchAnalysis!.consistency?.labelTr, 'Yüksek Tutarlılık');
      expect(card.branchAnalysis!.bigMeetResponse?.deltaVsNormalZ, 0.292);
      expect(card.branchAnalysis!.dqRatePct, 0.0);
      expect(card.branchAnalysis!.fieldStrengthZ, isNull);
    });

    test('parses base_reference_seconds and factor_breakdown_seconds', () {
      final json = <String, dynamic>{
        'profile': {
          'sporcu_id': 1169,
          'selected_branch': 'free_50',
          'age_exact': 14.92,
          'cinsiyet': 'M',
          'athlete_tier': 'tier_2_gelisen_rekabetci',
          'dominant_branch': 'free_400',
          'is_history_left_censored': true,
        },
        'current_best_seconds': 28.79,
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 0.3732,
          'z_p50': 0.3195,
          'z_cqr_low': -0.002,
          'z_cqr_high': 0.6445,
          'base_reference_seconds': 29.43,
          'expected_seconds_p50': 28.58,
          'cqr_low_seconds_p10': 27.74,
          'cqr_high_seconds_p90': 29.44,
          'band_width_seconds': 1.7,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [],
          'factor_breakdown_seconds': [
            {
              'label': 'Kişisel En İyi Derece (PB)',
              'delta_seconds': -0.95,
              'direction': 'faster',
              'detail_tr': 'Tarihsel en iyi derecesi (PB)',
            },
            {
              'label': 'Yaş Gelişimi',
              'delta_seconds': 0.16,
              'direction': 'slower',
              'detail_tr': 'Yaş ve biyolojik gelişim eğrisi',
            },
          ],
        },
      };

      final card = AthleteProfileCard.fromJson(json);
      expect(card.nextRacePrediction.baseReferenceSeconds, 29.43);
      expect(card.nextRacePrediction.factorBreakdownSeconds, hasLength(2));
      expect(card.nextRacePrediction.factorBreakdownSeconds.first.direction, 'faster');
      expect(card.nextRacePrediction.factorBreakdownSeconds.first.deltaSeconds, -0.95);
      expect(card.nextRacePrediction.factorBreakdownSeconds.last.direction, 'slower');
      expect(card.nextRacePrediction.factorBreakdownSeconds.last.deltaSeconds, 0.16);
    });

    test('enduranceProfileLabel and buildGeneralProfileSummaryTr follow positive=Sprinter, negative=Endurance', () {
      AthleteProfileCard makeCard(int sid, double score) {
        return AthleteProfileCard.fromJson({
          'profile': {
            'sporcu_id': sid,
            'selected_branch': 'free_100',
            'age_exact': 14.92,
            'cinsiyet': 'M',
            'athlete_tier': 'tier_2_gelisen_rekabetci',
            'dominant_branch': 'free_100',
            'is_history_left_censored': true,
            'sprinter_endurance_score': score,
          },
          'current_best_seconds': 59.56,
          'goal_ladder': [],
          'next_race_prediction': {
            'z_huber': 0.0,
            'z_p50': 0.0,
            'z_cqr_low': -0.3,
            'z_cqr_high': 0.3,
            'confidence_label': 'yuksek_tutarlilik',
            'show_wide_uncertainty_badge': false,
            'ui_explanations_tr': [],
          },
        });
      }

      final mustafa = makeCard(1197, 0.745);
      expect(mustafa.profile.enduranceProfileLabel, 'Sprinter Eğilimli');
      expect(
        mustafa.buildGeneralProfileSummaryTr(),
        contains('sprinter eğilimli bir mesafe profiline sahip'),
      );

      final endurance = makeCard(9999, -0.42);
      expect(endurance.profile.enduranceProfileLabel, 'Dayanıklılık Eğilimli');
      expect(
        endurance.buildGeneralProfileSummaryTr(),
        contains('dayanıklılık eğilimli bir mesafe profiline sahip'),
      );

      final balanced = makeCard(8888, 0.0);
      expect(balanced.profile.enduranceProfileLabel, 'Dengeli Profil');
      expect(
        balanced.buildGeneralProfileSummaryTr(),
        contains('dengeli bir mesafe profiline sahip'),
      );
    });

    test('parses recent vs career dominant branch, endurance windows, and null fallback', () {
      final jsonShift = <String, dynamic>{
        'profile': {
          'sporcu_id': 1152,
          'selected_branch': 'free_400',
          'age_exact': 14.92,
          'cinsiyet': 'M',
          'athlete_tier': 'tier_1_elit',
          'dominant_branch': 'free_50',
          'dominant_branch_tr': '50m Serbest',
          'dominant_branch_recent_tr': '50m Serbest',
          'dominant_branch_career_tr': '400m Serbest',
          'branch_shift_note_tr':
              'Tarihsel olarak 400m Serbest öne çıkarken, son 12 ayda 50m Serbest daha güçlü.',
          'is_history_left_censored': true,
          'sprinter_endurance_score': 0.271,
          'endurance_profile_recent': {
            'score': 0.271,
            'label_tr': 'Sprinter Eğilimli',
            'sprint_n': 18,
            'endurance_n': 16,
            'sprint_median_z': 0.603,
            'endurance_median_z': 0.332,
            'window_days': 365,
          },
          'endurance_profile_career': {
            'score': 0.05,
            'label_tr': 'Dengeli Profil',
            'sprint_n': 54,
            'endurance_n': 49,
            'sprint_median_z': 0.84,
            'endurance_median_z': 0.79,
          },
          'endurance_shift_note_tr':
              'Tarihsel profil dengeli profil görünürken, son 12 ayda sprinter eğilimli öne çıkıyor.',
        },
        'current_best_seconds': 268.89,
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 0.5,
          'z_p50': 0.5,
          'z_cqr_low': 0.1,
          'z_cqr_high': 0.9,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [],
        },
      };

      final cShift = AthleteProfileCard.fromJson(jsonShift);
      expect(cShift.profile.dominantBranchRecentTr, '50m Serbest');
      expect(cShift.profile.dominantBranchCareerTr, '400m Serbest');
      expect(cShift.profile.branchShiftNoteTr, contains('son 12 ayda 50m Serbest'));
      expect(cShift.profile.enduranceProfileRecent?.labelTr, 'Sprinter Eğilimli');
      expect(cShift.profile.enduranceProfileRecent?.windowDays, 365);
      expect(cShift.profile.enduranceProfileCareer?.labelTr, 'Dengeli Profil');
      expect(cShift.profile.enduranceShiftNoteTr, contains('sprinter eğilimli öne çıkıyor'));
      expect(cShift.buildGeneralProfileSummaryTr(), contains('sprinter eğilimli'));

      // enduranceProfileRecent == null -> career fallback (-0.35 -> Dayanıklılık Eğilimli)
      final jsonFallback = <String, dynamic>{
        'profile': {
          'sporcu_id': 7777,
          'selected_branch': 'free_400',
          'age_exact': 14.0,
          'cinsiyet': 'F',
          'athlete_tier': 'tier_2_gelisen_rekabetci',
          'dominant_branch': 'free_400',
          'is_history_left_censored': false,
          'endurance_profile_recent': null,
          'endurance_profile_career': {
            'score': -0.35,
            'label_tr': 'Dayanıklılık Eğilimli',
            'sprint_n': 4,
            'endurance_n': 6,
            'sprint_median_z': 0.1,
            'endurance_median_z': 0.45,
          },
        },
        'current_best_seconds': 280.0,
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 0.0,
          'z_p50': 0.0,
          'z_cqr_low': -0.3,
          'z_cqr_high': 0.3,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [],
        },
      };

      final cFb = AthleteProfileCard.fromJson(jsonFallback);
      expect(cFb.profile.enduranceProfileRecent, isNull);
      expect(cFb.profile.enduranceProfileLabel, 'Dayanıklılık Eğilimli');
      expect(cFb.buildGeneralProfileSummaryTr(), contains('dayanıklılık eğilimli'));
    });

    testWidgets('renders im_400 hybrid note when applied and hides when false; handles legacy null payload', (tester) async {
      final hybridCard = AthleteProfileCard.fromJson({
        'profile': {
          'sporcu_id': 431,
          'selected_branch': 'medley_400',
          'age_exact': 15.2,
          'cinsiyet': 'M',
          'athlete_tier': 'tier_1_elit',
          'dominant_branch': 'free_50',
          'dominant_branch_recent_tr': '50m Serbest',
          'dominant_branch_career_tr': '400m Serbest',
          'is_history_left_censored': false,
          'endurance_profile_recent': {
            'score': 0.38,
            'label_tr': 'Sprinter Eğilimli',
            'sprint_n': 10,
            'endurance_n': 5,
            'sprint_median_z': 0.0,
            'endurance_median_z': -0.38,
            'window_days': 365,
          },
          'endurance_profile_career': {
            'score': 0.07,
            'label_tr': 'Dengeli Profil',
            'sprint_n': 51,
            'endurance_n': 46,
            'sprint_median_z': -0.21,
            'endurance_median_z': -0.28,
          },
        },
        'current_best_seconds': 305.0,
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 2.7,
          'z_p50': 2.75,
          'z_cqr_low': 1.9,
          'z_cqr_high': 3.07,
          'expected_seconds_p50': 303.58,
          'cqr_low_seconds_p10': 297.73,
          'cqr_high_seconds_p90': 319.85,
          'band_width_seconds': 22.12,
          'confidence_label': 'yuksek_tutarlilik',
          'show_wide_uncertainty_badge': false,
          'ui_explanations_tr': [],
          'prediction_method': 'hybrid_50_50_im400',
          'v3_p50_seconds': 282.11,
          'composite_im_seconds': 325.04,
        },
      });

      expect(hybridCard.nextRacePrediction.imHybridApplied, isTrue);
      expect(hybridCard.nextRacePrediction.imV3RawP50, 282.11);
      expect(hybridCard.nextRacePrediction.imCompositeRefSeconds, 325.04);

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: AthletePerfCard(
                card: hybridCard,
                availableBranches: const ['medley_400'],
                selectedBranch: 'medley_400',
              ),
            ),
          ),
        ),
      );

      expect(find.textContaining('50/50 hibrit birleştirildi'), findsOneWidget);
      expect(find.textContaining('4×100m Ref:'), findsOneWidget);

      // Legacy null payload (no new fields at all)
      final legacyCard = AthleteProfileCard.fromJson({
        'profile': {
          'sporcu_id': 100,
          'selected_branch': 'free_50',
          'age_exact': 13.0,
          'cinsiyet': 'F',
          'athlete_tier': 'tier_3_taban',
          'dominant_branch': 'free_50',
          'is_history_left_censored': false,
        },
        'current_best_seconds': 31.0,
        'goal_ladder': [],
        'next_race_prediction': {
          'z_huber': 0.0,
          'z_p50': 0.0,
          'z_cqr_low': -0.5,
          'z_cqr_high': 0.5,
          'expected_seconds_p50': 31.0,
          'cqr_low_seconds_p10': 29.5,
          'cqr_high_seconds_p90': 32.5,
          'band_width_seconds': 3.0,
          'confidence_label': 'genis_belirsizlik',
          'show_wide_uncertainty_badge': true,
          'ui_explanations_tr': [],
        },
      });
      expect(legacyCard.nextRacePrediction.imHybridApplied, isFalse);
      expect(legacyCard.profile.dominantBranchRecentTr, isNull);
    });
  });
}
