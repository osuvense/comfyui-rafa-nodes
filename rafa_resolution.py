# -*- coding: utf-8 -*-
"""
rafa_resolution.py — Resolución (Rafa), nodo de resoluciones v3
Parte del repo comfyui-rafa-nodes - github.com/osuvense/comfyui-rafa-nodes
Diseno: [REF]-nodo-prompt-generator.md § 8 (knowledge del project, no en el repo).

Mismo criterio que Prompt Studio: las resoluciones viven en los perfiles .md
(<RAFA_PERFILES_DIR>/modelos/<id>.md y <RAFA_PERFILES_DIR>/video/<id>.md, clave
'resoluciones' de la cabecera YAML), no en el codigo. Cada entrada es [ancho, alto]
o [ancho, alto, "nombre"].

El desplegable lista '<nombre del modelo> — <ancho>×<alto>[ (nombre)]' de todos los
perfiles. Al ejecutar, el ancho y el alto se leen de la propia etiqueta, no del
archivo: la salida depende solo de los widgets y de la entrada (cache de ComfyUI
estable) y el nodo funciona aunque el perfil cambie o falte en ese momento.

v3 (24/12/2026): puente entre la entrada y la generacion (Rafa: que sirva «de puente
tambien entre la imagen de partida o el video de partida y la generacion»; requisito
del 22/12: que nada se deforme). Con una imagen, o los fotogramas de un video,
conectados en 'imagen':
- Orientacion 'según la entrada': vertical u horizontal como la entrada (si es
  cuadrada, la del perfil). Sin entrada equivale a 'tal cual'.
- Ajuste 'lienzo a la entrada': el lienzo toma la proporcion de la entrada, con los
  mismos megapixeles que la resolucion elegida, redondeado al multiplo del modelo.
  El multiplo es el mayor de 64, 32, 16 u 8 que divide la resolucion elegida: las
  del perfil ya cumplen lo que pide su modelo (H3 pide lados en multiplos de 32).
- Ajuste 'cortar al lienzo': se queda la resolucion elegida (orientada) y la entrada
  se recorta al centro a esa proporcion.
- Salida 'imagen': la entrada recortada al centro y escalada al lienzo, todos los
  fotogramas, sin estirar (el mismo recorte que ImageScale con crop 'center'). Es la
  que va al nodo de video: el de imagen a video de H3 estira la imagen al lienzo.
  Reduce con 'area' y amplia con 'bicubic'. Sin entrada sale None.
- Salida 'info': lo que se ha hecho, en una linea.
Sin 'imagen' conectada, el ancho y el alto salen igual que en la v2.

El nodo viejo (ResolutionPreset, lista fija en el codigo) no se toca: lo usan los
workflows y el bot.
"""
import math
import re
from typing import Any, Dict, List, Tuple

try:
    from .rafa_prompt_studio import _list_ids, load_profile, SIN_PERFILES
except ImportError:  # tests, cargado fuera del paquete
    from rafa_prompt_studio import _list_ids, load_profile, SIN_PERFILES

LOG = "[RafaResolution]"
SEGUN = "según la entrada"
ORIENTACIONES = ["tal cual", "vertical", "horizontal", SEGUN]
LIENZO_A_LA_ENTRADA = "lienzo a la entrada"
CORTAR_AL_LIENZO = "cortar al lienzo"
AJUSTES = [LIENZO_A_LA_ENTRADA, CORTAR_AL_LIENZO]
CARPETAS = ("modelos", "video")
_LABEL_RE = re.compile(r"—\s*(\d+)×(\d+)")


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


def opciones() -> List[str]:
    opts = []
    for sub in CARPETAS:
        for mid in _list_ids(sub):
            try:
                meta, _, _ = load_profile(sub, mid)
            except Exception as e:
                print(f"{LOG} perfil {sub}/{mid}.md ilegible: {e}")
                continue
            nombre = str(meta.get("nombre") or mid)
            for w, h, n in _entradas(meta):
                opts.append(f"{nombre} — {w}×{h}" + (f" ({n})" if n else ""))
    return opts or [SIN_PERFILES]


def parse_label(label: str) -> Tuple[int, int]:
    m = _LABEL_RE.search(label or "")
    if not m:
        raise ValueError(f"Etiqueta de resolución no reconocida: {label!r}. "
                         f"¿Hay perfiles con 'resoluciones' en modelos/ o video/?")
    return int(m.group(1)), int(m.group(2))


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
    return max(m, int(round(ancho / m)) * m), max(m, int(round(alto / m)) * m)


def recorte_centrado(iw: int, ih: int, w: int, h: int) -> Tuple[int, int]:
    """Pixeles que se quitan a cada lado (x, y) al recortar iw×ih al centro a la proporcion w/h.
    La misma cuenta que comfy.utils.common_upscale con crop='center'."""
    oa, na = iw / ih, w / h
    x = y = 0
    if oa > na:
        x = round((iw - iw * (na / oa)) / 2)
    elif oa < na:
        y = round((ih - ih * (oa / na)) / 2)
    return x, y


def escalar(imagen, w: int, h: int):
    """Recorta al centro y escala todos los fotogramas a w×h (IMAGE de ComfyUI: B×H×W×C)."""
    import comfy.utils  # solo existe dentro de ComfyUI; los tests lo sustituyen
    ih, iw = int(imagen.shape[1]), int(imagen.shape[2])
    metodo = "area" if w * h < iw * ih else "bicubic"
    s = comfy.utils.common_upscale(imagen.movedim(-1, 1), w, h, metodo, "center")
    s = s.movedim(1, -1)
    return s.clamp(0.0, 1.0) if metodo == "bicubic" else s


def _mp(w: int, h: int) -> str:
    return f"{w * h / 1e6:.2f}".replace(".", ",")


class RafaResolution:
    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        # ComfyUI vuelve a llamar a INPUT_TYPES en cada /object_info: una resolucion
        # nueva en un perfil aparece al refrescar las definiciones de nodos.
        return {
            "required": {
                "resolucion": (opciones(), {"tooltip": "De la clave 'resoluciones' de los perfiles de modelos/ y video/."}),
                "orientacion": (ORIENTACIONES, {"default": SEGUN,
                                                "tooltip": "'según la entrada': vertical u horizontal como la imagen o el vídeo conectado. Sin entrada, como 'tal cual'."}),
            },
            "optional": {
                "imagen": ("IMAGE", {"tooltip": "Imagen de partida, o los fotogramas del vídeo de partida. Sale recortada al centro y escalada al lienzo, sin estirar."}),
                "ajuste": (AJUSTES, {"default": LIENZO_A_LA_ENTRADA,
                                     "tooltip": "'lienzo a la entrada': el lienzo toma la proporción de la entrada con los megapíxeles de la resolución elegida. 'cortar al lienzo': se queda la resolución elegida y la entrada se recorta al centro."}),
            },
        }

    RETURN_TYPES = ("INT", "INT", "IMAGE", "STRING")
    RETURN_NAMES = ("width", "height", "imagen", "info")
    FUNCTION = "resolver"
    CATEGORY = "rafa"

    def resolver(self, resolucion, orientacion=SEGUN, imagen=None, ajuste=LIENZO_A_LA_ENTRADA):
        w0, h0 = parse_label(resolucion)
        m = multiplo(w0, h0)
        avisos = []
        if m < 16:
            avisos.append(f"{w0}×{h0} no es múltiplo de 16")

        if imagen is None:
            w, h = orientar(w0, h0, "tal cual" if orientacion == SEGUN else orientacion)
            info = f"sin entrada · lienzo {w}×{h} ({_mp(w, h)} MP)"
            if avisos:
                info += " · aviso: " + "; ".join(avisos)
            print(f"{LOG} {info}")
            return (w, h, None, info)

        n, ih, iw = int(imagen.shape[0]), int(imagen.shape[1]), int(imagen.shape[2])
        o_entrada = orientacion_de(iw, ih)
        if ajuste == CORTAR_AL_LIENZO:
            o = orientacion
            if orientacion == SEGUN:
                o = o_entrada  # cuadrada: 'tal cual', la del perfil
            w, h = orientar(w0, h0, o)
        else:
            if orientacion in ("vertical", "horizontal") and o_entrada not in ("tal cual", orientacion):
                avisos.append(f"pedida {orientacion}, la entrada es {o_entrada}: manda la entrada")
            w, h = lienzo_a_la_entrada(w0, h0, iw, ih, m)

        x, y = recorte_centrado(iw, ih, w, h)
        out = escalar(imagen, w, h)
        if x:
            corte = f"recorte al centro: {x} px a cada lado"
        elif y:
            corte = f"recorte al centro: {y} px arriba y abajo"
        else:
            corte = "sin recorte"
        info = (f"entrada {iw}×{ih} ({o_entrada}) · lienzo {w}×{h} ({_mp(w, h)} MP, múltiplo {m}, {ajuste}) · {corte}"
                + (f" · {n} fotogramas" if n > 1 else ""))
        if avisos:
            info += " · aviso: " + "; ".join(avisos)
        print(f"{LOG} {info}")
        return (w, h, out, info)


NODE_CLASS_MAPPINGS = {"RafaResolution": RafaResolution}
NODE_DISPLAY_NAME_MAPPINGS = {"RafaResolution": "Resolución (Rafa)"}
