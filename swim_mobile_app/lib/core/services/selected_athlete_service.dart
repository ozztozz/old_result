import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'selected_club_service.dart';

/// Kullanıcının açılışta seçtiği sporcu ve mod bilgisini kalıcı olarak saklar.
/// ChangeNotifier yapısıyla tüm ekranların anlık güncellenmesini sağlar.
class SelectedAthleteService extends ChangeNotifier {
  static final SelectedAthleteService instance =
      SelectedAthleteService._internal();

  SelectedAthleteService._internal();

  static const String _keyAthleteId = 'selected_athlete_id';
  static const String _keyAthleteName = 'selected_athlete_name';
  static const String _keyAthleteClub = 'selected_athlete_club';
  static const String _keyAthleteBirthYear = 'selected_athlete_birth_year';
  static const String _keyMode = 'selected_user_mode';

  SharedPreferences? _prefs;
  int? _athleteId;
  String? _athleteName;
  String? _clubName;
  int? _birthYear;
  String? _mode;
  bool _isInitialized = false;

  int? get athleteId => _athleteId;
  String? get athleteName => _athleteName;
  String? get clubName => _clubName;
  int? get birthYear => _birthYear;
  String? get mode => _mode;
  bool get isInitialized => _isInitialized;

  bool get hasSelectedAthlete =>
      _athleteId != null &&
      _athleteName != null &&
      _athleteName!.trim().isNotEmpty;

  /// Servisi başlatıp kayıtlı sporcu seçimini yükler.
  Future<void> init() async {
    if (_isInitialized) return;
    try {
      _prefs = await SharedPreferences.getInstance();
      _athleteId = _prefs?.getInt(_keyAthleteId);
      _athleteName = _prefs?.getString(_keyAthleteName);
      _clubName = _prefs?.getString(_keyAthleteClub);
      _birthYear = _prefs?.getInt(_keyAthleteBirthYear);
      _mode = _prefs?.getString(_keyMode);
      _isInitialized = true;
      notifyListeners();
    } catch (_) {
      _isInitialized = true;
    }
  }

  /// Seçili sporcuyu kaydeder ve varsa seçili kulübü temizler.
  Future<void> setAthlete({
    required int id,
    required String name,
    String? clubName,
    int? birthYear,
  }) async {
    if (SelectedClubService.instance.hasSelectedClub) {
      await SelectedClubService.instance.clearClub();
    }
    _prefs ??= await SharedPreferences.getInstance();
    _athleteId = id;
    _athleteName = name.trim();
    _clubName = clubName?.trim();
    _birthYear = birthYear;
    _mode = 'athlete';

    await _prefs?.setInt(_keyAthleteId, id);
    await _prefs?.setString(_keyAthleteName, _athleteName!);
    await _prefs?.setString(_keyMode, 'athlete');

    if (_clubName != null && _clubName!.isNotEmpty) {
      await _prefs?.setString(_keyAthleteClub, _clubName!);
    } else {
      await _prefs?.remove(_keyAthleteClub);
    }

    if (birthYear != null) {
      await _prefs?.setInt(_keyAthleteBirthYear, birthYear);
    } else {
      await _prefs?.remove(_keyAthleteBirthYear);
    }

    notifyListeners();
  }

  /// Seçili sporcuyu temizler (yeniden açılış seçimine dönmek için).
  Future<void> clearAthlete() async {
    _prefs ??= await SharedPreferences.getInstance();
    _athleteId = null;
    _athleteName = null;
    _clubName = null;
    _birthYear = null;
    _mode = null;

    await _prefs?.remove(_keyAthleteId);
    await _prefs?.remove(_keyAthleteName);
    await _prefs?.remove(_keyAthleteClub);
    await _prefs?.remove(_keyAthleteBirthYear);
    await _prefs?.remove(_keyMode);

    notifyListeners();
  }
}
