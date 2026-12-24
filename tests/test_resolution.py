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


# --- v3 y v3.1: puente con la entrada y control del recorte (24/12/2026) ---
import numpy as np  # noqa: E402

V1 = """---
id: v1
nombre: Vídeo Uno
resoluciones:
  - [960, 544, borrador]
  - [832, 480, fija]
---
# V1
"""


def _fake_comfy(llamadas):
    """Sustituye comfy.utils.common_upscale con numpy: recorte al centro opcional y vecino más cercano."""
    import types
    comfy = types.ModuleType("comfy")
    utils = types.ModuleType("comfy.utils")

    def common_upscale(s, w, h, metodo, crop):
        llamadas.append((tuple(s.shape), w, h, metodo, crop))
        if crop == "center":
            oh, ow = s.shape[-2], s.shape[-1]
            oa, na = ow / oh, w / h
            x = y = 0
            if oa > na:
                x = round((ow - ow * (na / oa)) / 2)
            elif oa < na:
                y = round((oh - oh * (oa / na)) / 2)
            s = s[..., y:oh - y, x:ow - x]
        ys = (np.arange(h) * s.shape[-2] / h).astype(int)
        xs = (np.arange(w) * s.shape[-1] / w).astype(int)
        return s[..., ys, :][..., xs]

    utils.common_upscale = common_upscale
    comfy.utils = utils
    sys.modules["comfy"] = comfy
    sys.modules["comfy.utils"] = utils


def _img(n, alto, ancho, valor=0.5):
    return np.full((n, alto, ancho, 3), valor, dtype=np.float32)


def test_opciones_incluye_perfiles_de_video():
    make_dir({"modelos/m1.md": M1, "video/v1.md": V1})
    ops = rr.opciones()
    assert ops[:2] == ["Modelo Uno — 1360×1024", "Modelo Uno — 832×1248 (retrato)"]
    assert "Vídeo Uno — 960×544 (borrador)" in ops and "Vídeo Uno — 832×480 (fija)" in ops


def test_multiplo_y_fija():
    assert rr.multiplo(1360, 1024) == 16
    assert rr.multiplo(960, 544) == 32
    assert rr.multiplo(832, 480) == 32
    assert rr.multiplo(1024, 1024) == 64
    assert rr.multiplo(1000, 1000) == 8
    assert rr.es_fija("Viggle — 832×480 (fija)") and not rr.es_fija("H3 — 960×544 (borrador)")


def test_sin_entrada_segun_es_tal_cual():
    w, h, img, vista, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN)
    assert (w, h) == (960, 544) and img is None and vista is None and "sin entrada" in info


def test_puente_video_vertical_a_h3():
    _fake_comfy([])
    clip = _img(3, 1920, 1080)  # clip vertical de 1080×1920
    w, h, img, vista, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, clip, rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (544, 960)
    assert img.shape == (3, 960, 544, 3) and vista.shape == (1, 1920, 1080, 3)
    assert "lienzo 544×960" in info and "3 fotogramas" in info and "múltiplo 32" in info
    assert "recorte: 7 px arriba y 7 abajo" in info and "aviso" not in info


def test_puente_imagen_de_krea_a_h3():
    _fake_comfy([])
    w, h, img, _, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 1360, 1024), rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (640, 832) and img.shape == (1, 832, 640, 3)
    assert rr.recorte_centrado(1024, 1360, 640, 832) == (0, 14)
    assert "recorte: 14 px arriba y 15 abajo" in info


def test_ventana_segun_encuadre():
    assert rr.ventana(1440, 1080, 832, 480, "centro") == (0, 124, 1440, 831)
    assert rr.ventana(1440, 1080, 832, 480, "arriba") == (0, 0, 1440, 831)
    assert rr.ventana(1440, 1080, 832, 480, "abajo") == (0, 249, 1440, 831)
    assert rr.ventana(1920, 1080, 480, 832, "izquierda") == (0, 0, 623, 1080)
    assert rr.ventana(1920, 1080, 480, 832, "derecha") == (1297, 0, 623, 1080)


def test_encuadre_controla_donde_se_corta_y_avisa():
    _fake_comfy([])
    n = rr.RafaResolution()
    base = ("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440), rr.CORTAR_AL_LIENZO)  # 4:3 en un lienzo 16:9
    *_, centro = n.resolver(*base, "centro")
    *_, arriba = n.resolver(*base, "arriba")
    *_, abajo = n.resolver(*base, "abajo")
    assert "recorte: 124 px arriba y 125 abajo" in centro
    assert "recorte: 0 px arriba y 249 abajo" in arriba
    assert "recorte: 249 px arriba y 0 abajo" in abajo
    assert "más de un 5 %" in centro and "encuadre arriba" in arriba


def test_encuadre_segun_la_mascara_sigue_a_la_persona():
    _fake_comfy([])
    m = np.zeros((2, 1080, 1920), dtype=np.float32)  # persona a la derecha, se mueve un poco
    m[0, 200:1000, 1400:1700] = 1.0
    m[1, 250:1050, 1450:1750] = 1.0
    caja = rr.caja_de_mascara(m, 1920, 1080)
    assert caja == (1400, 200, 1750, 1050)
    w, h, img, _, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", "vertical", _img(2, 1080, 1920),
                                                       rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA, m)
    assert (w, h) == (480, 832) and img.shape == (2, 832, 480, 3)
    x0, y0, cw, ch = rr.ventana(1920, 1080, 480, 832, rr.SEGUN_MASCARA, caja)
    assert x0 <= 1400 and x0 + cw >= 1750 and "no cabe" not in info


def test_mascara_a_otra_resolucion():
    m = np.zeros((1, 540, 960), dtype=np.float32)  # la mitad que la imagen
    m[0, 100:500, 700:850] = 1.0
    assert rr.caja_de_mascara(m, 1920, 1080) == (1400, 200, 1700, 1000)
    assert rr.caja_de_mascara(np.zeros((1, 10, 10), dtype=np.float32), 100, 100) is None


def test_aviso_si_la_persona_no_cabe():
    _fake_comfy([])
    m = np.zeros((1, 1080, 1920), dtype=np.float32)
    m[0, 100:1000, 200:1700] = 1.0  # más ancha que el recorte vertical
    *_, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", "vertical", _img(1, 1080, 1920),
                                            rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA, m)
    assert "la persona no cabe entera" in info


def test_encuadre_mascara_sin_mascara_avisa():
    _fake_comfy([])
    *_, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440),
                                            rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA)
    assert "sin máscara" in info


def test_resolucion_fija_no_se_adapta():
    _fake_comfy([])
    w, h, img, _, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440),
                                                      rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (832, 480) and img.shape == (1, 480, 832, 3) and "resolución fija" in info


def test_rellenar_no_recorta():
    _fake_comfy([])
    imagen = _img(1, 1080, 1440, 0.8)
    assert rr.encaje(1440, 1080, 832, 480) == (640, 480, 96, 0)
    w, h, img, vista, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.RELLENAR_NEGRO)
    assert (w, h) == (832, 480) and img.shape == (1, 480, 832, 3) and vista.shape == (1, 480, 832, 3)
    assert float(img[0, 240, 10, 0]) == 0.0  # banda negra
    assert abs(float(img[0, 240, 416, 0]) - 0.8) < 1e-6  # la imagen, entera
    assert "relleno de 96 px a cada lado, sin recortar" in info
    _, _, dif, _, _ = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.RELLENAR_DIFUMINADO)
    assert float(dif[0, 240, 10, 0]) > 0.0  # banda difuminada, no negra


def test_vista_previa_oscurece_lo_que_se_corta():
    _fake_comfy([])
    imagen = _img(1, 1080, 1440, 0.8)
    *_, vista, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.CORTAR_AL_LIENZO, "arriba")
    assert abs(float(vista[0, 1000, 700, 0]) - 0.24) < 1e-5  # cortado: oscurecido
    assert abs(float(vista[0, 400, 700, 0]) - 0.8) < 1e-6  # se queda: igual
    assert float(vista[0, 0, 700, 1]) == 1.0  # marco verde
    assert abs(float(imagen[0, 1000, 700, 0]) - 0.8) < 1e-6  # la entrada no se toca


def test_orientacion_pedida_que_choca_avisa():
    _fake_comfy([])
    w, h, _, _, info = rr.RafaResolution().resolver("H3 — 960×544", "vertical", _img(1, 1080, 1920), rr.LIENZO_A_LA_ENTRADA)
    assert (w, h) == (960, 544) and "manda la entrada" in info


def test_amplia_con_bicubic_y_reduce_con_area():
    ll = []
    _fake_comfy(ll)
    rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 400, 300), rr.LIENZO_A_LA_ENTRADA)
    assert ll[-1][3] == "bicubic"
    rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 1920, 1080), rr.LIENZO_A_LA_ENTRADA)
    assert ll[-1][3] == "area"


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
