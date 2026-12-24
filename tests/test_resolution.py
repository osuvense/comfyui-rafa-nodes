# -*- coding: utf-8 -*-
"""Tests locales de RafaResolution con perfiles ficticios.
Uso:  python3 -m pytest tests/ -q     (o  python3 tests/test_resolution.py)
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import rafa_resolution as rr  # noqa: E402

M1 = """---
id: m1
nombre: Modelo Uno
resoluciones:
  - [1360, 1024]
  - [832, 1248, retrato]
  - [10]
  - [a, b]
---
# M1
"""
M2 = """---
id: m2
nombre: Modelo Dos
---
# sin resoluciones
"""


def make_dir(files):
    d = tempfile.mkdtemp()
    for rel, txt in files.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w", encoding="utf-8").write(txt)
    os.environ["RAFA_PERFILES_DIR"] = d
    return d


def test_opciones_desde_perfiles():
    make_dir({"modelos/m1.md": M1, "modelos/m2.md": M2, "modelos/_x.md": M1})
    assert rr.opciones() == ["Modelo Uno — 1360×1024", "Modelo Uno — 832×1248 (retrato)"]
    req = rr.RafaResolution.INPUT_TYPES()["required"]
    assert req["resolucion"][0] == rr.opciones()


def test_sin_perfiles():
    os.environ["RAFA_PERFILES_DIR"] = tempfile.mkdtemp()
    old = rr.SIN_PERFILES
    assert rr.opciones() == [old]


def test_resolver_y_orientacion():
    n = rr.RafaResolution()
    assert n.resolver("Modelo Uno — 1360×1024")[:2] == (1360, 1024)
    assert n.resolver("Modelo Uno — 1360×1024", "vertical")[:2] == (1024, 1360)
    assert n.resolver("Modelo Uno — 832×1248 (retrato)", "horizontal")[:2] == (1248, 832)
    assert n.resolver("Modelo Uno — 832×1248 (retrato)", "tal cual")[:2] == (832, 1248)


def test_resolver_no_lee_archivos():
    os.environ["RAFA_PERFILES_DIR"] = "/no/existe"
    assert rr.RafaResolution().resolver("Cualquiera — 1024×1024")[:2] == (1024, 1024)


# --- v3: puente entre la entrada y la generacion (24/12/2026) ---

V1 = """---
id: v1
nombre: Vídeo Uno
resoluciones:
  - [960, 544, borrador]
---
# V1
"""


class FakeT:
    """Lo minimo de un tensor de ComfyUI que usa el nodo: shape, movedim y clamp."""

    def __init__(self, shape):
        self.shape = tuple(shape)

    def movedim(self, a, b):
        s = list(self.shape)
        a %= len(s)
        b %= len(s)
        d = s.pop(a)
        s.insert(b, d)
        return FakeT(s)

    def clamp(self, lo, hi):
        return self


def _fake_comfy(llamadas):
    """Sustituye comfy.utils.common_upscale: apunta la llamada y devuelve B×C×h×w."""
    import types
    comfy = types.ModuleType("comfy")
    utils = types.ModuleType("comfy.utils")

    def common_upscale(s, w, h, metodo, crop):
        llamadas.append((s.shape, w, h, metodo, crop))
        return FakeT((s.shape[0], s.shape[1], h, w))

    utils.common_upscale = common_upscale
    comfy.utils = utils
    sys.modules["comfy"] = comfy
    sys.modules["comfy.utils"] = utils


def test_opciones_incluye_perfiles_de_video():
    make_dir({"modelos/m1.md": M1, "video/v1.md": V1})
    ops = rr.opciones()
    assert ops[:2] == ["Modelo Uno — 1360×1024", "Modelo Uno — 832×1248 (retrato)"]
    assert "Vídeo Uno — 960×544 (borrador)" in ops


def test_multiplo():
    assert rr.multiplo(1360, 1024) == 16
    assert rr.multiplo(960, 544) == 32
    assert rr.multiplo(832, 480) == 32
    assert rr.multiplo(1024, 1024) == 64
    assert rr.multiplo(1000, 1000) == 8


def test_sin_entrada_segun_es_tal_cual():
    w, h, img, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN)
    assert (w, h) == (960, 544) and img is None and "sin entrada" in info


def test_puente_video_vertical_a_h3():
    ll = []
    _fake_comfy(ll)
    clip = FakeT((124, 1920, 1080, 3))  # 5 s de un clip vertical de 1080×1920
    w, h, img, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, clip, rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (544, 960)
    assert img.shape == (124, 960, 544, 3)
    assert ll[-1][1:] == (544, 960, "area", "center")
    assert "lienzo 544×960" in info and "124 fotogramas" in info and "múltiplo 32" in info


def test_puente_imagen_de_krea_a_h3():
    _fake_comfy([])
    img_krea = FakeT((1, 1360, 1024, 3))  # 1024×1360 vertical
    w, h, img, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, img_krea, rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (640, 832) and w % 32 == 0 and h % 32 == 0
    assert rr.recorte_centrado(1024, 1360, 640, 832) == (0, 14)
    assert "14 px arriba y abajo" in info


def test_cortar_al_lienzo_sigue_la_orientacion_de_la_entrada():
    _fake_comfy([])
    n = rr.RafaResolution()
    w, h, _, info = n.resolver("Viggle — 832×480", rr.SEGUN, FakeT((150, 1080, 1920, 3)), rr.CORTAR_AL_LIENZO)
    assert (w, h) == (832, 480) and "24 px a cada lado" in info
    w, h, _, _ = n.resolver("Viggle — 832×480", rr.SEGUN, FakeT((150, 1920, 1080, 3)), rr.CORTAR_AL_LIENZO)
    assert (w, h) == (480, 832)


def test_orientacion_pedida_que_choca_avisa():
    _fake_comfy([])
    w, h, _, info = rr.RafaResolution().resolver("H3 — 960×544", "vertical", FakeT((1, 1080, 1920, 3)),
                                                 rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (960, 544) and "manda la entrada" in info


def test_amplia_con_bicubic():
    ll = []
    _fake_comfy(ll)
    rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, FakeT((1, 400, 300, 3)), rr.LIENZO_A_LA_ENTRADA)
    assert ll[-1][3] == "bicubic"


def test_etiqueta_mala():
    try:
        rr.RafaResolution().resolver("(sin perfiles)")
    except ValueError:
        return
    raise AssertionError("debia fallar")


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("OK  ", name)
            except Exception as e:
                fails += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if fails else 0)
