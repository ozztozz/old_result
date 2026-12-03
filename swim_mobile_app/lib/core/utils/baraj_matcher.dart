import '../../data/models/baraj_rule.dart';
import '../../data/models/race_result.dart';
import 'swim_time_formatter.dart';

/// Seçili bir baraj kuralı ile yarış sonucunun karşılaştırma sonucu.
class BarajMatchResult {
  final BarajRule rule;
  final bool passed;
  final int deltaCs;

  const BarajMatchResult({
    required this.rule,
    required this.passed,
    required this.deltaCs,
  });

  /// Başındaki gereksiz 00: / 0'lar olmadan baraj derecesi
  String get formattedSure {
    if (rule.sureCs > 0) {
      return SwimTimeFormatter.formatCs(rule.sureCs);
    }
    return rule.sure
        .trim()
        .replaceFirst(RegExp(r'^(?:00:)+0?|^0+(?=\d)'), '');
  }
}

/// Yarış sonuçlarını yalnızca kullanıcının seçtiği baraj kurallarıyla eşleştirir.
abstract final class BarajMatcher {
  static BarajMatchResult? evaluate(
    RaceResult result,
    List<BarajRule> rules, {
    int? fallbackDistance,
    String? fallbackStroke,
    String? fallbackGender,
    String? preferredPool,
  }) {
    if (rules.isEmpty) return null;

    final rawStatus = result.resultStatus.trim().toUpperCase();
    if (rawStatus == 'WAITING' ||
        rawStatus == 'DQ' ||
        rawStatus == 'DSQ' ||
        rawStatus == 'DNS' ||
        rawStatus == 'DNF') {
      return null;
    }

    final timeCs = result.timeCs;
    if (timeCs == null || timeCs <= 0) return null;

    final distance = result.distance ?? fallbackDistance;
    if (distance == null || distance <= 0) return null;

    final strokeKey = _normalizeStroke(
      result.stroke.isNotEmpty
          ? result.stroke
          : (result.strokeLabel.isNotEmpty
              ? result.strokeLabel
              : (fallbackStroke ?? '')),
    );
    if (strokeKey.isEmpty) return null;

    final genderKey = _normalizeGender(fallbackGender ?? '');

    final candidates = <BarajRule>[];
    for (final rule in rules) {
      if (rule.sureCs <= 0) continue;
      if (rule.mesafe != distance) continue;
      if (_normalizeStroke(rule.stil) != strokeKey) continue;

      final ruleGender = _normalizeGender(rule.cinsiyet);
      if (ruleGender.isNotEmpty &&
          genderKey.isNotEmpty &&
          ruleGender != genderKey) {
        continue;
      }

      if (result.birthYear != null) {
        if (rule.dogumYillari.isNotEmpty &&
            !rule.dogumYillari.contains(result.birthYear)) {
          continue;
        }
        if (rule.dogumYillari.isEmpty &&
            rule.maxDogumYili != null &&
            result.birthYear! > rule.maxDogumYili!) {
          continue;
        }
      }

      candidates.add(rule);
    }

    if (candidates.isEmpty) return null;

    var poolFiltered = candidates;
    if (preferredPool != null && preferredPool.trim().isNotEmpty) {
      final normPool = _fold(preferredPool);
      final matchedPool =
          candidates.where((r) => _fold(r.havuz) == normPool).toList();
      if (matchedPool.isNotEmpty) {
        poolFiltered = matchedPool;
      }
    } else {
      final lc = candidates.where((r) => _fold(r.havuz) == '50m').toList();
      if (lc.isNotEmpty) {
        poolFiltered = lc;
      }
    }

    poolFiltered.sort((a, b) {
      final aKatilim = _fold(a.barajTuru).contains('katilim') ? 0 : 1;
      final bKatilim = _fold(b.barajTuru).contains('katilim') ? 0 : 1;
      if (aKatilim != bKatilim) return aKatilim.compareTo(bKatilim);
      return a.sureCs.compareTo(b.sureCs);
    });

    final chosen = poolFiltered.first;
    return BarajMatchResult(
      rule: chosen,
      passed: timeCs <= chosen.sureCs,
      deltaCs: timeCs - chosen.sureCs,
    );
  }

  static String _fold(String raw) {
    return raw
        .trim()
        .replaceAll('İ', 'i')
        .replaceAll('I', 'i')
        .replaceAll('ı', 'i')
        .replaceAll('Ş', 's')
        .replaceAll('ş', 's')
        .replaceAll('Ğ', 'g')
        .replaceAll('ğ', 'g')
        .replaceAll('Ç', 'c')
        .replaceAll('ç', 'c')
        .replaceAll('Ö', 'o')
        .replaceAll('ö', 'o')
        .replaceAll('Ü', 'u')
        .replaceAll('ü', 'u')
        .toLowerCase();
  }

  static String _normalizeStroke(String raw) {
    final s = _fold(raw);
    if (s.isEmpty) return '';
    if (s.contains('free') || s.contains('serbest')) return 'free';
    if (s.contains('back') || s.contains('sirt')) return 'back';
    if (s.contains('breast') || s.contains('kurbaga')) return 'breast';
    if (s.contains('fly') || s.contains('kelebek')) return 'fly';
    if (s.contains('medley') || s.contains('karisik') || s == 'im') {
      return 'medley';
    }
    return s;
  }

  static String _normalizeGender(String raw) {
    final s = _fold(raw);
    if (s.isEmpty || s.contains('karma') || s.contains('hepsi')) return '';
    if (s.contains('kadin') ||
        s.contains('kiz') ||
        s.contains('bayan') ||
        s == 'f') {
      return 'female';
    }
    if (s.contains('erkek') || s == 'bay' || s == 'm') {
      return 'male';
    }
    return '';
  }
}
