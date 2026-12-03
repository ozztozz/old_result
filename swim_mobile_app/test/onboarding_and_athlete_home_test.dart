import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:swim_mobile_app/core/services/selected_athlete_service.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/data/models/athlete.dart';
import 'package:swim_mobile_app/data/repositories/swim_repository.dart';
import 'package:swim_mobile_app/features/home/athlete_home_screen.dart';
import 'package:swim_mobile_app/features/onboarding/onboarding_screen.dart';
import 'package:swim_mobile_app/shared/widgets/live_result_row.dart';

class _FakeOnboardingRepository implements SwimRepository {
  @override
  Future<GlobalSearchResult> searchGlobal(
    String q, {
    String type = 'all',
    String? city,
  }) async {
    if (type != 'athlete') {
      return GlobalSearchResult(athletes: const [], clubs: const []);
    }
    return GlobalSearchResult(
      athletes: [
        AthleteSearchItem(
          id: 42,
          name: 'AHMET YILMAZ',
          birthYear: 2010,
          clubName: 'FENERBAHÇE SPOR KULÜBÜ',
        ),
      ],
      clubs: const [],
    );
  }

  @override
  Future<AthleteDetail> getAthleteDetail(int athleteId) async {
    return AthleteDetail(
      id: athleteId,
      name: 'AHMET YILMAZ',
      birthYear: 2010,
      age: 16,
      gender: 'Erkek',
      clubName: 'FENERBAHÇE SPOR KULÜBÜ',
      clubId: 1,
      stats: AthleteStats(
        totalRaces: 24,
        podiumCount: 9,
        podiumRate: 37.5,
        standardsPassed: 4,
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
        id: 1,
        meetId: 100,
        meetName: 'TÜRKİYE ŞAMPİYONASI',
        date: '2026-03-15',
        course: 'LC',
        eventNo: '12',
        distance: 100,
        stroke: 'Freestyle',
        strokeLabel: 'Serbest',
        heat: '4',
        lane: 4,
        rank: '1',
        time: '51.42',
        timeCs: 5142,
        resultStatus: 'OK',
        points: 720,
        clubName: 'FENERBAHÇE SPOR KULÜBÜ',
      ),
      AthleteRaceHistoryItem(
        id: 2,
        meetId: 101,
        meetName: 'KISA KULVAR SEÇME',
        date: '2026-02-10',
        course: 'SC',
        eventNo: '5',
        distance: 50,
        stroke: 'Butterfly',
        strokeLabel: 'Kelebek',
        heat: '2',
        lane: 3,
        rank: '3',
        time: '25.80',
        timeCs: 2580,
        resultStatus: 'OK',
        points: 680,
        clubName: 'FENERBAHÇE SPOR KULÜBÜ',
      ),
      AthleteRaceHistoryItem(
        id: 3,
        meetId: 102,
        meetName: 'BAHAR KUPASI',
        date: '2026-04-01',
        course: 'LC',
        eventNo: '8',
        distance: 200,
        stroke: 'Freestyle',
        strokeLabel: 'Serbest',
        heat: '3',
        lane: 5,
        rank: '2',
        time: '1:54.10',
        timeCs: 11410,
        resultStatus: 'OK',
        points: 710,
        clubName: 'FENERBAHÇE SPOR KULÜBÜ',
      ),
      AthleteRaceHistoryItem(
        id: 4,
        meetId: 102,
        meetName: 'BAHAR KUPASI',
        date: '2026-04-01',
        course: 'LC',
        eventNo: '14',
        distance: 100,
        stroke: 'Backstroke',
        strokeLabel: 'Sırtüstü',
        heat: '2',
        lane: 4,
        rank: '1',
        time: '57.25',
        timeCs: 5725,
        resultStatus: 'OK',
        points: 735,
        clubName: 'FENERBAHÇE SPOR KULÜBÜ',
      ),
    ];
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await SelectedAthleteService.instance.clearAthlete();
  });

  test('SelectedAthleteService persists and clears athlete selection', () async {
    final service = SelectedAthleteService.instance;
    expect(service.hasSelectedAthlete, isFalse);

    await service.setAthlete(
      id: 42,
      name: 'Ahmet Yılmaz',
      clubName: 'Fenerbahçe SK',
      birthYear: 2010,
    );

    expect(service.hasSelectedAthlete, isTrue);
    expect(service.athleteId, 42);
    expect(service.athleteName, 'Ahmet Yılmaz');
    expect(service.clubName, 'Fenerbahçe SK');
    expect(service.birthYear, 2010);

    await service.clearAthlete();
    expect(service.hasSelectedAthlete, isFalse);
  });

  testWidgets(
    'OnboardingScreen allows choosing Sporcu, searching and selecting an athlete',
    (tester) async {
      final repo = _FakeOnboardingRepository();
      var completed = false;

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: OnboardingScreen(
            repository: repo,
            onAthleteSelected: () => completed = true,
          ),
        ),
      );

      expect(find.text('Sporcu Seç'), findsOneWidget);
      expect(find.text('Kulüp Seç'), findsOneWidget);
      expect(find.text('Yakında'), findsOneWidget);

      final clubCard = find.byKey(const Key('onboarding_club_card'));
      await tester.ensureVisible(clubCard);
      await tester.tap(clubCard);
      await tester.pump();
      expect(
        find.text('Kulüp seçimi özelliği yakında eklenecektir.'),
        findsOneWidget,
      );

      final athleteCard = find.byKey(const Key('onboarding_athlete_card'));
      await tester.ensureVisible(athleteCard);
      await tester.tap(athleteCard);
      await tester.pumpAndSettle();

      await tester.enterText(
        find.byKey(const Key('onboarding_athlete_search_field')),
        'Ahmet',
      );
      await tester.pump(const Duration(milliseconds: 350));
      await tester.pumpAndSettle();

      expect(find.text('Ahmet Yilmaz'), findsOneWidget);

      await tester.tap(find.text('Ahmet Yilmaz'));
      await tester.pumpAndSettle();

      expect(completed, isTrue);
      expect(SelectedAthleteService.instance.athleteId, 42);
      expect(SelectedAthleteService.instance.athleteName, 'AHMET YILMAZ');
    },
  );

  testWidgets(
    'AthleteHomeScreen displays athlete card, stats and latest meet results via LiveResultRow',
    (tester) async {
      final repo = _FakeOnboardingRepository();
      await SelectedAthleteService.instance.setAthlete(
        id: 42,
        name: 'AHMET YILMAZ',
        clubName: 'FENERBAHÇE SPOR KULÜBÜ',
        birthYear: 2010,
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(),
          home: AthleteHomeScreen(repository: repo),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('athlete_home_card')), findsOneWidget);
      expect(find.text('Ahmet Yilmaz'), findsOneWidget);
      expect(find.text('24'), findsOneWidget);
      expect(find.text('9'), findsOneWidget);

      expect(find.text('Son Yarış Dereceleri'), findsOneWidget);
      expect(find.text('2 derece'), findsOneWidget);
      expect(find.text('Bahar Kupasi'), findsOneWidget);
      expect(find.byType(LiveResultRow), findsNWidgets(2));
      expect(find.text('200m Serbest'), findsOneWidget);
      expect(find.text('1:54.10'), findsOneWidget);
      expect(find.text('100m Sırtüstü'), findsOneWidget);
      expect(find.text('57.25'), findsOneWidget);

      // Önceki müsabakalardaki yarışlar gösterilmemeli
      expect(find.text('100m Serbest'), findsNothing);
      expect(find.text('50m Kelebek'), findsNothing);
    },
  );
}
