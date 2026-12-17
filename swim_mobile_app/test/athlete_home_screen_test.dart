import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:swim_mobile_app/core/services/selected_athlete_service.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/data/models/athlete.dart';
import 'package:swim_mobile_app/data/models/baraj_rule.dart';
import 'package:swim_mobile_app/data/models/race_result.dart';
import 'package:swim_mobile_app/data/repositories/swim_repository.dart';
import 'package:swim_mobile_app/features/home/athlete_home_screen.dart';

class _FakeAthleteHomeRepository implements SwimRepository {
  @override
  Future<AthleteDetail> getAthleteDetail(int athleteId) async {
    return AthleteDetail(
      id: athleteId,
      name: 'Ada Yılmaz',
      birthYear: 2012,
      age: 14,
      gender: 'Kadın',
      clubName: 'Fenerbahçe SK',
      clubId: 10,
      stats: AthleteStats(
        totalRaces: 12,
        podiumCount: 4,
        podiumRate: 33.3,
        standardsPassed: 2,
      ),
      scoutNote: '',
      pbs50m: const [],
      pbs25m: const [],
    );
  }

  @override
  Future<List<AthleteRaceHistoryItem>> getAthleteRaces(
    int athleteId, {
    String? stroke,
    int? distance,
    String? year,
    int page = 1,
    int pageSize = 100,
    bool fetchAll = false,
  }) async {
    return [
      AthleteRaceHistoryItem(
        id: 101,
        meetId: 55,
        meetName: 'Türkiye Yaz Şampiyonası',
        date: '2026-07-10',
        course: 'LC',
        eventNo: '3',
        day: 1,
        distance: 100,
        stroke: 'Free',
        strokeLabel: 'Serbest',
        heat: 'Seri 2/6',
        lane: 4,
        rank: '1.',
        time: '01:01.20',
        timeCs: 6120,
        seedTime: '01:02.50',
        seedTimeCs: 6250,
        pbTime: '01:00.40',
        pbTimeCs: 6040,
        resultStatus: 'OK',
        points: 580,
        qualifyingStandard: QualifyingStandard(
          passed: true,
          badge: 'Türkiye Yaz Barajı',
        ),
        splitTimes: const {'50m': '29.40', '100m': '1:01.20'},
        clubName: 'Fenerbahçe SK',
      ),
    ];
  }

  @override
  Future<BarajFeedResponse> getBarajlar({
    String? barajAdi,
    int? eventId,
    String? city,
    String? month,
    String? barajTuru,
    String? havuz,
    String? cinsiyet,
    String? yas,
    String? stil,
    bool eventsOnly = false,
  }) async {
    const event = BarajEventOption(
      eventId: 500,
      barajAdi: '13-14 Yaş Türkiye Barajı',
      title: '13-14 Yaş Türkiye Barajı',
      city: 'İstanbul',
      dateText: '2026-07-10',
      startDate: '2026-07-10',
    );
    final rules = (eventId == 500 || barajAdi != null)
        ? [
            const BarajRule(
              id: 1,
              barajAdi: '13-14 Yaş Türkiye Barajı',
              barajTuru: 'Katılım Barajı',
              havuz: '50m',
              cinsiyet: 'Kadın',
              yasEtiketi: '14 Yaş',
              mesafe: 100,
              stil: 'Serbest',
              sure: '01:03.00',
              sureCs: 6300,
              dogumYillari: [2012],
            ),
          ]
        : <BarajRule>[];
    return BarajFeedResponse(
      rules: rules,
      barajNames: const ['13-14 Yaş Türkiye Barajı'],
      ageLabels: const ['14 Yaş'],
      events: const [event],
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  testWidgets(
    'AthleteHomeScreen shows seed time, progress arrow, and baraj badge when baraj selected',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await SelectedAthleteService.instance.setAthlete(
        id: 1,
        name: 'Ada Yılmaz',
        clubName: 'Fenerbahçe SK',
        birthYear: 2012,
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: Scaffold(
            body: AthleteHomeScreen(
              repository: _FakeAthleteHomeRepository(),
            ),
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(find.text('01:02.50'), findsOneWidget);
      expect(find.text('PB 01:00.40'), findsOneWidget);
      expect(find.byIcon(Icons.arrow_drop_up_outlined), findsOneWidget);
      expect(find.text('1. Gün'), findsOneWidget);
      expect(find.text('Y-3/6 S2/4'), findsOneWidget);
      expect(find.textContaining('FINA'), findsNothing);
      expect(find.text('Türkiye Yaz Barajı'), findsOneWidget);

      // Ara dereceler butonuna basıp split değerini doğrula
      await tester.tap(find.byTooltip('Ara dereceler'));
      await tester.pumpAndSettle();
      expect(find.text('Ara Dereceler'), findsOneWidget);
      expect(find.textContaining('29.40'), findsOneWidget);

      await tester.tap(
        find.byKey(const ValueKey('athlete_home_select_baraj_button')),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.text('13-14 Yaş Türkiye Barajı').last);
      await tester.pumpAndSettle();

      expect(find.text('✓ Baraj 1:03.00'), findsOneWidget);

      expect(find.byKey(const ValueKey('athlete_home_link_pb')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('athlete_home_link_calendar')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('athlete_home_link_baraj')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('athlete_home_link_top25')),
        findsOneWidget,
      );

      await tester.tap(find.byKey(const ValueKey('athlete_home_link_pb')));
      await tester.pumpAndSettle();
      expect(find.text('Best Time (PB)'), findsOneWidget);
      await tester.tap(find.byTooltip('Kapat'));
      await tester.pumpAndSettle();
    },
  );
}
