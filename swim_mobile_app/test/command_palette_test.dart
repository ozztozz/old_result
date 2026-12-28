import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:swim_mobile_app/core/services/favorite_athletes_service.dart';
import 'package:swim_mobile_app/core/services/selected_club_service.dart';
import 'package:swim_mobile_app/core/theme/app_theme.dart';
import 'package:swim_mobile_app/core/utils/string_utils.dart';
import 'package:swim_mobile_app/data/models/athlete.dart';
import 'package:swim_mobile_app/data/models/baraj_rule.dart';
import 'package:swim_mobile_app/data/repositories/swim_repository.dart';
import 'package:swim_mobile_app/shared/widgets/brand_header_bar.dart';
import 'package:swim_mobile_app/shared/widgets/command_palette_sheet.dart';

class _FakeCommandSearchRepository implements SwimRepository {
  @override
  Future<GlobalSearchResult> searchGlobal(
    String q, {
    String type = 'all',
    String? city,
    int? clubId,
    List<int>? athleteIds,
  }) async {
    if (q.toLowerCase().contains('emre')) {
      return GlobalSearchResult(
        athletes: [
          AthleteSearchItem(
            id: 15595,
            name: 'Emre GÜRDENLİ',
            birthYear: 2000,
            clubName: 'GALATASARAY SPOR KULÜBÜ',
          ),
          AthleteSearchItem(
            id: 99999,
            name: 'Emre RAKİP',
            birthYear: 2001,
            clubName: 'BAŞKA KULÜP',
          ),
        ],
        clubs: const [],
      );
    }
    return GlobalSearchResult(athletes: const [], clubs: const []);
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
    return const BarajFeedResponse(
      rules: [],
      barajNames: ['Milli Takım Seçme Barajı'],
      events: [
        BarajEventOption(
          eventId: 700,
          barajAdi: 'Milli Takım Seçme Barajı',
          title: '2027 Milli Takım Seçme Barajı',
          city: 'İstanbul',
          dateText: '14–17 Nisan 2027',
        ),
      ],
      ageLabels: [],
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test('StringUtils.normalizeForSearch normalizes Turkish characters', () {
    expect(StringUtils.normalizeForSearch('Şampiyona Iğdır'), 'sampiyona igdir');
    expect(StringUtils.normalizeForSearch('Üçüncü Öğün'), 'ucuncu ogun');
    expect(StringUtils.normalizeForSearch('Sıralama & Çıkış'), 'siralama & cikis');
  });

  testWidgets(
    'BrandHeaderBar opens CommandPaletteSheet and filters commands and athletes',
    (WidgetTester tester) async {
      SharedPreferences.setMockInitialValues({});
      await FavoriteAthletesService.instance.clearAll();
      await SelectedClubService.instance.setClub(
        id: 5,
        name: 'Galatasaray Spor Kulübü',
      );
      addTearDown(() async {
        await SelectedClubService.instance.clearClub();
        await FavoriteAthletesService.instance.clearAll();
      });

      CommandPaletteRegistry.instance.configure(
        repository: _FakeCommandSearchRepository(),
        onSelectTab: (_) {},
      );

      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.light(const CoolSophisticatedLightPalette()),
          home: const Scaffold(
            body: SafeArea(
              child: BrandHeaderBar(subtitle: 'Sporcular'),
            ),
          ),
        ),
      );

      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const ValueKey('brand_header_quick_search')));
      await tester.pumpAndSettle();

      expect(find.text('Hızlı Arama'), findsOneWidget);
      expect(find.text('SIK KULLANILANLAR'), findsOneWidget);
      expect(find.text('Barajlar'), findsOneWidget);

      // Search with ASCII equivalent of Turkish chars ("siralama")
      await tester.enterText(find.byType(TextField), 'siralama');
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pumpAndSettle();

      expect(find.text('EŞLEŞEN İŞLEVLER'), findsOneWidget);
      expect(find.text('Top 25 Sıralama'), findsOneWidget);
      expect(find.text('Barajlar'), findsNothing);

      // Search for an athlete ("emre")
      await tester.enterText(find.byType(TextField), 'emre');
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pumpAndSettle();

      expect(find.text('SPORCULAR'), findsOneWidget);
      expect(find.text('Emre Gürdenli'), findsOneWidget);
      expect(find.text('2000 · Galatasaray Spor Kulübü'), findsOneWidget);
      expect(find.text('Emre Rakip'), findsNothing);

      // Search for a baraj ("milli takim")
      await tester.enterText(find.byType(TextField), 'milli takim');
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pumpAndSettle();

      expect(find.text('BARAJLAR'), findsOneWidget);
      expect(find.text('2027 Milli Takım Seçme Barajı'), findsOneWidget);
      expect(find.text('14–17 Nisan 2027 · İstanbul'), findsOneWidget);

      // Search for a non-existent feature/athlete
      await tester.enterText(find.byType(TextField), 'zzzzzz');
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pumpAndSettle();

      expect(find.text('Eşleşen işlev bulunamadı'), findsOneWidget);
    },
  );
}
