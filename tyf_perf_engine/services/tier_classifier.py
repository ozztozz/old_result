# -*- coding: utf-8 -*-
"""
tyf_perf_engine/services/tier_classifier.py
===========================================
Merkezi yüzdelik seviye sınıflandırması (Single Source of Truth).
%1, %1-%5, %5-%10 ve sonrasında %10'luk dilimlerle %100'e kadar olumlu dil.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

# (max_pct_inclusive, code, label_tr, desc_tr, tier_index_1_12, bar_level_1_4)
PERCENTILE_TIERS: List[Tuple[float, str, str, str, int, int]] = [
    (1.0,   "tier_elit",               "Elit Seviye",         "Yaş grubunun zirvesinde performans sergiliyor.",                  12, 4),
    (5.0,   "tier_ust_duzey",          "Üst Düzey",           "Ulusal rekabet standardına çok yakın.",                          11, 4),
    (10.0,  "tier_yuksek_rekabetci",   "Yüksek Rekabetçi",    "Üst grupta güçlü ve istikrarlı bir konumda.",                    10, 4),
    (20.0,  "tier_ileri_rekabetci",    "İleri Rekabetçi",     "Bir üst seviyeye geçiş potansiyeli yüksek.",                      9, 3),
    (30.0,  "tier_gelisen_rekabetci",  "Gelişen Rekabetçi",   "Güçlü bir rekabet temeli oluşturmuş.",                           8, 3),
    (40.0,  "tier_guclu_gelisim",      "Güçlü Gelişim",       "Yaş grubu ortalamasının üzerinde ilerliyor.",                    7, 3),
    (50.0,  "tier_dengeli",            "Dengeli Gelişim",     "Orta üstü bantta istikrarlı adımlarla yükseliyor.",              6, 2),
    (60.0,  "tier_yukselen_potansiyel","Yükselen Potansiyel", "Orta banda çok yakın; düzenli çalışmayla hızlı sıçrama açık.",   5, 2),
    (70.0,  "tier_aktif_gelisim",      "Aktif Gelişim",       "Teknik ve dayanıklılık kazanımları birikiyor.",                  4, 2),
    (80.0,  "tier_teknik_guclenme",    "Teknik Güçlenme",     "Temel teknikleri yarış temposuna aktarma aşamasında.",           3, 1),
    (90.0,  "tier_saglam_baslangic",   "Sağlam Başlangıç",    "Yarış deneyimi kazanarak gelişim zeminini kuruyor.",             2, 1),
    (100.0, "tier_gelisim_yolculugu",  "Gelişim Yolculuğu",   "Her yarış yeni bir deneyim ve kişisel ilerleme fırsatı.",        1, 1),
]


def classify_tier_from_z(z_adj_age: Optional[float]) -> Dict[str, Any]:
    """
    z_adj_age değerinden yaş grubu yüzdelik dilimini ve 12 kademeli olumlu seviyeyi döndürür.
    """
    if z_adj_age is None or not math.isfinite(float(z_adj_age)):
        pct_exact = 75.0
    else:
        cdf = 0.5 * (1.0 + math.erf(float(z_adj_age) / math.sqrt(2.0)))
        pct_exact = max(0.1, min(100.0, (1.0 - cdf) * 100.0))

    pct_int = max(1, min(100, int(round(pct_exact))))
    chosen = PERCENTILE_TIERS[-1]
    for row in PERCENTILE_TIERS:
        if pct_exact <= row[0]:
            chosen = row
            break

    _, code, label_tr, desc_tr, tier_idx, bar_lvl = chosen
    peer_label = f"Yaş grubunda ilk %{pct_int}" if pct_int <= 50 else None

    return {
        "athlete_tier": code,
        "tier_label_tr": label_tr,
        "tier_desc_tr": desc_tr,
        "tier_index": tier_idx,
        "tier_bar_level": bar_lvl,
        "tier_total": len(PERCENTILE_TIERS),
        "percentile": pct_int,
        "peer_percentile_label": peer_label,
    }


def get_next_tier_goal(z_adj_age: Optional[float]) -> str:
    """Seçili branşın güncel dilimine göre bir sonraki kademe hedefini tek satır döner."""
    info = classify_tier_from_z(z_adj_age)
    cur_idx = int(info["tier_index"])
    if cur_idx >= len(PERCENTILE_TIERS):
        return "Zirve bandını koruma / yeni PB"
    for max_pct, _code, label_tr, _desc_tr, idx, _bar in PERCENTILE_TIERS:
        if idx == cur_idx + 1:
            pct_str = str(int(max_pct)) if float(max_pct).is_integer() else str(max_pct)
            return f"İlk %{pct_str} ({label_tr})"
    return "Zirve bandını koruma / yeni PB"
