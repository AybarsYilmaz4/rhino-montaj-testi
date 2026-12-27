#! python3
# -*- coding: utf-8 -*-
"""
Montaj Testi v1.0 (Rhino 8, Python 3)

Modeldeki kapalı katılar birbirinin içine giriyor mu? Bütün parça çiftlerine bakar, ortak hacmi mm³ olarak ölçer ve
modelin üstünde kırmızıyla gösterir. İstenirse seçilen parçaları adım adım döndürür ya da kaydırır, her konumda yeniden bakar.
Parçalara dokunmaz: Sonuçlar 'Montaj Testi' katmanına eklenir, tek bir Ctrl+Z hepsini geri alır.

Kurulum: kurulum.py bir kez çalıştırılır. Sonra komut satırına MontajTesti yazılır.

Yazar: Aybars Yılmaz (Claude Code ile birlikte geliştirildi). MIT lisansı.
"""
import ctypes
import json
import math
import os
import time
import traceback

try:
    import Rhino
    import scriptcontext as sc
    import System
    import Rhino.Geometry as rg
    import Eto.Drawing as drawing
    import Eto.Forms as forms
    IN_RHINO = True
except ImportError:
    IN_RHINO = False

ARAC, SURUM = "Montaj Testi", "1.0"
TOL = 0.001            # boolean toleransı (mm)
AG_PAYI = 0.1          # ağın yüzeyden sapabileceği pay; çizgiyle taramada bundan kısa örtüşme sayılmaz (mm)
DEGME = 1e-4           # sınır kutuları bundan az örtüşen çift atlanır (mm)
VARSAYILAN = {"esik_mm3": 0.02, "bilerek_siki": [], "hareketler": []}

# ---------------------------------------------------------------------------
# ORTAK YARDIMCILAR (yedi araçta da aynıdır; her araç tek başına çalışsın diye dosyanın içinde durur)
# ---------------------------------------------------------------------------

NOT_METNI = "Ön kontrol – mühendislik doğrulaması yerine geçmez."
IZ = "rhino_testi"                     # sonuç nesnelerine yazılan iz; testler bu nesneleri parça saymaz
KIRMIZI, YESIL, TURUNCU, GRI = (214, 64, 56), (46, 158, 91), (222, 138, 32), (128, 136, 144)


class Iptal(Exception):
    """Kullanıcı Esc'ye bastı ya da seçimi bıraktı."""


def sayi(v, hane=2):
    """Türkçe yazım: binlik nokta, ondalık virgül (1.123,57)"""
    return "{:,.{}f}".format(v, hane).translate({44: 46, 46: 44})


def csv_sayi(v, hane=2):
    """Excel'in sayı olarak okuması için binlik ayraçsız"""
    return "" if v is None else ("%.*f" % (hane, v)).replace(".", ",")


def sayi_oku(metin):
    """'0,02' de '0.02' de aynı sayıdır. İkisi birlikte geçerse sondaki ondalıktır."""
    m = metin.strip().replace(" ", "")
    if "," in m and "." in m:
        m = m.replace("." if m.rfind(",") > m.rfind(".") else ",", "")
    return float(m.replace(",", "."))


def binlik(n):
    return "{:,}".format(int(n)).replace(",", ".")


def buyuk(metin):
    """Türkçe büyük harf: i -> İ"""
    return metin.replace("i", "İ").replace("ı", "I").upper()


# --- dosyalar
def cikti_kok(belge):
    """Rapor ve ayar dosyalarının yolu (uzantısız): modelin yanı, olmazsa Belgeler\\RhinoTestleri"""
    if belge.Path:
        klasor, ad = os.path.split(os.path.splitext(belge.Path)[0])
        if os.access(klasor, os.W_OK):
            return os.path.join(klasor, ad)
    else:
        ad = "adsiz"
    klasor = os.path.join(System.Environment.GetFolderPath(System.Environment.SpecialFolder.MyDocuments), "RhinoTestleri")
    if not os.path.isdir(klasor):
        os.makedirs(klasor)
    return os.path.join(klasor, ad)


def json_oku(yol):
    if not os.path.isfile(yol):
        return {}
    try:
        with open(yol, encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except ValueError:
        print("Ayar dosyası okunamadı, varsayılan değerler kullanılıyor: " + yol)
        return {}


def json_yaz(yol, veri):
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)


def ayar_oku(belge, yol):
    """Modelin yanındaki ayar dosyası. Kaydedilmemiş belge, başka bir modelden kalan ayarı okumaz."""
    return json_oku(yol) if belge.Path or sc.sticky.get(IZ + yol) == belge.RuntimeSerialNumber else {}


def ayar_yaz(belge, yol, veri):
    json_yaz(yol, veri)
    sc.sticky[IZ + yol] = belge.RuntimeSerialNumber


def metin_yaz(yol, metin):
    with open(yol, "w", encoding="utf-8-sig") as f:
        f.write(metin + "\n")


def csv_yaz(yol, satirlar):
    """Türkçe Excel için: ';' ayraçlı, BOM'lu"""
    def hucre(v):
        v = str(v).replace(";", ",").replace("\r", " ").replace("\n", " ")
        return "'" + v if v[:1] in ("=", "@", "+") or v[:1] == "-" and not v[1:2].isdigit() else v     # parça adı formül sayılmasın
    with open(yol, "w", encoding="utf-8-sig", newline="") as f:
        f.write("".join(";".join(hucre(v) for v in s) + "\r\n" for s in satirlar))


# --- modeli okuma
def mm_carpani(belge):
    """Model birimi -> mm. Hesaplar hep mm ile yapılır."""
    return Rhino.RhinoMath.UnitScale(belge.ModelUnitSystem, Rhino.UnitSystem.Millimeters)


def birim_notu(belge):
    if belge.ModelUnitSystem == Rhino.UnitSystem.Millimeters:
        return ""
    return "Model birimi mm değil (%s); ölçüler hesapta mm'ye çevrilir." % belge.GetUnitSystemName(True, False, True, True)


def bizim(nesne):
    return bool(nesne.Attributes.GetUserString(IZ))


def gorunen_nesneler(belge):
    a = Rhino.DocObjects.ObjectEnumeratorSettings()
    a.HiddenObjects, a.LockedObjects, a.DeletedObjects = False, True, False
    return [n for n in belge.Objects.GetObjectList(a) if n.Visible and belge.Layers[n.Attributes.LayerIndex].IsVisible and not bizim(n)]


TUR_ADI = {"Curve": "eğri", "Point": "nokta", "PointSet": "nokta bulutu", "Annotation": "yazı ya da ölçü", "TextDot": "etiket", "Mesh": "ağ (mesh)",
           "Surface": "açık yüzey", "Brep": "açık yüzey", "Extrusion": "açık yüzey", "SubD": "açık yüzey", "Hatch": "tarama", "Light": "ışık"}


class Parca(object):
    """Modeldeki bir kapalı katı. brep mm cinsindendir."""

    def __init__(self, ad, katman, kimlik, brep):
        self.ad, self.katman, self.kimlik, self.brep = ad, katman, kimlik, brep


def parcalari_oku(belge, yalniz=None):
    """Görünen kapalı katılar -> [Parca], {atlanan tür: sayı}. Bloklar parçalarına açılır."""
    c = mm_carpani(belge)
    olcek = rg.Transform.Scale(rg.Point3d.Origin, c)
    liste, atlanan, sayac = [], {}, {}

    def ekle(nesne, donusum, kimlik):
        g = nesne.Geometry
        katman = belge.Layers[nesne.Attributes.LayerIndex].Name
        b = g.DuplicateBrep() if isinstance(g, rg.Brep) else g.ToBrep() if isinstance(g, (rg.Extrusion, rg.SubD)) else None
        if b is None or not b.IsSolid:
            tur = TUR_ADI.get(str(g.ObjectType), str(g.ObjectType))
            atlanan[tur] = atlanan.get(tur, 0) + 1
            return
        if donusum is not None:
            b.Transform(donusum)
        if c != 1.0:
            b.Transform(olcek)
        if b.SolidOrientation == rg.BrepSolidOrientation.Inward:
            b.Flip()
        ad = nesne.Attributes.Name or katman
        sayac[ad] = sayac.get(ad, 0) + 1
        liste.append(Parca(ad if sayac[ad] == 1 else "%s (%d)" % (ad, sayac[ad]), katman, kimlik, b))

    def gez(nesne, donusum, kimlik):
        if isinstance(nesne, Rhino.DocObjects.InstanceObject):
            t = nesne.InstanceXform if donusum is None else donusum * nesne.InstanceXform
            for alt in nesne.InstanceDefinition.GetObjects():
                gez(alt, t, kimlik)
        else:
            ekle(nesne, donusum, kimlik)
    for nesne in gorunen_nesneler(belge):
        if yalniz is None or str(nesne.Id) in yalniz:
            gez(nesne, None, str(nesne.Id))
    return liste, atlanan


def uyar(ad, kalip):
    """Parça adı kalıba uyuyor mu? 'Vida' kalıbı 'Vida' ve 'Vida (2)' adlarına uyar; * ve ? kullanılabilir."""
    from fnmatch import fnmatchcase
    kok = ad.split(" (")[0]
    return kalip in (ad, kok) or fnmatchcase(ad, kalip) or fnmatchcase(kok, kalip)


def secilen_parcalar(kimlikler):
    """Seçilen nesnelerdeki kapalı katılar -> (adlar, kimlikler), aynı sırada"""
    P = [p for p in parcalari_oku(sc.doc)[0] if p.kimlik in kimlikler]
    if not P:
        mesaj("Seçimde kapalı katı yok.")
        raise Iptal()
    return [p.ad for p in P], [p.kimlik for p in P]


def hareketliler(parcalar, t):
    """Harekete katılan parçalar -> (sıra numaraları, modelde olmayan adlar). Kimliğiyle, parça yeniden çizildiyse adıyla tanınır."""
    oynar, eksik = set(), []
    kimlikler = t.get("kimlikler") or [None] * len(t["parcalar"])
    for ad, k in zip(t["parcalar"], kimlikler):
        b = set(i for i, p in enumerate(parcalar) if p.kimlik == k) or set(i for i, p in enumerate(parcalar) if uyar(p.ad, ad))
        oynar |= b
        if not b:
            eksik.append(ad)
    return sorted(oynar), eksik


def eksik_notu(eksik):
    return "Harekette adı geçen parça modelde yok: %s. Hesap kalan parçalarla yapılır." % ", ".join(eksik)


def atlanan_metni(atlanan):
    return ", ".join("%d %s" % (n, t) for t, n in sorted(atlanan.items(), key=lambda q: -q[1]))


# --- sonuçları modele yazma
def isaretleri_sil(belge, arac):
    """Bu aracın önceki sonuç nesnelerini ve boş kalan katmanlarını siler."""
    a = Rhino.DocObjects.ObjectEnumeratorSettings()
    a.HiddenObjects = a.LockedObjects = True
    for n in [n for n in belge.Objects.GetObjectList(a) if n.Attributes.GetUserString(IZ) == arac]:
        belge.Objects.Delete(n, True, True)
    for l in sorted((l for l in belge.Layers if not l.IsDeleted and l.GetUserString(IZ) == arac), key=lambda l: -l.FullPath.count("::")):
        if not belge.Objects.FindByLayer(l) and l.Index != belge.Layers.CurrentLayerIndex:
            belge.Layers.Purge(l.Index, True)


class Cizici(object):
    """Sonuçları 'Araç adı::alt katman' düzeninde, tek geri alma adımıyla modele ekler. Ölçüler mm gelir."""

    def __init__(self, belge, arac):
        self.belge, self.arac, self.kimlikler = belge, arac, []
        self.geri = rg.Transform.Scale(rg.Point3d.Origin, 1.0 / mm_carpani(belge))

    def __enter__(self):
        self.kayit = self.belge.BeginUndoRecord(self.arac)
        self.belge.Views.RedrawEnabled = False
        isaretleri_sil(self.belge, self.arac)
        self.ust, self.alt = None, {}
        return self

    def __exit__(self, *_):
        self.belge.Views.RedrawEnabled = True
        self.belge.EndUndoRecord(self.kayit)
        self.belge.Views.Redraw()

    def _katman(self, ad, ust, renk):
        yol = ad if ust is None else ust.FullPath + "::" + ad
        i = self.belge.Layers.FindByFullPath(yol, -1)
        if i < 0:
            l = Rhino.DocObjects.Layer()
            l.Name, l.Color = ad, System.Drawing.Color.FromArgb(*renk)
            if ust is not None:
                l.ParentLayerId = ust.Id
            l.SetUserString(IZ, self.arac)
            i = self.belge.Layers.Add(l)
        return self.belge.Layers[i]

    def ekle(self, geometri, katman, ad, renk):
        self.ust = self.ust or self._katman(self.arac, None, GRI)
        if katman not in self.alt:
            self.alt[katman] = self._katman(katman, self.ust, renk)
        oz = Rhino.DocObjects.ObjectAttributes()
        oz.LayerIndex, oz.Name = self.alt[katman].Index, ad
        oz.ObjectColor = System.Drawing.Color.FromArgb(*renk)
        oz.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
        oz.SetUserString(IZ, self.arac)
        if isinstance(geometri, rg.Point3d):
            geometri = rg.Point(geometri)
        g = geometri.Duplicate()
        g.Transform(self.geri)
        k = self.belge.Objects.Add(g, oz)
        if str(k) != "00000000-0000-0000-0000-000000000000":
            self.kimlikler.append(k)
        return k

    def etiket(self, metin, nokta, renk, katman="Etiket"):
        d = rg.TextDot(metin, nokta)
        d.FontHeight = 13
        return self.ekle(d, katman, metin, renk)


# --- Rhino'da seçim (pencere kapalıyken, komut satırından)
def nesne_sec(istek, en_az=1, secili=None):
    """Kullanıcıya nesne seçtirir -> [nesne kimliği]. Esc'de Iptal."""
    belge = sc.doc
    belge.Objects.UnselectAll()
    for k in secili or []:
        belge.Objects.Select(System.Guid(k))
    g = Rhino.Input.Custom.GetObject()
    g.SetCommandPrompt(istek)
    g.GeometryFilter = (Rhino.DocObjects.ObjectType.Brep | Rhino.DocObjects.ObjectType.Extrusion | Rhino.DocObjects.ObjectType.SubD
                        | Rhino.DocObjects.ObjectType.InstanceReference)
    g.SubObjectSelect = False
    g.GroupSelect = True
    g.EnablePreSelect(bool(secili), True)
    g.EnableUnselectObjectsOnExit(True)
    g.DeselectAllBeforePostSelect = False
    g.GetMultiple(en_az, 0)
    if g.CommandResult() != Rhino.Commands.Result.Success:
        raise Iptal()
    k = [str(g.Object(i).ObjectId) for i in range(g.ObjectCount)]
    belge.Objects.UnselectAll()
    belge.Views.Redraw()
    return k


def nokta_sec(istek, taban=None, bos_olur=False):
    """Kullanıcıya nokta seçtirir -> (x, y, z) mm. bos_olur ise Enter'da None döner."""
    c = mm_carpani(sc.doc)
    g = Rhino.Input.Custom.GetPoint()
    g.SetCommandPrompt(istek)
    if taban is not None:
        p = rg.Point3d(*[v / c for v in taban])
        g.SetBasePoint(p, True)
        g.DrawLineFromPoint(p, True)
    g.AcceptNothing(bos_olur)
    r = g.Get()
    if r == Rhino.Input.GetResult.Nothing and bos_olur:
        return None
    if g.CommandResult() != Rhino.Commands.Result.Success:
        raise Iptal()
    p = g.Point()
    return (p.X * c, p.Y * c, p.Z * c)


# --- uzun işler
def esc_basildi():
    """Rhino öndeyken Esc'ye basıldı mı? Script komut olarak çalışırken Rhino'nun Esc olayı gelmediği için tuşa doğrudan bakılır."""
    if os.name != "nt":
        return False
    u, surec_no = ctypes.windll.user32, ctypes.c_ulong()
    basildi = u.GetAsyncKeyState(27) & 0x8001          # basılı ya da son bakıştan beri basılmış
    u.GetWindowThreadProcessId(ctypes.c_void_p(u.GetForegroundWindow()), ctypes.byref(surec_no))
    return bool(basildi) and surec_no.value == os.getpid()


class Ilerleme(object):
    """Komut satırında ve durum çubuğunda ilerleme gösterir, Esc'ye basılınca işi keser."""

    def __init__(self, metin, toplam):
        self.metin, self.toplam, self.kes, self.son, self.yer = metin, max(1, int(toplam)), False, 0.0, 0
        self.ek, self.yazi = "", None      # ek: yüzde yerine yazılacak bilgi

    def _yaz(self, i):
        Rhino.UI.StatusBar.UpdateProgressMeter(int(i), True)
        # Rhino durum çubuğundaki göstergeyi dar pencerede çizmiyor; komut satırı her zaman görünür
        yazi = "%s: %s. Durdurmak için Esc" % (self.metin, self.ek or "%%%d" % (100 * i // self.toplam))
        if yazi != self.yazi:
            self.yazi = yazi
            Rhino.RhinoApp.SetCommandPrompt(yazi)
        Rhino.RhinoApp.Wait()

    def _esc(self, gonderen, e):
        self.kes = True

    def __enter__(self):
        Rhino.RhinoApp.EscapeKeyPressed += self._esc
        esc_basildi()                      # önceden basılmış Esc sayılmaz
        Rhino.UI.StatusBar.ShowProgressMeter(0, self.toplam, self.metin, True, True)
        self.onceki = Rhino.RhinoApp.CommandPrompt
        self._yaz(0)
        return self

    def __call__(self, i):
        if time.time() - self.son > 0.1 or i >= self.toplam:
            self.son = time.time()
            self.kes = esc_basildi() or self.kes
            self._yaz(min(i, self.toplam))
        if self.kes:
            t = time.time()
            while os.name == "nt" and ctypes.windll.user32.GetAsyncKeyState(27) & 0x8000 and time.time() - t < 3:
                time.sleep(0.02)           # tuş bırakılmadan dönülürse aynı Esc sıradaki pencereyi de kapatır
            Rhino.RhinoApp.Wait()
            raise Iptal()

    def __exit__(self, *_):
        Rhino.RhinoApp.EscapeKeyPressed -= self._esc
        Rhino.UI.StatusBar.HideProgressMeter()
        Rhino.RhinoApp.SetCommandPrompt(self.onceki)


# --- pencere parçaları (Eto). Python 3'te metin kendiliğinden etikete dönüşmez, o yüzden elle çevrilir.
if IN_RHINO:
    from Rhino.UI import EtoExtensions, RhinoEtoApp

    def renk_ver(rgb):
        return drawing.Color.FromArgb(*rgb)

    def etiket(metin="", kalin=False, boy=None, renk=None, en=None):
        l = forms.Label()
        l.Text = metin
        l.VerticalAlignment = forms.VerticalAlignment.Center
        if kalin or boy:
            l.Font = drawing.Font(l.Font.Family, boy or l.Font.Size, drawing.FontStyle.Bold if kalin else getattr(drawing.FontStyle, "None"))
        if renk:
            l.TextColor = renk_ver(renk)
        if en:                             # satır kaydıran etikette Eto boyu tek satır sanar, bu yüzden boy ölçülüp verilir
            l.Width, l.Wrap = en, forms.WrapMode.Word
            l.Height = int(math.ceil(l.Font.MeasureString(metin).Width * 1.06 / en)) * int(math.ceil(l.Font.LineHeight * 1.25)) + 6
        return l

    class SayiKutusu(object):
        """Virgülü de noktayı da ondalık kabul eden sayı kutusu. Yukarı ve aşağı ok tuşları değeri artırır, azaltır."""

        def __init__(self, deger, en_az, en_cok, hane, artis, en):
            self.en_az, self.en_cok, self.hane, self.artis, self.son, self.islem = float(en_az), float(en_cok), hane, float(artis), float(deger), None
            self.kutu = forms.TextBox()
            self.kutu.Width, self.kutu.TextAlignment = en, forms.TextAlignment.Right
            self.Value = deger
            self.kutu.LostFocus += lambda s, e: setattr(self, "Value", self.Value)
            self.kutu.TextChanged += lambda s, e: self.islem() if self.islem else None
            self.kutu.KeyDown += self._tus

        def _tus(self, gonderen, e):
            yon = {forms.Keys.Up: 1, forms.Keys.Down: -1}.get(e.Key)
            if yon:
                self.Value, e.Handled = self.Value + yon * self.artis, True

        @property
        def Value(self):
            try:
                self.son = min(self.en_cok, max(self.en_az, sayi_oku(self.kutu.Text)))
            except ValueError:
                pass                       # anlaşılmayan yazıda son geçerli değer kalır
            return self.son

        @Value.setter
        def Value(self, v):
            m = "%.*f" % (self.hane, min(self.en_cok, max(self.en_az, float(v))))
            self.kutu.Text = (m.rstrip("0").rstrip(".") if "." in m else m).replace(".", ",")

        @property
        def Enabled(self):
            return self.kutu.Enabled

        @Enabled.setter
        def Enabled(self, v):
            self.kutu.Enabled = v

    def sayi_kutusu(deger, en_az, en_cok, hane=0, artis=1.0, en=80):
        return SayiKutusu(deger, en_az, en_cok, hane, artis, en)

    def denetim(p):
        return etiket(p) if isinstance(p, str) else getattr(p, "kutu", p)

    def acilir(secenekler, secili=0, en=None):
        d = forms.DropDown()
        d.DataStore = [str(s) for s in secenekler]
        d.SelectedIndex = secili
        if en:
            d.Width = en
        return d

    def isaret_kutusu(metin, acik):
        k = forms.CheckBox()
        k.Text, k.Checked = metin, bool(acik)
        return k

    def metin_kutusu(metin, en=None):
        t = forms.TextBox()
        t.Text = metin or ""
        if en:
            t.Width = en
        return t

    def dugme(metin, islem, en=None):
        b = forms.Button()
        b.Text = metin
        b.Click += lambda s, e: islem()
        b.Width = en or max(90, 7 * len(metin) + 30)
        return b

    def satir(*parcalar):
        """Yan yana dizer; None esneyen boşluktur."""
        l = forms.StackLayout()
        l.Orientation, l.Spacing, l.VerticalContentAlignment = forms.Orientation.Horizontal, 6, forms.VerticalAlignment.Center
        for p in parcalar:
            if p is None:
                l.Items.Add(forms.StackLayoutItem(None, True))
            else:
                l.Items.Add(forms.StackLayoutItem(denetim(p)))
        return l

    def grup(baslik, satirlar):
        l = forms.DynamicLayout()
        l.Spacing = drawing.Size(8, 6)
        for s in satirlar:
            if isinstance(s, tuple):
                l.AddRow(*[denetim(p) for p in s])
            else:
                l.AddSeparateRow(denetim(s))
        g = forms.GroupBox()
        g.Text, g.Padding, g.Content = baslik, drawing.Padding(10, 8), l
        return g

    def tablo(sutunlar, satirlar, boy, secilince=None):
        """sutunlar: [(başlık, genişlik)], satirlar: [[metin, ...]]"""
        t = forms.GridView()
        t.Height, t.Width, t.GridLines = boy, sum(en for _, en in sutunlar) + 26, forms.GridLines.Horizontal
        for i, (baslik, en) in enumerate(sutunlar):
            s = forms.GridColumn()
            s.HeaderText, s.Width, s.DataCell, s.Resizable = baslik, en, forms.TextBoxCell(i), True
            t.Columns.Add(s)
        tablo_doldur(t, satirlar)
        if secilince:
            t.SelectionChanged += lambda s, e: secilince(t.SelectedRow) if t.SelectedRow >= 0 else None
        return t

    def tablo_doldur(t, satirlar):
        v = System.Collections.Generic.List[System.Object]()
        for s in satirlar:
            v.Add(forms.GridItem(System.Array[System.Object]([str(q) for q in s])))
        t.DataStore = v

    def mesaj(metin, baslik=None):
        forms.MessageBox.Show(RhinoEtoApp.MainWindowForDocument(sc.doc), metin, baslik or ARAC, forms.MessageBoxType.Information)

    class Pencere(object):
        """Açıkken model döndürülebilen pencere. Bir düğme bitir('...') der, goster() o metni döndürür.

        Eto penceresi türetilmez, içeride tutulur: Python 3'te iki kat türetilen .NET sınıfında Close(True) kayboluyor.
        """
        konum = None

        def __init__(self, baslik, sagda=False):
            self.dlg = forms.Dialog[bool]()
            self.dlg.Title, self.dlg.Padding, self.dlg.Resizable = baslik, drawing.Padding(12), False
            self.sonuc, self.sagda, self.odak = "iptal", sagda, None

        def yerlestir(self, satirlar, dugmeler, varsayilan, iptal):
            """dugmeler: soldan sağa düğmeler (None esneyen boşluk)"""
            l = forms.DynamicLayout()
            l.Spacing = drawing.Size(8, 8)
            for s in satirlar:
                l.AddRow(s)
            l.AddRow(satir(*dugmeler))
            self.dlg.Content, self.dlg.DefaultButton, self.dlg.AbortButton = l, varsayilan, iptal

        def bitir(self, sonuc):
            self.sonuc = sonuc
            self.dlg.Close(True)

        def _acilinca(self, gonderen, e):
            if self.sagda:
                p = RhinoEtoApp.MainWindowForDocument(sc.doc).Bounds
                self.dlg.Location = drawing.Point(int(max(p.X, p.Right - self.dlg.Width - 30)), int(p.Y + 150))
            elif type(self).konum is not None:
                self.dlg.Location = type(self).konum
            denetim(self.odak or self.dlg.DefaultButton).Focus()       # Enter ana düğmeye gitsin

        def goster(self):
            EtoExtensions.UseRhinoStyle(self.dlg)
            self.dlg.Shown += self._acilinca
            EtoExtensions.ShowSemiModal(self.dlg, sc.doc, RhinoEtoApp.MainWindowForDocument(sc.doc))
            type(self).konum = self.dlg.Location
            return self.sonuc


# --- görünüş
class Saydam(object):
    """Sonuç penceresi açıkken parçaları saydam gösterir, kapanınca eski görünüşe döner."""

    def __init__(self, belge):
        self.belge, self.eski = belge, {}
        self.kamera = [(v.ActiveViewport, Rhino.DocObjects.ViewportInfo(v.ActiveViewport)) for v in belge.Views]

    def kamerayi_geri_al(self):
        for vp, k in self.kamera:
            vp.SetViewProjection(k, True)
        self.belge.Views.Redraw()

    def ac(self, acik=True):
        for v in self.belge.Views:
            vp = v.ActiveViewport
            if acik:
                self.eski.setdefault(vp.Id, vp.DisplayMode)
                m = Rhino.Display.DisplayModeDescription.GetDisplayMode(Rhino.Display.DisplayModeDescription.GhostedId)
                if m is not None:
                    vp.DisplayMode = m
            elif vp.Id in self.eski:
                vp.DisplayMode = self.eski.pop(vp.Id)
        self.belge.Views.Redraw()


def yaklas(belge, kutu, pay=2.5):
    """Bütün görünüşleri mm cinsinden verilen kutuya yaklaştırır."""
    if not kutu.IsValid:
        return
    k = rg.BoundingBox(kutu.Min, kutu.Max)
    if pay:                                # pay 0 ise kutunun kendisi ekrana sığdırılır
        r = max(k.Diagonal.Length * pay / 2.0, 1.0)
        k = rg.BoundingBox(k.Center - rg.Vector3d(r, r, r), k.Center + rg.Vector3d(r, r, r))
    k.Transform(rg.Transform.Scale(rg.Point3d.Origin, 1.0 / mm_carpani(belge)))
    for v in belge.Views:
        v.ActiveViewport.ZoomBoundingBox(k)
    belge.Views.Redraw()


def hata_goster():
    """Beklenmeyen hatayı komut satırına ve bir pencereye yazar; model olduğu gibi kalır."""
    h = traceback.format_exc()
    print(h)
    mesaj("Beklenmeyen bir hata oldu, model değiştirilmedi.\n\n%s\n\nAyrıntı komut geçmişinde (F2)." % h.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# 1) HESAP
# ---------------------------------------------------------------------------

def hacim(b):
    v = rg.VolumeMassProperties.Compute(b)
    return abs(v.Volume) if v else 0.0


def yuzey_noktalari(b, en_cok=12):
    """Katının üstünden örnek noktalar: köşeler ve kenar ortaları"""
    p = [k.Location for k in b.Vertices] + [k.PointAt(k.Domain.Mid) for k in b.Edges]
    return p[::max(1, len(p) // en_cok)]


def icinde_mi(a, b):
    """a, b'nin içinde mi? Yüzeyleri kesişmeyen iki katı için kullanılır."""
    p = yuzey_noktalari(a)
    return bool(p) and sum(b.IsPointInside(q, TOL, True) for q in p) > len(p) / 2.0


def orneklemeyle(a, b, n=16):
    """Son çare: ortak bölgeyi n x n x n noktayla tarar, yaklaşık hacim verir."""
    k = rg.BoundingBox.Intersection(a.GetBoundingBox(True), b.GetBoundingBox(True))
    d = k.Max - k.Min
    ic = 0
    for i in range(n):
        for j in range(n):
            for m in range(n):
                p = rg.Point3d(k.Min.X + d.X * (i + 0.5) / n, k.Min.Y + d.Y * (j + 0.5) / n, k.Min.Z + d.Z * (m + 0.5) / n)
                ic += a.IsPointInside(p, TOL, True) and b.IsPointInside(p, TOL, True)
    return ic / float(n ** 3) * d.X * d.Y * d.Z


def ag(b):
    """Katının tek parça ağı (çizgiyle tarama için)"""
    m = rg.Mesh()
    for q in rg.Mesh.CreateFromBrep(b, rg.MeshingParameters.FastRenderMesh) or []:
        m.Append(q)
    return m


def dolu_araliklar(m, p, yon, boy):
    """p noktasından geçen çizginin ağın içinde kalan aralıkları. Kenara denk gelip tek sayıda kesen çizgi atlanır."""
    t = []
    for q in rg.Intersect.Intersection.MeshLine(m, rg.Line(p, p + yon * boy)) or []:
        t.append((q - p) * yon)
    t.sort()
    t = [v for i, v in enumerate(t) if i == 0 or v - t[i - 1] > 1e-6]
    return list(zip(t[::2], t[1::2])) if len(t) % 2 == 0 else []


def cizgiyle_ortusme(ma, mb, n=9):
    """Sınır kutularının ortak bölgesinden üç yönde n x n çizgi geçirir; iki ağın da içinde kalan en uzun parçayı verir (mm)."""
    ka, kb = ma.GetBoundingBox(True), mb.GetBoundingBox(True)
    k, u = rg.BoundingBox.Intersection(ka, kb), rg.BoundingBox.Union(ka, kb)
    alt, d, taban, boy = (k.Min.X, k.Min.Y, k.Min.Z), k.Max - k.Min, (u.Min.X, u.Min.Y, u.Min.Z), u.Diagonal.Length + 2
    d, en = (d.X, d.Y, d.Z), 0.0
    for e in range(3):
        yon = rg.Vector3d(*[1.0 if q == e else 0.0 for q in range(3)])
        for i in range(n):
            for j in range(n):
                pay, p = [(i + 0.4637) / n, (j + 0.5279) / n], [0.0] * 3      # kenarlara denk gelmesin diye ortadan kaçık
                for q in range(3):
                    p[q] = taban[q] - 1.0 if q == e else alt[q] + d[q] * pay.pop()
                p = rg.Point3d(*p)
                A = dolu_araliklar(ma, p, yon, boy)
                for b0, b1 in dolu_araliklar(mb, p, yon, boy) if A else []:
                    for a0, a1 in A:
                        en = max(en, min(a1, b1) - max(a0, b0))
    return en


def ortak_hacim(a, b, aglar=None):
    """İki katının ortak hacmi (mm³), bulunma yolu ve ortak bölgenin katıları.

    Brep.CreateBooleanIntersection üç ayrı cevap verir:
      dolu liste  ortak hacim hesaplandı
      boş liste   yüzeyler kesişmiyor: Parçalar ya ayrıdır ya da biri ötekinin TAMAMEN içindedir
      None        yüzler üst üste: Parçalar birbirine değiyor olabilir, aynı parçanın iki kopyası da olabilir
    Son ikisini "çakışma yok" saymak, gövdenin içinde kalmış bir parçayı ya da üst üste iki kopyayı gözden kaçırır.
    aglar: iki katının hazır ağını veren işlev (hareket boyunca ağ yeniden kurulmasın diye)
    """
    r = rg.Brep.CreateBooleanIntersection(a, b, TOL)
    if r is not None and len(r) > 0 and all(q.IsSolid for q in r):
        return sum(hacim(q) for q in r), "kesişiyor", list(r)
    if r is not None and len(r) == 0:
        for ic, dis in ((a, b), (b, a)):
            if icinde_mi(ic, dis):
                return hacim(ic), "tamamen içinde", [ic.DuplicateBrep()]
        return 0.0, "ayrı", []
    u = rg.Brep.CreateBooleanUnion([a, b], TOL)
    va, vb = hacim(a), hacim(b)
    if u and all(q.IsValid for q in u):
        v = va + vb - sum(hacim(q) for q in u)
        if v <= 1e-6 * (va + vb) + 1e-3:
            if len(u) == 1:                                                  # tek katıya birleşti, hacim eksilmedi
                return 0.0, "değiyor", []
            if cizgiyle_ortusme(*(aglar() if aglar else (ag(a), ag(b)))) < AG_PAYI:      # birleşim sessizce başarısız olmuş olabilir
                return 0.0, "değiyor", []
    v = orneklemeyle(a, b)
    if v > 0:
        k = rg.BoundingBox.Intersection(a.GetBoundingBox(True), b.GetBoundingBox(True))
        return v, "yaklaşık hacim", [rg.Brep.CreateFromBox(k)]
    return 0.0, "değiyor", []


def adimlar(t):
    n = int(math.floor((t["son"] - t["bas"]) / float(t["adim"]) + 1e-9)) + 1
    return [t["bas"] + i * t["adim"] for i in range(max(1, n))]


def donusum(t, deger):
    """Hareketin 'deger' konumundaki dönüşümü (mm)"""
    eksen = rg.Vector3d(*[float(v) for v in t.get("eksen", (0, 0, 1))])
    eksen.Unitize()
    if t["tur"] == "don":
        return rg.Transform.Rotation(math.radians(deger), eksen, rg.Point3d(*[float(v) for v in t.get("merkez", (0, 0, 0))]))
    return rg.Transform.Translation(eksen * float(deger))


def araliklar(degerler, adim):
    """[160, 165, 170, 200] -> '160–170, 200'"""
    grup = []
    for d in degerler:
        if grup and d - grup[-1][1] <= adim * 1.001:
            grup[-1][1] = d
        else:
            grup.append([d, d])
    return ", ".join("%g" % a if a == b else "%g–%g" % (a, b) for a, b in grup)


class Test(object):
    """Bütün bulguları toplar. Bilerek sıkı geçen çiftler sonradan ayrıldığı için liste değişince hesap yinelenmez."""

    def __init__(self, parcalar, ayar, ilerle=lambda i: None):
        self.parcalar, self.ayar = parcalar, dict(VARSAYILAN, **ayar)
        self.cift = self.hesaplanan = 0
        t0, n = time.time(), len(parcalar)
        self.duran = []                                    # [(a, b, mm3, yol, katılar)]
        kutu = [p.brep.GetBoundingBox(True) for p in parcalar]
        self._ag = {}
        for i in range(n):
            for j in range(i + 1, n):
                self.cift += 1
                b = self._dene(parcalar[i].brep, parcalar[j].brep, kutu[i], kutu[j], lambda: (self._agi(i), self._agi(j)))
                if b:
                    self.duran.append((parcalar[i], parcalar[j]) + b)
            ilerle(100.0 * (i + 1) / n)
        self.hareketler, self.eksik = [], []               # [(ayar, adımlar, {(a, b): [(konum, mm3)]})], modelde olmayan parçalar
        for no, t in enumerate(self.ayar["hareketler"]):
            oynar, eksik = hareketliler(parcalar, t)
            sabit = [i for i in range(n) if i not in oynar]
            if not oynar or not sabit:
                raise ValueError("'%s' hareketinde %s. Hareketi sil ya da parçaları yeniden seç." % (
                    t["ad"], "oynayan parça modelde yok (%s)" % ", ".join(eksik) if not oynar else "duran parça kalmadı"))
            self.eksik += [ad for ad in eksik if ad not in self.eksik]
            degerler, bulunan = adimlar(t), {}
            for sira, d in enumerate(degerler):
                x = donusum(t, d)
                for i in oynar:
                    k = parcalar[i].brep.DuplicateBrep()
                    k.Transform(x)
                    kk = k.GetBoundingBox(True)
                    for j in sabit:
                        b = self._dene(k, parcalar[j].brep, kk, kutu[j], lambda: (self._agi(i, x), self._agi(j)))
                        if b:
                            bulunan.setdefault((i, j), []).append((d, b[0]))
                ilerle(100.0 * (no + 1 + (sira + 1.0) / len(degerler)))
            self.hareketler.append((t, degerler, bulunan))
        self.sure = time.time() - t0

    def _agi(self, i, x=None):
        if i not in self._ag:
            self._ag[i] = ag(self.parcalar[i].brep)
        if x is None:
            return self._ag[i]
        m = self._ag[i].DuplicateMesh()
        m.Transform(x)
        return m

    def _dene(self, a, b, ka, kb, aglar):
        k = rg.BoundingBox.Intersection(ka, kb)
        if not k.IsValid or min(k.Max.X - k.Min.X, k.Max.Y - k.Min.Y, k.Max.Z - k.Min.Z) < DEGME:
            return None
        self.hesaplanan += 1
        v, yol, katilar = ortak_hacim(a, b, aglar)
        return (round(v, 3), yol, katilar) if v > self.ayar["esik_mm3"] else None

    def bilerek(self, a, b):
        return any((uyar(a.ad, p) and uyar(b.ad, q)) or (uyar(a.ad, q) and uyar(b.ad, p)) for p, q in self.ayar["bilerek_siki"])

    def konumda(self, t, i, j, d):
        """Hareketli i parçasının d konumunda j ile ortak katıları"""
        k = self.parcalar[i].brep.DuplicateBrep()
        k.Transform(donusum(t, d))
        return ortak_hacim(k, self.parcalar[j].brep)[2]

    def bulgular(self):
        """Tablonun satırları: önce çakışmalar, en sonda bilerek sıkı geçenler"""
        S = []
        for a, b, v, yol, katilar in self.duran:
            S.append(dict(nerede="Duran hâl", a=a, b=b, mm3=v, not_=yol, katilar=katilar, bilerek=self.bilerek(a, b), t=None))
        for t, degerler, bulunan in self.hareketler:
            birim = "°" if t["tur"] == "don" else " mm"
            for (i, j), L in bulunan.items():
                a, b = self.parcalar[i], self.parcalar[j]
                d, v = max(L, key=lambda q: q[1])
                S.append(dict(nerede=t["ad"], a=a, b=b, mm3=v, konum=d, t=t, i=i, j=j, katilar=None, bilerek=self.bilerek(a, b),
                              not_="en çok %g%s; %d adımın %d tanesinde (%s%s)" % (d, birim, len(degerler), len(L), araliklar([q[0] for q in L], t["adim"]), birim)))
        return sorted(S, key=lambda s: (s["bilerek"], s["t"] is not None, -s["mm3"]))

    def carpan_adim(self, no):
        """no. harekette çarpma olan konumlar (bilerek sıkı çiftler sayılmaz)"""
        _, _, bulunan = self.hareketler[no]
        return sorted(set(q[0] for (i, j), L in bulunan.items() if not self.bilerek(self.parcalar[i], self.parcalar[j]) for q in L))

    def ozet(self):
        """(başlık, sorun var mı)"""
        n = sum(1 for s in self.bulgular() if not s["bilerek"] and s["t"] is None)
        m = sum(1 for no in range(len(self.hareketler)) if self.carpan_adim(no))
        if not n and not m:
            return "Çakışma yok", False
        parca = (["duran hâlde %d çakışma" % n] if n else []) + (["%s çarpma" % ("harekette" if m == 1 else "%d harekette" % m)] if m else [])
        metin = ", ".join(parca)
        return metin[0].upper() + metin[1:], True


# ---------------------------------------------------------------------------
# 2) RAPOR VE MODELDEKİ İŞARETLER
# ---------------------------------------------------------------------------

def rapor_metni(model, test, atlanan):
    S = ["%s v%s: %s" % (buyuk(ARAC), SURUM, model), "",
         "%d kapalı katı, %d çift. Sınır kutusu örtüşen %d denemenin ortak hacmi hesaplandı." % (len(test.parcalar), test.cift, test.hesaplanan)]
    if atlanan:
        S.append("Atlanan nesneler (kapalı katı değil): " + atlanan_metni(atlanan))
    if test.eksik:
        S.append("UYARI: " + eksik_notu(test.eksik))
    B = test.bulgular()
    duran = [s for s in B if s["t"] is None and not s["bilerek"]]
    S += ["", "Duran hâl: " + ("%d çakışma" % len(duran) if duran else "çakışma yok")]
    S += ["   %s + %s: %s mm³ (%s)" % (s["a"].ad, s["b"].ad, sayi(s["mm3"]), s["not_"]) for s in duran]
    for no, (t, degerler, _) in enumerate(test.hareketler):
        c, birim = test.carpan_adim(no), "°" if t["tur"] == "don" else " mm"
        S += ["", "%s: %g–%g%s, %d adım. " % (t["ad"], t["bas"], degerler[-1], birim, len(degerler)) +
              ("Çarpan adım: %d (%s%s)" % (len(c), araliklar(c, t["adim"]), birim) if c else "Çarpma yok.")]
        S += ["   %s + %s: %s mm³ (%s)" % (s["a"].ad, s["b"].ad, sayi(s["mm3"]), s["not_"]) for s in B if s["t"] is t and not s["bilerek"]]
    siki = sorted(set("%s + %s" % (s["a"].ad, s["b"].ad) for s in B if s["bilerek"]))
    if siki:
        S += ["", "Bilerek sıkı geçtiği için sayılmayan: " + "; ".join(siki)]
    return "\n".join(S + ["", "Süre: %s sn" % sayi(test.sure, 1), NOT_METNI])


def rapor_yaz(kok, model, test, atlanan):
    metin = rapor_metni(model, test, atlanan)
    metin_yaz(kok + "_montaj_raporu.txt", metin)
    csv_yaz(kok + "_montaj_raporu.csv", [["Nerede", "Parça", "Parça", "Ortak hacim (mm³)", "Açıklama", "Durum"]] + [
        [s["nerede"], s["a"].ad, s["b"].ad, csv_sayi(s["mm3"], 3), s["not_"], "bilerek sıkı" if s["bilerek"] else "çakışma"] for s in test.bulgular()])
    return kok + "_montaj_raporu.txt", metin


def isaretle(belge, test):
    """Ortak bölgeleri kırmızı katı olarak, çarpan hareketin en kötü konumunu turuncu kopya olarak ekler. -> tablo satırları"""
    B = test.bulgular()
    with Cizici(belge, ARAC) as c:
        for s in B:
            if s["katilar"] is None:
                s["katilar"] = test.konumda(s["t"], s["i"], s["j"], s["konum"])
            kutu = rg.BoundingBox.Empty
            for k in s["katilar"]:
                kutu.Union(k.GetBoundingBox(True))
            s["kutu"] = kutu
            if s["bilerek"]:
                continue
            ad = "%s + %s" % (s["a"].ad, s["b"].ad)
            for k in s["katilar"]:
                c.ekle(k, "Ortak bölge", ad, KIRMIZI)
            ek = "" if s["t"] is None else ", %g%s" % (s["konum"], "°" if s["t"]["tur"] == "don" else " mm")
            c.etiket("%s: %s mm³%s" % (ad, sayi(s["mm3"]), ek), kutu.Center, KIRMIZI)
        for no, (t, _, bulunan) in enumerate(test.hareketler):
            kotu = [s for s in B if s["t"] is t and not s["bilerek"]]
            if kotu:
                d = max(kotu, key=lambda s: s["mm3"])["konum"]
                for i in hareketliler(test.parcalar, t)[0]:
                    k = test.parcalar[i].brep.DuplicateBrep()
                    k.Transform(donusum(t, d))
                    c.ekle(k, "En kötü konum", "%s, %g" % (test.parcalar[i].ad, d), TURUNCU)
    return B


# ---------------------------------------------------------------------------
# 3) PENCERELER
# ---------------------------------------------------------------------------

if IN_RHINO:
    class AyarPenceresi(Pencere):
        def __init__(self, d, parcalar, atlanan):
            super().__init__("%s v%s – Parçalar birbirinin içine giriyor mu?" % (ARAC, SURUM))
            self.d = d
            n = len(parcalar)
            secenek = ["Görünen bütün kapalı katılar" + (" (%d)" % n if d["_secili"] is None else "")]
            if d["_secili"] is not None:
                secenek.append("Yalnız seçtiklerim (%d)" % n)
            self.kapsam = acilir(secenek, len(secenek) - 1, 250)
            self.esik = sayi_kutusu(d["esik_mm3"], 0, 1000, 2, 0.01)
            g1 = [("Bakılacak parçalar", self.kapsam, dugme("Modelden seç…", lambda: self.bitir("parca_sec"))),
                  ("Bundan küçük çakışmayı sayma (mm³)", self.esik, None)]
            if atlanan:
                g1.append(etiket("Atlanacak: %s. Yalnız kapalı katılar ölçülür." % atlanan_metni(atlanan), renk=TURUNCU, en=470))
            if birim_notu(sc.doc):
                g1.append(etiket(birim_notu(sc.doc), renk=TURUNCU, en=470))

            self.liste = forms.ListBox()
            self.liste.Height, self.liste.Width = 66, 300
            self.liste.DataStore = [self._hareket_adi(t) for t in d["hareketler"]]
            self.liste.SelectedIndexChanged += lambda s, e: self._goster_hareket()
            self.bas, self.son, self.adim = (sayi_kutusu(v, -100000, 100000, 1, 1, 80) for v in (0, 0, 5))
            self.adim.en_az = 0.001
            self.adim.hane = 3
            for k in (self.bas, self.son, self.adim):
                k.islem = self._oku_hareket
            self.dolduruluyor, self.birim = False, etiket(renk=GRI)
            g2 = [etiket("Seçtiğin parçalar adım adım oynatılır, her konumda çarpmaya bakılır.", en=470),
                  satir(self.liste, forms.StackLayout(forms.StackLayoutItem(dugme("Dönme ekle…", lambda: self.bitir("dondur"), 130)),
                                                      forms.StackLayoutItem(dugme("Kayma ekle…", lambda: self.bitir("kaydir"), 130)),
                                                      forms.StackLayoutItem(dugme("Sil", self._sil, 130)))),
                  satir("Başlangıç", self.bas, "Bitiş", self.son, "Adım", self.adim, self.birim)]
            eksik = sorted(set(ad for t in d["hareketler"] for ad in hareketliler(parcalar, t)[1]))
            if eksik:
                g2.append(etiket(eksik_notu(eksik), renk=TURUNCU, en=470))
            siki = "; ".join("%s + %s" % tuple(q) for q in d["bilerek_siki"])
            g3 = [satir(etiket(siki or "Yok. Sonuç penceresinden eklenir.", en=360), None, dugme("Boşalt", self._bosalt))]
            self.siki_kutusu = grup("Bilerek sıkı geçen, sayılmayacak çiftler", g3)
            tamam, vazgec = dugme("Testi çalıştır", lambda: self.bitir("calistir")), dugme("İptal", lambda: self.bitir("iptal"))
            self.yerlestir([grup("Parçalar", g1), grup("Hareket (isteğe bağlı)", g2), self.siki_kutusu, etiket(NOT_METNI, renk=GRI)],
                           [None, tamam, vazgec], tamam, vazgec)
            if d["hareketler"]:
                self.liste.SelectedIndex = len(d["hareketler"]) - 1
            else:
                self._goster_hareket()

        @staticmethod
        def _hareket_adi(t):
            return "%s: %s" % (t["ad"], ", ".join(t["parcalar"]))

        def _secilen(self):
            i = self.liste.SelectedIndex
            return self.d["hareketler"][i] if 0 <= i < len(self.d["hareketler"]) else None

        def _goster_hareket(self):
            t, self.dolduruluyor = self._secilen(), True
            self.birim.Text = "" if t is None else "derece" if t["tur"] == "don" else "mm"
            for k, ad in ((self.bas, "bas"), (self.son, "son"), (self.adim, "adim")):
                k.Enabled = t is not None
                if t is not None:
                    k.Value = float(t[ad])
            self.dolduruluyor = False

        def _oku_hareket(self):
            t = self._secilen()
            if t is not None and not self.dolduruluyor:
                t["bas"], t["son"], t["adim"] = float(self.bas.Value), float(self.son.Value), max(0.001, float(self.adim.Value))

        def _sil(self):
            i = self.liste.SelectedIndex
            if i >= 0:
                self.d["hareketler"].pop(i)
                self.liste.DataStore = [self._hareket_adi(t) for t in self.d["hareketler"]]
                self.liste.SelectedIndex = len(self.d["hareketler"]) - 1
                self._goster_hareket()

        def _bosalt(self):
            self.d["bilerek_siki"] = []
            self.siki_kutusu.Content = etiket("Yok. Sonuç penceresinden eklenir.")

        def oku(self):
            self.d["esik_mm3"] = float(self.esik.Value)
            if self.kapsam.SelectedIndex == 0:
                self.d["_secili"] = None

    class SonucPenceresi(Pencere):
        SUTUN = [("Nerede", 110), ("Parça", 110), ("Parça", 110), ("Ortak hacim", 90), ("Açıklama", 270)]

        def __init__(self, belge, test, rapor, siki_ekle, saydam):
            super().__init__("%s – Sonuç" % ARAC, sagda=True)
            self.belge, self.test, self.rapor, self.siki_ekle = belge, test, rapor, siki_ekle
            self.bulgu = isaretle(belge, test)
            self.baslik, self.alt = etiket(boy=15, kalin=True), etiket(renk=GRI)
            self.t = tablo(self.SUTUN, [], 170, self._sec)
            s = isaret_kutusu("Parçaları saydam göster", True)
            s.CheckedChanged += lambda g, e: saydam.ac(bool(s.Checked))
            kapat, sil = dugme("Kapat", lambda: self.bitir("kapat")), dugme("İşaretleri sil ve kapat", lambda: self.bitir("sil"))
            self.siki_dugme = dugme("Bilerek sıkı say", self._siki)
            uyari = [etiket("Uyarı: " + eksik_notu(test.eksik), renk=TURUNCU, en=690)] if test.eksik else []
            self.yerlestir([self.baslik, self.alt, self.t] + uyari + [satir(s, None, self.siki_dugme),
                            etiket("Satıra tıklayınca model oraya yaklaşır. Pencere açıkken modeli döndürebilirsin.", renk=GRI), etiket(NOT_METNI, renk=GRI)],
                           [dugme("Raporu aç", lambda: System.Diagnostics.Process.Start("notepad.exe", '"%s"' % self.rapor)), None, sil, kapat], kapat, kapat)
            self._yenile()

        def _yenile(self):
            metin, sorun = self.test.ozet()
            self.baslik.Text, self.baslik.TextColor = metin, renk_ver(KIRMIZI if sorun else YESIL)
            konum = sum(len(h[1]) for h in self.test.hareketler)
            self.alt.Text = "%d parça, %d çift%s denendi, %s sn" % (len(self.test.parcalar), self.test.cift, " ve %d konum" % konum if konum else "", sayi(self.test.sure, 1))
            tablo_doldur(self.t, [[b["nerede"], b["a"].ad, b["b"].ad, sayi(b["mm3"]) + " mm³", ("Bilerek sıkı; " if b["bilerek"] else "") + b["not_"]] for b in self.bulgu])
            if self.bulgu:
                self.t.SelectedRow = 0

        def _sec(self, i):
            if i < len(self.bulgu):
                self.siki_dugme.Enabled = not self.bulgu[i]["bilerek"]
                yaklas(self.belge, self.bulgu[i]["kutu"], 6.0)

        def _siki(self):
            i = self.t.SelectedRow
            if 0 <= i < len(self.bulgu) and not self.bulgu[i]["bilerek"]:
                self.siki_ekle(self.bulgu[i]["a"].ad, self.bulgu[i]["b"].ad)
                self.bulgu = isaretle(self.belge, self.test)
                self._yenile()


# ---------------------------------------------------------------------------
# 4) ÇALIŞTIRMA
# ---------------------------------------------------------------------------

def hareket_ekle(d, tur):
    """Komut satırından hareketli parçaları ve ekseni sorar."""
    ad = "Dönen" if tur == "don" else "Kayan"
    adlar, kimlik = secilen_parcalar(nesne_sec("%s parçaları seç, sonra Enter'a bas" % ad))
    t = dict(ad="%s %d" % ("Dönme" if tur == "don" else "Kayma", 1 + len(d["hareketler"])), parcalar=adlar, kimlikler=kimlik, tur=tur)
    if tur == "don":
        a = nokta_sec("Dönme ekseninin üstünde bir nokta göster")
        b = nokta_sec("Eksenin ikinci noktasını göster (Enter: düşey eksen)", a, True)
        t.update(merkez=a, eksen=(0, 0, 1) if b is None else [q - p for p, q in zip(a, b)], bas=0.0, son=355.0, adim=5.0)
    else:
        a = nokta_sec("Kaymanın başladığı noktayı göster")
        b = nokta_sec("Kaymanın bittiği noktayı göster", a)
        boy = math.sqrt(sum((q - p) ** 2 for p, q in zip(a, b)))
        if boy < 1e-6:
            return
        t.update(eksen=[(q - p) / boy for p, q in zip(a, b)], bas=0.0, son=round(boy, 3), adim=round(boy / 20.0, 3))
    d["hareketler"].append(t)


def calistir():
    belge = sc.doc
    kok, degismis = cikti_kok(belge), belge.Modified
    d = dict(VARSAYILAN, **ayar_oku(belge, kok + "_montaj.json"))
    d["_secili"] = None
    while True:
        parcalar, atlanan = parcalari_oku(belge, d["_secili"])
        p = AyarPenceresi(d, parcalar, atlanan)
        secim = p.goster()
        p.oku()
        if secim == "iptal":
            print("%s: iptal edildi." % ARAC)
            return
        try:
            if secim == "parca_sec":
                d["_secili"] = set(nesne_sec("Bakılacak parçaları seç, sonra Enter'a bas", 2))
            elif secim in ("dondur", "kaydir"):
                hareket_ekle(d, "don" if secim == "dondur" else "kaydir")
        except Iptal:
            continue
        if secim != "calistir":
            continue
        parcalar, atlanan = parcalari_oku(belge, d["_secili"])
        if len(parcalar) < 2:
            mesaj("Çakışma aramak için en az iki kapalı katı gerekir. Şu an görünen kapalı katı: %d." % len(parcalar))
            continue
        ayar = {k: v for k, v in d.items() if not k.startswith("_")}
        ayar_yaz(belge, kok + "_montaj.json", ayar)
        try:
            with Ilerleme("Montaj testi", 100 * (1 + len(ayar["hareketler"]))) as ilerle:
                test = Test(parcalar, ayar, ilerle)
            break
        except Iptal:
            print("%s: durduruldu." % ARAC)
            return
        except ValueError as h:
            mesaj(str(h))
    model = os.path.basename(belge.Path) if belge.Path else "adsız model"
    rapor, metin = rapor_yaz(kok, model, test, atlanan)

    def siki_ekle(a, b):
        test.ayar["bilerek_siki"].append([a, b])
        ayar_yaz(belge, kok + "_montaj.json", test.ayar)
        rapor_yaz(kok, model, test, atlanan)
    saydam = Saydam(belge)
    saydam.ac()
    try:
        secim = SonucPenceresi(belge, test, rapor, siki_ekle, saydam).goster()
    finally:
        saydam.ac(False)
    if secim == "sil":
        isaretleri_sil(belge, ARAC)
        saydam.kamerayi_geri_al()
        belge.Modified = degismis
    print("=" * 60)
    print(rapor_metni(model, test, atlanan))
    print("Rapor: " + rapor)
    print("=" * 60)


if __name__ == "__main__" and IN_RHINO:
    try:
        calistir()
    except Exception:
        hata_goster()
