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

# Perfiles de vídeo con lo que declaran H3 y Viggle (v3.2): múltiplo del modelo y rejilla de fotogramas.
H3 = """---
id: h3
nombre: H3
multiplo: 32
rejilla_fotogramas: [17, 5]
resoluciones:
  - [960, 544]
  - [1344, 768]
  - [1360, 1024, mal]
---
# H3
"""
VIGGLE = """---
id: viggle
nombre: Viggle
multiplo: 32
rejilla_fotogramas: [17, 5]
fotogramas_max: 345
fotogramas_min: 90
resoluciones:
  - [832, 480, fija]
---
# Viggle
"""


def _perfiles_video():
    make_dir({"modelos/m1.md": M1, "video/h3.md": H3, "video/viggle.md": VIGGLE})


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
    _perfiles_video()
    w, h, img, vista, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN)[:5]
    assert (w, h) == (960, 544) and img is None and vista is None and "sin entrada" in info


def test_puente_video_vertical_a_h3():
    _perfiles_video()
    _fake_comfy([])
    clip = _img(5, 1920, 1080)  # clip vertical de 1080×1920 (5 fotogramas: el primero de la rejilla 17·n + 5)
    w, h, img, vista, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, clip, rr.LIENZO_A_LA_ENTRADA)[:5]
    assert (w, h) == (544, 960)
    assert img.shape == (5, 960, 544, 3) and vista.shape == (1, 1920, 1080, 3)
    assert "lienzo 544×960" in info and "5 fotogramas" in info and "múltiplo 32" in info
    assert "recorte: 7 px arriba y 7 abajo" in info and "aviso" not in info


def test_puente_imagen_de_krea_a_h3():
    _perfiles_video()
    _fake_comfy([])
    w, h, img, _, info = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 1360, 1024), rr.LIENZO_A_LA_ENTRADA)[:5]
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
    _perfiles_video()
    _fake_comfy([])
    n = rr.RafaResolution()
    base = ("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440), rr.CORTAR_AL_LIENZO)  # 4:3 en un lienzo 16:9
    centro = n.resolver(*base, "centro")[4]
    arriba = n.resolver(*base, "arriba")[4]
    abajo = n.resolver(*base, "abajo")[4]
    assert "recorte: 124 px arriba y 125 abajo" in centro
    assert "recorte: 0 px arriba y 249 abajo" in arriba
    assert "recorte: 249 px arriba y 0 abajo" in abajo
    assert "más de un 5 %" in centro and "encuadre arriba" in arriba


def test_encuadre_segun_la_mascara_sigue_a_la_persona():
    _perfiles_video()
    _fake_comfy([])
    m = np.zeros((2, 1080, 1920), dtype=np.float32)  # persona a la derecha, se mueve un poco
    m[0, 200:1000, 1400:1700] = 1.0
    m[1, 250:1050, 1450:1750] = 1.0
    caja = rr.caja_de_mascara(m, 1920, 1080)
    assert caja == (1400, 200, 1750, 1050)
    w, h, img, _, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", "vertical", _img(2, 1080, 1920),
                                                       rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA, m)[:5]
    assert (w, h) == (480, 832) and img.shape == (2, 832, 480, 3)
    x0, y0, cw, ch = rr.ventana(1920, 1080, 480, 832, rr.SEGUN_MASCARA, caja)
    assert x0 <= 1400 and x0 + cw >= 1750 and "no cabe" not in info


def test_mascara_a_otra_resolucion():
    m = np.zeros((1, 540, 960), dtype=np.float32)  # la mitad que la imagen
    m[0, 100:500, 700:850] = 1.0
    assert rr.caja_de_mascara(m, 1920, 1080) == (1400, 200, 1700, 1000)
    assert rr.caja_de_mascara(np.zeros((1, 10, 10), dtype=np.float32), 100, 100) is None


def test_aviso_si_la_persona_no_cabe():
    _perfiles_video()
    _fake_comfy([])
    m = np.zeros((1, 1080, 1920), dtype=np.float32)
    m[0, 100:1000, 200:1700] = 1.0  # más ancha que el recorte vertical
    info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", "vertical", _img(1, 1080, 1920),
                                        rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA, m)[4]
    assert "la persona no cabe entera" in info


def test_encuadre_mascara_sin_mascara_avisa():
    _perfiles_video()
    _fake_comfy([])
    info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440),
                                        rr.CORTAR_AL_LIENZO, rr.SEGUN_MASCARA)[4]
    assert "sin máscara" in info


def test_resolucion_fija_no_se_adapta():
    _perfiles_video()
    _fake_comfy([])
    w, h, img, _, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440),
                                                      rr.LIENZO_A_LA_ENTRADA)[:5]
    assert (w, h) == (832, 480) and img.shape == (1, 480, 832, 3) and "resolución fija" in info


def test_rellenar_no_recorta():
    _perfiles_video()
    _fake_comfy([])
    imagen = _img(1, 1080, 1440, 0.8)
    assert rr.encaje(1440, 1080, 832, 480) == (640, 480, 96, 0)
    w, h, img, vista, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.RELLENAR_NEGRO)[:5]
    assert (w, h) == (832, 480) and img.shape == (1, 480, 832, 3) and vista.shape == (1, 480, 832, 3)
    assert float(img[0, 240, 10, 0]) == 0.0  # banda negra
    assert abs(float(img[0, 240, 416, 0]) - 0.8) < 1e-6  # la imagen, entera
    assert "relleno de 96 px a cada lado, sin recortar" in info
    dif = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.RELLENAR_DIFUMINADO)[2]
    assert float(dif[0, 240, 10, 0]) > 0.0  # banda difuminada, no negra


def test_vista_previa_oscurece_lo_que_se_corta():
    _perfiles_video()
    _fake_comfy([])
    imagen = _img(1, 1080, 1440, 0.8)
    vista, info = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, imagen, rr.CORTAR_AL_LIENZO, "arriba")[3:5]
    assert abs(float(vista[0, 1000, 700, 0]) - 0.24) < 1e-5  # cortado: oscurecido
    assert abs(float(vista[0, 400, 700, 0]) - 0.8) < 1e-6  # se queda: igual
    assert float(vista[0, 0, 700, 1]) == 1.0  # marco verde
    assert abs(float(imagen[0, 1000, 700, 0]) - 0.8) < 1e-6  # la entrada no se toca


def test_orientacion_pedida_que_choca_avisa():
    _perfiles_video()
    _fake_comfy([])
    w, h, _, _, info = rr.RafaResolution().resolver("H3 — 960×544", "vertical", _img(1, 1080, 1920), rr.LIENZO_A_LA_ENTRADA)[:5]
    assert (w, h) == (960, 544) and "manda la entrada" in info


def test_amplia_con_bicubic_y_reduce_con_area():
    _perfiles_video()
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


# --- v3.2 (25/12/2026): revisión del agente revisor ---

def test_multiplo_lo_pone_el_modelo():
    _perfiles_video()
    _fake_comfy([])
    # H3 declara 32: una entrada vertical de 1080×1920 da lados múltiplos de 32 (con 16 salía 880, que H3 no admite)
    w, h, img, _, info = rr.RafaResolution().resolver("H3 — 1344×768", rr.SEGUN, _img(1, 1920, 1080), rr.LIENZO_A_LA_ENTRADA)[:5]
    assert (w, h) == (768, 1344) and w % 32 == 0 and h % 32 == 0 and "múltiplo 32" in info
    # Una resolución del perfil que no es múltiplo del modelo se redondea y avisa
    w, h, _, _, info = rr.RafaResolution().resolver("H3 — 1360×1024 (mal)", rr.SEGUN, _img(1, 1024, 1360), rr.CORTAR_AL_LIENZO)[:5]
    assert w % 32 == 0 and h % 32 == 0 and "no es múltiplo de 32" in info
    # Un perfil que no declara múltiplo (Krea) sigue con el deducido, sin aviso
    w, h, _, _, info = rr.RafaResolution().resolver("Modelo Uno — 1360×1024", rr.SEGUN, _img(1, 1920, 1080), rr.LIENZO_A_LA_ENTRADA)[:5]
    assert "múltiplo 16" in info and "aviso" not in info


def test_validate_inputs_acepta_etiquetas_fuera_de_la_lista():
    _perfiles_video()
    assert rr.RafaResolution.VALIDATE_INPUTS("H3 — 960×544") is True
    assert rr.RafaResolution.VALIDATE_INPUTS("Otro modelo que ya no está — 1280×736 (HD)") is True
    assert isinstance(rr.RafaResolution.VALIDATE_INPUTS("(sin perfiles)"), str)


def test_perfil_ausente_avisa_y_deduce():
    _perfiles_video()
    _fake_comfy([])
    w, h, _, _, info = rr.RafaResolution().resolver("Borrado — 960×544", rr.SEGUN, _img(1, 544, 960), rr.LIENZO_A_LA_ENTRADA)[:5]
    assert (w, h) == (960, 544) and "no encuentro el perfil" in info and "múltiplo 32" in info


def test_rejilla_corta_el_video_y_da_los_fotogramas():
    _perfiles_video()
    _fake_comfy([])
    out = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(130, 544, 960), rr.LIENZO_A_LA_ENTRADA)
    assert out[2].shape[0] == 124 and out[5] == 124 and "130 → 124" in out[4]
    assert rr.en_rejilla(124, 17, 5) == 124 and rr.en_rejilla(243, 17, 5) == 243 and rr.en_rejilla(4, 17, 5) == 0
    # Una imagen suelta no se toca y da 1; sin entrada, 0
    assert rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 544, 960))[5] == 1
    assert rr.RafaResolution().resolver("H3 — 960×544")[5] == 0


def test_viggle_tope_y_minimo():
    _perfiles_video()
    _fake_comfy([])
    largo = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(400, 480, 832), rr.CORTAR_AL_LIENZO)
    assert largo[5] == 345 and largo[2].shape[0] == 345
    corto = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(60, 480, 832), rr.CORTAR_AL_LIENZO)
    assert corto[5] == 56 and "al menos 90" in corto[4]


def test_mascara_sale_con_el_mismo_recorte():
    _perfiles_video()
    _fake_comfy([])
    m = np.zeros((3, 1080, 1440), dtype=np.float32)
    m[:, 300:700, 600:800] = 1.0
    out = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(3, 1080, 1440), rr.CORTAR_AL_LIENZO, "centro", m)
    mk = out[6]
    assert mk.shape == (3, 480, 832)
    x0, y0, cw, ch = rr.ventana(1440, 1080, 832, 480, "centro")
    # el centro de la persona cae en el mismo sitio del lienzo que en la entrada recortada
    cy, cx = int((500 - y0) * 480 / ch), int((700 - x0) * 832 / cw)
    assert float(mk[0, cy, cx]) == 1.0 and float(mk[0, 5, 5]) == 0.0
    # Una máscara a la mitad de resolución sale igual de bien colocada
    mh = m[:, ::2, ::2]
    mk2 = rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(3, 1080, 1440), rr.CORTAR_AL_LIENZO, "centro", mh)[6]
    assert mk2.shape == (3, 480, 832) and float(mk2[0, cy, cx]) == 1.0
    # Sin máscara conectada, la salida es None
    assert rr.RafaResolution().resolver("Viggle — 832×480 (fija)", rr.SEGUN, _img(1, 1080, 1440), rr.CORTAR_AL_LIENZO)[6] is None


def test_mascara_con_rellenar_y_rejilla():
    _perfiles_video()
    _fake_comfy([])
    m = np.ones((130, 544, 960), dtype=np.float32)
    out = rr.RafaResolution().resolver("H3 — 960×544", "vertical", _img(130, 544, 960), rr.RELLENAR_NEGRO, "centro", m)
    assert out[6].shape[0] == 124 and out[2].shape[0] == 124
    # bandas a 0 arriba y abajo, la máscara entera en medio
    w, h = out[0], out[1]
    fw, fh, ox, oy = rr.encaje(960, 544, w, h)
    assert oy > 0 and float(out[6][0, 0, w // 2]) == 0.0 and float(out[6][0, h // 2, w // 2]) == 1.0


def test_lote_largo_por_tramos():
    _perfiles_video()
    ll = []
    _fake_comfy(ll)
    out = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(39, 544, 960), rr.LIENZO_A_LA_ENTRADA)
    assert out[2].shape == (39, 544, 960, 3)
    assert [c[0][0] for c in ll] == [16, 16, 7]  # tres tramos, nunca el lote entero de una vez

def test_lienzo_forzado_por_otro_nodo():
    _perfiles_video()
    _fake_comfy([])
    # el primer fotograma, vertical, dio 544×960; el último, de otra proporción, cae en el mismo lienzo
    out = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 1080, 1440), rr.LIENZO_A_LA_ENTRADA,
                                       "centro", None, 544, 960)
    assert out[:2] == (544, 960) and out[2].shape == (1, 960, 544, 3) and "lienzo forzado a 544×960" in out[4]
    assert "cortar al lienzo" in out[4]
    assert rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, None, rr.LIENZO_A_LA_ENTRADA, "centro", None, 544, 960)[:2] == (544, 960)
    out = rr.RafaResolution().resolver("H3 — 960×544", rr.SEGUN, _img(1, 1080, 1440), rr.CORTAR_AL_LIENZO, "centro", None, 540, 960)
    assert out[:2] == (544, 960) and "no es múltiplo de 32" in out[4]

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
