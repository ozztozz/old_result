import 'package:flutter_test/flutter_test.dart';
import 'package:swim_mobile_app/core/utils/baraj_matcher.dart';
import 'package:swim_mobile_app/data/models/baraj_rule.dart';
import 'package:swim_mobile_app/data/models/race_result.dart';

void main() {
  group('BarajMatcher', () {
    final rules = [
      const BarajRule(
        id: 1,
        barajAdi: 'Türkiye Şampiyonası',
        barajTuru: 'Katılım Barajı',
        havuz: '50m',
        cinsiyet: 'Erkek',
        yasEtiketi: '14 Yaş',
        dogumYillari: [2012],
        mesafe: 100,
        stil: 'Serbest',
        sure: '58.00',
        sureCs: 5800,
      ),
    ];

    test('returns null when rules list is empty (no baraj selected)', () {
      final result = RaceResult(
        id: 1,
        eventNo: '1',
        distance: 100,
        stroke: 'free',
        strokeLabel: 'Serbest',
        heat: '1',
        rank: '1',
        time: '57.00',
        timeCs: 5700,
        resultStatus: 'OK',
        source: 'live',
        athleteId: 10,
        athleteName: 'Test Sporcu',
        birthYear: 2012,
        clubName: 'Test SK',
        qualifyingStandard: QualifyingStandard(passed: true, badge: 'A1'),
      );

      expect(
        BarajMatcher.evaluate(result, const [], fallbackGender: 'Erkekler'),
        isNull,
      );
    });

    test('evaluates passed and missed against selected baraj rule', () {
      final passedResult = RaceResult(
        id: 1,
        eventNo: '1',
        distance: 100,
        stroke: 'free',
        strokeLabel: 'Serbest',
        heat: '1',
        rank: '1',
        time: '57.25',
        timeCs: 5725,
        resultStatus: 'OK',
        source: 'live',
        athleteId: 10,
        athleteName: 'Geçen Sporcu',
        birthYear: 2012,
        clubName: 'Test SK',
      );

      final missedResult = RaceResult(
        id: 2,
        eventNo: '1',
        distance: 100,
        stroke: 'free',
        strokeLabel: 'Serbest',
        heat: '1',
        rank: '2',
        time: '58.45',
        timeCs: 5845,
        resultStatus: 'OK',
        source: 'live',
        athleteId: 11,
        athleteName: 'Kalan Sporcu',
        birthYear: 2012,
        clubName: 'Test SK',
      );

      final passEval = BarajMatcher.evaluate(
        passedResult,
        rules,
        fallbackGender: 'Erkekler',
      );
      expect(passEval, isNotNull);
      expect(passEval!.passed, isTrue);
      expect(passEval.deltaCs, -75);

      final missEval = BarajMatcher.evaluate(
        missedResult,
        rules,
        fallbackGender: 'Erkekler',
      );
      expect(missEval, isNotNull);
      expect(missEval!.passed, isFalse);
      expect(missEval.deltaCs, 45);
    });
  });
}
