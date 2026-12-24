# -*- coding: utf-8 -*-
from django.urls import path
from . import live_sse, views

app_name = 'sonuclar'

urlpatterns = [
    path('', views.index, name='index'),
    path('sporcular/', views.sporcu_listesi, name='sporcu_listesi'),
    path('sporcular/<int:pk>/', views.sporcu_detay, name='sporcu_detay'),
    path('kulupler/', views.kulup_listesi, name='kulup_listesi'),
    path('kulupler/<int:pk>/', views.kulup_detay, name='kulup_detay'),
    path('sonuclar/', views.yaris_sonuclari_ara, name='yaris_sonuclari_ara'),
    path('musabakalar/', views.musabaka_listesi, name='musabaka_listesi'),
    path('musabakalar/<int:pk>/', views.musabaka_detay, name='musabaka_detay'),
    path('musabakalar/<int:pk>/analiz/', views.musabaka_analiz, name='musabaka_analiz'),
    path('musabakalar/<int:event_id>/kulup/<int:kulup_id>/modal/', views.musabaka_kulup_modal, name='musabaka_kulup_modal'),
    path('musabakalar/<int:event_id>/sporcu/<int:sporcu_id>/modal/', views.musabaka_sporcu_modal, name='musabaka_sporcu_modal'),
    path('sporcu-eslestirme/', views.sporcu_eslestir_sayfasi, name='sporcu_eslestir_sayfasi'),
    path('api/sporcu-ara/', views.api_sporcu_ara, name='api_sporcu_ara'),
    path('api/sporcu-eslestir/', views.api_sporcu_eslestir, name='api_sporcu_eslestir'),
    path('api/sporcular/<int:sporcu_id>/sonuclar/', views.api_sporcu_sonuclari, name='api_sporcu_sonuclari'),
    path('api/sporcular/<int:sporcu_id>/sonuclar/<str:kategori>/<int:mesafe>/', views.api_sporcu_sonuclari, name='api_sporcu_kategori_mesafe_sonuclari'),
    path('api/sporcular/<int:sporcu_id>/<str:kategori>/<int:mesafe>/', views.api_sporcu_sonuclari, name='api_sporcu_kategori_mesafe_sonuclari_short'),
    path('api/sporcular/<int:sporcu_id>/', views.api_sporcu_sonuclari, name='api_sporcu_detay_api'),
    path('api/sporcu-sonuclari/', views.api_sporcu_sonuclari, name='api_sporcu_sonuclari_query'),
    path('canli/', views.canli_yaris_listesi, name='canli_yaris_listesi'),
    path('canli/denetim/', views.canli_parser_denetim, name='canli_parser_denetim'),
    path('api/canli/denetim/', views.api_canli_parser_denetim, name='api_canli_parser_denetim'),
    path('canli/stream/', live_sse.live_meet_stream, name='canli_yaris_stream_all'),
    path('canli/<int:pk>/stream/', live_sse.live_meet_stream, name='canli_yaris_stream'),
    path('canli/<int:pk>/tara/', views.canli_yaris_tara, name='canli_yaris_tara'),
    path('canli/<int:pk>/durdur/', views.canli_yaris_durdur, name='canli_yaris_durdur'),
    path('canli/<int:pk>/baraj-guncelle/', views.canli_yaris_baraj_guncelle, name='canli_yaris_baraj_guncelle'),
    path('canli/<int:pk>/sil/', views.canli_yaris_sil, name='canli_yaris_sil'),
    path('api/canli-yarislar-durum/', views.api_canli_yarislar_durum, name='api_canli_yarislar_durum'),
    path('api/canli/<int:pk>/detay/', views.api_canli_yaris_detay, name='api_canli_yaris_detay'),
    # Mobil Uygulama & APK Dağıtımı
    path('mobil-uygulama/', views.mobil_uygulama, name='mobil_uygulama'),
    path('mobil-uygulama/indir/', views.mobil_uygulama_indir, name='mobil_uygulama_indir'),
    path('mobil-uygulama/indir/<int:surum_id>/', views.mobil_uygulama_indir, name='mobil_uygulama_indir_surum'),
    path('mobil-uygulama/yukle/', views.mobil_uygulama_yukle, name='mobil_uygulama_yukle'),
    path('mobil-uygulama/surum/<int:surum_id>/durum/', views.mobil_uygulama_durum_degistir, name='mobil_uygulama_durum_degistir'),
    path('mobil-uygulama/surum/<int:surum_id>/sil/', views.mobil_uygulama_sil, name='mobil_uygulama_sil'),
]
