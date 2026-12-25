# -*- coding: utf-8 -*-
"""
rafa_resolution.py — Resolución (Rafa), nodo de resoluciones v3.2
Parte del repo comfyui-rafa-nodes - github.com/osuvense/comfyui-rafa-nodes
Diseno: [REF]-nodo-prompt-generator.md § 8 (knowledge del project, no en el repo).

Mismo criterio que Prompt Studio: las resoluciones viven en los perfiles .md
(<RAFA_PERFILES_DIR>/modelos/<id>.md y <RAFA_PERFILES_DIR>/video/<id>.md, clave
'resoluciones' de la cabecera YAML), no en el codigo. Cada entrada es [ancho, alto]
o [ancho, alto, "nombre"]. Si el nombre lleva la palabra «fija» (p. ej. Viggle:
[832, 480, "fija"]), el modelo solo admite ese lienzo y no se adapta a la entrada.
Claves opcionales de la cabecera, del modelo y no de cada resolucion:
- 'multiplo': el multiplo de los lados que pide el modelo (H3 y Viggle: 32). Sin
  ella, el mayor de 64, 32, 16 u 8 que divide la resolucion elegida.
- 'rejilla_fotogramas': [paso, resto] (H3: [17, 5], es decir 17·n + 5), con
  'fotogramas_max' y 'fotogramas_min' opcionales (Viggle: 345 y 90). Un video que
  entra se corta al mayor numero de fotogramas de la rejilla que quepa.

El desplegable lista '<nombre del modelo> — <ancho>×<alto>[ (nombre)]' de todos los
perfiles. El ancho y el alto se leen de la propia etiqueta, y VALIDATE_INPUTS acepta
cualquier etiqueta con esa forma: un workflow guardado sigue funcionando aunque la
resolucion ya no este en la lista (perfil cambiado o ausente en ese pod). El multiplo
y la rejilla si se leen del perfil al ejecutar; si el perfil falta, se deducen de la
resolucion y la linea 'info' lo avisa.

v3 (24/12/2026): puente entre la entrada y la generacion (Rafa: que sirva «de puente
tambien entre la imagen de partida o el video de partida y la generacion»; requisito
del 22/12: que nada se deforme).
v3.1 (24/12/2026): control del recorte (Rafa: «me preocupa lo del recorte [...] sobre
todo si no tengo control sobre como se aplica»): donde se corta, rellenar en vez de
cortar y una vista previa de lo que se queda.
v3.2 (25/12/2026, revision del agente revisor y estudio de H3): el multiplo sale del modelo (H3 pide
32; con una resolucion de Krea salian lados de 16 que H3 no admite); VALIDATE_INPUTS
para que una etiqueta que ya no esta en la lista no pare el workflow; video cortado a
la rejilla de fotogramas del modelo, con su salida 'fotogramas' (Viggle exige que el
clip tenga exactamente los fotogramas pedidos); la mascara sale recortada igual que la
imagen; el lote se procesa por tramos para no duplicar la memoria con clips largos; y 'ancho_fijo'
y 'alto_fijo' fuerzan el lienzo de otro nodo, para que el ultimo fotograma o un fotograma fijado caigan
en el mismo lienzo que el primero.

Con una imagen, o los fotogramas de un video, conectados en 'imagen':
- Orientacion 'según la entrada': vertical u horizontal como la entrada (si es
  cuadrada, la del perfil). Sin entrada equivale a 'tal cual'.
- Ajuste:
  · 'lienzo a la entrada': el lienzo toma la proporcion de la entrada, con los mismos
    megapixeles que la resolucion elegida, redondeado al multiplo del modelo. Solo se
    pierden los pocos pixeles del redondeo.
  · 'cortar al lienzo': se queda la resolucion elegida (orientada) y la entrada se
    recorta a esa proporcion por donde diga 'encuadre'.
  · 'rellenar con negro' y 'rellenar difuminado': la entrada entera, sin recortar,
    encajada en el lienzo; lo que sobra se rellena (negro, o la propia imagen muy
    difuminada). Ojo: el modelo vera esas bandas.
- Encuadre (donde se corta): centro, arriba, abajo, izquierda, derecha, o 'según la
  máscara': centra el recorte en la persona de la 'mascara' (p. ej. la de SAM),
  usando la union de todos los fotogramas para que el encuadre no se mueva.
- Salidas: 'imagen' (la entrada ajustada al lienzo, todos los fotogramas, sin
  estirar), 'vista_previa' (el primer fotograma con lo que se queda marcado en verde,
  lo que se corta oscurecido y la persona en amarillo si hay mascara; en los modos de
  relleno, el lienzo tal cual), 'info' (lo que se ha hecho, con avisos si se corta
  mas del 5 % de un lado o si la persona no cabe entera), 'fotogramas' (los que salen:
  0 sin entrada, 1 con una imagen) y 'mascara' (la conectada, con el mismo recorte y
  al tamaño del lienzo; vacia si no se conecta ninguna).
Para que un fotograma pintado o una segunda entrada lleve el mismo recorte que el
clip, se pasa por otro nodo igual con los mismos ajustes y la misma mascara.
Sin 'imagen' conectada, el ancho y el alto salen igual que en la v2.

Por que hace falta (DATO, codigo leido el 24/12/2026): el nodo de imagen a video de H3
estira la imagen de partida al lienzo (MiniMaxH3ImageToVideo, crop 'disabled');
MiniMaxH3AddGuide y el ultimo fotograma recortan al centro; Viggle recorta al centro
el clip que no le llega a su lienzo 16:9 (832×480) y estira o recorta sus fotogramas
fijados. Pasando antes por aqui, todo llega ya a su tamaño y nadie recorta por su
cuenta. Las imagenes de referencia (Ref2VA, Viggle) no pasan por este nodo: H3 y
Viggle las escalan manteniendo la proporcion y sin recortar, pero redondean cada lado
a 32 px (deforma un 1-3 %): conviene darlas ya a un tamaño que no se redondee.

El nodo viejo (ResolutionPreset, lista fija en el codigo) no se toca: lo usan los
workflows y el bot.
"""
import math
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from .rafa_prompt_studio import _list_ids, load_profile, SIN_PERFILES
except ImportError:  # tests, cargado fuera del paquete
    from rafa_prompt_studio import _list_ids, load_profile, SIN_PERFILES

LOG = "[RafaResolution]"
SEGUN = "según la entrada"
ORIENTACIONES = ["tal cual", "vertical", "horizontal", SEGUN]
LIENZO_A_LA_ENTRADA = "lienzo a la entrada"
CORTAR_AL_LIENZO = "cortar al lienzo"
RELLENAR_NEGRO = "rellenar con negro"
RELLENAR_DIFUMINADO = "rellenar difuminado"
AJUSTES = [LIENZO_A_LA_ENTRADA, CORTAR_AL_LIENZO, RELLENAR_NEGRO, RELLENAR_DIFUMINADO]
SEGUN_MASCARA = "según la máscara"
ENCUADRES = ["centro", "arriba", "abajo", "izquierda", "derecha", SEGUN_MASCARA]
CARPETAS = ("modelos", "video")
AVISO_RECORTE = 0.05  # avisa si se pierde mas de un 5 % de un lado
TRAMO = 16  # fotogramas por tramo al recortar y escalar (memoria acotada con clips largos)
_LABEL_RE = re.compile(r"—\s*(\d+)×(\d+)")
_NOMBRE_RE = re.compile(r"\(([^)]*)\)\s*$")


def _entradas(meta: Dict[str, Any]) -> List[Tuple[int, int, str]]:
    out = []
    for r in meta.get("resoluciones") or []:
        if isinstance(r, (list, tuple)) and len(r) >= 2:
            try:
                w, h = int(r[0]), int(r[1])
            except (TypeError, ValueError):
                continue
            nombre = str(r[2]).strip() if len(r) >= 3 and r[2] is not None else ""
            out.append((w, h, nombre))
    return out


def etiqueta(nombre: str, w: int, h: int, n: str = "") -> str:
    return f"{nombre} — {w}×{h}" + (f" ({n})" if n else "")


def _mapa() -> Dict[str, Dict[str, Any]]:
    """Etiqueta del desplegable -> cabecera del perfil de su modelo (en el orden de las carpetas y los perfiles)."""
    out: Dict[str, Dict[str, Any]] = {}
    for sub in CARPETAS:
        for mid in _list_ids(sub):
            try:
                meta, _, _ = load_profile(sub, mid)
            except Exception as e:
                print(f"{LOG} perfil {sub}/{mid}.md ilegible: {e}")
                continue
            nombre = str(meta.get("nombre") or mid)
            for w, h, n in _entradas(meta):
                out.setdefault(etiqueta(nombre, w, h, n), dict(meta))
    return out


def opciones() -> List[str]:
    return list(_mapa()) or [SIN_PERFILES]


def meta_de(label: str) -> Optional[Dict[str, Any]]:
    """La cabecera del perfil de la etiqueta, o None si ya no esta en ningun perfil."""
    return _mapa().get(label)


def parse_label(label: str) -> Tuple[int, int]:
    m = _LABEL_RE.search(label or "")
    if not m:
        raise ValueError(f"Etiqueta de resolución no reconocida: {label!r}. "
                         f"¿Hay perfiles con 'resoluciones' en modelos/ o video/?")
    return int(m.group(1)), int(m.group(2))


def es_fija(label: str) -> bool:
    """La resolucion lleva «fija» en su nombre: el modelo solo admite ese lienzo."""
    m = _NOMBRE_RE.search(label or "")
    return bool(m and "fija" in m.group(1).lower())


def orientar(w: int, h: int, orientacion: str) -> Tuple[int, int]:
    if orientacion == "vertical":
        return min(w, h), max(w, h)
    if orientacion == "horizontal":
        return max(w, h), min(w, h)
    return w, h


def multiplo(w: int, h: int) -> int:
    """El mayor de 64, 32, 16 u 8 que divide los dos lados (8 si ninguno)."""
    for m in (64, 32, 16, 8):
        if w % m == 0 and h % m == 0:
            return m
    return 8


def _int(v: Any) -> Optional[int]:
    try:
        i = int(v)
    except (TypeError, ValueError):
        return None
    return i if i > 0 else None


def multiplo_del_modelo(meta: Optional[Dict[str, Any]], w: int, h: int) -> Tuple[int, bool]:
    """(multiplo, declarado): el 'multiplo' del perfil si lo declara; si no, el que se deduce de w×h."""
    m = _int((meta or {}).get("multiplo"))
    return (m, True) if m else (multiplo(w, h), False)


def rejilla_del_modelo(meta: Optional[Dict[str, Any]]) -> Optional[Tuple[int, int, Optional[int], Optional[int]]]:
    """(paso, resto, maximo, minimo) de 'rejilla_fotogramas' del perfil, o None si no declara rejilla."""
    r = (meta or {}).get("rejilla_fotogramas")
    if not (isinstance(r, (list, tuple)) and len(r) == 2):
        return None
    paso, resto = _int(r[0]), _int(r[1])
    if not paso or resto is None:
        return None
    return paso, resto, _int((meta or {}).get("fotogramas_max")), _int((meta or {}).get("fotogramas_min"))


def en_rejilla(n: int, paso: int, resto: int, maximo: Optional[int] = None) -> int:
    """El mayor k·paso + resto que no pasa de n (ni de 'maximo'); 0 si ni el primero cabe."""
    tope = min(n, maximo) if maximo else n
    if tope < resto:
        return 0
    return (tope - resto) // paso * paso + resto


def redondear(v: float, m: int) -> int:
    return max(m, int(round(v / m)) * m)


def orientacion_de(iw: int, ih: int) -> str:
    if ih > iw:
        return "vertical"
    if iw > ih:
        return "horizontal"
    return "tal cual"


def lienzo_a_la_entrada(w: int, h: int, iw: int, ih: int, m: int) -> Tuple[int, int]:
    """Lienzo con la proporcion de la entrada (iw×ih) y los megapixeles de w×h, en multiplos de m."""
    asp = iw / ih
    ancho = math.sqrt(w * h * asp)
    alto = ancho / asp
    return redondear(ancho, m), redondear(alto, m)


def ventana(iw: int, ih: int, w: int, h: int, encuadre: str = "centro",
            caja: Optional[Tuple[int, int, int, int]] = None) -> Tuple[int, int, int, int]:
    """La mayor ventana (x0, y0, ancho, alto) con la proporcion w/h dentro de iw×ih, colocada segun 'encuadre'.
    'caja' = (x0, y0, x1, y1) de la persona, para 'según la máscara'."""
    if iw / ih > w / h:
        ch, cw = ih, min(iw, int(round(ih * w / h)))
    else:
        cw, ch = iw, min(ih, int(round(iw * h / w)))
    libre_x, libre_y = iw - cw, ih - ch
    x0, y0 = int(round(libre_x / 2)), int(round(libre_y / 2))
    if encuadre == "arriba":
        y0 = 0
    elif encuadre == "abajo":
        y0 = libre_y
    elif encuadre == "izquierda":
        x0 = 0
    elif encuadre == "derecha":
        x0 = libre_x
    elif encuadre == SEGUN_MASCARA and caja is not None:
        cx, cy = (caja[0] + caja[2]) / 2, (caja[1] + caja[3]) / 2
        x0 = min(max(0, int(round(cx - cw / 2))), libre_x)
        y0 = min(max(0, int(round(cy - ch / 2))), libre_y)
    return x0, y0, cw, ch


def recorte_centrado(iw: int, ih: int, w: int, h: int) -> Tuple[int, int]:
    """Pixeles que se quitan a la izquierda y arriba (x, y) al recortar iw×ih al centro a la proporcion w/h."""
    x0, y0, _, _ = ventana(iw, ih, w, h, "centro")
    return x0, y0


def encaje(iw: int, ih: int, w: int, h: int) -> Tuple[int, int, int, int]:
    """La entrada entera dentro de w×h sin recortar: (ancho, alto, x0, y0) de la imagen encajada."""
    s = min(w / iw, h / ih)
    fw, fh = min(w, max(1, int(round(iw * s)))), min(h, max(1, int(round(ih * s))))
    return fw, fh, (w - fw) // 2, (h - fh) // 2


def _mascara_3d(mascara):
    """MASK [B,H,W] o [H,W] -> [B,H,W]."""
    mh, mw = int(mascara.shape[-2]), int(mascara.shape[-1])
    return mascara.reshape(-1, mh, mw)


def caja_de_mascara(mascara, iw: int, ih: int) -> Optional[Tuple[int, int, int, int]]:
    """Caja (x0, y0, x1, y1) en pixeles de la entrada de la union de todos los fotogramas de una MASK; None si esta vacia."""
    m3 = _mascara_3d(mascara)
    mh, mw = int(m3.shape[-2]), int(m3.shape[-1])
    union = (m3 > 0.5).sum(0) > 0
    filas = [bool(v) for v in union.any(1).tolist()]
    cols = [bool(v) for v in union.any(0).tolist()]
    if not any(filas):
        return None
    y0, y1 = filas.index(True), mh - 1 - filas[::-1].index(True)
    x0, x1 = cols.index(True), mw - 1 - cols[::-1].index(True)
    sx, sy = iw / mw, ih / mh
    return int(x0 * sx), int(y0 * sy), int(math.ceil((x1 + 1) * sx)), int(math.ceil((y1 + 1) * sy))


def _mover_ejes(x, a: int, b: int):
    if hasattr(x, "movedim"):
        return x.movedim(a, b)
    import numpy as np  # tests sin torch
    return np.moveaxis(x, a, b)


def _cat(partes):
    if hasattr(partes[0], "movedim"):
        import torch
        return torch.cat(partes, 0)
    import numpy as np
    return np.concatenate(partes, 0)


def _ceros_como(x, shape):
    if hasattr(x, "movedim"):
        import torch
        return torch.zeros(shape, dtype=x.dtype, device=x.device)
    import numpy as np
    return np.zeros(shape, dtype=x.dtype)


def _por_tramos(x, fn):
    """Aplica fn a x por tramos de TRAMO fotogramas y los junta: el lote entero no se copia de una vez."""
    n = int(x.shape[0])
    if n <= TRAMO:
        return fn(x)
    return _cat([fn(x[i:i + TRAMO]) for i in range(0, n, TRAMO)])


def _escalar(imagen, w: int, h: int, crop: str = "disabled"):
    """IMAGE B×H×W×C → B×h×w×C con comfy.utils.common_upscale (area al reducir, bicubic al ampliar)."""
    import comfy.utils  # solo existe dentro de ComfyUI; los tests lo sustituyen
    ih, iw = int(imagen.shape[1]), int(imagen.shape[2])
    metodo = "area" if w * h < iw * ih else "bicubic"
    s = comfy.utils.common_upscale(_mover_ejes(imagen, -1, 1), w, h, metodo, crop)
    s = _mover_ejes(s, 1, -1)
    return s.clip(0.0, 1.0) if metodo == "bicubic" else s


def _escalar_mascara(m3, w: int, h: int):
    """MASK B×H×W → B×h×w (area al reducir, bilinear al ampliar)."""
    import comfy.utils
    mh, mw = int(m3.shape[1]), int(m3.shape[2])
    if (mw, mh) == (w, h):
        return m3 * 1.0
    metodo = "area" if w * h < mw * mh else "bilinear"
    s = comfy.utils.common_upscale(m3[:, None], w, h, metodo, "disabled")[:, 0]
    return s.clip(0.0, 1.0)


def recortar_y_escalar(imagen, x0: int, y0: int, cw: int, ch: int, w: int, h: int):
    return _por_tramos(imagen, lambda t: _escalar(t[:, y0:y0 + ch, x0:x0 + cw, :3], w, h))


def recortar_mascara(mascara, iw: int, ih: int, x0: int, y0: int, cw: int, ch: int, w: int, h: int):
    """La mascara con la misma ventana que la imagen (escalada si la mascara es de otro tamaño), al lienzo w×h."""
    m3 = _mascara_3d(mascara)
    mh, mw = int(m3.shape[1]), int(m3.shape[2])
    sx, sy = mw / iw, mh / ih
    mx0, my0 = int(round(x0 * sx)), int(round(y0 * sy))
    mcw, mch = max(1, int(round(cw * sx))), max(1, int(round(ch * sy)))
    return _por_tramos(m3, lambda t: _escalar_mascara(t[:, my0:my0 + mch, mx0:mx0 + mcw], w, h))


def rellenar(imagen, w: int, h: int, difuminado: bool):
    """La entrada entera encajada en w×h; el resto, negro o la imagen muy difuminada."""
    ih, iw = int(imagen.shape[1]), int(imagen.shape[2])
    fw, fh, ox, oy = encaje(iw, ih, w, h)

    def tramo(t):
        img = t[..., :3]
        peque = _escalar(img, max(1, w // 16), max(1, h // 16), "center")
        fondo = _escalar(peque, w, h)
        lienzo = fondo * (1.0 if difuminado else 0.0)
        lienzo[:, oy:oy + fh, ox:ox + fw, :] = _escalar(img, fw, fh)
        return lienzo
    return _por_tramos(imagen, tramo)


def rellenar_mascara(mascara, iw: int, ih: int, w: int, h: int):
    """La mascara entera encajada como la imagen en 'rellenar'; las bandas, a 0."""
    m3 = _mascara_3d(mascara)
    fw, fh, ox, oy = encaje(iw, ih, w, h)

    def tramo(t):
        lienzo = _ceros_como(t, (int(t.shape[0]), h, w))
        lienzo[:, oy:oy + fh, ox:ox + fw] = _escalar_mascara(t, fw, fh)
        return lienzo
    return _por_tramos(m3, tramo)


def _marco(p, x0: int, y0: int, cw: int, ch: int, grosor: int, color: Tuple[float, float, float]):
    for c in range(3):
        p[:, y0:y0 + grosor, x0:x0 + cw, c] = color[c]
        p[:, y0 + ch - grosor:y0 + ch, x0:x0 + cw, c] = color[c]
        p[:, y0:y0 + ch, x0:x0 + grosor, c] = color[c]
        p[:, y0:y0 + ch, x0 + cw - grosor:x0 + cw, c] = color[c]


def vista_previa_recorte(imagen, x0: int, y0: int, cw: int, ch: int, caja=None):
    """Primer fotograma: lo que se corta, oscurecido; lo que se queda, con marco verde; la persona, en amarillo."""
    p = imagen[:1, ..., :3] * 1.0
    ih, iw = int(p.shape[1]), int(p.shape[2])
    p[:, :y0] *= 0.3
    p[:, y0 + ch:] *= 0.3
    p[:, y0:y0 + ch, :x0] *= 0.3
    p[:, y0:y0 + ch, x0 + cw:] *= 0.3
    grosor = max(2, int(round(min(iw, ih) / 200)))
    if caja is not None:
        _marco(p, caja[0], caja[1], max(1, caja[2] - caja[0]), max(1, caja[3] - caja[1]), max(1, grosor // 2), (1.0, 0.85, 0.0))
    _marco(p, x0, y0, cw, ch, grosor, (0.0, 1.0, 0.2))
    return p


def _mp(w: int, h: int) -> str:
    return f"{w * h / 1e6:.2f}".replace(".", ",")


def _pct(v: float) -> str:
    return f"{v * 100:.1f}".replace(".", ",") + " %"


class RafaResolution:
    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        # ComfyUI vuelve a llamar a INPUT_TYPES en cada /object_info: una resolucion
        # nueva en un perfil aparece al refrescar las definiciones de nodos.
        return {
            "required": {
                "resolucion": (opciones(), {"tooltip": "De la clave 'resoluciones' de los perfiles de modelos/ y video/: elige una del modelo que va a generar. Si el nombre dice «fija», el lienzo no se adapta a la entrada."}),
                "orientacion": (ORIENTACIONES, {"default": SEGUN,
                                                "tooltip": "'según la entrada': vertical u horizontal como la imagen o el vídeo conectado. Sin entrada, como 'tal cual'."}),
            },
            "optional": {
                "imagen": ("IMAGE", {"tooltip": "Imagen de partida, o los fotogramas del vídeo de partida. Sale ajustada al lienzo, sin estirar, y el vídeo, cortado a los fotogramas que admite el modelo. Las referencias no pasan por aquí."}),
                "ajuste": (AJUSTES, {"default": LIENZO_A_LA_ENTRADA,
                                     "tooltip": "'lienzo a la entrada': el lienzo toma la proporción de la entrada (solo se pierden los píxeles del redondeo). 'cortar al lienzo': se queda la resolución elegida y se recorta por donde diga 'encuadre'. 'rellenar': la entrada entera, sin recortar, con bandas negras o difuminadas que el modelo verá."}),
                "encuadre": (ENCUADRES, {"default": "centro",
                                         "tooltip": "Por dónde se corta. 'según la máscara' centra el recorte en la persona de la máscara conectada (la unión de todos los fotogramas, para que el encuadre no se mueva)."}),
                "mascara": ("MASK", {"tooltip": "Opcional: la persona (p. ej. de SAM), para el encuadre 'según la máscara' y para avisar si no cabe entera. Sale por 'mascara' con el mismo recorte que la imagen."}),
                "ancho_fijo": ("INT", {"forceInput": True, "tooltip": "Opcional: el 'width' de otro nodo Resolución. Con 'alto_fijo', el lienzo es ese, exacto: para que el último fotograma, un fotograma fijado o un pintado caigan en el mismo lienzo que el primero."}),
                "alto_fijo": ("INT", {"forceInput": True, "tooltip": "Opcional: el 'height' de otro nodo Resolución (va con 'ancho_fijo')."}),
            },
        }

    RETURN_TYPES = ("INT", "INT", "IMAGE", "IMAGE", "STRING", "INT", "MASK")
    RETURN_NAMES = ("width", "height", "imagen", "vista_previa", "info", "fotogramas", "mascara")
    FUNCTION = "resolver"
    CATEGORY = "rafa"

    @classmethod
    def VALIDATE_INPUTS(cls, resolucion):
        # Al nombrar 'resolucion' aqui, ComfyUI no la compara con la lista del desplegable
        # («Value not in list»): vale cualquier etiqueta con la forma «— ancho×alto».
        try:
            parse_label(resolucion)
        except ValueError as e:
            return str(e)
        return True

    @classmethod
    def IS_CHANGED(cls, resolucion="", **kwargs):
        # El resto de entradas ya entra en la cache de ComfyUI; aqui, lo que se lee del perfil.
        meta = meta_de(resolucion) or {}
        return repr((meta.get("multiplo"), meta.get("rejilla_fotogramas"),
                     meta.get("fotogramas_max"), meta.get("fotogramas_min")))

    def resolver(self, resolucion, orientacion=SEGUN, imagen=None, ajuste=LIENZO_A_LA_ENTRADA,
                 encuadre="centro", mascara=None, ancho_fijo=0, alto_fijo=0):
        w0, h0 = parse_label(resolucion)
        meta = meta_de(resolucion)
        m, declarado = multiplo_del_modelo(meta, w0, h0)
        avisos = []
        if meta is None:
            avisos.append(f"no encuentro el perfil de «{resolucion}»: el múltiplo ({m}) sale de la resolución")
        if declarado and (w0 % m or h0 % m):
            avisos.append(f"{w0}×{h0} no es múltiplo de {m}, que pide el modelo: se redondea")
        elif m < 16:
            avisos.append(f"{w0}×{h0} no es múltiplo de 16")
        forzado = None
        if ancho_fijo and alto_fijo and int(ancho_fijo) > 0 and int(alto_fijo) > 0:
            fw0, fh0 = int(ancho_fijo), int(alto_fijo)
            if declarado and (fw0 % m or fh0 % m):
                avisos.append(f"el lienzo forzado {fw0}×{fh0} no es múltiplo de {m}: se redondea")
                fw0, fh0 = redondear(fw0, m), redondear(fh0, m)
            forzado = (fw0, fh0)

        if imagen is None:
            w, h = orientar(w0, h0, "tal cual" if orientacion == SEGUN else orientacion)
            if declarado:
                w, h = redondear(w, m), redondear(h, m)
            if forzado:
                w, h = forzado
            info = f"sin entrada · lienzo {w}×{h} ({_mp(w, h)} MP)"
            if avisos:
                info += " · aviso: " + "; ".join(avisos)
            print(f"{LOG} {info}")
            return (w, h, None, None, info, 0, None)

        n, ih, iw = int(imagen.shape[0]), int(imagen.shape[1]), int(imagen.shape[2])
        nm = int(_mascara_3d(mascara).shape[0]) if mascara is not None else 0
        cortado = ""
        rej = rejilla_del_modelo(meta)
        if rej and n > 1:
            paso, resto, maximo, minimo = rej
            n2 = en_rejilla(n, paso, resto, maximo)
            if n2 == 0:
                avisos.append(f"el vídeo tiene {n} fotogramas: el modelo pide al menos {resto}; sale tal cual")
            else:
                if minimo and n2 < minimo:
                    avisos.append(f"quedan {n2} fotogramas y el modelo pide al menos {minimo}")
                if n2 < n:
                    cortado = f"fotogramas {n} → {n2} (rejilla {paso}·n + {resto} del modelo)"
                    imagen = imagen[:n2]
                    if nm == n:
                        mascara = mascara.reshape(-1, *mascara.shape[-2:])[:n2]
                    n = n2

        o_entrada = orientacion_de(iw, ih)
        if ajuste == LIENZO_A_LA_ENTRADA and es_fija(resolucion):
            ajuste = CORTAR_AL_LIENZO
            avisos.append("resolución fija del modelo: se corta al lienzo en vez de adaptarlo")

        if ajuste == LIENZO_A_LA_ENTRADA:
            if orientacion in ("vertical", "horizontal") and o_entrada not in ("tal cual", orientacion):
                avisos.append(f"pedida {orientacion}, la entrada es {o_entrada}: manda la entrada")
            w, h = lienzo_a_la_entrada(w0, h0, iw, ih, m)
        else:
            o = o_entrada if orientacion == SEGUN else orientacion  # cuadrada: 'tal cual', la del perfil
            w, h = orientar(w0, h0, o)
            if declarado:
                w, h = redondear(w, m), redondear(h, m)

        if forzado:
            w, h = forzado
            if ajuste == LIENZO_A_LA_ENTRADA:
                ajuste = CORTAR_AL_LIENZO
            avisos.append(f"lienzo forzado a {w}×{h} por ancho_fijo y alto_fijo")

        caja = caja_de_mascara(mascara, iw, ih) if mascara is not None else None
        if encuadre == SEGUN_MASCARA and caja is None:
            avisos.append("encuadre 'según la máscara' sin máscara (o vacía): se recorta al centro")

        mask_out = None
        if ajuste in (RELLENAR_NEGRO, RELLENAR_DIFUMINADO):
            out = rellenar(imagen, w, h, ajuste == RELLENAR_DIFUMINADO)
            if mascara is not None:
                mask_out = rellenar_mascara(mascara, iw, ih, w, h)
            fw, fh, ox, oy = encaje(iw, ih, w, h)
            if ox:
                hecho = f"relleno de {ox} px a cada lado, sin recortar"
            elif oy:
                hecho = f"relleno de {oy} px arriba y abajo, sin recortar"
            else:
                hecho = "sin relleno ni recorte"
            vista = out[:1] * 1.0
        else:
            x0, y0, cw, ch = ventana(iw, ih, w, h, encuadre, caja)
            out = recortar_y_escalar(imagen, x0, y0, cw, ch, w, h)
            if mascara is not None:
                mask_out = recortar_mascara(mascara, iw, ih, x0, y0, cw, ch, w, h)
            izq, der, arr, aba = x0, iw - x0 - cw, y0, ih - y0 - ch
            if izq or der:
                hecho = f"recorte: {izq} px a la izquierda y {der} a la derecha ({_pct((izq + der) / iw)} del ancho)"
            elif arr or aba:
                hecho = f"recorte: {arr} px arriba y {aba} abajo ({_pct((arr + aba) / ih)} del alto)"
            else:
                hecho = "sin recorte"
            if (izq + der) / iw > AVISO_RECORTE or (arr + aba) / ih > AVISO_RECORTE:
                avisos.append("se pierde más de un 5 % de un lado: mira la vista previa")
            if caja is not None:
                fuera = max(0, x0 - caja[0]) + max(0, caja[2] - (x0 + cw)) + max(0, y0 - caja[1]) + max(0, caja[3] - (y0 + ch))
                if fuera:
                    avisos.append(f"la persona no cabe entera: se cortan {fuera} px de ella")
            vista = vista_previa_recorte(imagen, x0, y0, cw, ch, caja)

        info = (f"entrada {iw}×{ih} ({o_entrada}) · lienzo {w}×{h} ({_mp(w, h)} MP, múltiplo {m}, {ajuste}"
                + ("" if ajuste in (RELLENAR_NEGRO, RELLENAR_DIFUMINADO) else f", encuadre {encuadre}")
                + f") · {hecho}" + (f" · {n} fotogramas" if n > 1 else "") + (f" · {cortado}" if cortado else ""))
        if avisos:
            info += " · aviso: " + "; ".join(avisos)
        print(f"{LOG} {info}")
        return (w, h, out, vista, info, n, mask_out)


NODE_CLASS_MAPPINGS = {"RafaResolution": RafaResolution}
NODE_DISPLAY_NAME_MAPPINGS = {"RafaResolution": "Resolución (Rafa)"}
