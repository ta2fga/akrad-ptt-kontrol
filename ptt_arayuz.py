"""ptt_arayuz.py — AKRAD PTT Kontrol tkinter arayüzü ve uygulama girişi.

Ne işe yarar: Seri port (RTS/DTR) ile telsiz PTT'sini kontrol eder; test tonu, mikrofon aktarımı,
RX kaydı, çağrı işareti tanıtımı, DTMF, ses dosyası ve SSTV gönderimi sekmelerini sunar.
Bağlantılar: ses işleri ses_motoru.py'ye, SSTV kodlama sstv.py'ye devredilir; ptt_arayuz.spec
ile PyInstaller EXE'si üretilir. Ayarlar ayarlar.json'a, TX kaydı dosyaya yazılır (depoya girmez).
Önemli: PTT her hata yolunda ve kapanışta bırakılmalı (AGENTS.md §4); uzun işler iş parçacığında.
Test: python ptt_arayuz.py (otomatik test yok; gerçek telsizle veya sahte portla deneyin).
"""
import csv
import datetime as dt
import json
import os
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import numpy as np
import serial
import serial.tools.list_ports

import ses_motoru as sm

# --------------------------------------------------------------------- Sabitler
TEST_TONLARI = {
    "Bas": [300, 400, 500],
    "Orta": [800, 1000, 1500],
    "Tiz": [2000, 2500, 3000],
}
SURELER = ["3 sn", "5 sn", "10 sn", "30 sn", "Sürekli"]
TARAMA_ADIM_SN = 1.5


def uygulama_klasoru():
    """Ayar ve kayıt dosyalarının tutulacağı klasör (exe veya betiğin yanı)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


KLASOR = uygulama_klasoru()
AYAR_DOSYASI = os.path.join(KLASOR, "ayarlar.json")
TX_KAYIT_DOSYASI = os.path.join(KLASOR, "tx_kayit.csv")

VARSAYILAN_AYARLAR = {
    "port": "",
    "ptt_hatti": "RTS",
    "ters_mantik": False,
    "oto_baglan": True,
    "cikis_aygiti": "",
    "giris_aygiti": "",
    "tot_sn": 180,
    "tx_gecikme_ms": 300,
    "tx_birakma_ms": 200,
    "oto_ptt": True,
    "frekans": 1000,
    "sure": "5 sn",
    "seviye": 50,
    "cagri_isareti": "",
    "cw_wpm": 18,
    "cw_frekans": 700,
    "tanitim_tipi": "CW",
    "tanitim_wav": "",
    "tanitim_ekle": False,
    "mikrofon_kazanc": 100,
    "bosluk_mikrofon": True,
    "kayit_klasoru": os.path.join(KLASOR, "kayitlar"),
    "sstv_mod": "Martin M1",
    "sstv_cagri_yaz": True,
    "dtmf": "",
}


def ayarlari_yukle():
    ayar = dict(VARSAYILAN_AYARLAR)
    try:
        with open(AYAR_DOSYASI, encoding="utf-8") as f:
            ayar.update(json.load(f))
    except (OSError, ValueError):
        pass
    return ayar


def sure_yaz(sn):
    sn = int(sn)
    return f"{sn // 60:02d}:{sn % 60:02d}"


# --------------------------------------------------------------------- Uygulama
class PTTControlApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AKRAD PTT Kontrol")
        self.root.geometry("560x660")
        self.root.minsize(540, 620)

        self.ayar = ayarlari_yukle()
        self.motor = sm.SesMotoru()

        self.telsiz_port = None
        self.is_transmitting = False
        self.tx_baslangic = None
        self.tx_kaynak = ""
        self.gonderim = None          # {"aciklama":..., "ptt_bizde": bool, "sure": float|None}
        self.zamanlayicilar = []
        self.bosluk_basili = False
        self.cikis_listesi = []
        self.giris_listesi = []

        self._ust_kisim()
        sekmeler = ttk.Notebook(root)
        sekmeler.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self._sekme_ton(sekmeler)
        self._sekme_ses(sekmeler)
        self._sekme_gonder(sekmeler)
        self._sekme_kayit_defteri(sekmeler)
        self._sekme_ayarlar(sekmeler)

        self.durum = tk.Label(root, text="Hazır.", anchor="w", fg="gray", relief="sunken", padx=6)
        self.durum.pack(fill="x", side="bottom")

        self._kisayollar()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self.refresh_ports()
        self.aygitlari_yenile()
        if self.ayar["oto_baglan"] and self.ayar["port"]:
            self.root.after(300, self._oto_baglan)
        self._tik()

    # ================================================================= Arayüz
    def _ust_kisim(self):
        ust = tk.Frame(self.root)
        ust.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(ust, text="Port:").pack(side="left")
        self.port_combo = ttk.Combobox(ust, state="readonly", width=34)
        self.port_combo.pack(side="left", padx=4)
        self.btn_refresh = tk.Button(ust, text="Yenile", command=self.refresh_ports)
        self.btn_refresh.pack(side="left")
        self.btn_connect = tk.Button(ust, text="Bağlan", width=12, command=self.toggle_connection)
        self.btn_connect.pack(side="left", padx=4)

        self.btn_ptt = tk.Button(self.root, text="MANDAL BAS (TX)", font=("Helvetica", 16, "bold"),
                                 bg="gray", fg="white", state="disabled", command=self.toggle_ptt)
        self.btn_ptt.pack(fill="x", padx=10, pady=4, ipady=14)

        bilgi = tk.Frame(self.root)
        bilgi.pack(fill="x", padx=10, pady=(0, 6))
        self.lbl_tx = tk.Label(bilgi, text="RX", font=("Consolas", 12, "bold"), fg="green", width=22, anchor="w")
        self.lbl_tx.pack(side="left")
        tk.Label(bilgi, text="Giriş:").pack(side="left")
        self.vu = tk.Canvas(bilgi, width=160, height=14, bg="#222", highlightthickness=0)
        self.vu.pack(side="left", padx=4)
        tk.Label(bilgi, text="Boşluk: bas-konuş · Esc: acil dur", fg="gray").pack(side="right")

    def _sekme_ton(self, nb):
        f = tk.Frame(nb, padx=10, pady=8)
        nb.add(f, text="Test Tonu")
        self.secili_frekans = tk.IntVar(value=self.ayar["frekans"])
        grid = tk.Frame(f)
        grid.pack(fill="x")
        for sutun, (grup, frekanslar) in enumerate(TEST_TONLARI.items()):
            tk.Label(grid, text=grup, font=("Helvetica", 10, "bold")).grid(row=0, column=sutun, padx=12, sticky="w")
            for satir, fr in enumerate(frekanslar, start=1):
                tk.Radiobutton(grid, text=f"{fr} Hz", variable=self.secili_frekans, value=fr
                               ).grid(row=satir, column=sutun, padx=12, sticky="w")
            grid.grid_columnconfigure(sutun, weight=1)

        ayar = tk.Frame(f)
        ayar.pack(fill="x", pady=(8, 0))
        tk.Label(ayar, text="Süre:").grid(row=0, column=0, sticky="w")
        self.sure_combo = ttk.Combobox(ayar, state="readonly", values=SURELER, width=10)
        self.sure_combo.set(self.ayar["sure"])
        self.sure_combo.grid(row=0, column=1, sticky="w", padx=5)
        tk.Label(ayar, text="Seviye (%):").grid(row=1, column=0, sticky="w")
        self.seviye = tk.Scale(ayar, from_=5, to=100, orient="horizontal", length=240)
        self.seviye.set(self.ayar["seviye"])
        self.seviye.grid(row=1, column=1, sticky="w", padx=5)

        self.oto_ptt = tk.BooleanVar(value=self.ayar["oto_ptt"])
        tk.Checkbutton(f, text="Gönderim sırasında PTT'yi otomatik bas (port bağlıysa)",
                       variable=self.oto_ptt).pack(anchor="w", pady=(4, 0))

        b = tk.Frame(f)
        b.pack(fill="x", pady=(8, 0))
        tk.Button(b, text="▶ Tonu Gönder", bg="#1f6feb", fg="white", font=("Helvetica", 11, "bold"),
                  command=self.ton_gonder).pack(side="left", expand=True, fill="x", padx=(0, 3))
        tk.Button(b, text="Tarama (tüm tonlar)", command=self.tarama_gonder
                  ).pack(side="left", expand=True, fill="x", padx=3)
        tk.Button(b, text="İki Ton (700+1900)", command=self.iki_ton_gonder
                  ).pack(side="left", expand=True, fill="x", padx=3)
        tk.Button(b, text="■ Durdur", command=self.gonderim_durdur
                  ).pack(side="left", expand=True, fill="x", padx=(3, 0))

        tk.Label(f, text="İki ton testi, yükselteç doğrusallığını (intermodülasyon bozulması) ölçmek için kullanılır.\n"
                         "Telsiz ses bandı ~300–3000 Hz olduğu için bas tonlar 300 Hz'den başlar.",
                 fg="gray", justify="left").pack(anchor="w", pady=(10, 0))

    def _sekme_ses(self, nb):
        f = tk.Frame(nb, padx=10, pady=8)
        nb.add(f, text="Mikrofon / Kayıt")

        m = tk.LabelFrame(f, text=" Mikrofondan konuşma ", padx=8, pady=6)
        m.pack(fill="x")
        tk.Label(m, text="Seçili giriş aygıtındaki ses, telsize giden çıkış aygıtına aktarılır.",
                 fg="gray").pack(anchor="w")
        sat = tk.Frame(m)
        sat.pack(fill="x", pady=4)
        tk.Label(sat, text="Kazanç (%):").pack(side="left")
        self.mik_kazanc = tk.Scale(sat, from_=10, to=300, orient="horizontal", length=220)
        self.mik_kazanc.set(self.ayar["mikrofon_kazanc"])
        self.mik_kazanc.pack(side="left", padx=5)
        self.btn_konus = tk.Button(m, text="🎤 Konuş (PTT + mikrofon)", font=("Helvetica", 11, "bold"),
                                   command=self.konus_degistir)
        self.btn_konus.pack(fill="x", pady=(2, 4))
        self.bosluk_mik = tk.BooleanVar(value=self.ayar["bosluk_mikrofon"])
        tk.Checkbutton(m, text="Boşluk tuşu ile bas-konuşta mikrofonu da aktar",
                       variable=self.bosluk_mik).pack(anchor="w")

        k = tk.LabelFrame(f, text=" Telsizden gelen sesi kaydet (RX) ", padx=8, pady=6)
        k.pack(fill="x", pady=(10, 0))
        sat = tk.Frame(k)
        sat.pack(fill="x")
        tk.Label(sat, text="Klasör:").pack(side="left")
        self.kayit_klasoru = tk.StringVar(value=self.ayar["kayit_klasoru"])
        tk.Entry(sat, textvariable=self.kayit_klasoru, width=40).pack(side="left", padx=4, fill="x", expand=True)
        tk.Button(sat, text="...", command=self._kayit_klasoru_sec).pack(side="left")
        sat = tk.Frame(k)
        sat.pack(fill="x", pady=(6, 0))
        self.btn_kayit = tk.Button(sat, text="● Kaydı Başlat", fg="#b30000", width=16, command=self.kayit_degistir)
        self.btn_kayit.pack(side="left")
        tk.Button(sat, text="Klasörü Aç", command=lambda: self._klasor_ac(self.kayit_klasoru.get())
                  ).pack(side="left", padx=6)
        self.lbl_kayit = tk.Label(sat, text="", fg="gray")
        self.lbl_kayit.pack(side="left", padx=6)

    def _sekme_gonder(self, nb):
        f = tk.Frame(nb, padx=10, pady=6)
        nb.add(f, text="Tanıtım / Gönder")

        t = tk.LabelFrame(f, text=" Çağrı işareti tanıtımı ", padx=8, pady=4)
        t.pack(fill="x")
        sat = tk.Frame(t)
        sat.pack(fill="x")
        tk.Label(sat, text="Çağrı işareti:").pack(side="left")
        self.cagri = tk.StringVar(value=self.ayar["cagri_isareti"])
        tk.Entry(sat, textvariable=self.cagri, width=12).pack(side="left", padx=4)
        tk.Label(sat, text="WPM:").pack(side="left")
        self.cw_wpm = tk.Spinbox(sat, from_=5, to=40, width=4)
        self.cw_wpm.delete(0, "end"); self.cw_wpm.insert(0, self.ayar["cw_wpm"])
        self.cw_wpm.pack(side="left", padx=4)
        tk.Label(sat, text="Ton (Hz):").pack(side="left")
        self.cw_frekans = tk.Spinbox(sat, from_=400, to=1200, increment=50, width=5)
        self.cw_frekans.delete(0, "end"); self.cw_frekans.insert(0, self.ayar["cw_frekans"])
        self.cw_frekans.pack(side="left", padx=4)
        sat = tk.Frame(t)
        sat.pack(fill="x", pady=(4, 0))
        self.tanitim_tipi = tk.StringVar(value=self.ayar["tanitim_tipi"])
        tk.Radiobutton(sat, text="Mors (CW)", variable=self.tanitim_tipi, value="CW").pack(side="left")
        tk.Radiobutton(sat, text="Ses dosyası:", variable=self.tanitim_tipi, value="WAV").pack(side="left")
        self.tanitim_wav = tk.StringVar(value=self.ayar["tanitim_wav"])
        tk.Entry(sat, textvariable=self.tanitim_wav, width=22).pack(side="left", fill="x", expand=True)
        tk.Button(sat, text="...", command=lambda: self._wav_sec(self.tanitim_wav)).pack(side="left")
        sat = tk.Frame(t)
        sat.pack(fill="x", pady=(4, 0))
        tk.Button(sat, text="▶ Tanıtımı Gönder", command=self.tanitim_gonder).pack(side="left")
        self.tanitim_ekle = tk.BooleanVar(value=self.ayar["tanitim_ekle"])
        tk.Checkbutton(sat, text="Ton/dosya/SSTV gönderiminin sonuna tanıtım ekle",
                       variable=self.tanitim_ekle).pack(side="left", padx=6)

        d = tk.LabelFrame(f, text=" DTMF ", padx=8, pady=4)
        d.pack(fill="x", pady=(6, 0))
        self.dtmf = tk.StringVar(value=self.ayar["dtmf"])
        tk.Entry(d, textvariable=self.dtmf, width=24).pack(side="left")
        tk.Button(d, text="▶ DTMF Gönder", command=self.dtmf_gonder).pack(side="left", padx=6)
        tk.Label(d, text="0-9 * # A-D, boşluk = duraklama", fg="gray").pack(side="left")

        s = tk.LabelFrame(f, text=" Ses dosyası gönder (WAV) ", padx=8, pady=4)
        s.pack(fill="x", pady=(6, 0))
        self.gonder_wav = tk.StringVar()
        tk.Entry(s, textvariable=self.gonder_wav).pack(side="left", fill="x", expand=True)
        tk.Button(s, text="...", command=lambda: self._wav_sec(self.gonder_wav)).pack(side="left")
        tk.Button(s, text="▶ Gönder", command=self.dosya_gonder).pack(side="left", padx=(6, 0))

        v = tk.LabelFrame(f, text=" SSTV resim gönder ", padx=8, pady=4)
        v.pack(fill="x", pady=(6, 0))
        sat = tk.Frame(v)
        sat.pack(fill="x")
        varsayilan_resim = os.path.join(os.path.dirname(KLASOR), "sstv.jpg")
        self.sstv_resim = tk.StringVar(value=varsayilan_resim if os.path.exists(varsayilan_resim) else "")
        tk.Entry(sat, textvariable=self.sstv_resim).pack(side="left", fill="x", expand=True)
        tk.Button(sat, text="...", command=self._resim_sec).pack(side="left")
        sat = tk.Frame(v)
        sat.pack(fill="x", pady=(4, 0))
        tk.Label(sat, text="Mod:").pack(side="left")
        self.sstv_mod = ttk.Combobox(sat, state="readonly", width=12,
                                     values=["Martin M1", "Scottie S1", "Robot 36"])
        self.sstv_mod.set(self.ayar["sstv_mod"])
        self.sstv_mod.pack(side="left", padx=4)
        self.sstv_cagri = tk.BooleanVar(value=self.ayar["sstv_cagri_yaz"])
        tk.Checkbutton(sat, text="Resme çağrı işaretini yaz", variable=self.sstv_cagri).pack(side="left")
        tk.Button(sat, text="▶ SSTV Gönder", command=self.sstv_gonder).pack(side="right")

        b = tk.Frame(f)
        b.pack(fill="x", pady=(6, 0))
        tk.Button(b, text="■ Gönderimi Durdur", command=self.gonderim_durdur).pack(fill="x")

    def _sekme_kayit_defteri(self, nb):
        f = tk.Frame(nb, padx=10, pady=8)
        nb.add(f, text="TX Kaydı")
        self.lbl_toplam = tk.Label(f, text="", anchor="w")
        self.lbl_toplam.pack(fill="x")
        kolonlar = ("zaman", "sure", "kaynak")
        self.tablo = ttk.Treeview(f, columns=kolonlar, show="headings", height=14)
        for k, baslik, gen in (("zaman", "Başlangıç", 160), ("sure", "Süre", 70), ("kaynak", "Gönderim", 260)):
            self.tablo.heading(k, text=baslik)
            self.tablo.column(k, width=gen, anchor="w")
        kaydir = ttk.Scrollbar(f, orient="vertical", command=self.tablo.yview)
        self.tablo.configure(yscrollcommand=kaydir.set)
        self.tablo.pack(side="left", fill="both", expand=True, pady=(6, 0))
        kaydir.pack(side="left", fill="y", pady=(6, 0))
        self._tx_kaydini_yukle()

    def _sekme_ayarlar(self, nb):
        f = tk.Frame(nb, padx=10, pady=8)
        nb.add(f, text="Ayarlar")
        r = 0

        def satir(etiket):
            nonlocal r
            tk.Label(f, text=etiket).grid(row=r, column=0, sticky="w", pady=3)
            r += 1
            return r - 1

        sr = satir("Ses çıkışı (telsize):")
        self.cikis_combo = ttk.Combobox(f, state="readonly", width=42)
        self.cikis_combo.grid(row=sr, column=1, sticky="we", padx=5)
        self.cikis_combo.bind("<<ComboboxSelected>>", lambda e: self._aygit_uygula())
        sr = satir("Ses girişi (telsizden / mikrofon):")
        self.giris_combo = ttk.Combobox(f, state="readonly", width=42)
        self.giris_combo.grid(row=sr, column=1, sticky="we", padx=5)
        self.giris_combo.bind("<<ComboboxSelected>>", lambda e: self._aygit_uygula())
        tk.Button(f, text="Ses aygıtlarını yenile", command=self.aygitlari_yenile
                  ).grid(row=r, column=1, sticky="w", padx=5); r += 1

        ttk.Separator(f).grid(row=r, column=0, columnspan=2, sticky="we", pady=6); r += 1
        sr = satir("PTT hattı:")
        hat = tk.Frame(f)
        hat.grid(row=sr, column=1, sticky="w", padx=5)
        self.ptt_hatti = tk.StringVar(value=self.ayar["ptt_hatti"])
        for h in ("RTS", "DTR", "RTS+DTR"):
            tk.Radiobutton(hat, text=h, variable=self.ptt_hatti, value=h,
                           command=self._hat_degisti).pack(side="left")
        self.ters_mantik = tk.BooleanVar(value=self.ayar["ters_mantik"])
        tk.Checkbutton(f, text="Ters mantık (hat düşükken TX)", variable=self.ters_mantik,
                       command=self._hat_degisti).grid(row=r, column=1, sticky="w", padx=5); r += 1
        self.oto_baglan = tk.BooleanVar(value=self.ayar["oto_baglan"])
        tk.Checkbutton(f, text="Açılışta son kullanılan porta otomatik bağlan",
                       variable=self.oto_baglan).grid(row=r, column=1, sticky="w", padx=5); r += 1

        ttk.Separator(f).grid(row=r, column=0, columnspan=2, sticky="we", pady=6); r += 1
        self.spin = {}
        for anahtar, etiket, ust in (("tot_sn", "Zaman aşımı TOT (sn, 0 = kapalı):", 1800),
                                     ("tx_gecikme_ms", "PTT → ses gecikmesi (ms):", 2000),
                                     ("tx_birakma_ms", "Ses → PTT bırakma gecikmesi (ms):", 2000)):
            sr = satir(etiket)
            s = tk.Spinbox(f, from_=0, to=ust, increment=10 if "ms" in anahtar else 30, width=7)
            s.delete(0, "end"); s.insert(0, self.ayar[anahtar])
            s.grid(row=sr, column=1, sticky="w", padx=5)
            self.spin[anahtar] = s

        tk.Label(f, text=f"Ayarlar kapanışta kaydedilir:\n{AYAR_DOSYASI}", fg="gray", justify="left"
                 ).grid(row=r, column=0, columnspan=2, sticky="w", pady=(12, 0)); r += 1
        tk.Button(f, text="Ayarları şimdi kaydet", command=self.ayarlari_kaydet
                  ).grid(row=r, column=0, sticky="w", pady=4)
        f.grid_columnconfigure(1, weight=1)

    def _kisayollar(self):
        # Butonların boşluk ile tetiklenmesini kapat; boşluk = bas-konuş
        self.root.unbind_class("Button", "<Key-space>")
        self.root.unbind_class("TButton", "<Key-space>")
        self.root.bind_all("<KeyPress-space>", self._bosluk_bas)
        self.root.bind_all("<KeyRelease-space>", self._bosluk_birak)
        self.root.bind_all("<Escape>", lambda e: self.acil_dur())

    # ================================================================= Yardımcılar
    def durum_yaz(self, metin, renk="black"):
        self.durum.config(text=metin, fg=renk)

    def _sayi(self, anahtar):
        try:
            return int(self.spin[anahtar].get())
        except (ValueError, KeyError):
            return int(VARSAYILAN_AYARLAR[anahtar])

    def _zamanla(self, ms, fonk):
        self.zamanlayicilar.append(self.root.after(ms, fonk))

    def _zamanlayicilari_iptal(self):
        for z in self.zamanlayicilar:
            try:
                self.root.after_cancel(z)
            except Exception:
                pass
        self.zamanlayicilar = []

    def _wav_sec(self, degisken):
        yol = filedialog.askopenfilename(filetypes=[("WAV ses dosyası", "*.wav"), ("Tümü", "*.*")])
        if yol:
            degisken.set(yol)

    def _resim_sec(self):
        yol = filedialog.askopenfilename(filetypes=[("Resim", "*.jpg *.jpeg *.png *.bmp *.gif"), ("Tümü", "*.*")])
        if yol:
            self.sstv_resim.set(yol)

    def _kayit_klasoru_sec(self):
        yol = filedialog.askdirectory(initialdir=self.kayit_klasoru.get() or KLASOR)
        if yol:
            self.kayit_klasoru.set(yol)

    def _klasor_ac(self, yol):
        os.makedirs(yol, exist_ok=True)
        os.startfile(yol)

    # ================================================================= Ses aygıtları
    def aygitlari_yenile(self):
        try:
            self.cikis_listesi = sm.cikis_aygitlari()
            self.giris_listesi = sm.giris_aygitlari()
        except Exception as e:
            self.cikis_listesi = [(None, "Windows varsayılanı")]
            self.giris_listesi = [(None, "Windows varsayılanı")]
            self.durum_yaz(f"Ses aygıtları okunamadı: {e}", "red")
        self.cikis_combo["values"] = [ad for _, ad in self.cikis_listesi]
        self.giris_combo["values"] = [ad for _, ad in self.giris_listesi]
        # Aygıt sıra numaraları değişebildiği için ada göre geri bul
        self.cikis_combo.set(self.ayar["cikis_aygiti"] if self.ayar["cikis_aygiti"] in self.cikis_combo["values"]
                             else self.cikis_listesi[0][1])
        self.giris_combo.set(self.ayar["giris_aygiti"] if self.ayar["giris_aygiti"] in self.giris_combo["values"]
                             else self.giris_listesi[0][1])
        self._aygit_uygula()

    def _aygit_uygula(self):
        cikis = dict((ad, i) for i, ad in self.cikis_listesi)
        giris = dict((ad, i) for i, ad in self.giris_listesi)
        self.motor.cikis_aygiti = cikis.get(self.cikis_combo.get())
        self.motor.giris_aygiti = giris.get(self.giris_combo.get())

    # ================================================================= Port
    def refresh_ports(self):
        self.port_combo.set("")
        ports = serial.tools.list_ports.comports()
        port_list = [f"{p.device} - {p.description}" for p in ports]
        self.port_combo["values"] = port_list
        kayitli = [p for p in port_list if p.split(" - ")[0] == self.ayar["port"]]
        if kayitli:
            self.port_combo.set(kayitli[0])
        elif port_list:
            self.port_combo.current(0)

    def port_bagli(self):
        return self.telsiz_port is not None and self.telsiz_port.is_open

    def _oto_baglan(self):
        if not self.port_bagli() and self.port_combo.get().split(" - ")[0] == self.ayar["port"]:
            self.toggle_connection(sessiz=True)

    def _hat_yaz(self, tx):
        """PTT hattını (RTS/DTR) ayarlar; ters mantık seçiliyse seviyeyi çevirir."""
        seviye = (not tx) if self.ters_mantik.get() else tx
        hat = self.ptt_hatti.get()
        # Kullanılmayan hat her zaman düşük kalır
        self.telsiz_port.rts = seviye if "RTS" in hat else False
        self.telsiz_port.dtr = seviye if "DTR" in hat else False

    def _hat_degisti(self):
        if self.port_bagli():
            self._hat_yaz(self.is_transmitting)

    def toggle_connection(self, sessiz=False):
        if not self.port_bagli():
            secim = self.port_combo.get()
            if not secim:
                if not sessiz:
                    messagebox.showwarning("Uyarı", "Lütfen donanım listesinden bir port seçin!")
                return
            port_adi = secim.split(" - ")[0]
            try:
                # Portu açmadan önce hatları düşük ayarla: açılışta telsiz kısa süre TX'e geçmesin
                p = serial.Serial()
                p.port = port_adi
                p.rts = False
                p.dtr = False
                p.open()
                self.telsiz_port = p
                self._hat_yaz(False)
                self.ayar["port"] = port_adi
                self.btn_connect.config(text="Bağlantıyı Kes", fg="red")
                self.btn_ptt.config(state="normal", bg="green", activebackground="darkgreen")
                self.port_combo.config(state="disabled")
                self.btn_refresh.config(state="disabled")
                self.durum_yaz(f"{port_adi} bağlandı.", "green")
            except Exception as e:
                if sessiz:
                    self.durum_yaz(f"{port_adi} otomatik bağlanamadı: {e}", "red")
                else:
                    messagebox.showerror("Port Hatası", f"{port_adi} açılamadı.\nBaşka bir program kullanıyor olabilir.\n\nHata: {e}")
        else:
            self.acil_dur(mesaj=False)
            try:
                self._hat_yaz(False)
                self.telsiz_port.close()
            except Exception:
                pass
            self.telsiz_port = None
            self.is_transmitting = False
            self.btn_connect.config(text="Bağlan", fg="black")
            self.btn_ptt.config(state="disabled", bg="gray", text="MANDAL BAS (TX)")
            self.port_combo.config(state="readonly")
            self.btn_refresh.config(state="normal")
            self.durum_yaz("Bağlantı kesildi.", "gray")

    # ================================================================= PTT
    def ptt_ayarla(self, tx, kaynak="Manuel"):
        if not self.port_bagli() or tx == self.is_transmitting:
            return
        try:
            self._hat_yaz(tx)
        except Exception as e:
            self.durum_yaz(f"PTT hatası: {e}", "red")
            return
        self.is_transmitting = tx
        if tx:
            self.tx_baslangic = dt.datetime.now()
            self.tx_kaynak = kaynak
            self.btn_ptt.config(text="MANDAL BIRAK (RX)", bg="red", activebackground="darkred")
        else:
            self._tx_kaydet()
            self.btn_ptt.config(text="MANDAL BAS (TX)", bg="green", activebackground="darkgreen")

    def toggle_ptt(self):
        if self.gonderim or self.motor.mikrofon_acik():
            self.acil_dur(mesaj=False)
            return
        self.ptt_ayarla(not self.is_transmitting)

    def acil_dur(self, mesaj=True):
        """Tüm gönderimleri durdurur ve PTT'yi hemen bırakır."""
        self._zamanlayicilari_iptal()
        self.motor.dur()
        if self.motor.mikrofon_acik():
            self.motor.mikrofon_durdur()
        self.gonderim = None
        self.bosluk_basili = False
        self.btn_konus.config(text="🎤 Konuş (PTT + mikrofon)", bg="SystemButtonFace")
        self.ptt_ayarla(False)
        if mesaj:
            self.durum_yaz("Durduruldu, PTT bırakıldı.", "gray")

    def _bosluk_bas(self, e):
        if isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Spinbox, ttk.Combobox, tk.Text)):
            return
        if self.bosluk_basili or self.gonderim or not self.port_bagli():
            return "break"
        self.bosluk_basili = True
        self.ptt_ayarla(True, "Bas-konuş (boşluk)")
        if self.bosluk_mik.get():
            try:
                self.motor.mikrofon_baslat(self.mik_kazanc.get() / 100.0)
            except Exception as hata:
                self.durum_yaz(f"Mikrofon açılamadı: {hata}", "red")
        return "break"

    def _bosluk_birak(self, e):
        if not self.bosluk_basili:
            return
        self.bosluk_basili = False
        if self.motor.mikrofon_acik():
            self.motor.mikrofon_durdur()
        self.ptt_ayarla(False)
        return "break"

    # ================================================================= Gönderim
    def _tanitim_sesi(self):
        if self.tanitim_tipi.get() == "WAV":
            yol = self.tanitim_wav.get()
            if not yol or not os.path.exists(yol):
                raise ValueError("Tanıtım ses dosyası seçilmemiş veya bulunamadı.")
            return sm.wav_yukle(yol)
        cagri = self.cagri.get().strip()
        if not cagri:
            raise ValueError("Çağrı işareti girilmemiş.")
        return sm.cw(cagri, wpm=int(self.cw_wpm.get()), frekans=int(self.cw_frekans.get()),
                     seviye=self.seviye.get() / 100.0)

    def gonder(self, veri, aciklama, dongu=False, tanitim_eklenebilir=True):
        """Ses verisini (gerekirse PTT basarak) telsize gönderir."""
        if self.gonderim or self.motor.mikrofon_acik():
            self.acil_dur(mesaj=False)
        if tanitim_eklenebilir and self.tanitim_ekle.get() and not dongu:
            try:
                ara = np.zeros(int(sm.ORNEKLEME_HIZI * 0.5), dtype=np.float32)
                veri = np.concatenate([veri, ara, self._tanitim_sesi()])
                aciklama += " + tanıtım"
            except ValueError as e:
                self.durum_yaz(f"Tanıtım eklenemedi: {e}", "red")

        ptt_bizde = False
        gecikme = 0
        if self.oto_ptt.get() and self.port_bagli():
            if not self.is_transmitting:
                self.ptt_ayarla(True, aciklama)
                ptt_bizde = True
                gecikme = self._sayi("tx_gecikme_ms")
            etiket = "[TX]"
        else:
            etiket = "[sadece yerel çalma]"
        sure = None if dongu else len(veri) / sm.ORNEKLEME_HIZI
        self.gonderim = {"aciklama": aciklama, "ptt_bizde": ptt_bizde, "sure": sure}

        def cal():
            try:
                self.motor.cal(veri, dongu=dongu,
                               bitince=lambda: self.root.after(0, self._gonderim_bitti))
            except Exception as e:
                self.gonderim_durdur()
                messagebox.showerror("Ses Hatası", str(e))
                return
            self.durum_yaz(f"{aciklama} gönderiliyor... {etiket}",
                           "#b30000" if self.is_transmitting else "black")

        self._zamanla(gecikme, cal)

    def _gonderim_bitti(self):
        if self.gonderim:
            self.gonderim_durdur(mesaj="Gönderim tamamlandı.")

    def gonderim_durdur(self, mesaj="Gönderim durduruldu."):
        self._zamanlayicilari_iptal()
        self.motor.dur()
        g, self.gonderim = self.gonderim, None
        if g and g["ptt_bizde"]:
            self.root.after(self._sayi("tx_birakma_ms"), lambda: self.ptt_ayarla(False))
        if g:
            self.durum_yaz(mesaj, "gray")

    def ton_gonder(self):
        fr = self.secili_frekans.get()
        sure_metin = self.sure_combo.get()
        seviye = self.seviye.get() / 100.0
        if sure_metin == "Sürekli":
            self.gonder(sm.sinus(fr, 1.0, seviye), f"{fr} Hz sürekli ton", dongu=True)
        else:
            sure = float(sure_metin.split()[0])
            self.gonder(sm.sinus(fr, sure, seviye), f"{fr} Hz ton ({int(sure)} sn)")

    def tarama_gonder(self):
        seviye = self.seviye.get() / 100.0
        frekanslar = [fr for grup in TEST_TONLARI.values() for fr in grup]
        veri = np.concatenate([sm.sinus(fr, TARAMA_ADIM_SN, seviye) for fr in frekanslar])
        self.gonder(veri, "Tarama")
        gecikme = self._sayi("tx_gecikme_ms") if self.gonderim and self.gonderim["ptt_bizde"] else 0
        for i, fr in enumerate(frekanslar):
            self._zamanla(gecikme + int(i * TARAMA_ADIM_SN * 1000),
                          lambda i=i, fr=fr: self.durum_yaz(f"Tarama: {fr} Hz ({i + 1}/{len(frekanslar)})", "#b30000"))

    def iki_ton_gonder(self):
        sure_metin = self.sure_combo.get()
        seviye = self.seviye.get() / 100.0
        if sure_metin == "Sürekli":
            self.gonder(sm.iki_ton(700, 1900, 1.0, seviye), "İki ton 700+1900 Hz (sürekli)", dongu=True)
        else:
            sure = float(sure_metin.split()[0])
            self.gonder(sm.iki_ton(700, 1900, sure, seviye), f"İki ton 700+1900 Hz ({int(sure)} sn)")

    def tanitim_gonder(self):
        try:
            veri = self._tanitim_sesi()
        except Exception as e:
            messagebox.showwarning("Tanıtım", str(e))
            return
        self.gonder(veri, f"Tanıtım ({self.cagri.get().strip() or 'ses dosyası'})", tanitim_eklenebilir=False)

    def dtmf_gonder(self):
        try:
            veri = sm.dtmf(self.dtmf.get(), seviye=self.seviye.get() / 100.0)
        except ValueError as e:
            messagebox.showwarning("DTMF", str(e))
            return
        if len(veri) == 0:
            return
        self.gonder(veri, f"DTMF {self.dtmf.get()}", tanitim_eklenebilir=False)

    def dosya_gonder(self):
        yol = self.gonder_wav.get()
        if not yol or not os.path.exists(yol):
            messagebox.showwarning("Ses dosyası", "Lütfen bir WAV dosyası seçin.")
            return
        try:
            # %50 seviye = dosyanın kendi seviyesi; üstü yükseltir (kırpılarak)
            veri = np.clip(sm.wav_yukle(yol) * (self.seviye.get() / 50.0), -1.0, 1.0)
        except Exception as e:
            messagebox.showerror("Ses dosyası", f"Dosya okunamadı: {e}")
            return
        self.gonder(veri.astype(np.float32), f"Dosya: {os.path.basename(yol)}")

    def sstv_gonder(self):
        yol = self.sstv_resim.get()
        if not yol or not os.path.exists(yol):
            messagebox.showwarning("SSTV", "Lütfen bir resim seçin.")
            return
        mod = self.sstv_mod.get()
        metin = self.cagri.get().strip() if self.sstv_cagri.get() else None
        seviye = self.seviye.get() / 100.0
        self.durum_yaz(f"SSTV ({mod}) hazırlanıyor...", "black")

        def is_parcacigi():
            try:
                import sstv
                goruntu = sstv.goruntu_hazirla(yol, mod, metin)
                veri = sstv.kodla(goruntu, mod, sr=sm.ORNEKLEME_HIZI, seviye=seviye)
                self.root.after(0, lambda: self.gonder(veri, f"SSTV {mod} ({len(veri) // sm.ORNEKLEME_HIZI} sn)"))
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("SSTV", f"SSTV hazırlanamadı: {e}"))

        threading.Thread(target=is_parcacigi, daemon=True).start()

    # ================================================================= Mikrofon / Kayıt
    def konus_degistir(self):
        if self.motor.mikrofon_acik():
            self.motor.mikrofon_durdur()
            self.btn_konus.config(text="🎤 Konuş (PTT + mikrofon)", bg="SystemButtonFace")
            self.root.after(self._sayi("tx_birakma_ms"), lambda: self.ptt_ayarla(False))
            self.durum_yaz("Mikrofon kapatıldı.", "gray")
            return
        if self.gonderim:
            self.gonderim_durdur()
        if self.port_bagli():
            self.ptt_ayarla(True, "Mikrofon")
        try:
            self.motor.mikrofon_baslat(self.mik_kazanc.get() / 100.0)
        except Exception as e:
            self.ptt_ayarla(False)
            messagebox.showerror("Mikrofon", str(e))
            return
        self.btn_konus.config(text="■ Konuşmayı Bitir", bg="#ffb3b3")
        self.durum_yaz("Mikrofon aktarılıyor" + (" [TX]" if self.is_transmitting else " [sadece yerel]"), "#b30000")

    def kayit_degistir(self):
        if self.motor.kayit_acik():
            sure = self.motor.kayit_durdur()
            self.btn_kayit.config(text="● Kaydı Başlat")
            self.lbl_kayit.config(text=f"Kaydedildi ({sure_yaz(sure or 0)}): {os.path.basename(self._kayit_yolu)}")
            return
        klasor = self.kayit_klasoru.get() or os.path.join(KLASOR, "kayitlar")
        try:
            os.makedirs(klasor, exist_ok=True)
            self._kayit_yolu = os.path.join(klasor, dt.datetime.now().strftime("RX_%Y%m%d_%H%M%S.wav"))
            self.motor.kayit_baslat(self._kayit_yolu)
        except Exception as e:
            messagebox.showerror("Kayıt", f"Kayıt başlatılamadı: {e}")
            return
        self.btn_kayit.config(text="■ Kaydı Durdur")

    # ================================================================= TX kaydı
    def _tx_kaydet(self):
        if not self.tx_baslangic:
            return
        sure = (dt.datetime.now() - self.tx_baslangic).total_seconds()
        satir = [self.tx_baslangic.strftime("%Y-%m-%d %H:%M:%S"), f"{sure:.1f}", self.tx_kaynak]
        self.tx_baslangic = None
        try:
            yeni = not os.path.exists(TX_KAYIT_DOSYASI)
            with open(TX_KAYIT_DOSYASI, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f, delimiter=";")
                if yeni:
                    w.writerow(["baslangic", "sure_sn", "gonderim"])
                w.writerow(satir)
        except OSError as e:
            self.durum_yaz(f"TX kaydı yazılamadı: {e}", "red")
        self._tabloya_ekle(satir)

    def _tabloya_ekle(self, satir):
        self.tablo.insert("", 0, values=(satir[0], sure_yaz(float(satir[1])), satir[2]))
        bugun = dt.date.today().strftime("%Y-%m-%d")
        toplam = sum(float(self.tablo.set(i, "sure").split(":")[0]) * 60 + float(self.tablo.set(i, "sure").split(":")[1])
                     for i in self.tablo.get_children() if self.tablo.set(i, "zaman").startswith(bugun))
        adet = sum(1 for i in self.tablo.get_children() if self.tablo.set(i, "zaman").startswith(bugun))
        self.lbl_toplam.config(text=f"Bugün: {adet} gönderim, toplam TX süresi {sure_yaz(toplam)}   ·   Dosya: {TX_KAYIT_DOSYASI}")

    def _tx_kaydini_yukle(self):
        satirlar = []
        try:
            with open(TX_KAYIT_DOSYASI, newline="", encoding="utf-8-sig") as f:
                r = csv.reader(f, delimiter=";")
                next(r, None)
                satirlar = [s for s in r if len(s) == 3]
        except OSError:
            pass
        for s in satirlar[-500:]:
            try:
                self._tabloya_ekle(s)
            except ValueError:
                pass
        if not satirlar:
            self.lbl_toplam.config(text=f"Henüz gönderim yok.   ·   Dosya: {TX_KAYIT_DOSYASI}")

    # ================================================================= Zamanlayıcı döngüsü
    def _tik(self):
        # TX süresi ve TOT
        if self.is_transmitting and self.tx_baslangic:
            gecen = (dt.datetime.now() - self.tx_baslangic).total_seconds()
            tot = self._sayi("tot_sn")
            metin = f"TX {sure_yaz(gecen)}"
            if tot > 0:
                kalan = tot - gecen
                metin += f"  (TOT {sure_yaz(max(0, kalan))})"
                if kalan <= 0:
                    self.acil_dur(mesaj=False)
                    self.durum_yaz(f"Zaman aşımı! {tot} sn dolduğu için PTT otomatik bırakıldı.", "red")
                    self.root.bell()
            self.lbl_tx.config(text=metin, fg="red")
        else:
            self.lbl_tx.config(text="RX", fg="green")
        # Giriş seviye göstergesi
        try:
            sev = self.motor.seviye() if (self.motor.kayit_acik() or self.motor.mikrofon_acik()) else 0.0
        except Exception:
            sev = 0.0
        self.vu.delete("all")
        gen = int(160 * min(1.0, sev))
        renk = "#2ea043" if sev < 0.7 else ("#d29922" if sev < 0.95 else "#f85149")
        self.vu.create_rectangle(0, 0, gen, 14, fill=renk, width=0)
        if self.motor.kayit_acik():
            self.lbl_kayit.config(text="Kaydediliyor...", fg="#b30000")
        self.root.after(200, self._tik)

    # ================================================================= Ayarlar / kapanış
    def ayarlari_kaydet(self):
        self.ayar.update({
            "ptt_hatti": self.ptt_hatti.get(),
            "ters_mantik": self.ters_mantik.get(),
            "oto_baglan": self.oto_baglan.get(),
            "cikis_aygiti": self.cikis_combo.get(),
            "giris_aygiti": self.giris_combo.get(),
            "tot_sn": self._sayi("tot_sn"),
            "tx_gecikme_ms": self._sayi("tx_gecikme_ms"),
            "tx_birakma_ms": self._sayi("tx_birakma_ms"),
            "oto_ptt": self.oto_ptt.get(),
            "frekans": self.secili_frekans.get(),
            "sure": self.sure_combo.get(),
            "seviye": self.seviye.get(),
            "cagri_isareti": self.cagri.get().strip(),
            "cw_wpm": int(self.cw_wpm.get() or 18),
            "cw_frekans": int(self.cw_frekans.get() or 700),
            "tanitim_tipi": self.tanitim_tipi.get(),
            "tanitim_wav": self.tanitim_wav.get(),
            "tanitim_ekle": self.tanitim_ekle.get(),
            "mikrofon_kazanc": self.mik_kazanc.get(),
            "bosluk_mikrofon": self.bosluk_mik.get(),
            "kayit_klasoru": self.kayit_klasoru.get(),
            "sstv_mod": self.sstv_mod.get(),
            "sstv_cagri_yaz": self.sstv_cagri.get(),
            "dtmf": self.dtmf.get(),
        })
        try:
            with open(AYAR_DOSYASI, "w", encoding="utf-8") as f:
                json.dump(self.ayar, f, ensure_ascii=False, indent=2)
            self.durum_yaz("Ayarlar kaydedildi.", "gray")
        except OSError as e:
            self.durum_yaz(f"Ayarlar kaydedilemedi: {e}", "red")

    def on_closing(self):
        try:
            self.ayarlari_kaydet()
        except Exception:
            pass
        self.acil_dur(mesaj=False)
        if self.motor.kayit_acik():
            self.motor.kayit_durdur()
        self.motor.kapat()
        if self.port_bagli():
            try:
                self._hat_yaz(False)
            except Exception:
                pass
            self.telsiz_port.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = PTTControlApp(root)
    root.mainloop()
