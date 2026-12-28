import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:swim_mobile_app/core/services/favorite_athletes_service.dart';
import 'package:swim_mobile_app/core/services/selected_club_service.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/data/models/athlete.dart';
import 'package:swim_mobile_app/data/models/meet.dart';
import 'package:swim_mobile_app/data/models/race_result.dart';
import 'package:swim_mobile_app/data/repositories/swim_repository.dart';
import 'package:swim_mobile_app/features/favorites/favorites_screen.dart';

class _FakeFavoritesRepository implements SwimRepository {
  final List<AthleteSummaryItem> items;
  final List<MeetSummary> meets;
  final Map<int, List<RaceResult>> meetResults;
  final Map<int, String> updatedNames = {};

  _FakeFavoritesRepository(
    this.items, {
    this.meets = const [],
    this.meetResults = const {},
  });

  @override
  Future<String> updateAthleteName(int athleteId, String name) async {
    updatedNames[athleteId] = name;
    return name;
  }

  @override
  Future<List<AthleteSummaryItem>> getAthletesSummary(List<int> ids) async {
    return items.where((item) => ids.contains(item.id)).toList();
  }

  @override
  Future<List<MeetSummary>> searchMeets({
    int page = 1,
    String? year,
    String? city,
    String? q,
    int? clubId,
    String? club,
    String? athlete,
    String? gender,
  }) async {
    return page == 1 ? meets : const [];
  }

  @override
  Future<List<RaceResult>> getMeetResults(
    int meetId, {
    String? eventNo,
    int? clubId,
    int? athleteId,
    String? status,
    int page = 1,
    bool summary = false,
  }) async {
    return page == 1 ? (meetResults[meetId] ?? const []) : const [];
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  testWidgets(
    'FavoritesScreen empty state renders without overflow at 360x780 and textScale 1.3',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      for (final id in List<int>.from(FavoriteAthletesService.instance.favoriteIds)) {
        await FavoriteAthletesService.instance.removeFavorite(id);
      }

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(const CoolSophisticatedLightPalette()),
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(360, 780),
              textScaler: TextScaler.linear(1.3),
            ),
            child: FavoritesScreen(
              repository: _FakeFavoritesRepository(const []),
              onGoToDiscover: () {},
            ),
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('Henüz favori sporcu eklemediniz'), findsOneWidget);
      expect(find.text("Keşfet'e Git"), findsOneWidget);
    },
  );

  testWidgets(
    'FavoritesScreen populated list with long athlete and club names does not overflow at 360x780 and textScale 1.3 (dark & light)',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await FavoriteAthletesService.instance.toggleFavorite(101);
      await FavoriteAthletesService.instance.toggleFavorite(102);

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final repo = _FakeFavoritesRepository([
        AthleteSummaryItem(
          id: 101,
          name: 'ABDURRAHMAN ŞAHİN İBRAHİMOĞLU',
          birthYear: 2006,
          clubName:
              'İSTANBUL BÜYÜKŞEHİR BELEDİYESİ SPOR KULÜBÜ YÜZME ŞUBESİ',
          latestRace: AthleteRaceBrief(
            distance: 200,
            stroke: 'KARIŞIK',
            time: '02:04.88',
            points: 812,
          ),
          topPerformance: AthleteRaceBrief(
            distance: 100,
            stroke: 'SERBEST',
            time: '49.12',
            points: 865,
          ),
        ),
        AthleteSummaryItem(
          id: 102,
          name: 'ZEYNEP GÜLŞAH ÇETİNKAYA',
          birthYear: 2008,
          clubName: 'FENERBAHÇE SPOR KULÜBÜ YÜZME TAKIMI',
          latestRace: AthleteRaceBrief(
            distance: 50,
            stroke: 'KELEBEK',
            time: 'DNS',
            points: null,
          ),
          topPerformance: AthleteRaceBrief(
            distance: 100,
            stroke: 'KELEBEK',
            time: '1:08.50',
            points: 408,
          ),
        ),
      ]);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.dark(const CoolSophisticatedDarkPalette()),
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(360, 780),
              textScaler: TextScaler.linear(1.3),
            ),
            child: FavoritesScreen(repository: repo),
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('TAKİP ÖZETİ'), findsOneWidget);
      expect(find.text('Abdurrahman Şahin İbrahimoğlu'), findsOneWidget);
      expect(find.text('Zeynep Gülşah Çetinkaya'), findsOneWidget);
      expect(find.text('SON YARIŞ'), findsNothing);
      expect(find.text('EN İYİ FINA'), findsNothing);
      expect(find.text('Doğru ismi yaz'), findsNothing);
    },
  );

  testWidgets(
    'FavoritesScreen allows user to enter and save custom name for masked athlete',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await FavoriteAthletesService.instance.clearAll();
      await FavoriteAthletesService.instance.init();
      await FavoriteAthletesService.instance.toggleFavorite(205);

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final repo = _FakeFavoritesRepository([
        AthleteSummaryItem(
          id: 205,
          name: 'Maskeli sporcu (E*** Y***)',
          birthYear: 2012,
          clubName: 'ANKARA YÜZME KULÜBÜ',
          latestRace: AthleteRaceBrief(
            distance: 50,
            stroke: 'SERBEST',
            time: '31.42',
            points: 420,
          ),
        ),
      ]);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(const CoolSophisticatedLightPalette()),
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(360, 780),
              textScaler: TextScaler.linear(1.3),
            ),
            child: FavoritesScreen(repository: repo),
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('E*** Y***'), findsOneWidget);
      expect(find.text('Doğru ismi yaz'), findsOneWidget);

      await tester.tap(find.text('Doğru ismi yaz'));
      await tester.pumpAndSettle();

      expect(find.text('Sporcu İsmini Düzenle'), findsOneWidget);

      // Mismatched name should show warning and not save
      await tester.enterText(find.byType(TextField).last, 'Ahmet Demir');
      await tester.tap(find.text('Kaydet'));
      await tester.pumpAndSettle();

      expect(
        find.text('Girilen ad maskeli kalıp (E*** Y***) ile uyuşmuyor.'),
        findsOneWidget,
      );
      expect(repo.updatedNames[205], isNull);

      // Matching name should save and close sheet
      await tester.enterText(find.byType(TextField).last, 'Elif Yılmaz');
      await tester.tap(find.text('Kaydet'));
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('Elif Yılmaz'), findsOneWidget);
      expect(find.text('Maskeli kayıt: E*** Y***'), findsNothing);
      expect(find.text('E*** Y***'), findsNothing);
      expect(find.byIcon(Icons.edit_outlined), findsNothing);
      expect(FavoriteAthletesService.instance.getCustomName(205), 'Elif Yılmaz');
      expect(repo.updatedNames[205], 'Elif Yılmaz');
    },
  );

  testWidgets(
    'FavoritesScreen groups athletes by age group with counts',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await FavoriteAthletesService.instance.clearAll();
      await FavoriteAthletesService.instance.init();
      await FavoriteAthletesService.instance.toggleFavorite(301);
      await FavoriteAthletesService.instance.toggleFavorite(302);
      await FavoriteAthletesService.instance.toggleFavorite(303);
      await FavoriteAthletesService.instance.toggleFavorite(304);

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final nowYear = DateTime.now().year;
      final repo = _FakeFavoritesRepository([
        AthleteSummaryItem(
          id: 301,
          name: 'ALİ VELİ',
          birthYear: 2012,
          clubName: 'TEST SK',
        ),
        AthleteSummaryItem(
          id: 302,
          name: 'AYŞE YILMAZ',
          birthYear: 2014,
          clubName: 'TEST SK',
        ),
        AthleteSummaryItem(
          id: 303,
          name: 'MEHMET KAYA',
          birthYear: 2014,
          clubName: 'TEST SK',
        ),
        AthleteSummaryItem(
          id: 304,
          name: 'CAN DEMİR',
          birthYear: null,
          clubName: 'TEST SK',
        ),
      ]);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(const CoolSophisticatedLightPalette()),
          home: MediaQuery(
            data: const MediaQueryData(
              size: Size(360, 780),
              textScaler: TextScaler.linear(1.3),
            ),
            child: FavoritesScreen(repository: repo),
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('${nowYear - 2014} Yaş (2014)'), findsOneWidget);
      expect(find.text('2 sporcu'), findsOneWidget);
      expect(find.text('${nowYear - 2012} Yaş (2012)'), findsOneWidget);
      expect(find.text('1 sporcu'), findsNWidgets(2));
      expect(find.text('Yaş Grubu Belirtilmemiş'), findsOneWidget);
    },
  );

  testWidgets(
    'FavoritesScreen in club mode filters athletes by primary/active club',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await FavoriteAthletesService.instance.clearAll();
      await SelectedClubService.instance.setClub(id: 10, name: 'Fenerbahçe SK');
      addTearDown(() async => SelectedClubService.instance.clearClub());

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final repo = _FakeFavoritesRepository(
        [
          AthleteSummaryItem(
            id: 401,
            name: 'AKTİF SPORCU',
            birthYear: 2012,
            clubName: 'FENERBAHÇE SPOR KULÜBÜ',
          ),
          AthleteSummaryItem(
            id: 402,
            name: 'ESKİ SPORCU',
            birthYear: 2012,
            clubName: 'GALATASARAY SPOR KULÜBÜ',
          ),
        ],
        meets: [
          MeetSummary(
            id: 1,
            name: 'Test Müsabakası',
            city: 'İstanbul',
            startDate: '2026-01-10',
            endDate: '2026-01-11',
            course: 'LC',
            totalRaces: 2,
            totalAthletes: 2,
          ),
        ],
        meetResults: {
          1: [
            RaceResult(
              id: 1,
              eventNo: '1',
              stroke: 'Freestyle',
              strokeLabel: 'Serbest',
              heat: '1',
              rank: '1',
              resultStatus: 'OK',
              source: 'db',
              athleteId: 401,
              athleteName: 'AKTİF SPORCU',
              clubId: 10,
              clubName: 'Fenerbahçe SK',
            ),
            RaceResult(
              id: 2,
              eventNo: '1',
              stroke: 'Freestyle',
              strokeLabel: 'Serbest',
              heat: '1',
              rank: '2',
              resultStatus: 'OK',
              source: 'db',
              athleteId: 402,
              athleteName: 'ESKİ SPORCU',
              clubId: 10,
              clubName: 'Fenerbahçe SK',
            ),
          ],
        },
      );

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(const CoolSophisticatedLightPalette()),
          home: FavoritesScreen(repository: repo),
        ),
      );

      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('Aktif Sporcu'), findsOneWidget);
      expect(find.text('Eski Sporcu'), findsNothing);
    },
  );
}
