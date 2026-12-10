# -*- coding: utf-8 -*-
"""
reporting.py
============
Backtest ve model karşılaştırma sonuçlarını okunabilir özet tablo ve
JSON/Markdown raporlarına dönüştürür.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict


def format_evaluation_summary(metrics: Dict[str, object]) -> str:
    """Değerlendirme metriklerini özet metin olarak biçimlendirir."""
    lines = ["=== TYF PERFORMANS MOTORU: MODEL KARŞILAŞTIRMA ÖZETİ ==="]

    bb = metrics["baseline_bias_corr"]
    lines.append("\n1) Başlangıç Seviyesine Göre Yanlılık (r(z0, gelişim), 0'a yakın = yansız):")
    for k, v in bb.items():
        lines.append(f"   - {k}: {v:+.4f}")

    tv = metrics["tier_visibility"]
    lines.append("\n2) Ortalama Altı vs Elit Görünürlüğü:")
    lines.append(f"   - Ortalama altı (n={tv['below_avg_n']:,}): pozitif payı=%{tv['below_avg_positive_dev_pct_b']}, ort_B={tv['below_avg_mean_b']:+.4f}, ort_C={tv['below_avg_mean_c']:+.4f}")
    lines.append(f"   - Elit top %10 (n={tv['elite_n']:,}): pozitif payı=%{tv['elite_positive_dev_pct_b']}, ort_B={tv['elite_mean_b']:+.4f}, ort_C={tv['elite_mean_c']:+.4f}")

    at = metrics["age_transition_continuity"]
    lines.append("\n3) Yaş Geçişi Sürekliliği:")
    lines.append(f"   - Yaş değiştiren çift={at['n_pairs']:,}, derecesi hızlanan={at['faster_pairs_n']:,}")
    lines.append(f"   - Hızlananlarda ort delta_z={at['faster_pairs_mean_delta_z']:+.4f}, ort dev_A={at['faster_pairs_mean_dev_a']:+.4f}")

    fp = metrics["future_prediction_corr"]
    lines.append(f"\n4) Gelecek Dönem (2026) Tahmin Gücü (n={fp['n_athletes']:,}, Spearman):")
    lines.append(f"   - Model A: {fp['spearman_a_vs_fut_resid']:+.4f}")
    lines.append(f"   - Model B: {fp['spearman_b_vs_fut_resid']:+.4f}")
    lines.append(f"   - Model C: {fp['spearman_c_vs_fut_resid']:+.4f}")

    fv = metrics["frequency_volatility"]
    lines.append("\n5) Örneklem Oynaklığı (Az Yarışan <=3 vs Çok Yarışan >=10 SD):")
    lines.append(f"   - Az yarışan (n={fv['low_freq_n']:,}): SD_A={fv['low_freq_sd_a']:.4f} -> SD_B={fv['low_freq_sd_b']:.4f} -> SD_C={fv['low_freq_sd_c']:.4f}")
    lines.append(f"   - Çok yarışan (n={fv['high_freq_n']:,}): SD_A={fv['high_freq_sd_a']:.4f}, SD_B={fv['high_freq_sd_b']:.4f}, SD_C={fv['high_freq_sd_c']:.4f}")

    lines.append("\n6) Kulüp Ağırlıklandırma Karşılaştırması:")
    for mode, vals in metrics["club_weighting_comparison"].items():
        lines.append(
            f"   - {mode:12s}: corr(N,EB)={vals['corr_size_vs_eb']:+.4f}, "
            f"küçük_SD(ham->EB)={vals['small_sd_raw']}->{vals['small_sd_eb']}, "
            f"Top10(küçük/büyük)={vals['top10_small_share']}/{vals['top10_large_share']}"
        )

    return "\n".join(lines)


def save_metrics_json(metrics: Dict[str, object], path: Path | str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2, default=str)
