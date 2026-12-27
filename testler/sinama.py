#! python3
# -*- coding: utf-8 -*-
"""Montaj Testi'nin sınanması: ortak hacmi elle hesaplanabilen parçalar. Rhino komut satırına:

    _-RunPythonScript "C:\\...\\rhino-montaj-testi\\testler\\sinama.py"

Açık modele dokunmaz. Sonuç komut geçmişine yazılır (F2).
"""
import importlib.util
import math
import os
import sys
import traceback

import Rhino
import Rhino.Geometry as rg
import System

BURASI = os.path.dirname(os.path.abspath(__file__))


def arac_yukle(dosya):
    """Aracı, penceresini açmadan yükler."""
    eski, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        t = importlib.util.spec_from_file_location("sinanan_" + dosya[:-3], os.path.join(os.path.dirname(BURASI), dosya))
        m = importlib.util.module_from_spec(t)
        t.loader.exec_module(m)
        return m
    finally:
        sys.dont_write_bytecode = eski


def kutu(x0, x1, y0, y1, z0, z1):
    return rg.Brep.CreateFromBox(rg.BoundingBox(x0, y0, z0, x1, y1, z1))


def silindir(r, z0, z1, x=0.0, y=0.0):
    return rg.Cylinder(rg.Circle(rg.Plane(rg.Point3d(x, y, z0), rg.Vector3d.ZAxis), r), z1 - z0).ToBrep(True, True)


def cikar(a, *digerleri):
    for b in digerleri:
        a = rg.Brep.CreateBooleanDifference(a, b, 0.001)[0]
    return a


def birlestir(*parcalar):
    return rg.Brep.CreateBooleanUnion(list(parcalar), 0.001)[0]


class Belge(object):
    """Ekranda görünmeyen geçici belge. Sınama, Rhino'da açık duran modele dokunmaz."""

    def __init__(self, birim=Rhino.UnitSystem.Millimeters):
        self.belge = Rhino.RhinoDoc.CreateHeadless(None)
        self.belge.ModelUnitSystem = birim

    def __enter__(self):
        return self.belge

    def __exit__(self, *_):
        self.belge.Dispose()


def oznitelik(belge, ad, katman="Parçalar"):
    oz, l = Rhino.DocObjects.ObjectAttributes(), belge.Layers.FindName(katman)
    oz.Name = ad
    oz.LayerIndex = l.Index if l is not None else belge.Layers.Add(katman, System.Drawing.Color.Black)
    return oz


def ekle(belge, geometri, ad, katman="Parçalar"):
    return belge.Objects.Add(geometri, oznitelik(belge, ad, katman))


class Sinama(object):
    """Karşılaştırmaları toplar, sonunda kaçının doğru çıktığını yazar."""

    def __init__(self):
        self.satirlar = []

    def bak(self, ad, beklenen, bulunan, birim="", pay=None):
        """pay: izin verilen fark; yazılmazsa binde bir"""
        iyi = abs(beklenen - bulunan) <= (1e-3 * max(1.0, abs(beklenen)) if pay is None else pay)
        self.satirlar.append((iyi, "%-52s beklenen %10.3f   bulunan %10.3f %s" % (ad, beklenen, bulunan, birim)))

    def esit(self, ad, beklenen, bulunan):
        self.satirlar.append((beklenen == bulunan, "%-52s %s" % (ad, bulunan if beklenen == bulunan else "beklenen: %s, bulunan: %s" % (beklenen, bulunan))))

    def yaz(self):
        for iyi, metin in self.satirlar:
            print(("tamam  " if iyi else "HATA   ") + metin.rstrip())
        print("%d karşılaştırmadan %d doğru" % (len(self.satirlar), sum(1 for iyi, _ in self.satirlar if iyi)))
        return all(iyi for iyi, _ in self.satirlar)


def yatik_silindir(r, y0, y1, z):
    return rg.Cylinder(rg.Circle(rg.Plane(rg.Point3d(0, y0, z), rg.Vector3d.YAxis), r), y1 - y0).ToBrep(True, True)


def kure(x, y, z, r):
    return rg.Sphere(rg.Point3d(x, y, z), r).ToBrep()


def ciftler():
    """[(ad, parça, parça, ortak hacim mm³)]"""
    A, pi = kutu(0, 10, 0, 10, 0, 10), math.pi
    delikli = cikar(kutu(-20, 20, -20, 20, 0, 10), silindir(5, -1, 11))
    U = cikar(kutu(0, 30, 0, 10, 0, 20), kutu(10, 20, -1, 11, 10, 21))
    dis_boru, ic_boru = cikar(silindir(12, 0, 30), silindir(10, -1, 31)), cikar(silindir(10, 5, 25), silindir(8, 4, 26))
    return [
        ("ayrı iki kutu", A, kutu(20, 30, 0, 10, 0, 10), 0),
        ("yüz yüze değen kutular", A, kutu(10, 20, 0, 10, 0, 10), 0),
        ("yüzü kısmen değen kutular", A, kutu(10, 20, 2, 8, 2, 8), 0),
        ("kenarı değen kutular", A, kutu(10, 20, 10, 20, 0, 10), 0),
        ("köşesi değen kutular", A, kutu(10, 20, 10, 20, 10, 20), 0),
        ("1 mm iç içe kutular", A, kutu(9, 19, 0, 10, 0, 10), 100),
        ("tamamen içinde kalan kutu", A, kutu(2, 4, 2, 4, 2, 4), 8),
        ("tamamen içinde kalan küre", A, kure(5, 5, 5, 2), 4 / 3 * pi * 8),
        ("üst üste iki eş kutu", A, A.DuplicateBrep(), 1000),
        ("üst üste iki eş silindir", silindir(5, 0, 10), silindir(5, 0, 10), 250 * pi),
        ("içinde, köşesi ortak", A, kutu(0, 4, 0, 4, 0, 4), 64),
        ("içinde, bir yüzü ortak", A, kutu(3, 6, 3, 6, 0, 4), 36),
        ("aynı taban, yarı boy", A, kutu(0, 10, 0, 10, 0, 5), 500),
        ("yüzünden yarım küre giren", A, kure(5, 5, 10, 5), 2 / 3 * pi * 125),
        ("aynı eksende kayık silindirler", silindir(5, 0, 10), silindir(5, 4, 14), 150 * pi),
        ("mil çapı = delik çapı", delikli, silindir(5, -5, 15), 0),
        ("mil 0,1 mm iri", delikli, silindir(5.05, -5, 15), pi * (5.05 ** 2 - 25) * 10),
        ("mil 0,2 mm ince", delikli, silindir(4.9, -5, 15), 0),
        ("U parçaya tam oturan kutu", U, kutu(10, 20, 0, 10, 10, 20), 0),
        ("U parçaya 0,5 mm giren kutu", U, kutu(10, 20, 0, 10, 9.5, 19.5), 50),
        ("iç içe kayan borular", dis_boru, ic_boru, 0),
        ("düzleme teğet silindir", kutu(-20, 20, 0, 40, -10, 0), yatik_silindir(5, 5, 25, 5), 0),
    ]


def calistir():
    M, s = arac_yukle("montaj_testi.py"), Sinama()
    for ad, a, b, beklenen in ciftler():
        v, yol, _ = M.ortak_hacim(a, b)
        s.bak(ad, beklenen, v, "mm³", 0.12 * beklenen if yol.startswith("yaklaşık") else None)

    # hareket: 10 mm küp 1 mm adımlarla kayar, 5 mm ilerideki 5 mm kalın duvarın içinden geçip öbür yüzüne değer
    with Belge() as belge:
        ekle(belge, kutu(20, 30, 0, 10, 0, 10), "Sürgü")
        ekle(belge, kutu(35, 40, 0, 10, 0, 10), "Duvar")
        P = M.parcalari_oku(belge)[0]
        hareket = dict(ad="Kayma", parcalar=["Sürgü"], tur="kaydir", eksen=[1, 0, 0], bas=0, son=20, adim=1)
        t = M.Test(P, dict(hareketler=[hareket]))
        s.bak("kayan küp: denenen konum", 21, len(t.hareketler[0][1]))
        s.esit("kayan küp: çarpan konumlar (mm)", list(range(6, 20)), [int(d) for d in t.carpan_adim(0)])
        s.bak("kayan küp: en büyük ortak hacim", 500, max(b["mm3"] for b in t.bulgular()), "mm³")
        s.esit("kayan küp: duran hâl", 0, len(t.duran))
        t = M.Test(P, dict(hareketler=[hareket], bilerek_siki=[["Sürgü", "Duvar"]]))
        s.esit("bilerek sıkı sayılan çift", ("Çakışma yok", False), t.ozet())

    # dönme: merkezden 30 mm uzaktaki 2 mm'lik mil, 90° ötedeki direğe yalnız iki yanındaki açılarda çarpar
    with Belge() as belge:
        ekle(belge, silindir(2, 0, 10, 30, 0), "Mil")
        ekle(belge, silindir(2, 0, 10, 0, 30), "Direk")
        t = M.Test(M.parcalari_oku(belge)[0], dict(hareketler=[dict(ad="Dönme", parcalar=["Mil"], tur="don", merkez=[0, 0, 0], eksen=[0, 0, 1], bas=0, son=355, adim=5)]))
        degen = [a for a in range(0, 360, 5) if 60 * math.sin(math.radians(abs(a - 90) / 2.0)) < 4]
        s.esit("dönen mil: çarpan açılar (°)", degen, [int(a) for a in t.carpan_adim(0)])

    # birim ve blok: inç modelde iki blok kopyası 0,1 inç iç içe
    with Belge(Rhino.UnitSystem.Inches) as belge:
        i = belge.InstanceDefinitions.Add("Küp", "", rg.Point3d.Origin, kutu(0, 1, 0, 1, 0, 1), oznitelik(belge, "Küp"))
        for x in (0.0, 0.9):
            belge.Objects.AddInstanceObject(i, rg.Transform.Translation(x, 0, 0), oznitelik(belge, "Küp bloğu"))
        P = M.parcalari_oku(belge)[0]
        s.esit("blok kopyaları ayrı parça sayılır", ["Küp", "Küp (2)"], [p.ad for p in P])
        s.bak("inç modelde ortak hacim", 0.1 * 25.4 ** 3, M.Test(P, {}).duran[0][2], "mm³")
    return s.yaz()


if __name__ == "__main__":
    try:
        calistir()
    except Exception:
        print(traceback.format_exc())
