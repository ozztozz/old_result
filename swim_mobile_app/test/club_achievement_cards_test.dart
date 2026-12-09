import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:swim_mobile_app/core/network/api_client.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/data/models/club_achievement_card.dart';
import 'package:swim_mobile_app/data/repositories/swim_repository.dart';
import 'package:swim_mobile_app/shared/widgets/club_achievement_card_widget.dart';

void main() {
  final sampleAchievementJson = <String, dynamic>{
    'card_type': 'achievement',
    'category': 'category_a',
    'category_code': 'A',
    'badge': 'KATEGORİ A · GELİŞİM İVMESİ',
    'title': 'Gelişim İvmesi',
    'subtitle': 'PB Geliştirme Oranı ve Ortalama % Zaman İyileşmesi',
    'club_id': 3400,
    'club_name': 'Istanbul Su Sporları Spor Kulübü',
    'province': 'İstanbul',
    'league': {
      'code': 'yukselen',
      'name': 'Yükselen Kulüpler Ligi',
      'short_name': 'Yükselen Kulüpler',
      'range_label': '26–75 Aktif Sporcu',
    },
    'league_basis':
        'Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan, lisansı o tarihte geçerli sporcu sayısı',
    'meet': {
      'id': 5,
      'name': '15 Temmuz Demokrasi Yüzme Müsabakası',
      'city': 'İstanbul',
      'start_date': '2026-07-16',
      'course': 'LC',
      'course_label': '50m Uzun Kulvar',
    },
    'hero_metric': {
      'label': 'PB Geliştirme Oranı',
      'value': '%87.0',
      'ci_display': 'Wilson Alt Sınır: %79.6',
      'subtitle': '100 / 115 Karşılaştırılabilir Startta PB (Debutant: 13)',
    },
    'transparency': {
      'percentile': 96.4,
      'n': 115,
      'n_label': 'PB karşılaştırılabilir start',
      'valid_starts': 128,
      'scope': 'lig_bazli',
      'scope_label': 'Yükselen Kulüpler Ligi',
      'raw_value': 0.869565,
      'ci_lower_bound': 0.796,
      'adjustment_method': 'Wilson alt güven sınırı (z=1.96)',
      'league_basis':
          'Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan, lisansı o tarihte geçerli sporcu sayısı',
      'computed_at': '2026-12-08',
    },
    'highlight_rank': {
      'scope': 'lig_bazli',
      'scope_label': 'Yükselen Kulüpler Ligi',
      'rank_available': true,
      'reason': null,
      'rank': 1,
      'total_clubs': 14,
      'percentile': 96.4,
    },
    'rankings': {
      'turkiye_genel': {
        'rank_available': true,
        'rank': 1,
        'total_clubs': 23,
        'percentile': 97.8,
      },
      'lig_bazli': {
        'rank_available': true,
        'rank': 1,
        'total_clubs': 14,
        'percentile': 96.4,
      },
      'il_bazli': {
        'rank_available': false,
        'reason': "Kırılımda eşiği geçen kulüp sayısı 5'in altında (n_kulup=3).",
        'rank': null,
        'total_clubs': 3,
        'percentile': null,
      },
    },
    'secondary_stats': [
      {'label': 'Wilson Alt Sınır', 'value': '%79.6'},
      {'label': 'Ort. % İyileşme', 'value': '-%7.47'},
      {'label': 'Örneklem (n)', 'value': '115'},
    ],
    'methodology_footnote':
        'TYF resmi sonuçları üzerinden Yükselen Kulüpler Ligi kategorisinde, yaş/branş normalize TR-Rudolph ve min. 8 start filtresiyle hesaplanmıştır.',
    'methodology_footnote_lines': {
      'line1':
          'TYF resmi sonuçları üzerinden Yükselen Kulüpler Ligi kategorisinde, yaş/branş normalize TR-Rudolph ve min. 8 start filtresiyle hesaplanmıştır.',
      'line2': 'n=128, yüzdelik=%96.4, hesap tarihi=2026-12-08.',
    },
  };

  final sampleSummaryJson = <String, dynamic>{
    'card_type': 'club_summary',
    'category': 'club_summary',
    'category_code': 'S',
    'badge': 'KULÜP İÇİ TAKIM ÖZETİ',
    'title': 'Kulüp İçi Takım Özeti',
    'subtitle': 'Min. 8 Start Eşiği Altı — Sıralamasız Kulüp Özeti',
    'club_id': 99,
    'club_name': 'Küçük Ada Spor Kulübü',
    'province': 'İstanbul',
    'league': {
      'code': 'gelisim',
      'name': 'Gelişim Ligi',
      'short_name': 'Gelişim',
      'range_label': '1–25 Aktif Sporcu',
    },
    'league_basis':
        'Müsabaka tarihinden geriye 180 gün içinde en az 1 resmi startı olan, lisansı o tarihte geçerli sporcu sayısı',
    'meet': {
      'id': 5,
      'name': '15 Temmuz Demokrasi Yüzme Müsabakası',
      'city': 'İstanbul',
      'start_date': '2026-07-16',
      'course': 'LC',
      'course_label': '50m Uzun Kulvar',
    },
    'hero_metric': {
      'label': 'Geçerli Resmi Start',
      'value': '7',
      'ci_display': '2 Sporcu · 5 Branş',
      'subtitle': '3 PB · 2 Debutant Start · 0 DSQ',
    },
    'transparency': null,
    'highlight_rank': null,
    'rankings': null,
    'secondary_stats': [
      {'label': 'Müsabaka Sporcusu', 'value': '2'},
      {'label': 'Temiz Yarış', 'value': '%100.0'},
    ],
    'methodology_footnote':
        'TYF resmi sonuçları üzerinden Gelişim Ligi kategorisinde derlenmiştir; min. 8 geçerli start eşiği sağlanmadığından sıralama üretilmemiştir.',
  };

  testWidgets('renders achievement card with Wilson CI, rank_available=false and footnote', (
    tester,
  ) async {
    final repo = SwimRepository(apiClient: ApiClient());
    final card = ClubAchievementCardModel.fromJson(sampleAchievementJson);

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.fromPalette(const CoolSophisticatedLightPalette()),
        home: Scaffold(
          body: SingleChildScrollView(
            child: ClubAchievementCardWidget(
              card: card,
              repository: repo,
            ),
          ),
        ),
      ),
    );

    expect(find.text('%87.0'), findsOneWidget);
    expect(find.text('Wilson Alt Sınır: %79.6'), findsOneWidget);
    expect(find.text('Sıralama Yok'), findsOneWidget);
    expect(find.text('Post / Story'), findsOneWidget);
    expect(find.textContaining('best time yaptı'), findsOneWidget);

    await tester.tap(find.text('Bu metrik nasıl hesaplanır?'));
    await tester.pumpAndSettle();
    expect(find.textContaining('n=128, yüzdelik=%96.4'), findsOneWidget);
    expect(find.textContaining('Adil Sıra Puanı'), findsOneWidget);
  });

  testWidgets('renders club_summary card without rankings in Crisp theme', (
    tester,
  ) async {
    final repo = SwimRepository(apiClient: ApiClient());
    final card = ClubAchievementCardModel.fromJson(sampleSummaryJson);

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.fromPalette(const ShadcnDarkPalette()),
        home: Scaffold(
          body: SingleChildScrollView(
            child: ClubAchievementCardWidget(
              card: card,
              repository: repo,
            ),
          ),
        ),
      ),
    );

    expect(find.text('KULÜP İÇİ TAKIM ÖZETİ'), findsOneWidget);
    expect(find.text('7'), findsOneWidget);
    expect(find.textContaining('Sıralama ve yüzdelik içermez'), findsOneWidget);
    expect(find.text('YARIŞ'), findsNothing);
  });

  testWidgets('ClubUnifiedCardWidget groups all team metrics in one card and expands rows', (
    tester,
  ) async {
    final repo = SwimRepository(apiClient: ApiClient());
    final entry = ClubCardsEntry.fromJson(<String, dynamic>{
      'club_id': 3400,
      'club_name': 'Istanbul Su Sporları Spor Kulübü',
      'province': 'İstanbul',
      'league': {
        'code': 'yukselen',
        'name': 'Yükselen Kulüpler Ligi',
        'short_name': 'Yükselen Kulüpler',
        'range_label': '26–75 Aktif Sporcu',
      },
      'active_athletes_180d': 44,
      'meet_athletes': 30,
      'valid_starts': 128,
      'dsq_count': 1,
      'debutant_starts': 13,
      'eligible_for_ranking': true,
      'primary_card': sampleAchievementJson,
      'achievement_cards': [sampleAchievementJson],
      'unified_metrics': [
        {
          'category': 'category_a',
          'code': 'A',
          'title': 'Kişisel Rekor Oranı',
          'plain_explanation':
              'Sporcular daha önce yüzdükleri yarışların kaçında kendi rekorunu kırdı?',
          'value_display': '%87.0',
          'detail_display': '100 / 115 yarışta rekor · Ort. -%7.5',
          'adjusted_display': 'Adil Sıra Puanı: %79.6',
          'n': 115,
          'raw_value': 0.87,
          'ci_lower_bound': 0.796,
          'is_primary': true,
          'is_featured': true,
          'active_rank': {
            'scope': 'lig_bazli',
            'scope_label': 'Yükselen Kulüpler Ligi',
            'rank_available': true,
            'rank': 1,
            'total_clubs': 14,
            'percentile': 96.4,
          },
          'rankings': sampleAchievementJson['rankings'],
        },
        {
          'category': 'category_b',
          'code': 'B',
          'title': 'Puan Yükselişi',
          'plain_explanation':
              'Sporcuların puanı son 6 aydaki kendi ortalamasına göre kaç puan arttı?',
          'value_display': '+4.8',
          'detail_display': '22 sporcu kıyaslandı',
          'adjusted_display': 'Dengelenmiş Fark: +3.5',
          'n': 22,
          'is_primary': false,
          'is_featured': false,
          'active_rank': {
            'scope': 'lig_bazli',
            'scope_label': 'Yükselen Kulüpler Ligi',
            'rank_available': true,
            'rank': 2,
            'total_clubs': 14,
            'percentile': 89.3,
          },
          'rankings': sampleAchievementJson['rankings'],
        },
        {
          'category': 'category_d',
          'code': 'D',
          'title': 'Takım Dengesi',
          'plain_explanation':
              'Başarı tek bir sporcuda mı, yoksa tüm takıma dengeli mi dağılmış?',
          'value_display': '86.2 / 100',
          'detail_display': 'Temiz yarış %99.2',
          'adjusted_display': '',
          'n': 129,
          'is_primary': false,
          'is_featured': false,
          'active_rank': {
            'scope': 'lig_bazli',
            'scope_label': 'Yükselen Kulüpler Ligi',
            'rank_available': true,
            'rank': 3,
            'total_clubs': 14,
            'percentile': 82.1,
          },
          'rankings': sampleAchievementJson['rankings'],
        },
        {
          'category': 'category_e',
          'code': 'E',
          'title': 'Baraj ve Final Başarısı',
          'plain_explanation':
              'Yarışların yüzde kaçında baraj geçildi veya finale kalındı?',
          'value_display': '%68.2',
          'detail_display': '30 / 44 baraj/final',
          'adjusted_display': '',
          'n': 44,
          'is_primary': false,
          'is_featured': false,
          'active_rank': {
            'scope': 'lig_bazli',
            'scope_label': 'Yükselen Kulüpler Ligi',
            'rank_available': true,
            'rank': 4,
            'total_clubs': 14,
            'percentile': 75.0,
          },
          'rankings': sampleAchievementJson['rankings'],
        },
        {
          'category': 'category_h',
          'code': 'H',
          'title': 'Genç ve Yeni Sporcu Başarısı',
          'plain_explanation':
              'Küçük yaş grubu ve ilk kez yarışan sporcular takıma ne kadar katkı verdi?',
          'value_display': '84.5',
          'detail_display': 'Pay %45 · Ort. 52.0 puan',
          'adjusted_display': '',
          'n': 12,
          'is_primary': false,
          'is_featured': false,
          'active_rank': {
            'scope': 'lig_bazli',
            'scope_label': 'Yükselen Kulüpler Ligi',
            'rank_available': true,
            'rank': 5,
            'total_clubs': 14,
            'percentile': 67.9,
          },
          'rankings': sampleAchievementJson['rankings'],
        },
      ],
    });

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.fromPalette(const CoolSophisticatedLightPalette()),
        home: Scaffold(
          body: SingleChildScrollView(
            child: ClubUnifiedCardWidget(
              entry: entry,
              repository: repo,
            ),
          ),
        ),
      ),
    );

    expect(find.text('TÜM TAKIM METRİKLERİ (5)'), findsOneWidget);
    expect(find.text('Puan Yükselişi'), findsOneWidget);
    expect(find.text('Diğer 1 metriği göster'), findsOneWidget);
    expect(find.text('Genç ve Yeni Sporcu Başarısı'), findsNothing);

    await tester.ensureVisible(find.text('Diğer 1 metriği göster'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Diğer 1 metriği göster'));
    await tester.pumpAndSettle();
    expect(find.text('Genç ve Yeni Sporcu Başarısı'), findsOneWidget);

    await tester.ensureVisible(find.text('Puan Yükselişi'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Puan Yükselişi'));
    await tester.pumpAndSettle();
    expect(find.text('YARIŞ'), findsOneWidget);
    expect(find.text('Sıralama Yok'), findsOneWidget);
  });

  testWidgets('ClubUnifiedCardWidget renders rank-free summary for <8 valid starts', (
    tester,
  ) async {
    final repo = SwimRepository(apiClient: ApiClient());
    final entry = ClubCardsEntry.fromJson(<String, dynamic>{
      'club_id': 99,
      'club_name': 'Küçük Ada Spor Kulübü',
      'province': 'İstanbul',
      'league': {
        'code': 'gelisim',
        'name': 'Gelişim Ligi',
        'short_name': 'Gelişim',
        'range_label': '1–25 Aktif Sporcu',
      },
      'active_athletes_180d': 8,
      'meet_athletes': 2,
      'valid_starts': 7,
      'dsq_count': 0,
      'debutant_starts': 2,
      'eligible_for_ranking': false,
      'primary_card': sampleSummaryJson,
      'achievement_cards': [sampleSummaryJson],
      'unified_metrics': const [],
    });

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.fromPalette(const ShadcnLightPalette()),
        home: Scaffold(
          body: SingleChildScrollView(
            child: ClubUnifiedCardWidget(
              entry: entry,
              repository: repo,
            ),
          ),
        ),
      ),
    );

    expect(find.text('KULÜP İÇİ TAKIM ÖZETİ'), findsOneWidget);
    expect(find.text('7'), findsOneWidget);
    expect(find.textContaining('Sıralama ve yüzdelik içermez'), findsOneWidget);
    expect(find.text('TÜM TAKIM METRİKLERİ'), findsNothing);
  });

  testWidgets('MeetMetricSummaryTile renders headline, summary text, leader and triggers tap', (
    tester,
  ) async {
    var tapped = false;
    final summary = MeetMetricSummary.fromJson(<String, dynamic>{
      'category': 'category_a',
      'code': 'A',
      'title': 'Kişisel Rekor Oranı',
      'plain_explanation':
          'Sporcular daha önce yüzdükleri yarışların kaçında kendi rekorunu kırdı?',
      'eligible_clubs': 23,
      'headline_value': '%64.2',
      'summary_text': '1.250 yarışın 802 tanesinde kişisel rekor kırıldı',
      'leader': {
        'club_id': 3400,
        'club_name': 'Istanbul Su Sporları Spor Kulübü',
        'league': 'Yükselen Kulüpler Ligi',
        'value_display': '%87.0',
        'detail_display': '100/115 rekor',
      },
    });

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.fromPalette(const CoolSophisticatedDarkPalette()),
        home: Scaffold(
          body: SizedBox(
            height: 186,
            child: MeetMetricSummaryTile(
              summary: summary,
              isSelected: false,
              onTap: () => tapped = true,
            ),
          ),
        ),
      ),
    );

    expect(find.text('%64.2'), findsOneWidget);
    expect(find.text('23 kulüp'), findsOneWidget);
    expect(find.text('%87.0'), findsOneWidget);
    expect(find.textContaining('802 tanesinde'), findsOneWidget);

    await tester.tap(find.byType(MeetMetricSummaryTile));
    expect(tapped, isTrue);
  });
}
