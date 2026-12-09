import 'package:flutter/widgets.dart';
import 'package:intl/intl.dart';

/// Sistem alt çubuğu kadar güvenli kaydırma boşluğu bırakır (`SafeArea` ile listeyi kesmez).
class BottomPadding extends StatelessWidget {
  const BottomPadding({
    super.key,
    this.minimum = 16,
  });

  final double minimum;

  static double of(
    BuildContext context, {
    double minimum = 16,
  }) {
    final double viewPadding = MediaQuery.viewPaddingOf(context).bottom;
    return viewPadding > minimum ? viewPadding : minimum;
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(height: of(context, minimum: minimum));
  }
}

/// Eksik / "null" metin değerlerini kullanıcıya göstermemek için yardımcılar.
extension StringUiX on String? {
  bool get isUsable {
    if (this == null) return false;
    final trimmed = this!.trim();
    return trimmed.isNotEmpty && trimmed.toLowerCase() != 'null';
  }

  String orPlaceholder([String placeholder = '-']) {
    if (!isUsable) return placeholder;
    return this!.trim();
  }
}

/// Sayısal miktarlar (adet, toplam vb.) için yerel biçimlendirme yardımcıları.
extension NumUiX on num {
  String humanizedCount({int? decimalDigits}) {
    return NumberFormat.decimalPatternDigits(
      decimalDigits: decimalDigits,
    ).format(this);
  }
}
