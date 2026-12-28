import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../utils/string_utils.dart';

/// Global Favori Sporcular Servisi
/// Kullanıcının takip ettiği sporcu ID'lerini ve maskeli sporcular için
/// kaydettiği özel isimleri SharedPreferences ile kalıcı olarak saklar,
/// ChangeNotifier ile ekranları anlık günceller.
class FavoriteAthletesService extends ChangeNotifier {
  static final FavoriteAthletesService instance =
      FavoriteAthletesService._internal();

  FavoriteAthletesService._internal();

  static const String _keyFavoriteIds = 'favorite_athlete_ids';
  static const String _keyCustomNames = 'favorite_athlete_custom_names';

  SharedPreferences? _prefs;
  final List<int> _favoriteIds = [];
  final Map<int, String> _customNames = {};
  bool _isInitialized = false;

  List<int> get favoriteIds => List.unmodifiable(_favoriteIds);
  Map<int, String> get customNames => Map.unmodifiable(_customNames);
  bool get isEmpty => _favoriteIds.isEmpty;
  bool get isInitialized => _isInitialized;

  bool isFavorite(int athleteId) => _favoriteIds.contains(athleteId);

  /// Sporcu için kullanıcının kaydettiği özel ismi döndürür (yoksa null).
  String? getCustomName(int athleteId) => _customNames[athleteId];

  /// Maskeli sporcu adı için kayıtlı özel isim varsa onu, yoksa biçimlendirilmiş
  /// ham ismi döndürür.
  String resolveDisplayName(int athleteId, String rawName) {
    final custom = _customNames[athleteId];
    if (custom != null &&
        custom.isNotEmpty &&
        StringUtils.isMaskedAthleteName(rawName)) {
      return custom;
    }
    return StringUtils.formatAthleteName(rawName);
  }

  /// Servisi başlatıp kayıtlı favori sporcu ID'lerini ve özel isimleri yükler
  Future<void> init() async {
    if (_isInitialized) return;
    try {
      _prefs = await SharedPreferences.getInstance();
      final stored = _prefs?.getStringList(_keyFavoriteIds) ?? [];
      _favoriteIds
        ..clear()
        ..addAll(stored.map(int.tryParse).whereType<int>());
      _loadCustomNamesFromPrefs();
      _isInitialized = true;
      notifyListeners();
    } catch (_) {
      _isInitialized = true;
    }
  }

  void _loadCustomNamesFromPrefs() {
    _customNames.clear();
    final rawJson = _prefs?.getString(_keyCustomNames);
    if (rawJson == null || rawJson.isEmpty) return;
    try {
      final decoded = jsonDecode(rawJson);
      if (decoded is Map<String, dynamic>) {
        decoded.forEach((key, value) {
          final id = int.tryParse(key);
          final name = value is String ? value.trim() : '';
          if (id != null && name.isNotEmpty) {
            _customNames[id] = name;
          }
        });
      }
    } catch (_) {}
  }

  /// Maskeli sporcu için kullanıcının girdiği doğru ismi kalıcı olarak kaydeder.
  Future<void> setCustomName(int athleteId, String name) async {
    _prefs ??= await SharedPreferences.getInstance();
    final cleaned = name.trim();
    if (cleaned.isEmpty) {
      _customNames.remove(athleteId);
    } else {
      _customNames[athleteId] = cleaned;
    }
    await _saveCustomNames();
    notifyListeners();
  }

  /// Sporcu için kaydedilmiş özel ismi siler.
  Future<void> clearCustomName(int athleteId) async {
    if (!_customNames.containsKey(athleteId)) return;
    _prefs ??= await SharedPreferences.getInstance();
    _customNames.remove(athleteId);
    await _saveCustomNames();
    notifyListeners();
  }

  /// Sporcuyu favorilere ekler veya çıkarır; yeni durumu döndürür
  Future<bool> toggleFavorite(int athleteId) async {
    _prefs ??= await SharedPreferences.getInstance();
    final added = !_favoriteIds.contains(athleteId);
    if (added) {
      _favoriteIds.add(athleteId);
    } else {
      _favoriteIds.remove(athleteId);
    }
    await _save();
    notifyListeners();
    return added;
  }

  /// Favorilerden belirli bir sporcuyu çıkarır
  Future<void> removeFavorite(int athleteId) async {
    if (!_favoriteIds.contains(athleteId)) return;
    _prefs ??= await SharedPreferences.getInstance();
    _favoriteIds.remove(athleteId);
    await _save();
    notifyListeners();
  }

  /// Testler için bellekteki durumu sıfırlar
  @visibleForTesting
  Future<void> clearAll() async {
    _prefs ??= await SharedPreferences.getInstance();
    _favoriteIds.clear();
    _customNames.clear();
    _isInitialized = false;
    await _prefs?.remove(_keyFavoriteIds);
    await _prefs?.remove(_keyCustomNames);
    notifyListeners();
  }

  Future<void> _save() async {
    await _prefs?.setStringList(
      _keyFavoriteIds,
      _favoriteIds.map((id) => id.toString()).toList(),
    );
  }

  Future<void> _saveCustomNames() async {
    final encoded = jsonEncode(
      _customNames.map((id, name) => MapEntry(id.toString(), name)),
    );
    await _prefs?.setString(_keyCustomNames, encoded);
  }
}
