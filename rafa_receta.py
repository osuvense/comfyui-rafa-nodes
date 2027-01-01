# -*- coding: utf-8 -*-
"""
rafa_receta.py — la «receta» de un archivo generado: de dónde salió, con qué intención y con qué ajustes
Parte del repo comfyui-rafa-nodes - github.com/osuvense/comfyui-rafa-nodes

Para animar una imagen que ya gusta, o para repetirla, hace falta saber cómo se hizo: la escena que pidió Rafa
(la intención), el prompt que se usó de verdad, los personajes con su LoRA y su fuerza, el modelo, el sampler, la
seed y el tamaño. Todo sale del propio archivo, sin ComfyUI y sin paquetes (biblioteca estándar de Python 3.9+;
ffprobe, si está, solo para WebM y MKV):

- Lectores (leer_info, leer_datos): PNG (tEXt, zTXt, iTXt, eXIf, delante o detrás de IDAT), JPEG (EXIF, XMP, COM),
  WebP (EXIF, XMP), MP4/MOV/M4V (moov/udta/meta: ilst con claves mdta o 4cc) y WebM/MKV (ffprobe). Solo se leen
  cabeceras: un MP4 de varios GB se recorre saltando sus datos.
- ComfyUI: el grafo (chunk o etiqueta 'prompt') se recorre desde el nodo que guardó el archivo hasta el sampler que
  lo produjo y, de ahí, al modelo (cadena de LoRAs hasta el cargador), al texto (encoders, PromptApprovalGate,
  Prompt Studio, nodos de texto), a la seed, al tamaño y al shift. Método general, sin casos por imagen: lo que no
  se puede seguir queda en 'nodos' y en 'avisos'.
- Prompt Studio y Prompt Studio FreeFuse registran cada prompt que generan en <output>/recetas/prompt_studio.jsonl
  (o RAFA_RECETAS_DIR), con una clave de sus inputs: el grafo solo guarda los inputs de Studio, no el texto que
  devolvió Claude. Prompt de vídeo apunta lo suyo (guion, diálogos…) en prompt_video.jsonl, en la misma carpeta.
- Draw Things (XMP: exif:UserComment en JSON y dc:description) y A1111/Forge (texto 'parameters').

Ojo con dos cosas del grafo guardado (se guarda al poner en cola, antes de ejecutar):
- PromptApprovalGate: su 'approved_text' es el prompt usado solo en «produccion (bucle)». En los otros modos el
  widget aún tiene lo de la vez anterior: manda lo que llega a la Puerta.
- Los nodos que muestran texto (ShowText, Show Any) guardan lo de la ejecución anterior: solo se usan si no hay
  otra vía, y con aviso.

Todo en funciones sin ComfyUI: la app «Metadatos» las importa tal cual (copia este archivo solo).
"""

import ast
import hashlib
import json
import math
import os
import re
import struct
import time
import zlib
from typing import Any, Dict, List, Optional, Tuple

LOG = "[RafaReceta]"
VERSION = "2.1"

STUDIO_CLASSES = ("RafaPromptStudio", "RafaPromptStudioFreeFuse")
# Inputs que forman la clave (los mismos para los dos Studios; los que no existan se ignoran)
CLAVE_CAMPOS = ("escena", "base", "lexico", "personaje_1", "personaje_2", "personaje_3", "personaje_4",
                "usar_estetica", "nsfw", "encuadre", "estilo", "variantes", "creatividad", "seed",
                "modelo_claude", "extra", "nombrar_rasgos_fijos", "reparto")
TEXT_ENCODERS = ("CLIPTextEncode", "CLIPTextEncodeFlux", "TextEncodeQwenImageEdit", "CLIPTextEncodeSDXL")
LORA_LOADERS = ("LoraLoader", "LoraLoaderModelOnly")
NINGUNO = "ninguno"
MAX_FF = 4  # huecos del Reparto FreeFuse (rafa_prompt_studio_freefuse.MAX_FF)


# ============================================================
# Registro de Prompt Studio
# ============================================================

def recetas_dir() -> str:
    d = os.getenv("RAFA_RECETAS_DIR", "").strip()
    if d:
        return d
    try:
        import folder_paths  # ComfyUI
        return os.path.join(folder_paths.get_output_directory(), "recetas")
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "_recetas")


def registro_path() -> str:
    return os.path.join(recetas_dir(), "prompt_studio.jsonl")


def _norm(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return round(v, 4)
    return v


def clave_studio(inputs: Dict[str, Any]) -> str:
    """Clave estable de una llamada a Prompt Studio a partir de sus inputs de widget."""
    d = {k: _norm(inputs[k]) for k in CLAVE_CAMPOS if k in inputs and not isinstance(inputs[k], list)}
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:32]


def registrar_studio(nodo: str, inputs: Dict[str, Any], prompt: str, negative: str,
                     extra: Optional[Dict[str, Any]] = None, path: Optional[str] = None) -> Optional[str]:
    """Anade una linea al registro. Nunca lanza: un fallo aqui no puede romper la generacion."""
    try:
        path = path or registro_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        limpio = {k: v for k, v in inputs.items() if k in CLAVE_CAMPOS}
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "nodo": nodo, "clave": clave_studio(inputs),
               "inputs": limpio, "prompt": prompt, "negative": negative}
        if inputs.get("personajes_reparto"):
            rec["personajes"] = list(inputs["personajes_reparto"])
        if extra:
            rec.update(extra)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec["clave"]
    except Exception as e:  # pragma: no cover
        print(f"{LOG} no se pudo registrar la receta: {e}")
        return None


_CACHE_JSONL: Dict[str, Tuple[Tuple[int, int], List[Dict[str, Any]], Dict[str, Any]]] = {}


def _jsonl(path: Optional[str]) -> List[Dict[str, Any]]:
    """Las filas de un .jsonl (en orden), en caché mientras no cambie el archivo (en un lote se lee una vez)."""
    return _jsonl_y_extra(path)[0]


def _jsonl_y_extra(path: Optional[str]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if not path:
        return [], {}
    try:
        st = os.stat(path)
    except OSError:
        return [], {}
    firma = (st.st_mtime_ns, st.st_size)
    c = _CACHE_JSONL.get(path)
    if c and c[0] == firma:
        return c[1], c[2]
    filas: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if isinstance(d, dict):
                    filas.append(d)
    except OSError:
        return [], {}
    extra: Dict[str, Any] = {}
    _CACHE_JSONL[path] = (firma, filas, extra)
    return filas, extra


def buscar_studio(inputs: Dict[str, Any], path: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], int]:
    """Registros cuyos inputs coinciden con los LITERALES del grafo (un input enlazado, p. ej. la
    escena que llega de Elegir idea, no esta en el grafo y no se compara). Devuelve el mas
    reciente y cuantos coinciden (>1 = ambiguo)."""
    path = path or registro_path()
    filas = _jsonl(path)
    if not filas:
        return None, 0
    lit = {k: _norm(v) for k, v in inputs.items() if k in CLAVE_CAMPOS and not isinstance(v, list)}
    if not lit:
        return None, 0
    exacta = clave_studio(inputs) if len(lit) == len([k for k in inputs if k in CLAVE_CAMPOS]) else None
    hallado, n = None, 0
    for rec in filas:
        if exacta and rec.get("clave") == exacta:
            hallado, n = rec, 1  # la clave exacta manda
            continue
        if exacta:
            continue
        ri = rec.get("inputs") or {}
        if all(_norm(ri.get(k)) == v for k, v in lit.items()):
            hallado, n = rec, n + 1
    return hallado, n


def _norm_texto(t: Any) -> str:
    return " ".join(t.split()) if isinstance(t, str) else ""


def _parecido(a: Any, b: Any) -> float:
    """0-1: cuánto se parecen dos textos, palabra a palabra (un prompt retocado en la Puerta da > 0,8;
    dos prompts distintos del mismo estilo, < 0,5)."""
    x, y = _norm_texto(a), _norm_texto(b)
    if not x or not y:
        return 0.0
    if x == y:
        return 1.0
    import difflib
    return difflib.SequenceMatcher(None, x.split()[:1500], y.split()[:1500], autojunk=False).ratio()


def buscar_por_prompt(texto: str, path: Optional[str] = None, campo: str = "prompt") -> Tuple[Optional[Dict[str, Any]], int]:
    """Filas de un registro (.jsonl) cuyo texto `campo` es el mismo que `texto` (sin contar espacios).
    Devuelve la más reciente y cuántas coinciden."""
    hits = filas_por_texto(texto, path, campo)
    return (hits[-1] if hits else None), len(hits)


def _ts_epoch(ts: Any, utc: bool = True) -> Optional[float]:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", str(ts or ""))
    if not m:
        return None
    t = tuple(int(x) for x in m.groups()) + (0, 0, -1)
    try:
        import calendar
        return float(calendar.timegm(t)) if utc else time.mktime(t)
    except (OverflowError, ValueError):
        return None


def antes_de(filas: List[Dict[str, Any]], momento: Optional[float], margen: float = 10.0) -> Optional[Dict[str, Any]]:
    """De varias filas de un registro, la última escrita antes de 'momento' (la fecha del archivo). Las horas de los
    registros son las del pod (UTC); si ninguna cuadra así, se prueba con la hora local (registro escrito en el Mac)."""
    if not momento or not filas:
        return None
    for utc in (True, False):
        ok = [(e, i) for i, f in enumerate(filas) for e in [_ts_epoch(f.get("ts"), utc)] if e is not None and e <= momento + margen]
        if ok:
            return filas[max(ok)[1]]
    return None


def filas_por_texto(texto: str, path: Optional[str] = None, campo: str = "prompt") -> List[Dict[str, Any]]:
    path = path or registro_path()
    n = _norm_texto(texto)
    if not n:
        return []
    filas, extra = _jsonl_y_extra(path)
    indice = extra.get(("indice", campo))
    if indice is None:
        indice = {}
        for f in filas:
            k = _norm_texto(f.get(campo))
            if k:
                indice.setdefault(k, []).append(f)
        extra[("indice", campo)] = indice
    return list(indice.get(n) or [])


def _filas_studio(inputs: Dict[str, Any], path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Las filas que encajan con las entradas literales de un Studio (misma lógica que buscar_studio)."""
    filas = _jsonl(path or registro_path())
    lit = {k: _norm(v) for k, v in inputs.items() if k in CLAVE_CAMPOS and not isinstance(v, list)}
    if not filas or not lit:
        return []
    exacta = clave_studio(inputs) if len(lit) == len([k for k in inputs if k in CLAVE_CAMPOS]) else None
    if exacta:
        return [r for r in filas if r.get("clave") == exacta]
    return [r for r in filas if all(_norm((r.get("inputs") or {}).get(k)) == v for k, v in lit.items())]


# ============================================================
# Lectura de archivos (sin Pillow)
# ============================================================

MAX_TEXTO = 64 * 1024 * 1024  # tope de lo que se descomprime o se lee de un campo de texto


def _lee(f, n: int) -> bytes:
    """n bytes exactos (o menos si se acaba el archivo)."""
    if n <= 0:
        return b""
    partes = []
    falta = n
    while falta > 0:
        b = f.read(falta)
        if not b:
            break
        partes.append(b)
        falta -= len(b)
    return b"".join(partes)


def _decod(b: bytes) -> str:
    """Texto de unos bytes: ASCII, UTF-8 si lo es, y si no latin-1 (lo que pide el PNG para tEXt)."""
    try:
        return b.decode("ascii")
    except UnicodeDecodeError:
        pass
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def _inflar(b: bytes) -> bytes:
    d = zlib.decompressobj()
    return d.decompress(b, MAX_TEXTO)


def _formato(cab: bytes) -> str:
    if cab.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if cab[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if cab[:4] == b"RIFF" and cab[8:12] == b"WEBP":
        return "webp"
    if cab[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot", b"uuid"):
        return "isobmff"
    if cab[:4] == b"\x1a\x45\xdf\xa3":
        return "ebml"
    if cab[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if cab[:4] in (b"II*\x00", b"MM\x00*"):
        return "tiff"
    return ""


# ---------- EXIF (TIFF) ----------

_EXIF_IFD0 = {
    0x010D: "DocumentName", 0x010E: "ImageDescription", 0x010F: "Make", 0x0110: "Model", 0x0112: "Orientation",
    0x0131: "Software", 0x0132: "DateTime", 0x013B: "Artist", 0x013C: "HostComputer", 0x8298: "Copyright",
    0x9C9B: "XPTitle", 0x9C9C: "XPComment", 0x9C9D: "XPAuthor", 0x9C9E: "XPKeywords", 0x9C9F: "XPSubject",
}
_EXIF_SUB = {
    0x829A: "ExposureTime", 0x829D: "FNumber", 0x8827: "ISO", 0x9003: "DateTimeOriginal", 0x9004: "DateTimeDigitized",
    0x9010: "OffsetTime", 0x9011: "OffsetTimeOriginal", 0x920A: "FocalLength", 0x9286: "UserComment",
    0x9290: "SubSecTime", 0xA002: "PixelXDimension", 0xA003: "PixelYDimension", 0xA420: "ImageUniqueID",
    0xA430: "CameraOwnerName", 0xA431: "BodySerialNumber", 0xA433: "LensMake", 0xA434: "LensModel",
    0xA435: "LensSerialNumber",
}
_EXIF_GPS = {0: "GPSVersionID", 1: "GPSLatitudeRef", 2: "GPSLatitude", 3: "GPSLongitudeRef", 4: "GPSLongitude",
             5: "GPSAltitudeRef", 6: "GPSAltitude", 7: "GPSTimeStamp", 29: "GPSDateStamp"}
_EXIF_TAM = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 129: 1}


def _user_comment(raw: bytes) -> str:
    pre, cuerpo = raw[:8], raw[8:]
    if pre.startswith(b"ASCII"):
        return _decod(cuerpo.rstrip(b"\x00"))
    if pre.startswith(b"UNICODE"):
        if cuerpo[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return cuerpo.decode("utf-16", "replace").rstrip("\x00")
        # el orden de bytes varía según quién lo escribió: en texto latino, el byte alto de cada par es 0
        m = cuerpo[:400]
        pares = sum(1 for i in range(0, len(m) - 1, 2) if m[i] == 0)
        impares = sum(1 for i in range(1, len(m), 2) if m[i] == 0)
        return cuerpo.decode("utf-16-be" if pares >= impares else "utf-16-le", "replace").rstrip("\x00")
    if pre.startswith(b"JIS"):
        return cuerpo.decode("shift_jis", "replace").rstrip("\x00")
    if pre == b"\x00" * 8:
        return _decod(cuerpo.rstrip(b"\x00"))
    return _decod(raw.rstrip(b"\x00"))


def _exif(b: bytes, info: Dict[str, str], pref: str = "EXIF:") -> None:
    """Etiquetas de texto (y GPS) de un bloque EXIF/TIFF; van a info como 'EXIF:<Nombre>'."""
    if len(b) < 8:
        return
    e = "<" if b[:2] == b"II" else ">" if b[:2] == b"MM" else None
    if not e:
        return
    L = len(b)

    def u16(o):
        return struct.unpack(e + "H", b[o:o + 2])[0]

    def u32(o):
        return struct.unpack(e + "I", b[o:o + 4])[0]

    def valor(tag, typ, cnt, raw):
        if tag == 0x9286:
            return _user_comment(raw)
        if tag in (0x9C9B, 0x9C9C, 0x9C9D, 0x9C9E, 0x9C9F):
            return raw.decode("utf-16-le", "replace").rstrip("\x00")
        if typ in (2, 129):
            return _decod(raw.split(b"\x00", 1)[0] if typ == 2 else raw.rstrip(b"\x00"))
        if typ == 7:
            return _decod(raw.rstrip(b"\x00"))
        if typ in (3, 4, 9, 1, 6, 8):
            fmt = {1: "B", 6: "b", 3: "H", 8: "h", 4: "I", 9: "i"}[typ]
            n = len(raw) // struct.calcsize(fmt)
            vals = struct.unpack(e + fmt * n, raw[:n * struct.calcsize(fmt)])
            return vals[0] if len(vals) == 1 else list(vals)
        if typ in (5, 10):
            fmt = "I" if typ == 5 else "i"
            vals = []
            for i in range(len(raw) // 8):
                a, c = struct.unpack(e + fmt + fmt, raw[8 * i:8 * i + 8])
                vals.append(a / c if c else 0.0)
            return vals[0] if len(vals) == 1 else vals
        return None

    vistos = set()
    gps: Dict[str, Any] = {}

    def ifd(off, tabla, destino):
        if off in vistos or off + 2 > L or len(vistos) > 16:
            return
        vistos.add(off)
        n = u16(off)
        for i in range(min(n, 1024)):
            p = off + 2 + 12 * i
            if p + 12 > L:
                break
            tag, typ, cnt = u16(p), u16(p + 2), u32(p + 4)
            tam = _EXIF_TAM.get(typ, 1) * cnt
            if tag in (0x8769, 0x8825) and typ in (4, 13):
                ifd(u32(p + 8), _EXIF_SUB if tag == 0x8769 else _EXIF_GPS, gps if tag == 0x8825 else destino)
                continue
            nombre = tabla.get(tag)
            if not nombre or tam > MAX_TEXTO:
                continue
            vo = p + 8 if tam <= 4 else u32(p + 8)
            if vo + tam > L:
                continue
            try:
                v = valor(tag, typ, cnt, b[vo:vo + tam])
            except Exception:
                continue
            if v is None or v == "":
                continue
            destino[nombre] = v

    datos: Dict[str, Any] = {}
    try:
        ifd(u32(4), _EXIF_IFD0, datos)
    except Exception:
        pass
    for k, v in datos.items():
        info[pref + k] = v if isinstance(v, str) else json.dumps(v)
    if gps:
        def grados(v, ref):
            if isinstance(v, list) and len(v) >= 3:
                g = v[0] + v[1] / 60.0 + v[2] / 3600.0
            elif isinstance(v, (int, float)):
                g = float(v)
            else:
                return None
            return -g if str(ref).upper().startswith(("S", "W")) else g
        lat = grados(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef", ""))
        lon = grados(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef", ""))
        if lat is not None and lon is not None:
            info[pref + "GPSLatitude"] = f"{lat:.6f}"
            info[pref + "GPSLongitude"] = f"{lon:.6f}"
            info[pref + "GPS"] = f"{lat:.6f}, {lon:.6f}"
        if isinstance(gps.get("GPSAltitude"), (int, float)):
            info[pref + "GPSAltitude"] = f"{gps['GPSAltitude']:.1f}"
        for k in ("GPSDateStamp",):
            if isinstance(gps.get(k), str):
                info[pref + k] = gps[k]


# ---------- XMP ----------

def _xmp(xml: str, info: Dict[str, str]) -> None:
    """Campos de un paquete XMP como 'XMP:<prefijo>:<nombre>' (rdf:Alt → x-default; Seq/Bag → unidos con «; »)."""
    if not xml or "<!ENTITY" in xml or "<!DOCTYPE" in xml or len(xml) > MAX_TEXTO:
        return
    prefijos = {uri: p for p, uri in re.findall(r'xmlns:([\w.\-]+)\s*=\s*["\']([^"\']*)["\']', xml)}
    rdf = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
    xmlns_lang = "{http://www.w3.org/XML/1998/namespace}lang"

    def nombre(tag):
        m = re.match(r"^\{([^}]*)\}(.*)$", tag)
        if not m:
            return tag
        return f"{prefijos.get(m.group(1), m.group(1))}:{m.group(2)}"

    try:
        import xml.etree.ElementTree as ET
        t = xml.strip().lstrip("\ufeff")
        raiz = ET.fromstring(t.encode("utf-8"))
    except Exception:
        # XMP mal formado: lo mínimo, por expresión regular
        for campo in ("exif:UserComment", "dc:description", "xmp:CreatorTool", "dc:creator", "dc:rights"):
            m = re.search(r"<%s>(.*?)</%s>" % (re.escape(campo), re.escape(campo)), xml, re.S)
            if m:
                lis = re.findall(r"<rdf:li[^>]*>(.*?)</rdf:li>", m.group(1), re.S)
                v = lis[0] if lis else m.group(1)
                import html
                info.setdefault("XMP:" + campo, html.unescape(v).strip())
        return
    for desc in raiz.iter(rdf + "Description"):
        for k, v in desc.attrib.items():
            if k.startswith(rdf) or k.startswith("{http://www.w3.org/XML"):
                continue
            if v and v.strip():
                info.setdefault("XMP:" + nombre(k), v.strip())
        for hijo in desc:
            n = nombre(hijo.tag)
            lis = list(hijo.iter(rdf + "li"))
            if lis:
                pref = [li for li in lis if li.get(xmlns_lang) == "x-default"]
                if pref and any(c.tag == rdf + "Alt" for c in hijo):
                    v = (pref[0].text or "").strip()
                else:
                    v = "; ".join((li.text or "").strip() for li in lis if (li.text or "").strip())
            else:
                v = (hijo.text or "").strip()
                if not v and hijo.attrib.get(rdf + "resource"):
                    v = hijo.attrib[rdf + "resource"]
            if v:
                info.setdefault("XMP:" + n, v)


# ---------- PNG ----------

def _leer_png(f, info: Dict[str, str], datos: Dict[str, Any]) -> None:
    f.seek(8)
    total = int(datos.get("tamano") or 0)
    while True:
        h = _lee(f, 8)
        if len(h) < 8:
            break
        n, t = struct.unpack(">I4s", h)
        if total and f.tell() + n + 4 > total + 4 and t != b"IEND":
            datos.setdefault("errores", []).append("el PNG está cortado")
            break
        if t in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"IHDR", b"acTL") and n <= MAX_TEXTO:
            d = _lee(f, n)
            f.seek(4, 1)  # CRC
            try:
                if t == b"tEXt":
                    k, _, v = d.partition(b"\x00")
                    info[k.decode("latin-1")] = _decod(v)
                elif t == b"zTXt":
                    k, _, v = d.partition(b"\x00")
                    info[k.decode("latin-1")] = _decod(_inflar(v[1:]))
                elif t == b"iTXt":
                    k, _, v = d.partition(b"\x00")
                    comp, v = v[0], v[2:]
                    _lang, _, v = v.partition(b"\x00")
                    _trad, _, v = v.partition(b"\x00")
                    info[k.decode("latin-1")] = (_inflar(v) if comp else v).decode("utf-8", "replace")
                elif t == b"eXIf":
                    _exif(d, info)
                elif t == b"IHDR" and len(d) >= 8:
                    datos["ancho"], datos["alto"] = struct.unpack(">II", d[:8])
                elif t == b"acTL" and len(d) >= 4:
                    datos["fotogramas"] = struct.unpack(">I", d[:4])[0]
            except Exception as e:
                datos.setdefault("errores", []).append(f"chunk {t.decode('latin-1')}: {e}")
        else:
            f.seek(n + 4, 1)
        if t == b"IEND":
            break
    x = info.get("XML:com.adobe.xmp")
    if x:
        _xmp(x, info)


# ---------- JPEG ----------

def _leer_jpeg(f, info: Dict[str, str], datos: Dict[str, Any]) -> None:
    f.seek(2)
    xmp, ext, coms = None, {}, []
    while True:
        b = _lee(f, 1)
        if not b:
            break
        if b != b"\xff":
            break  # fuera de sitio: se para aquí
        m = _lee(f, 1)
        while m == b"\xff":
            m = _lee(f, 1)
        if not m:
            break
        mk = m[0]
        if mk in (0xD8, 0x01) or 0xD0 <= mk <= 0xD7:
            continue
        if mk == 0xD9:
            break
        ln = _lee(f, 2)
        if len(ln) < 2:
            break
        n = struct.unpack(">H", ln)[0] - 2
        if n < 0:
            break
        if mk == 0xDA:
            break  # empiezan los datos de la imagen: ya no hay metadatos
        sof = 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC)
        if mk in (0xE1, 0xFE) or sof:
            d = _lee(f, n)
            if mk == 0xE1 and d.startswith(b"Exif\x00"):
                _exif(d[6:], info)
            elif mk == 0xE1 and d.startswith(b"http://ns.adobe.com/xap/1.0/\x00"):
                xmp = _decod(d[29:])
            elif mk == 0xE1 and d.startswith(b"http://ns.adobe.com/xmp/extension/\x00") and len(d) > 75:
                guid, off = d[35:67], struct.unpack(">I", d[71:75])[0]
                ext.setdefault(guid, []).append((off, d[75:]))
            elif mk == 0xFE:
                coms.append(_decod(d).rstrip("\x00"))
            elif sof and len(d) >= 5:
                datos["alto"], datos["ancho"] = struct.unpack(">HH", d[1:5])
        else:
            f.seek(n, 1)
    if coms:
        info["COM"] = "\n".join(c for c in coms if c)
    if xmp:
        info["XMP"] = xmp
        _xmp(xmp, info)
    for partes in ext.values():
        x = _decod(b"".join(p for _, p in sorted(partes)))
        info.setdefault("XMP_extendido", x)
        _xmp(x, info)


# ---------- WebP ----------

def _leer_webp(f, info: Dict[str, str], datos: Dict[str, Any]) -> None:
    f.seek(12)
    marcos = 0
    while True:
        h = _lee(f, 8)
        if len(h) < 8:
            break
        t, n = h[:4], struct.unpack("<I", h[4:])[0]
        pad = n & 1
        if t in (b"EXIF", b"XMP ") and n <= MAX_TEXTO:
            d = _lee(f, n)
            f.seek(pad, 1)
            if t == b"EXIF":
                _exif(d[6:] if d.startswith(b"Exif\x00") else d, info)
            else:
                info["XMP"] = _decod(d)
                _xmp(info["XMP"], info)
        elif t in (b"VP8X", b"VP8 ", b"VP8L"):
            d = _lee(f, min(n, 16))
            f.seek(n - min(n, 16) + pad, 1)
            if t == b"VP8X" and len(d) >= 10:
                datos["ancho"] = 1 + int.from_bytes(d[4:7], "little")
                datos["alto"] = 1 + int.from_bytes(d[7:10], "little")
            elif t == b"VP8 " and len(d) >= 10 and "ancho" not in datos and d[3:6] == b"\x9d\x01\x2a":
                datos["ancho"] = struct.unpack("<H", d[6:8])[0] & 0x3FFF
                datos["alto"] = struct.unpack("<H", d[8:10])[0] & 0x3FFF
            elif t == b"VP8L" and len(d) >= 5 and "ancho" not in datos and d[0] == 0x2F:
                bits = int.from_bytes(d[1:5], "little")
                datos["ancho"] = (bits & 0x3FFF) + 1
                datos["alto"] = ((bits >> 14) & 0x3FFF) + 1
        else:
            if t == b"ANMF":
                marcos += 1
            f.seek(n + pad, 1)
    if marcos:
        datos["fotogramas"] = marcos


# ---------- MP4 / MOV / M4V (ISO BMFF) ----------

_MP4_CONT = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"udta", b"edts", b"dinf", b"mvex", b"tref"}
_MP4_HOJA = {b"mvhd": 4096, b"tkhd": 4096, b"mdhd": 4096, b"hdlr": 4096, b"stsd": 65536, b"ftyp": 4096,
             b"stts": 16 * 1024 * 1024}
_UUID_XMP = bytes.fromhex("BE7ACFCB97A942E89C71999491E3AFAC")
# Los nombres que da ffprobe a las etiquetas de cuatro letras (así salen igual en MP4 y en MKV)
_ILST_NOMBRES = {"\xa9nam": "title", "\xa9cmt": "comment", "desc": "description", "ldes": "synopsis",
                 "\xa9too": "encoder", "\xa9swr": "encoder", "\xa9day": "date", "\xa9ART": "artist",
                 "aART": "album_artist", "\xa9alb": "album", "cprt": "copyright", "\xa9gen": "genre",
                 "\xa9wrt": "composer", "\xa9xyz": "location", "\xa9mak": "make", "\xa9mod": "model",
                 "\xa9lyr": "lyrics", "tvsh": "show", "\xa9grp": "grouping", "keyw": "keywords",
                 "\xa9des": "description", "\xa9inf": "info", "\xa9aut": "author", "\xa9enc": "encoded_by"}


def _mp4_cajas(f, ini: int, fin: int):
    pos = ini
    while pos + 8 <= fin:
        f.seek(pos)
        h = _lee(f, 8)
        if len(h) < 8:
            return
        n, t = struct.unpack(">I4s", h)
        cab = 8
        if n == 1:
            x = _lee(f, 8)
            if len(x) < 8:
                return
            n, cab = struct.unpack(">Q", x)[0], 16
        elif n == 0:
            n = fin - pos
        if n < cab:
            return
        if pos + n > fin:
            n = fin - pos  # caja cortada: hasta donde llega
        yield pos, n, cab, t
        pos += n


def _mp4_valor(tipo: int, b: bytes) -> Optional[str]:
    if tipo in (1, 4):
        return b.decode("utf-8", "replace")
    if tipo in (2, 5):
        return b.decode("utf-16-be", "replace")
    if tipo == 3:
        return b.decode("shift_jis", "replace")
    if tipo in (21, 22, 65, 66, 67, 74, 75, 76, 77, 78) and 1 <= len(b) <= 8:
        return str(int.from_bytes(b, "big", signed=tipo in (21, 65, 66, 67, 74)))
    if tipo == 23 and len(b) == 4:
        return repr(struct.unpack(">f", b)[0])
    if tipo == 24 and len(b) == 8:
        return repr(struct.unpack(">d", b)[0])
    if tipo in (13, 14, 27):
        return f"(imagen incrustada, {len(b)} bytes)"
    if tipo == 0:
        try:
            s = b.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return s if s and s.isprintable() else None
    return None


def _leer_mp4(f, info: Dict[str, str], datos: Dict[str, Any]) -> None:
    fin = int(datos.get("tamano") or 0)
    pistas: List[Dict[str, Any]] = []
    est: Dict[str, Any] = {"keys": [], "mvhd": None}

    def leer(pos, n):
        f.seek(pos)
        return _lee(f, n)

    def ilst(ini, fin_):
        for pos, n, cab, t in _mp4_cajas(f, ini, fin_):
            idx = struct.unpack(">I", t)[0]
            if est["keys"] and 1 <= idx <= len(est["keys"]):
                nombre = est["keys"][idx - 1]
            else:
                c = t.decode("latin-1")
                nombre = _ILST_NOMBRES.get(c, c)
            vals, nm = [], None
            for p2, n2, c2, t2 in _mp4_cajas(f, pos + cab, pos + n):
                if t2 == b"data" and 8 <= n2 - c2 <= MAX_TEXTO:
                    d = leer(p2 + c2, n2 - c2)
                    v = _mp4_valor(struct.unpack(">I", d[:4])[0] & 0xFFFFFF, d[8:])
                    if v is not None:
                        vals.append(v)
                elif t2 == b"name" and 4 < n2 - c2 < 4096:
                    nm = leer(p2 + c2, n2 - c2)[4:].decode("utf-8", "replace")
            if t == b"----" and nm:
                nombre = nm
            if vals and nombre not in info:
                info[nombre] = vals[0] if len(vals) == 1 else "; ".join(vals)

    def hoja(t, d, ruta):
        pista = pistas[-1] if (b"trak" in ruta and pistas) else None
        if t == b"ftyp" and len(d) >= 4:
            datos["marca"] = d[:4].decode("latin-1", "replace").strip()
        elif t == b"mvhd" and len(d) >= 20:
            if d[0] == 1 and len(d) >= 32:
                cre, _, ts, dur = struct.unpack(">QQIQ", d[4:32])
            else:
                cre, _, ts, dur = struct.unpack(">IIII", d[4:20])
            est["mvhd"] = (ts, dur, cre)
        elif pista is None:
            return
        elif t == b"tkhd" and len(d) >= 84:
            w, h = struct.unpack(">II", d[-8:])
            pista["ancho"], pista["alto"] = w >> 16, h >> 16
            m = struct.unpack(">9i", d[-44:-8])
            ang = int(round(math.degrees(math.atan2(m[1] / 65536.0, m[0] / 65536.0)))) % 360
            if ang:
                pista["rotacion"] = ang
        elif t == b"mdhd" and len(d) >= 20:
            if d[0] == 1 and len(d) >= 32:
                _, _, ts, dur = struct.unpack(">QQIQ", d[4:32])
            else:
                _, _, ts, dur = struct.unpack(">IIII", d[4:20])
            pista["escala"], pista["dur"] = ts, dur
        elif t == b"hdlr" and ruta and ruta[-1] == b"mdia" and len(d) >= 12:
            pista["tipo"] = d[8:12].decode("latin-1", "replace")
        elif t == b"stsd" and len(d) >= 16:
            pista["codec"] = d[12:16].decode("latin-1", "replace").strip()
            if pista.get("tipo") == "vide" and len(d) >= 44:
                pista["ancho_codec"], pista["alto_codec"] = struct.unpack(">HH", d[40:44])
        elif t == b"stts" and len(d) >= 8:
            nent = min(struct.unpack(">I", d[4:8])[0], (len(d) - 8) // 8)
            tot, deltas = 0, set()
            for c, dl in struct.iter_unpack(">II", d[8:8 + 8 * nent]):
                tot += c
                if len(deltas) < 8:
                    deltas.add(dl)
            pista["muestras"], pista["deltas"] = tot, deltas

    def recorrer(ini, fin_, ruta):
        for pos, n, cab, t in _mp4_cajas(f, ini, fin_):
            cuerpo, tam = pos + cab, n - cab
            if t in _MP4_CONT:
                if t == b"trak":
                    pistas.append({})
                recorrer(cuerpo, pos + n, ruta + (t,))
            elif t == b"meta":
                pk = leer(cuerpo, 8)
                salto = 0 if pk[4:8] in (b"hdlr", b"keys", b"ilst", b"free", b"xml ", b"iinf", b"pitm", b"iloc") else 4
                recorrer(cuerpo + salto, pos + n, ruta + (t,))
            elif t == b"ilst":
                ilst(cuerpo, pos + n)
            elif t == b"keys":
                d = leer(cuerpo, min(tam, 1 << 20))
                claves = []
                if len(d) >= 8:
                    p = 8
                    for _ in range(min(struct.unpack(">I", d[4:8])[0], 4096)):
                        if p + 8 > len(d):
                            break
                        tk = struct.unpack(">I", d[p:p + 4])[0]
                        if tk < 8:
                            break
                        claves.append(d[p + 8:p + tk].decode("utf-8", "replace"))
                        p += tk
                est["keys"] = claves
            elif t in _MP4_HOJA:
                hoja(t, leer(cuerpo, min(tam, _MP4_HOJA[t])), ruta)
            elif t == b"uuid" and 16 < tam <= MAX_TEXTO:
                if leer(cuerpo, 16) == _UUID_XMP:
                    info.setdefault("XMP", _decod(leer(cuerpo + 16, tam - 16)))
            elif t == b"XMP_" and tam <= MAX_TEXTO:
                info.setdefault("XMP", _decod(leer(cuerpo, tam)))
            elif t[:1] == b"\xa9" and b"udta" in ruta and 4 <= tam <= (1 << 20):
                d = leer(cuerpo, tam)
                c = t.decode("latin-1")
                nombre = _ILST_NOMBRES.get(c, c)
                ln = struct.unpack(">H", d[:2])[0]
                txt = d[4:4 + ln] if 0 < ln <= len(d) - 4 else d
                info.setdefault(nombre, _decod(txt).rstrip("\x00"))

    recorrer(0, fin, ())
    if info.get("XMP"):
        _xmp(info["XMP"], info)
    video = next((p for p in pistas if p.get("tipo") == "vide"), None)
    audio = next((p for p in pistas if p.get("tipo") == "soun"), None)
    if video:
        datos["es_video"] = True
        datos["ancho"] = video.get("ancho") or video.get("ancho_codec")
        datos["alto"] = video.get("alto") or video.get("alto_codec")
        esc, dur, n = video.get("escala"), video.get("dur"), video.get("muestras")
        if esc and dur:
            datos["duracion_s"] = round(dur / esc, 3)
        if n:
            datos["fotogramas"] = n
            deltas = video.get("deltas") or set()
            if esc and len(deltas) == 1 and next(iter(deltas)):
                datos["fps"] = round(esc / next(iter(deltas)), 3)
            elif datos.get("duracion_s"):
                datos["fps"] = round(n / datos["duracion_s"], 3)
        if video.get("codec"):
            datos["codec"] = video["codec"]
        if video.get("rotacion"):
            datos["rotacion"] = video["rotacion"]
    if audio:
        datos["audio"] = audio.get("codec") or "sí"
    mv = est.get("mvhd")
    if mv and mv[0] and not datos.get("duracion_s") and mv[1] < 2 ** 62:
        datos["duracion_s"] = round(mv[1] / mv[0], 3)
    if mv and mv[2] and mv[2] > 86400 * 365:
        try:
            datos["creado_contenedor"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mv[2] - 2082844800))
        except (OverflowError, OSError, ValueError):
            pass


# ---------- WebM / MKV (ffprobe) ----------

def _ffprobe() -> Optional[str]:
    for c in ("/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe", "/usr/bin/ffprobe"):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    try:
        import shutil
        return shutil.which("ffprobe")
    except Exception:
        return None


def _leer_ffprobe(path: str, info: Dict[str, str], datos: Dict[str, Any]) -> None:
    exe = _ffprobe()
    if not exe:
        datos.setdefault("errores", []).append("sin ffprobe no se pueden leer los WebM ni los MKV")
        return
    import subprocess
    try:
        r = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        d = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except Exception as e:
        datos.setdefault("errores", []).append(f"ffprobe: {e}")
        return
    fmt = d.get("format") or {}
    for k, v in (fmt.get("tags") or {}).items():
        nombre = k.lower() if k.isupper() else k
        info.setdefault(nombre, str(v))
    for s in d.get("streams") or []:
        if s.get("codec_type") == "video" and not datos.get("es_video"):
            datos["es_video"] = True
            datos["ancho"], datos["alto"] = s.get("width"), s.get("height")
            datos["codec"] = s.get("codec_name")
            fr = str(s.get("avg_frame_rate") or s.get("r_frame_rate") or "")
            m = re.match(r"^(\d+)/(\d+)$", fr)
            if m and int(m.group(2)):
                datos["fps"] = round(int(m.group(1)) / int(m.group(2)), 3)
            if str(s.get("nb_frames") or "").isdigit():
                datos["fotogramas"] = int(s["nb_frames"])
        elif s.get("codec_type") == "audio" and not datos.get("audio"):
            datos["audio"] = s.get("codec_name") or "sí"
    try:
        datos["duracion_s"] = round(float(fmt.get("duration")), 3)
    except (TypeError, ValueError):
        pass
    if datos.get("es_video") and not datos.get("fotogramas") and datos.get("fps") and datos.get("duracion_s"):
        datos["fotogramas"] = int(round(datos["fps"] * datos["duracion_s"]))


# ---------- todo junto ----------

_RE_A1111 = re.compile(r"(?:^|\n)Steps: \d+, ")


def _normalizar(info: Dict[str, str]) -> None:
    """Claves comunes a partir de lo que trae cada formato: 'prompt'/'workflow' de ComfyUI en el EXIF de WebP
    y JPEG («prompt:{…}» en Model, «workflow:{…}» en Make…), y 'parameters' de A1111/Forge en el EXIF."""
    for k in list(info):
        if not k.startswith("EXIF:"):
            continue
        v = info[k]
        m = re.match(r"^\s*([A-Za-z_][\w\-]*):\s*([\[{].*)$", v, re.S) if isinstance(v, str) else None
        if m and m.group(1) not in info:
            try:
                json.loads(m.group(2))
            except Exception:
                continue
            info[m.group(1)] = m.group(2)
    for k in ("comment", "Comment", "description"):
        v = info.get(k)
        if isinstance(v, str) and v.lstrip()[:1] == "{" and ("prompt" not in info or "workflow" not in info):
            try:
                d = json.loads(v)
            except Exception:
                continue
            if isinstance(d, dict) and ("prompt" in d or "workflow" in d):
                for c in ("prompt", "workflow"):
                    x = d.get(c)
                    if c not in info and x is not None:
                        info[c] = x if isinstance(x, str) else json.dumps(x)
    if "parameters" not in info:
        for k in ("EXIF:UserComment", "EXIF:ImageDescription", "EXIF:XPComment", "COM", "Comment", "comment"):
            v = info.get(k)
            if isinstance(v, str) and _RE_A1111.search(v) and not v.lstrip().startswith("{"):
                info["parameters"] = v
                break


def leer_archivo(path: str) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """(info, datos): los textos de generación y metadatos de texto del archivo, y lo que se sabe de él
    (formato, tamaño, ancho, alto, y en vídeo fps, fotogramas, duración, códec, audio)."""
    info: Dict[str, str] = {}
    st = os.stat(path)
    datos: Dict[str, Any] = {"formato": "", "tamano": st.st_size, "mtime": st.st_mtime}
    with open(path, "rb", buffering=0) as f:
        cab = _lee(f, 32)
        fmt = _formato(cab)
        datos["formato"] = fmt
        try:
            if fmt == "png":
                _leer_png(f, info, datos)
            elif fmt == "jpeg":
                _leer_jpeg(f, info, datos)
            elif fmt == "webp":
                _leer_webp(f, info, datos)
            elif fmt == "isobmff":
                _leer_mp4(f, info, datos)
        except Exception as e:
            datos.setdefault("errores", []).append(f"{fmt or 'archivo'}: {type(e).__name__}: {e}")
    if fmt == "ebml":
        _leer_ffprobe(path, info, datos)
    for k in list(info):
        if not isinstance(info[k], str):
            info[k] = str(info[k])
    _normalizar(info)
    return info, datos


def leer_info(path: str) -> Dict[str, str]:
    """Los textos de generación de cualquier formato (PNG, JPEG, WebP, MP4/MOV/M4V, WebM/MKV), sin Pillow:
    'prompt' y 'workflow' de ComfyUI, 'parameters' de A1111, 'h3_*' de las cadenas H3, 'XMP:…' y 'EXIF:…'."""
    return leer_archivo(path)[0]


def leer_info_png(path: str) -> Dict[str, str]:
    """Chunks de texto del PNG (prompt, workflow, rafa_receta...). Es leer_info: misma salida."""
    return leer_info(path)


def leer_datos(path: str) -> Dict[str, Any]:
    """Formato, tamaño en bytes, ancho y alto, y en vídeo fps, fotogramas, duración, códec y audio."""
    return leer_archivo(path)[1]


# ============================================================
# Ayudas antiguas (se mantienen: las usan otros módulos y las pruebas)
# ============================================================

def _resolver_literal(grafo: Dict[str, Any], valor: Any, prof: int = 0) -> Optional[str]:
    """Un input de texto puede ser literal o un enlace [id, salida] a un nodo de texto simple."""
    if isinstance(valor, str):
        return valor
    if isinstance(valor, list) and len(valor) == 2 and prof < 4:
        nodo = grafo.get(str(valor[0])) or {}
        ins = nodo.get("inputs") or {}
        for k in ("text", "string", "value", "prompt"):
            if k in ins:
                return _resolver_literal(grafo, ins[k], prof + 1)
    return None


def ideas_path() -> str:
    d = os.getenv("RAFA_IDEAS_DIR", "").strip()
    if d:
        return os.path.join(d, "historial.jsonl")
    try:
        import folder_paths  # ComfyUI
        return os.path.join(folder_paths.get_output_directory(), "ideas", "historial.jsonl")
    except Exception:
        pass
    r = os.getenv("RAFA_RECETAS_DIR", "").strip()
    if r:  # output/recetas y output/ideas son hermanas (así llegan al Mac con el espejo de salidas)
        cand = os.path.join(os.path.dirname(os.path.abspath(r)), "ideas", "historial.jsonl")
        if os.path.isfile(cand):
            return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ideas", "historial.jsonl")


def escena_desde_ideas(grafo: Dict[str, Any], enlace: Any, path: Optional[str] = None) -> Tuple[str, str]:
    """Si la escena de Studio llega de Elegir idea <- Ideas, recupera del historial de Ideas la
    escena elegida (peticion + seed de Ideas y el numero de Elegir idea). Devuelve (escena, aviso)."""
    if not (isinstance(enlace, list) and len(enlace) == 2):
        return "", ""
    eleg = grafo.get(str(enlace[0])) or {}
    if eleg.get("class_type") != "RafaElegirIdea":
        return "", ""
    ei = eleg.get("inputs") or {}
    num, link = ei.get("numero"), ei.get("ideas")
    ideas_n = grafo.get(str(link[0])) if isinstance(link, list) else None
    if not isinstance(num, int) or not ideas_n or ideas_n.get("class_type") != "RafaIdeas":
        return "", "Escena enlazada a Elegir idea, pero no se pudo seguir hasta Ideas."
    ii = ideas_n.get("inputs") or {}
    pet, seed = ii.get("peticion"), ii.get("seed")
    path = path or ideas_path()
    if not isinstance(pet, str) or not os.path.isfile(path):
        return "", "No está el historial de Ideas para recuperar la escena."
    hallada, n = None, 0
    for t in _jsonl(path):
        if t.get("peticion") == pet and (seed is None or t.get("seed") == seed):
            hallada, n = t, n + 1
    if not hallada:
        return "", "La tanda de Ideas de esta imagen no está en el historial."
    ideas = hallada.get("ideas") or []
    if not (1 <= num <= len(ideas)):
        return "", f"Elegir idea pide la {num}, pero la tanda tiene {len(ideas)}."
    av = f"Escena recuperada del historial de Ideas (idea {num})." + (
        f" {n} tandas con la misma petición y seed: se usa la más reciente." if n > 1 else "")
    return str(ideas[num - 1].get("escena") or ""), av


def reparto_del_grafo(grafo: Dict[str, Any], enlace: Any) -> List[str]:
    """Personajes de RafaRepartoFreeFuse si la entrada 'reparto' de Studio esta enlazada a el."""
    if not (isinstance(enlace, list) and len(enlace) == 2):
        return []
    n = grafo.get(str(enlace[0])) or {}
    if n.get("class_type") != "RafaRepartoFreeFuse":
        return []
    ins = n.get("inputs") or {}
    cuantos = ins.get("cuantos") if isinstance(ins.get("cuantos"), int) else 4  # 03/12/2026: solo los N primeros
    return [ins[f"personaje_{i}"] for i in range(1, min(4, cuantos) + 1)
            if isinstance(ins.get(f"personaje_{i}"), str) and ins[f"personaje_{i}"] != "ninguno"]


# ============================================================
# El grafo de ComfyUI
# ============================================================

_SAMPLERS = {"KSampler": 0, "KSamplerAdvanced": 0, "SamplerCustom": 0, "SamplerCustomAdvanced": 0,
             "FreeFusePhase1Sampler": 2}
_SALIDA_VIDEO = ("SaveVideo", "SaveWEBM", "VHS_VideoCombine", "MiniMaxH3ChainSegmentSave", "MiniMaxH3ChainAssemble")
_NO_SALIDA = ("PreviewAny", "SaveLatent", "CheckpointSave", "ModelSave", "CLIPSave", "VAESave", "LoraSave",
              "SaveAudio", "SaveAudioMP3", "SaveAudioOpus", "SaveText")
_MEDIOS = ("images", "image", "video", "frames", "segment", "manifest")
_TEXTO_CLAVES = ("text", "prompt", "t5xxl", "text_g", "clip_l", "text_l", "positive_prompt", "user_prompt",
                 "bert", "mt5xl")
_CLAVES_PRIMITIVO = ("value", "seed", "noise_seed", "string", "text", "int", "float", "number", "boolean",
                     "Value", "Text", "String", "Number", "prompt")
_NO_TAMANO = {"model", "clip", "vae", "audio_vae", "positive", "negative", "conditioning", "mask", "masks",
              "control_net", "guider", "sampler", "sigmas", "noise", "clip_vision", "style_model", "model_patch",
              "state", "audio", "plan", "freefuse_data"}
_SCHEDULERS = {"KarrasScheduler": "karras", "ExponentialScheduler": "exponential", "PolyexponentialScheduler":
               "polyexponential", "VPScheduler": "vp", "BetaSamplingScheduler": "beta", "SDTurboScheduler": "sd_turbo",
               "AlignYourStepsScheduler": "align_your_steps", "GITSScheduler": "gits", "LaplaceScheduler": "laplace",
               "OptimalStepsScheduler": "optimal_steps", "Flux2Scheduler": "flux2", "LTXVScheduler": "ltxv"}
_GENERADORES_TEXTO = ("ClaudePromptGenerator", "RafaPromptVideo", "RafaIdeas", "TextGenerate", "TextGenerateV2")
_CARGADORES = ("unet_name", "ckpt_name", "model_name", "model_path", "gguf_name")
_NO_CARGA_LORAS = ("RafaElencoLoras",)
_PASOS_CLAVES = ("steps", "sample_steps", "num_inference_steps", "num_steps")
_MISMAS_MEDIDAS = ("CreateVideo", "GetVideoComponents")  # entre el decodificador y la salida, no cambian medidas


def _orden_id(nid: Any) -> List[Any]:
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", str(nid))]


def _es_visor(ct: str) -> bool:
    c = ct.lower()
    return ("show" in c or "display" in c) and not any(x in c for x in ("image", "mask", "video", "preview"))


_MATES = {"round": round, "min": min, "max": max, "abs": abs, "int": int, "float": float,
          "floor": math.floor, "ceil": math.ceil, "sqrt": math.sqrt}


def _evaluar(expr: str, variables: Dict[str, Any]) -> Optional[float]:
    """Expresión aritmética sencilla (ComfyMathExpression), sin eval: + - * / // % **, round, min, max…"""
    try:
        arbol = ast.parse(expr.strip(), mode="eval")
    except Exception:
        return None

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name) and n.id in variables:
            return variables[n.id]
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            op = type(n.op)
            if op is ast.Add:
                return a + b
            if op is ast.Sub:
                return a - b
            if op is ast.Mult:
                return a * b
            if op is ast.Div:
                return a / b
            if op is ast.FloorDiv:
                return a // b
            if op is ast.Mod:
                return a % b
            if op is ast.Pow and abs(b) <= 64:
                return a ** b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _MATES and not n.keywords:
            return _MATES[n.func.id](*[ev(x) for x in n.args])
        if isinstance(n, ast.IfExp):
            return ev(n.body) if ev(n.test) else ev(n.orelse)
        raise ValueError("expresión no admitida")

    try:
        r = ev(arbol)
    except Exception:
        return None
    if isinstance(r, bool) or not isinstance(r, (int, float)) or not math.isfinite(r):
        return None
    return r


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v


def _a_cero(nombres: Any, cargan: List[Dict[str, Any]]) -> List[str]:
    """Las LoRAs puestas a fuerza 0 (no cargan), sin repetir y sin las que también cargan con fuerza en otro nodo
    (una LoRA dos veces en la cadena, a 1,0 y a 0,0, carga: no está «a cero»)."""
    usadas = {l.get("lora") for l in cargan}
    out: List[str] = []
    for x in nombres:
        if x not in usadas and x not in out:
            out.append(x)
    return out


class _Grafo:
    """El grafo de API de ComfyUI (el chunk 'prompt') con lo necesario para seguirlo sin ejecutarlo."""

    def __init__(self, grafo: Dict[str, Any], workflow: Any = None, registro: Optional[str] = None):
        self.g: Dict[str, Dict[str, Any]] = {}
        for k, v in grafo.items():
            if isinstance(v, dict) and isinstance(v.get("class_type"), str):
                self.g[str(k)] = v
        self.reg = registro
        self.avisos: List[str] = []
        self._avisados = set()
        self._memo: Dict[Tuple[str, int], Tuple[Any, Optional[str]]] = {}
        self._memo_rancio: Dict[Tuple[str, int], bool] = {}
        self._bfs: Dict[str, Dict[str, int]] = {}
        self._wf = workflow
        self._wf_titulos: Optional[Dict[str, str]] = None
        self._consumidores: Optional[Dict[Tuple[str, int], List[str]]] = None
        self._abajo: Optional[Dict[str, List[str]]] = None  # quién usa la salida de cada nodo
        self._studio_cache: Dict[str, Tuple[Optional[Dict[str, Any]], int]] = {}
        self.reg_exacto: Optional[Dict[str, Any]] = None
        self.studios: List[str] = []
        self.controlnets: List[Dict[str, Any]] = []
        self.bloqueo: Optional[str] = None
        self.prompt_usado: str = ""
        self._studio_por_fecha = False
        self.rancio = False  # el texto salió de algo guardado al poner la cola (Puerta fuera de producción, visores)
        self.momento: Optional[float] = None  # fecha del archivo (para elegir entre varias filas de un registro)
        self.dudosas: List[str] = []  # salidas que pudieron guardar el archivo, de samplers distintos

    # ---------- básicos ----------

    def avisar(self, txt: str) -> None:
        if txt and txt not in self._avisados:
            self._avisados.add(txt)
            self.avisos.append(txt)

    def tipo(self, nid: str) -> str:
        return str((self.g.get(nid) or {}).get("class_type") or "")

    def ins(self, nid: str) -> Dict[str, Any]:
        d = (self.g.get(nid) or {}).get("inputs")
        return d if isinstance(d, dict) else {}

    @staticmethod
    def es_enlace(v: Any) -> bool:
        return (isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], str)
                and isinstance(v[1], int) and not isinstance(v[1], bool))

    def enlace(self, v: Any) -> Optional[Tuple[str, int]]:
        if self.es_enlace(v) and v[0] in self.g:
            return v[0], v[1]
        return None

    def titulo(self, nid: str) -> str:
        t = ((self.g.get(nid) or {}).get("_meta") or {}).get("title")
        if isinstance(t, str) and t.strip():
            return t.strip()
        if self._wf_titulos is None:
            self._wf_titulos = {}
            wf = self._wf
            if isinstance(wf, str):
                try:
                    wf = json.loads(wf)
                except Exception:
                    wf = None
            if isinstance(wf, dict):
                for n in wf.get("nodes") or []:
                    if isinstance(n, dict) and isinstance(n.get("title"), str) and n["title"].strip():
                        self._wf_titulos[str(n.get("id"))] = n["title"].strip()
        return self._wf_titulos.get(nid, "")

    def etiqueta(self, nid: Optional[str]) -> str:
        if nid is None:
            return ""
        t = self.titulo(nid)
        base = f"{self.tipo(nid)} #{nid}"
        return f"{base} «{t}»" if t and t != self.tipo(nid) else base

    def bfs(self, nid: str) -> Dict[str, int]:
        """Todos los nodos de los que depende nid (con su distancia en saltos). De un interruptor
        (ComfySwitchNode) que se sabe sin ejecutar, solo la rama que deja pasar: la otra no se ejecuta."""
        if nid in self._bfs:
            return self._bfs[nid]
        dist = {nid: 0}
        cola = [nid]
        i = 0
        while i < len(cola):
            x = cola[i]
            i += 1
            for v in self.entradas_vivas(x):
                e = self.enlace(v)
                if e and e[0] not in dist:
                    dist[e[0]] = dist[x] + 1
                    cola.append(e[0])
        self._bfs[nid] = dist
        return dist

    def rama(self, nid: str) -> Tuple[bool, Optional[bool], Any]:
        """Un interruptor (ComfySwitchNode): (True, valor del switch, la entrada que deja pasar) si el switch se
        sabe sin ejecutar; (False, None, None) si se decide al ejecutar. No deja avisos ni marcas: es para
        recorrer el grafo."""
        ins = self.ins(nid)
        b, r = self.bloqueo, self.rancio
        try:
            sw = self.valor(ins.get("switch"))
        finally:
            self.bloqueo, self.rancio = b, r
        if isinstance(sw, bool):
            return True, sw, ins.get("on_true" if sw else "on_false")
        return False, None, None

    def entradas_vivas(self, nid: str) -> List[Any]:
        """Las entradas de un nodo que cuentan al ejecutar: todas, salvo en un interruptor resuelto (su switch y la
        rama que deja pasar)."""
        ins = self.ins(nid)
        if self.tipo(nid) == "ComfySwitchNode":
            ok, _sw, elegida = self.rama(nid)
            if ok:
                return [ins.get("switch"), elegida]
        return list(ins.values())

    def consumidores(self, e: Tuple[str, int]) -> List[str]:
        if self._consumidores is None:
            self._consumidores = {}
            for nid in self.g:
                for v in self.ins(nid).values():
                    if self.es_enlace(v):
                        self._consumidores.setdefault((v[0], v[1]), []).append(nid)
        return self._consumidores.get(e, [])

    def es_decodificador(self, nid: str) -> bool:
        """Saca imagen de un latente (VAEDecode y parecidos): lo que hay antes es una generación."""
        ins = self.ins(nid)
        return "vae" in ins and any(c in ins for c in ("samples", "latent")) and "Encode" not in self.tipo(nid)

    def uso_del_texto(self, nid: str, tope: int = 400) -> str:
        """Adónde va lo que sale de nid (un encoder de texto), hacia delante: «genera» si llega a un sampler o a un
        decodificador de latentes; «otro» si llega a un nodo que guarda sin pasar por ninguno (los textos de SAM 3,
        que solo buscan objetos para las máscaras: no son el prompt de una generación); «suelto» si no llega a nada
        (un grafo a medias)."""
        abajo = self._abajo
        if abajo is None:
            self.consumidores(("", 0))
            abajo = {}
            for (src, _k), dsts in (self._consumidores or {}).items():
                abajo.setdefault(src, []).extend(dsts)
            self._abajo = abajo
        guardan = set(self.salidas())
        visto, cola, guarda = {nid}, [nid], False
        while cola and len(visto) < tope:
            x = cola.pop()
            for y in abajo.get(x, []):
                if y in visto:
                    continue
                if self.es_sampler(y) or self.es_decodificador(y):
                    return "genera"
                guarda = guarda or y in guardan
                visto.add(y)
                cola.append(y)
        return "otro" if guarda else "suelto"

    # ---------- valores ----------

    def valor(self, v: Any, prof: int = 0) -> Any:
        """Valor de una entrada: el literal, o lo que da el nodo enlazado si se sabe sin ejecutar (si no, None)."""
        e = self.enlace(v)
        if e is None:
            return None if self.es_enlace(v) else v
        return self.salida(e[0], e[1], prof + 1)[0]

    def entero(self, v: Any) -> Optional[int]:
        x = self.valor(v)
        if isinstance(x, bool):
            return None
        if isinstance(x, int):
            return x
        if isinstance(x, float) and x.is_integer():
            return int(x)
        return None

    def numero(self, v: Any) -> Optional[float]:
        return _num(self.valor(v))

    def texto(self, v: Any, prof: int = 0) -> Tuple[Optional[str], Optional[str]]:
        """(texto, de dónde sale) de una entrada de texto."""
        e = self.enlace(v)
        if e is None:
            if self.es_enlace(v):
                self.avisar(f"Un enlace apunta al nodo #{v[0]}, que no está en el grafo.")
                return None, None
            return (v, "literal") if isinstance(v, str) else (None, None)
        val, fuente = self.salida(e[0], e[1], prof + 1)
        if isinstance(val, str):
            return val, fuente
        vis = self.mostrado(e)
        if vis is not None:
            return vis
        if self.bloqueo is None:
            self.bloqueo = e[0]
        return None, None

    def mostrado(self, e: Tuple[str, int]) -> Optional[Tuple[str, str]]:
        """El texto que enseña un nodo visor conectado a esa salida (es el de la ejecución anterior)."""
        for x in [e[0]] + self.consumidores(e):
            ct = self.tipo(x)
            if not _es_visor(ct):
                continue
            t = self.texto_guardado(x)
            if t:
                self.avisar(f"Texto sacado de lo que mostraba {self.etiqueta(x)} al poner la cola: es el de la "
                            "ejecución anterior (si no cambió nada, coincide).")
                self.rancio = True
                return t, ct
        return None

    def texto_guardado(self, nid: str) -> Optional[str]:
        ins = self.ins(nid)
        for c in ["text_0", "text", "value", "string"] + sorted(ins):
            v = ins.get(c)
            if isinstance(v, str) and v.strip():
                return v
        return None

    def salida(self, nid: str, k: int, prof: int = 0) -> Tuple[Any, Optional[str]]:
        """(valor, fuente) de la salida k del nodo nid, si se sabe sin ejecutar."""
        if prof > 60:
            return None, None
        clave = (nid, k)
        if clave in self._memo:
            self.rancio = self.rancio or self._memo_rancio.get(clave, False)
            return self._memo[clave]
        self._memo[clave] = (None, None)  # corta ciclos
        antes, self.rancio = self.rancio, False
        try:
            r = self._salida(nid, k, prof)
        except Exception:
            r = (None, None)
        self._memo[clave], self._memo_rancio[clave] = r, self.rancio
        self.rancio = antes or self.rancio
        return r

    def _seguir(self, v: Any, prof: int) -> Tuple[Any, Optional[str]]:
        e = self.enlace(v)
        if e is None:
            return (None, None) if self.es_enlace(v) else (v, "literal")
        return self.salida(e[0], e[1], prof + 1)

    def _salida(self, nid: str, k: int, prof: int) -> Tuple[Any, Optional[str]]:
        ct = self.tipo(nid)
        ins = self.ins(nid)

        def V(c):
            return self.valor(ins.get(c), prof)

        def T(c):
            return self.texto(ins.get(c), prof)

        if ct == "PromptApprovalGate":
            if k == 0:
                return self._puerta(nid, ins, prof)
            c = {1: "negative", 2: "clip_l", 3: "t5xxl"}.get(k)
            if c is None:
                return None, None
            return T(c) if c in ins else ("", "PromptApprovalGate")
        if ct in STUDIO_CLASSES:
            return self._studio_salida(nid, k)
        if ct == "RafaFreeFuseSpans":
            return T("prompt") if k == 0 else (None, None)
        if ct == "RafaElegirIdea" and k == 0:
            lista, f = T("ideas")
            num = self.entero(ins.get("numero"))
            if not isinstance(lista, str) or not isinstance(num, int):
                return None, None
            partes = re.split(r"(?m)^\s*(\d+)[.)]\s+", lista)
            items = {int(partes[i]): partes[i + 1].strip() for i in range(1, len(partes) - 1, 2)}
            if num not in items:
                return None, None
            it = items[num]
            return (it.split(" — ", 1)[1].strip() if " — " in it else it), f
        if ct == "StringConcatenate":
            (a, fa), (b, fb), d = T("string_a"), T("string_b"), V("delimiter")
            if a is None or b is None:
                return None, None
            return a + (d if isinstance(d, str) else "") + b, (fa if fa != "literal" else fb) or ct
        if ct == "RegexReplace":
            s, f = T("string")
            pat, rep = V("regex_pattern"), V("replace")
            if s is None or not isinstance(pat, str) or not isinstance(rep, str):
                return None, None
            fl = 0
            if V("case_insensitive") is not False:
                fl |= re.IGNORECASE
            if V("multiline") is True:
                fl |= re.MULTILINE
            if V("dotall") is True:
                fl |= re.DOTALL
            cnt = V("count")
            try:
                return re.sub(pat, rep, s, count=cnt if isinstance(cnt, int) else 0, flags=fl), f
            except re.error:
                return None, None
        if ct == "StringReplace":
            s, f = T("string")
            a, b = V("find"), V("replace")
            if s is None or not isinstance(a, str) or not isinstance(b, str):
                return None, None
            return (s.replace(a, b) if a else s), f
        if ct == "StringTrim":
            s, f = T("string")
            m = str(V("mode") or "Both")
            if s is None:
                return None, None
            return (s.lstrip() if m == "Left" else s.rstrip() if m == "Right" else s.strip()), f
        if ct == "StringSubstring":
            s, f = T("string")
            a, b = V("start"), V("end")
            if s is None or not isinstance(a, int) or not isinstance(b, int):
                return None, None
            return s[a:b], f
        if ct == "CaseConverter":
            s, f = T("string")
            m = str(V("mode") or "")
            if s is None:
                return None, None
            return {"UPPERCASE": s.upper(), "lowercase": s.lower(), "Capitalize": s.capitalize(),
                    "Title Case": s.title()}.get(m, s), f
        if ct == "SomethingToString":
            x = V("input")
            if x is None or isinstance(x, (dict,)):
                return None, None
            x = ", ".join(str(i) for i in x) if isinstance(x, list) else str(x)
            return f"{V('prefix') or ''}{x}{V('suffix') or ''}", ct
        if ct == "ComfySwitchNode":
            sw = V("switch")
            if isinstance(sw, bool):
                return self._seguir(ins.get("on_true" if sw else "on_false"), prof)
            return None, None
        if ct == "PreviewAny":  # vista que deja pasar lo que recibe (plantillas oficiales: «Refine Prompt?»)
            return self._seguir(ins.get("source"), prof) if k == 0 else (None, None)
        if ct == "ComfyMathExpression":
            expr = V("expression")
            vs = {}
            for c, v in ins.items():
                if c.startswith("values.") or (len(c) == 1 and c.isalpha()):
                    x = self.valor(v, prof)
                    if isinstance(x, bool) or not isinstance(x, (int, float)):
                        return None, None
                    vs[c.split(".", 1)[-1]] = x
            r = _evaluar(expr, vs) if isinstance(expr, str) else None
            if r is None:
                return None, None
            return (float(r) if k == 0 else int(r)), ct
        if ct == "KSampler Config (rgthree)":  # salidas: STEPS, REFINER_STEP, CFG, SAMPLER, SCHEDULER
            c = {0: "steps_total", 1: "refiner_step", 2: "cfg", 3: "sampler_name", 4: "scheduler"}.get(k)
            return (V(c), ct) if c else (None, None)
        if ct == "RafaResolution":
            wh = self._res_rafa(ins)
            if k in (0, 1):
                return (wh[k] if wh else None), ct
            if k == 5 and not self.es_enlace(ins.get("imagen")):
                return 0, ct
            return None, None
        if ct == "ResolutionPreset":
            wh = self._preset(ins)
            return ((wh[k] if wh and k in (0, 1) else None), ct)
        if _es_visor(ct):
            for c in ("text", "anything", "source", "input", "value", "string"):
                if self.es_enlace(ins.get(c)):
                    r = self._seguir(ins[c], prof)
                    if r[0] is not None:
                        return r
                    break
            t = self.texto_guardado(nid)
            if t:
                self.avisar(f"Texto sacado de lo que mostraba {self.etiqueta(nid)} al poner la cola: es el de la "
                            "ejecución anterior (si no cambió nada, coincide).")
                self.rancio = True
                return t, ct
            return None, None
        # primitivos (PrimitiveInt, PrimitiveStringMultiline, Seed (rgthree), INTConstant…): un valor sin enlaces
        if k == 0 and not any(self.es_enlace(v) for v in ins.values()):
            lits = {c: v for c, v in ins.items() if isinstance(v, (str, int, float, bool))}
            if len(lits) <= 3:
                for c in _CLAVES_PRIMITIVO:
                    if c in lits:
                        return lits[c], ct
            if len(lits) == 1 and len(ins) == 1:
                return next(iter(lits.values())), ct
        if self.bloqueo is None:
            self.bloqueo = nid
        return None, None

    def _res_rafa(self, ins: Dict[str, Any]) -> Optional[Tuple[int, int]]:
        """Ancho y alto que da «Resolución (Rafa)» cuando no dependen de la imagen de entrada (rafa_resolution)."""
        lab = self.valor(ins.get("resolucion"))
        m = re.search(r"—\s*(\d+)×(\d+)", lab) if isinstance(lab, str) else None
        if not m:
            return None
        w0, h0 = int(m.group(1)), int(m.group(2))
        ori = self.valor(ins.get("orientacion"))
        ori = ori if isinstance(ori, str) else "según la entrada"
        fija = bool(re.search(r"\(([^)]*fija[^)]*)\)\s*$", lab, re.I))
        aj = self.valor(ins.get("ajuste"))
        aj = aj if isinstance(aj, str) else "lienzo a la entrada"
        if self.es_enlace(ins.get("imagen")):
            if aj == "lienzo a la entrada" and not fija:
                return None  # el lienzo toma la proporción de la entrada
            if ori not in ("tal cual", "vertical", "horizontal"):
                return None  # orientación según la entrada
            o = ori
        else:
            o = "tal cual" if ori == "según la entrada" else ori
        w, h = (min(w0, h0), max(w0, h0)) if o == "vertical" else (max(w0, h0), min(w0, h0)) if o == "horizontal" else (w0, h0)
        af, al = ins.get("ancho_fijo"), ins.get("alto_fijo")
        if af is not None and al is not None:
            a, b = self.entero(af), self.entero(al)
            if isinstance(a, int) and isinstance(b, int) and a > 0 and b > 0:
                return a, b
            if self.es_enlace(af) or self.es_enlace(al):
                return None
        return w, h

    def _preset(self, ins: Dict[str, Any]) -> Optional[Tuple[int, int]]:
        lab = self.valor(ins.get("preset"))
        m = re.search(r"\((\d+)×(\d+)\)", lab) if isinstance(lab, str) else None
        if not m:
            return None
        w, h = int(m.group(1)), int(m.group(2))
        o = self.valor(ins.get("orientacion"))
        return (min(w, h), max(w, h)) if o != "Horizontal" else (max(w, h), min(w, h))

    # ---------- Puerta y Prompt Studio ----------

    def _puerta(self, nid: str, ins: Dict[str, Any], prof: int) -> Tuple[Optional[str], Optional[str]]:
        """Lo que salió de PromptApprovalGate. En «produccion (bucle)» es approved_text; en los otros modos el
        approved_text del archivo es el de la vez anterior (el grafo se guarda antes de ejecutar)."""
        modo = self.valor(ins.get("mode"))
        modo = modo if isinstance(modo, str) else ""
        apro = self.valor(ins.get("approved_text"))
        apro = apro.strip() if isinstance(apro, str) else ""
        if modo.startswith("produccion"):
            if apro:
                return apro, "PromptApprovalGate"
            self.avisar(f"{self.etiqueta(nid)} está en producción sin texto aprobado: ComfyUI no habría generado nada.")
            return None, None
        t, f = self.texto(ins.get("prompt"), prof)
        if isinstance(t, str) and t.strip():
            if modo.startswith("revisar"):
                self.avisar(f"La Puerta ({self.etiqueta(nid)}) estaba en «revisar y editar»: si retocaste el texto "
                            "al aprobarlo, ese retoque no queda en el archivo; se muestra el que le llegó.")
            return t.strip(), f
        if apro:
            self.avisar(f"El prompt sale del texto aprobado de la Puerta ({self.etiqueta(nid)}, modo «{modo}»): "
                        "es el que tenía guardado al poner la cola, el de la vez anterior.")
            self.rancio = True
            return apro, "PromptApprovalGate"
        return None, None

    def reg_de_studio(self, nid: str) -> Tuple[Optional[Dict[str, Any]], int, str]:
        """La entrada del registro de Prompt Studio de ese nodo: la que coincide con el prompt usado, o la que
        encaja con sus entradas literales (puede haber varias: se usa la más reciente)."""
        if nid not in self.studios:
            self.studios.append(nid)
        if self.reg_exacto and self.reg_exacto.get("nodo") in (self.tipo(nid), None):
            return self.reg_exacto, 1, "prompt"
        if nid not in self._studio_cache:
            filas = _filas_studio(self.ins(nid), self.reg)
            hit, n = (filas[-1] if filas else None), len(filas)
            if n > 1:
                cerca = antes_de(filas, self.momento)
                if cerca is not None:
                    hit = cerca
                    self._studio_por_fecha = True
            if hit and self.prompt_usado:
                p = _parecido(hit.get("prompt"), self.prompt_usado)
                if p < 0.6:
                    self.avisar("El registro de Prompt Studio que encaja por sus entradas es de otra generación (su "
                                "prompt es otro): no se usa para esta imagen.")
                    hit, n = None, 0
                elif p < 1.0:
                    self.avisar("El prompt usado no es idéntico al que registró Prompt Studio: se retocó en la Puerta.")
            self._studio_cache[nid] = (hit, n)
        hit, n = self._studio_cache[nid]
        return hit, n, "entradas"

    def _studio_salida(self, nid: str, k: int) -> Tuple[Optional[str], Optional[str]]:
        hit, n, _ = self.reg_de_studio(nid)
        if k not in (0, 1) or not hit:
            return None, None
        if n > 1:
            self.avisar(self._aviso_varios(n))
        return str((hit.get("prompt") if k == 0 else hit.get("negative")) or ""), "registro"

    def _aviso_varios(self, n: int) -> str:
        return (f"{n} registros encajan con esta imagen (un input enlazado no está en el grafo): se usa el "
                + ("último escrito antes de la fecha del archivo." if self._studio_por_fecha else "más reciente.")
                + " Revisa la escena.")

    # ---------- salidas y samplers ----------

    def salidas(self) -> List[str]:
        out = []
        for nid in self.g:
            ct = self.tipo(nid)
            if ct in _NO_SALIDA:
                continue
            ins = self.ins(nid)
            medio = any(c in ins for c in _MEDIOS)
            if ct in _SALIDA_VIDEO or (medio and ("filename_prefix" in ins or "Save" in ct or "Preview" in ct
                                                  or "Combine" in ct)):
                out.append(nid)
        return out

    def es_salida_video(self, nid: str) -> bool:
        ct = self.tipo(nid)
        return ct in _SALIDA_VIDEO or ("Video" in ct and "Save" in ct) or "VideoCombine" in ct

    def es_sampler(self, nid: str) -> bool:
        ct = self.tipo(nid)
        if ct in _SAMPLERS:
            return True
        if ct.endswith("Select"):
            return False
        ins = self.ins(nid)
        if ("sampler" in ct.lower() and any(c in ins for c in ("seed", "noise_seed", "noise", "sigmas", "steps"))
                and any(c in ins for c in ("model", "guider", "positive"))):
            return True
        # detallistas (FaceDetailer, Ultimate SD Upscale…): con seed, pasos y modelo
        if (any(c in ins for c in ("seed", "noise_seed")) and "steps" in ins and "model" in ins
                and any(c in ins for c in ("positive", "image", "images", "latent_image"))):
            return True
        return self.todo_en_uno(nid)

    def todo_en_uno(self, nid: str) -> bool:
        """Nodos que generan solos (p. ej. RC Z-Image Turbo o los de servicios en la nube): seed, pasos y prompt."""
        ins = self.ins(nid)
        return (any(c in ins for c in ("seed", "noise_seed")) and any(c in ins for c in _PASOS_CLAVES)
                and any(c in ins for c in ("prompt", "text", "positive_prompt")) and "model" not in ins
                and self.tipo(nid) not in _GENERADORES_TEXTO and "guider" not in ins)

    def prioridad(self, nid: str) -> int:
        ct = self.tipo(nid)
        if ct in _SAMPLERS:
            return _SAMPLERS[ct]
        if "sampler" in ct.lower():
            return 1
        return 4 if self.todo_en_uno(nid) else 3

    def sampler_arriba(self, nid: str) -> bool:
        return any(self.es_sampler(x) for x in self.bfs(nid) if x != nid)

    def _prefijo(self, nid: str) -> Optional[str]:
        v = self.valor(self.ins(nid).get("filename_prefix"))
        return v if isinstance(v, str) and v.strip() else None

    def casa_nombre(self, nid: str, archivo: Optional[str]) -> bool:
        """El nombre del archivo es el que pone ese nodo: <prefijo>_00001_.png (ComfyUI) o <prefijo>_00001.mp4 (VHS)."""
        pre = self._prefijo(nid)
        if not pre or not archivo:
            return False
        base = os.path.basename(pre.replace("\\", "/"))
        tallo = os.path.splitext(os.path.basename(archivo))[0]
        tallo = re.sub(r"_\d{4,}_?(?:-audio)?$", "", tallo)
        if "%" in base:
            patron = "^" + ".*?".join(re.escape(p) for p in re.split(r"%[^%]*%", base)) + "$"
            return re.match(patron, tallo) is not None
        return tallo == base

    def medidas_salida(self, nid: str) -> Optional[Dict[str, Any]]:
        """Ancho, alto y fotogramas de lo que guarda esa salida cuando sale tal cual de un sampler (salida ←
        [CreateVideo] ← VAEDecode ← sampler): los del latente de ese sampler. None si por el camino hay algo que
        puede cambiarlos (la cuadrícula de un XY plot, el montaje de varios tramos, un reescalado…)."""
        x, sig = nid, None
        for _ in range(12):
            ins, ct = self.ins(x), self.tipo(x)
            if x != nid and self.es_sampler(x):
                a = self.analizar_sampler(x)
                if a["_lat"] is not None:
                    return self.tamano(a["_lat"])
                w, h = self.entero(ins.get("width")), self.entero(ins.get("height"))
                return {"ancho": w, "alto": h, "fotogramas": None} if w and h else None
            if x != nid and self.es_decodificador(x):
                sig = ins.get("samples", ins.get("latent"))
            elif x != nid and ct == "ComfySwitchNode":
                ok, _sw, sig = self.rama(x)
                if not ok:
                    return None
            elif x == nid or ct in _MISMAS_MEDIDAS:
                sig = next((ins[c] for c in _MEDIOS if c in ins), None)
            else:
                return None
            e = self.enlace(sig)
            if e is None:
                return None
            x = e[0]
        return None

    def casa_medidas(self, nid: str, datos: Dict[str, Any], es_video: bool) -> bool:
        """Lo que guarda esa salida tiene las medidas del archivo: ancho y alto en una imagen; los fotogramas (y el
        ancho y el alto, si se saben) en un vídeo. Solo cuenta lo que se sabe seguro por los dos lados."""
        m = self.medidas_salida(nid)
        if not m:
            return False
        w, h = datos.get("ancho"), datos.get("alto")
        if es_video:
            f, largo = datos.get("fotogramas"), m.get("fotogramas")
            # el VAE de vídeo comprime el tiempo de 4 en 4 (Wan, Hunyuan) o de 8 en 8 (LTX): con length 10 salen 9
            if not f or not isinstance(largo, int) or f not in (largo, (largo - 1) // 4 * 4 + 1, (largo - 1) // 8 * 8 + 1):
                return False
            return not (m.get("ancho") and m.get("alto") and w and h) or (m["ancho"], m["alto"]) == (w, h)
        return bool(w and h and m.get("ancho") and m.get("alto")) and (m["ancho"], m["alto"]) == (w, h)

    def elegir_salida(self, archivo: Optional[str], es_video: bool, info: Dict[str, str],
                      datos: Optional[Dict[str, Any]] = None) -> Tuple[Optional[str], List[str]]:
        """El nodo que guardó el archivo. Si quedan varios que salen de samplers distintos, quedan en self.dudosas."""
        self.dudosas = []
        outs = self.salidas()
        if not outs:
            return None, []
        pool = outs
        por_nombre = [o for o in outs if self.casa_nombre(o, archivo)]
        if por_nombre:
            pool = por_nombre
        if len(pool) > 1:
            t = [o for o in pool if self.es_salida_video(o) == bool(es_video)]
            if t:
                pool = t
        if len(pool) > 1 and ("h3_manifest" in info or "h3_seed" in info):
            pista = "Assemble" if "h3_manifest" in info else "SegmentSave"
            t = [o for o in pool if pista in self.tipo(o)]
            if t:
                pool = t
        if len(pool) > 1:
            t = [o for o in pool if self.sampler_arriba(o)]
            if t:
                pool = t
        if len(pool) > 1:
            t = [o for o in pool if "Preview" not in self.tipo(o)]
            if t:
                pool = t
        if len(pool) > 1 and datos and (es_video or not any(self.es_salida_video(o) for o in pool)):
            # por las medidas del propio archivo: la cuadrícula de un XY plot no mide lo que una imagen suelta, ni el
            # montaje de varios tramos tiene los fotogramas de un tramo. (La primera imagen que VHS guarda con cada
            # vídeo no vale para esto: la de un tramo y la del montaje miden lo mismo.)
            t = [o for o in pool if self.casa_medidas(o, datos, es_video)]
            if t:
                pool = t
        pool = sorted(pool, key=lambda o: (-len(self.bfs(o)), _orden_id(o)))
        elegida = pool[0]
        if len(pool) > 1:
            principales = {self.samplers_desde(o)[0] for o in pool}
            if len(principales) > 1:
                self.dudosas = pool
        return elegida, [o for o in outs if o != elegida]

    def samplers_desde(self, salida: str) -> Tuple[Optional[str], List[str]]:
        """El sampler que produjo lo que guarda esa salida (el más cercano por el camino, prefiriendo los de verdad
        a los auxiliares como FreeFusePhase1Sampler) y los demás que hay por encima, por cercanía."""
        dist = self.bfs(salida)
        cands = [n for n in dist if n != salida and self.es_sampler(n)]
        if not cands:
            return None, []
        p = min(cands, key=lambda n: (self.prioridad(n), dist[n], _orden_id(n)))
        return p, sorted([n for n in cands if n != p], key=lambda n: (dist[n], _orden_id(n)))

    def samplers_sueltos(self) -> Tuple[Optional[str], List[str]]:
        """Sin salida: el sampler del que no depende ningún otro."""
        cands = [n for n in self.g if self.es_sampler(n)]
        if not cands:
            return None, []
        finales = [s for s in cands if not any(s in self.bfs(o) for o in cands if o != s)] or cands
        p = min(finales, key=lambda n: (self.prioridad(n), _orden_id(n)))
        return p, sorted([n for n in cands if n != p], key=_orden_id)

    def analizar_sampler(self, nid: str) -> Dict[str, Any]:
        ct = self.tipo(nid)
        ins = self.ins(nid)
        d: Dict[str, Any] = {"id": nid, "tipo": ct, "titulo": self.titulo(nid), "seed": None, "pasos": None,
                             "cfg": None, "sampler": None, "scheduler": None, "denoise": None, "extra": {},
                             "_modelo": None, "_pos": None, "_neg": None, "_lat": None, "_seed_v": None,
                             "_pasos_v": None}
        if "guider" in ins or "sigmas" in ins or "noise" in ins:
            # SamplerCustomAdvanced (y SamplerCustom): ruido, guía, sampler y sigmas en nodos aparte
            if "noise" in ins:
                d["_seed_v"] = ins["noise"]
                d["seed"], sin_ruido = self._ruido(ins["noise"])
                if sin_ruido:
                    d["extra"]["ruido"] = "sin ruido (DisableNoise)"
            else:
                d["_seed_v"] = ins.get("noise_seed")
                d["seed"] = self.entero(ins.get("noise_seed"))
                if ins.get("add_noise") is False:
                    d["extra"]["anade_ruido"] = "disable"
            g = self.enlace(ins.get("guider"))
            if g:
                gi = self.ins(g[0])
                d["_modelo"] = gi.get("model")
                d["_pos"] = next((gi[c] for c in ("positive", "conditioning", "cond1", "cond") if c in gi), None)
                d["_neg"] = gi.get("negative")
                d["cfg"] = self.numero(gi["cfg"]) if "cfg" in gi else self.numero(gi.get("cfg_conds"))
                d["extra"]["guider"] = self.tipo(g[0])
            else:
                d["_modelo"] = ins.get("model")
                d["_pos"] = ins.get("positive")
                d["_neg"] = ins.get("negative")
                d["cfg"] = self.numero(ins.get("cfg"))
            d["sampler"] = self._sampler_obj(ins.get("sampler"))
            d["pasos"], d["scheduler"], d["denoise"], ex = self._sigmas(ins.get("sigmas"))
            sg = self.enlace(ins.get("sigmas"))
            d["_pasos_v"] = self.ins(sg[0]).get("steps") if sg else None
            d["extra"].update(ex)
            if d["_modelo"] is None:
                s = self.enlace(ins.get("sigmas"))
                if s and "model" in self.ins(s[0]):
                    d["_modelo"] = self.ins(s[0])["model"]
            d["_lat"] = ins.get("latent_image", ins.get("latent"))
        else:
            sk = next((c for c in ("seed", "noise_seed") if c in ins), None)
            d["_seed_v"] = ins.get(sk) if sk else None
            d["seed"] = self.entero(ins.get(sk)) if sk else None
            pk = next((c for c in _PASOS_CLAVES if c in ins), "steps")
            d["pasos"] = self.entero(ins.get(pk))
            d["_pasos_v"] = ins.get(pk)
            d["cfg"] = self.numero(ins["cfg"]) if "cfg" in ins else self.numero(ins.get("guidance_scale"))
            sn, sc = self.valor(ins.get("sampler_name")), self.valor(ins.get("scheduler"))
            d["sampler"] = sn if isinstance(sn, str) else None
            d["scheduler"] = sc if isinstance(sc, str) else None
            d["denoise"] = self.numero(ins.get("denoise"))
            d["_modelo"] = ins.get("model")
            d["_pos"] = next((ins[c] for c in ("positive", "conditioning") if c in ins), None)
            d["_neg"] = next((ins[c] for c in ("negative", "neg_conditioning") if c in ins), None)
            d["_lat"] = next((ins[c] for c in ("latent_image", "latent", "samples") if c in ins), None)
            if d["_pos"] is None and self.todo_en_uno(nid):
                d["_texto_propio"] = True
            if "start_at_step" in ins or "end_at_step" in ins:
                a, b = self.entero(ins.get("start_at_step")), self.entero(ins.get("end_at_step"))
                d["extra"]["pasos_desde"] = a
                d["extra"]["pasos_hasta"] = b
                if isinstance(ins.get("add_noise"), str):
                    d["extra"]["anade_ruido"] = ins["add_noise"]
        return d

    def seed_efectiva(self, principal: str, s: Dict[str, Any], otros: List[str]) -> Tuple[Optional[int], str]:
        """(seed, sampler que la da): la del sampler o, si su pasada no añade ruido (Wan 2.2 en dos pasadas…), la de
        la anterior en la línea del latente que sí lo añade."""
        if s["extra"].get("anade_ruido") == "disable" and otros:
            lat = self.enlace(s.get("_lat"))
            previos = self.bfs(lat[0]) if lat else {}
            for nid in otros:
                if nid not in previos:
                    continue
                a = self.analizar_sampler(nid)
                if a["extra"].get("anade_ruido") != "disable" and a["seed"] is not None:
                    return a["seed"], nid
        return s["seed"], principal

    def _ruido(self, v: Any) -> Tuple[Optional[int], bool]:
        e = self.enlace(v)
        if e is None:
            return (v if isinstance(v, int) and not isinstance(v, bool) else None), False
        ct = self.tipo(e[0])
        ins = self.ins(e[0])
        if ct == "DisableNoise":
            return None, True
        for c in ("noise_seed", "seed"):
            if c in ins:
                return self.entero(ins[c]), False
        return None, False

    def _sampler_obj(self, v: Any) -> Optional[str]:
        e = self.enlace(v)
        if e is None:
            return v if isinstance(v, str) else None
        ins = self.ins(e[0])
        if "sampler_name" in ins:
            x = self.valor(ins["sampler_name"])
            return x if isinstance(x, str) else None
        ct = self.tipo(e[0])
        return re.sub(r"^Sampler", "", ct) or ct

    def _sigmas(self, v: Any, prof: int = 0) -> Tuple[Optional[int], Optional[str], Optional[float], Dict[str, Any]]:
        e = self.enlace(v)
        if e is None or prof > 8:
            return None, None, None, {}
        nid, k = e
        ct, ins = self.tipo(nid), self.ins(nid)
        if ct == "ManualSigmas":
            s = self.valor(ins.get("sigmas"))
            nums = re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", s) if isinstance(s, str) else []
            return (len(nums) - 1 if len(nums) > 1 else None), "manual", None, ({"sigmas": s} if s else {})
        if ct in ("SplitSigmas", "SplitSigmasDenoise"):
            p, sch, dn, ex = self._sigmas(ins.get("sigmas"), prof + 1)
            paso = self.entero(ins.get("step"))
            if ct == "SplitSigmas" and isinstance(paso, int) and isinstance(p, int):
                ex = dict(ex, corte=f"SplitSigmas en el paso {paso}: {'primera' if k == 0 else 'segunda'} parte")
                p = paso if k == 0 else max(p - paso, 0)
            return p, sch, dn, ex
        if self.es_enlace(ins.get("sigmas")) and "steps" not in ins:
            return self._sigmas(ins["sigmas"], prof + 1)  # FlipSigmas, SetFirstSigma…
        pasos = self.entero(ins.get("steps"))
        sch = self.valor(ins.get("scheduler"))
        if not isinstance(sch, str):
            sch = _SCHEDULERS.get(ct) or (re.sub(r"Scheduler$", "", ct).lower() or ct)
        return pasos, sch, self.numero(ins.get("denoise")), {}

    # ---------- texto de un conditioning ----------

    def cond(self, v: Any, prof: int = 0) -> Dict[str, Any]:
        """Lo que hay detrás de una entrada de conditioning: {"texto", "fuente", "nodo", "guidance", "otros"}."""
        e = self.enlace(v)
        if e is None or prof > 40:
            return {}
        nid, k = e
        ct, ins = self.tipo(nid), self.ins(nid)
        if ct == "ComfySwitchNode":
            ok, _sw, elegida = self.rama(nid)
            if ok:
                return self.cond(elegida, prof + 1)
            if self.bloqueo is None:
                self.bloqueo = nid
            return {"nodo": None, "texto": None}
        if ct == "ConditioningZeroOut":
            return {"texto": "", "fuente": ct, "nodo": nid, "cero": True}
        if "control_net" in ins:
            self._controlnet(nid, ins)
        claves = [c for c in _TEXTO_CLAVES if c in ins]
        if claves and ("clip" in ins or ct in TEXT_ENCODERS):
            textos = [(c,) + self.texto(ins[c], prof) for c in claves]
            elegido = (next((x for x in textos if isinstance(x[1], str) and x[1].strip()), None)
                       or next((x for x in textos if x[1] is not None), None))
            r: Dict[str, Any] = {"nodo": nid, "guidance": self.numero(ins.get("guidance")) if "guidance" in ins else None}
            if elegido:
                c, t, f = elegido
                r["texto"] = t
                r["fuente"] = ct if f in (None, "literal") else f
                otros = {c2: t2 for c2, t2, _ in textos if c2 != c and isinstance(t2, str) and t2.strip()
                         and _norm_texto(t2) != _norm_texto(t)}
                if otros:
                    r["otros"] = otros
            else:
                r["texto"] = None
            return r
        if k == 0 and "positive" in ins:
            r = self.cond(ins["positive"], prof + 1)
        elif k == 1 and "negative" in ins:
            r = self.cond(ins["negative"], prof + 1)
        elif "conditioning" in ins:
            r = self.cond(ins["conditioning"], prof + 1)
        elif "conditioning_to" in ins:
            r = self.cond(ins["conditioning_to"], prof + 1)
        elif "conditioning_1" in ins:
            r = self.cond(ins["conditioning_1"], prof + 1)
            self.avisar(f"{self.etiqueta(nid)} junta dos conditioning: se muestra el texto del primero.")
        elif "positive" in ins:
            r = self.cond(ins["positive"], prof + 1)
        else:
            if self.bloqueo is None:
                self.bloqueo = nid
            return {"nodo": None, "texto": None}
        if "guidance" in ins and r.get("guidance") is None:
            r["guidance"] = self.numero(ins["guidance"])
        return r

    def _controlnet(self, nid: str, ins: Dict[str, Any]) -> None:
        nombre = None
        e = self.enlace(ins.get("control_net") if "control_net" in ins else ins.get("model_patch"))
        if e:
            ci = self.ins(e[0])
            for c in ("control_net_name", "name", "model_name", "ckpt_name"):
                x = self.valor(ci.get(c))
                if isinstance(x, str):
                    nombre = x
                    break
        f = self.numero(ins.get("strength"))
        d = {"nodo": self.etiqueta(nid), "modelo": nombre, "fuerza": f}
        if d not in self.controlnets:
            self.controlnets.append(d)

    # ---------- modelo, CLIP, VAE y tamaño ----------

    def loras_nodo(self, nid: str) -> Optional[List[Dict[str, Any]]]:
        """Las LoRAs que carga un nodo (None si no es un cargador de LoRAs)."""
        ct, ins = self.tipo(nid), self.ins(nid)
        et = self.etiqueta(nid)

        def una(nombre, fv, fcv=None):
            if not isinstance(nombre, str) or nombre.strip() in ("", "None", NINGUNO):
                return None
            d = {"lora": nombre, "fuerza": self.numero(fv), "nodo": et}
            fc = self.numero(fcv) if fcv is not None else None
            if fc is not None:
                d["fuerza_clip"] = fc
            if d["fuerza"] is None and self.es_enlace(fv):
                self.avisar(f"La fuerza de la LoRA {nombre} la da otro nodo al ejecutar (cambia en cada imagen o "
                            f"la calcula {self.etiqueta(fv[0]) if fv[0] in self.g else '#' + fv[0]}).")
            return d

        if "lora_name" in ins:
            fv = ins["strength_model"] if "strength_model" in ins else ins.get("strength")
            d = una(self.valor(ins["lora_name"]), fv, ins.get("strength_clip"))
            return [d] if d else []
        if any(isinstance(v, dict) and "lora" in v for v in ins.values()):  # Power Lora Loader (rgthree)
            out = []
            for c in sorted(ins, key=_orden_id):
                v = ins[c]
                if isinstance(v, dict) and "lora" in v and v.get("on", True):
                    d = una(v.get("lora"), v.get("strength"), v.get("strengthTwo"))
                    if d:
                        out.append(d)
            return out
        if "lora_stack" in ins and self.enlace(ins["lora_stack"]) and "lora" in ct.lower():
            pila = self.enlace(ins["lora_stack"])
            return (self.loras_nodo(pila[0]) or []) if pila else []
        cl = ct.lower()
        if "lora" in cl and any(x in cl for x in ("stack", "loader", "load")) and ct not in _NO_CARGA_LORAS:
            # pilas: Lora Loader Stack (rgthree), CR LoRA Stack…
            out = []
            for c in sorted(ins, key=_orden_id):
                m = re.match(r"^lora(?:_name)?_?(\d+)$", c)
                if not m:
                    continue
                i = m.group(1)
                sw = ins.get(f"switch_{i}")
                if isinstance(sw, str) and sw.lower() == "off":
                    continue
                fk = next((x for x in (f"strength_{i}", f"model_weight_{i}", f"strength_model_{i}", f"lora_wt_{i}",
                                       f"model_str_{i}") if x in ins), None)
                ck = next((x for x in (f"clip_weight_{i}", f"strength_clip_{i}", f"clip_str_{i}") if x in ins), None)
                d = una(self.valor(ins[c]), ins.get(fk) if fk else None, ins.get(ck) if ck else None)
                if d:
                    out.append(d)
            if "lora_stack" in ins:
                pila = self.enlace(ins["lora_stack"])
                if pila:
                    out = (self.loras_nodo(pila[0]) or []) + out
            return out
        return None

    def reparto_de(self, nid: str) -> List[Dict[str, Any]]:
        """Lo que carga «Reparto FreeFuse (Rafa)»: cada hueco activo con su personaje, su LoRA y su fuerza
        (LoRA «auto» = la del nodo Elenco; misma lógica que plan_reparto de rafa_prompt_studio_freefuse)."""
        ins = self.ins(nid)
        elenco: Dict[str, Dict[str, Any]] = {}
        ev = ins.get("elenco")
        e = self.enlace(ev)
        if e and self.tipo(e[0]) == "RafaElencoLoras":
            ei = self.ins(e[0])
            for i in range(1, 9):
                p, l = self.valor(ei.get(f"personaje_{i}")), self.valor(ei.get(f"lora_{i}"))
                if not isinstance(p, str) or p == NINGUNO or not isinstance(l, str) or l in ("", NINGUNO):
                    continue
                if p in elenco:
                    self.avisar(f"Elenco: {p} está dos veces (ComfyUI habría parado con error).")
                    continue
                fz = self.numero(ei.get(f"fuerza_{i}", 1.0))
                elenco[p] = {"lora": l, "fuerza": fz if fz is not None else 1.0}
        elif ev is not None:
            s = self.valor(ev)
            try:
                elenco = json.loads(s) if isinstance(s, str) else {}
            except Exception:
                elenco = {}
        cuantos = self.entero(ins.get("cuantos"))
        cuantos = cuantos if isinstance(cuantos, int) else MAX_FF
        filas = []
        for i in range(1, MAX_FF + 1):
            if i > cuantos:
                continue
            p = self.valor(ins.get(f"personaje_{i}"))
            if not isinstance(p, str) or not p or p == NINGUNO:
                continue
            l = self.valor(ins.get(f"lora_{i}"))
            fz = self.numero(ins.get(f"fuerza_{i}", 1.0))
            if l == "auto":
                fila = elenco.get(p) or elenco.get(p.partition("/")[0])
                if fila:
                    l, fz = fila.get("lora"), _num(fila.get("fuerza"))
                else:
                    l = None
                    self.avisar(f"Reparto: {p} (hueco {i}) está en «auto» pero el Elenco no le da LoRA.")
            filas.append({"personaje": p, "lora": l if isinstance(l, str) and l != NINGUNO else None,
                          "fuerza": fz, "papel": i})
        return filas

    def cadena_modelo(self, v: Any) -> Dict[str, Any]:
        """Del modelo que entra al sampler hacia abajo: LoRAs, Reparto, shift, otros parches y el cargador."""
        res: Dict[str, Any] = {"modelo": None, "nodo_modelo": None, "loras": [], "a_cero": [], "shift": None,
                               "shift_extra": {}, "otros": [], "reparto": None, "completa": False, "cortada": None}
        por_nodo: List[List[Dict[str, Any]]] = []
        e = self.enlace(v)
        if e is None and self.es_enlace(v):
            res["cortada"] = str(v[0])
        visto = set()
        while e and len(visto) < 100:
            nid = e[0]
            if nid in visto:
                break
            visto.add(nid)
            ct, ins = self.tipo(nid), self.ins(nid)
            if ct == "ComfySwitchNode":  # interruptor (p. ej. «Enable LoRA?» de las plantillas): la rama que pasa
                ok, sw, elegida = self.rama(nid)
                e2 = self.enlace(elegida) if ok else None
                if e2 is None:
                    res["cortada"] = nid
                    break
                res["otros"].append(f"{self.etiqueta(nid)}: {'on_true' if sw else 'on_false'}")
                e = e2
                continue
            loras = self.loras_nodo(nid)
            if loras is not None:
                por_nodo.append([l for l in loras if l.get("fuerza") != 0])
                res["a_cero"] += [l["lora"] for l in loras if l.get("fuerza") == 0]
            elif ct == "RafaRepartoFreeFuse":
                filas = self.reparto_de(nid)
                res["reparto"] = filas
                por_nodo.append([{"lora": f["lora"], "fuerza": f["fuerza"], "personaje": f["personaje"],
                                  "nodo": self.etiqueta(nid)} for f in filas if f.get("lora") and f.get("fuerza") != 0])
            elif ct.startswith("ModelSampling") or ct == "MiniMaxH3SigmaShift" or ("Shift" in ct and "model" in ins):
                if res["shift"] is None and not res["shift_extra"]:
                    if "shift" in ins or "shift_video" in ins:
                        res["shift"] = self.numero(ins.get("shift", ins.get("shift_video")))
                    for c in ("shift_audio", "max_shift", "base_shift", "sampling"):
                        if c in ins:
                            res["shift_extra"][c] = self.valor(ins[c])
                    res["shift_extra"]["nodo"] = self.etiqueta(nid)
            elif "model" not in ins and any(c in ins for c in _CARGADORES):
                for c in _CARGADORES:
                    x = self.valor(ins.get(c))
                    if isinstance(x, str):
                        res["modelo"] = x
                        break
                res["nodo_modelo"] = nid
                res["completa"] = True
                break
            else:
                res["otros"].append(self.etiqueta(nid))
                if "model_patch" in ins or "control_net" in ins:
                    self._controlnet(nid, ins)
            sig = ins.get("model")
            if sig is None:
                sig = next((ins[c] for c in ("unet_model", "base_model", "model1", "MODEL") if c in ins), None)
            if sig is None:
                res["cortada"] = nid
                break
            e2 = self.enlace(sig)
            if e2 is None:
                if self.es_enlace(sig):
                    res["cortada"] = str(sig[0])
                break
            e = e2
        for grupo in reversed(por_nodo):  # del cargador hacia arriba, en el orden en que se aplican
            res["loras"].extend(grupo)
        res["a_cero"] = _a_cero(reversed(res["a_cero"]), res["loras"])
        return res

    def cadena_clip(self, v: Any) -> Tuple[Optional[str], Optional[int]]:
        e = self.enlace(v)
        visto = set()
        skip = None
        while e and len(visto) < 60:
            nid = e[0]
            if nid in visto:
                break
            visto.add(nid)
            ct, ins = self.tipo(nid), self.ins(nid)
            if ct == "ComfySwitchNode":
                ok, _sw, elegida = self.rama(nid)
                e = self.enlace(elegida) if ok else None
                continue
            if ct == "CLIPSetLastLayer":
                skip = self.entero(ins.get("stop_at_clip_layer"))
            nombres = [self.valor(ins[c]) for c in ("clip_name", "clip_name1", "clip_name2", "clip_name3",
                                                    "clip_name4") if c in ins]
            nombres = [x for x in nombres if isinstance(x, str) and x]
            if nombres:
                return " + ".join(nombres), skip
            if "clip" in ins and self.es_enlace(ins["clip"]):
                e = self.enlace(ins["clip"])
                continue
            ck = self.valor(ins.get("ckpt_name"))
            if isinstance(ck, str):
                return f"{ck} (el del checkpoint)", skip
            return None, skip
        return None, skip

    def _cargador_vae(self, v: Any) -> Optional[str]:
        e = self.enlace(v)
        visto = set()
        while e and len(visto) < 30:
            nid = e[0]
            if nid in visto:
                break
            visto.add(nid)
            ins = self.ins(nid)
            if self.tipo(nid) == "ComfySwitchNode":
                ok, _sw, elegida = self.rama(nid)
                e = self.enlace(elegida) if ok else None
                continue
            if "vae_name" in ins:
                x = self.valor(ins["vae_name"])
                return x if isinstance(x, str) else None
            if "ckpt_name" in ins:
                x = self.valor(ins["ckpt_name"])
                return f"{x} (el del checkpoint)" if isinstance(x, str) else None
            if "vae" in ins:
                e = self.enlace(ins["vae"])
                continue
            return None
        return None

    def vae_de(self, salida: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
        """VAE de vídeo/imagen y de audio que decodifican lo que guarda la salida."""
        if not salida:
            return None, None
        dist = self.bfs(salida)
        vid = aud = None
        for nid in sorted(dist, key=lambda n: (dist[n], _orden_id(n))):
            ct, ins = self.tipo(nid), self.ins(nid)
            if "vae" in ins and any(c in ins for c in ("samples", "latent")) and "Encode" not in ct:
                nombre = self._cargador_vae(ins["vae"])
                if "Audio" in ct:
                    aud = aud or nombre
                else:
                    vid = vid or nombre
            if vid and aud:
                break
        return vid, aud

    def tamano(self, v: Any) -> Optional[Dict[str, Any]]:
        """Ancho, alto, lote y fotogramas del latente que entra al sampler (el primer nodo con width y height)."""
        e = self.enlace(v)
        if e is None:
            return None
        cola, dist, i = [e[0]], {e[0]: 0}, 0
        largo = None
        while i < len(cola) and i < 400:
            nid = cola[i]
            i += 1
            ct, ins = self.tipo(nid), self.ins(nid)
            if largo is None:
                for c in ("length", "frames", "num_frames", "video_frames", "frame_count"):
                    if c in ins:
                        x = self.entero(ins[c])
                        if isinstance(x, int) and x > 0:
                            largo = x
                            break
            if ct in ("RafaResolution", "ResolutionPreset"):
                wh = self._res_rafa(ins) if ct == "RafaResolution" else self._preset(ins)
                lab = self.valor(ins.get("resolucion" if ct == "RafaResolution" else "preset"))
                return {"ancho": wh[0] if wh else None, "alto": wh[1] if wh else None, "lote": None,
                        "fotogramas": largo, "nodo": nid, "pedida": lab if isinstance(lab, str) else None}
            if "width" in ins and "height" in ins:
                w, h = self.entero(ins["width"]), self.entero(ins["height"])
                ok = isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0
                pedida = None
                for c in ("width", "height"):
                    x = self.enlace(ins[c])
                    if x and self.tipo(x[0]) in ("RafaResolution", "ResolutionPreset") and not ok:
                        lab = self.valor(self.ins(x[0]).get("resolucion" if self.tipo(x[0]) == "RafaResolution" else "preset"))
                        pedida = lab if isinstance(lab, str) else None
                lote = self.entero(ins.get("batch_size")) if "batch_size" in ins else None
                return {"ancho": w if ok else None, "alto": h if ok else None, "lote": lote, "fotogramas": largo,
                        "nodo": nid, "pedida": pedida}
            vivas = ins.items() if ct != "ComfySwitchNode" else [("x", x) for x in self.entradas_vivas(nid)]
            for c, x in vivas:
                if c in _NO_TAMANO:
                    continue
                e2 = self.enlace(x)
                if e2 and e2[0] not in dist:
                    dist[e2[0]] = dist[nid] + 1
                    cola.append(e2[0])
        return {"ancho": None, "alto": None, "lote": None, "fotogramas": largo, "nodo": None, "pedida": None}

    def fps_de(self, salida: Optional[str]) -> Optional[float]:
        if not salida:
            return None
        dist = self.bfs(salida)
        for nid in sorted(dist, key=lambda n: (dist[n], _orden_id(n))):
            ins = self.ins(nid)
            for c in ("fps", "frame_rate"):
                if c in ins:
                    x = self.numero(ins[c])
                    if x:
                        return float(x)
        return None

    def entradas(self, salida: Optional[str]) -> Dict[str, List[str]]:
        """Imágenes y vídeos de partida (LoadImage, LoadVideo…) de los que depende la salida."""
        out: Dict[str, List[str]] = {}
        if not salida:
            return out
        for nid in sorted(self.bfs(salida), key=_orden_id):
            ct, ins = self.tipo(nid), self.ins(nid)
            if not ct.startswith(("LoadImage", "LoadVideo", "VHS_LoadVideo", "VHS_LoadImage", "RafaCargarReceta")):
                continue
            for c in ("image", "video", "file", "path", "video_path"):
                x = self.valor(ins.get(c))
                if isinstance(x, str) and x:
                    clave = "videos" if ("Video" in ct or c in ("video", "file", "video_path")) else "imagenes"
                    if x not in out.setdefault(clave, []):
                        out[clave].append(x)
                    break
        return out

    def nodos(self) -> List[Dict[str, Any]]:
        out = []
        for nid in sorted(self.g, key=_orden_id):
            vals: Dict[str, Any] = {}
            for c, v in self.ins(nid).items():
                if self.es_enlace(v):
                    vals[c] = f"← {self.tipo(v[0])} #{v[0]}" if v[0] in self.g else f"← #{v[0]} (no está en el grafo)"
                else:
                    vals[c] = v
            out.append({"id": nid, "tipo": self.tipo(nid), "titulo": self.titulo(nid), "valores": vals})
        return out


# ============================================================
# La receta
# ============================================================

def _receta_vacia() -> Dict[str, Any]:
    return {"origen": "ninguno", "escena": "", "prompt": "", "negative": "", "personajes": [], "base": "",
            "seed": None, "loras": [], "avisos": [],
            "fuente": "ninguna", "prompt_fuente": "", "reparto": [], "modelo": None, "clip": None, "vae": None,
            "sampler": None, "scheduler": None, "pasos": None, "cfg": None, "guidance": None, "shift": None,
            "denoise": None, "ancho": None, "alto": None, "lote": None, "video": None, "samplers": [], "extra": {},
            "nodos": []}


def _limpio(o: Any) -> Any:
    """Que todo se pueda pasar a JSON estricto (sin NaN ni infinitos, sin tuplas ni conjuntos)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _limpio(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_limpio(v) for v in o]
    if isinstance(o, set):
        return [_limpio(v) for v in sorted(o, key=str)]
    if isinstance(o, bytes):
        return o.decode("utf-8", "replace")
    return o


# Claves y tokens que no deben salir de la receta (la app enseña los nodos y deja copiarlos): por cómo empiezan, y
# por el nombre del campo (api_key, token…) con un valor que parece una clave (sin espacios, 12 caracteres o más).
_SECRETOS = (("clave de Anthropic", r"sk-ant-[A-Za-z0-9_\-]{16,}"), ("clave de OpenAI u otra «sk-»", r"sk-[A-Za-z0-9_\-]{20,}"),
             ("clave «sk_»", r"sk_[A-Za-z0-9]{24,}"), ("token de Hugging Face", r"hf_[A-Za-z0-9]{24,}"),
             ("token de GitHub", r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"),
             ("clave de AWS", r"(?:AKIA|ASIA)[0-9A-Z]{16}"), ("token de Slack", r"xox[abposr]-[A-Za-z0-9\-]{10,}"),
             ("clave de Google", r"AIza[0-9A-Za-z_\-]{35}"), ("token de GitLab", r"glpat-[A-Za-z0-9_\-]{20,}"),
             ("clave de RunPod", r"rpa_[A-Za-z0-9]{20,}"), ("clave de Replicate", r"r8_[A-Za-z0-9]{30,}"),
             ("clave de Groq", r"gsk_[A-Za-z0-9]{30,}"), ("clave de xAI", r"xai-[A-Za-z0-9]{30,}"))
_RE_SECRETO = re.compile(r"(?<![A-Za-z0-9_\-])(?:" + "|".join(f"({p})" for _q, p in _SECRETOS) + r")(?![A-Za-z0-9_\-])")
_RE_CAMPO_SECRETO = re.compile(r"(?i)(api[_\-\s]?key|apikey|secret|password|passwd|contrase|bearer|credential|"
                               r"private[_\-]?key|(?:^|[_\-\s])token$)")
_PREFIJOS_SECRETO = ("sk-", "sk_", "hf_", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_", "AKIA", "ASIA", "xox",
                     "AIza", "glpat-", "rpa_", "r8_", "gsk_", "xai-")  # filtro rápido antes de la expresión regular


def _tapa(que: str, valor: str) -> str:
    return f"[{que} {'tapado' if que.startswith('token') else 'tapada'}: {len(valor)} caracteres]"


def _tapar_secretos(o: Any, hallados: List[Dict[str, str]], nodo: str = "", campo: str = "") -> Any:
    """Copia de o con las claves y tokens tapados (se ve que hay una clave, no la clave). Apunta cada una en
    'hallados' ({nodo, campo, que})."""
    if isinstance(o, dict):
        return {k: _tapar_secretos(v, hallados, nodo, str(k)) for k, v in o.items()}
    if isinstance(o, list):
        return [_tapar_secretos(v, hallados, nodo, campo) for v in o]
    if not isinstance(o, str) or len(o) < 12:
        return o
    v = o.strip()
    if campo and _RE_CAMPO_SECRETO.search(campo) and len(v) >= 12 and not any(c.isspace() for c in v) \
            and not v.startswith("[") and not v.startswith("←"):
        m = _RE_SECRETO.fullmatch(v)
        que = next((q for (q, _p), g in zip(_SECRETOS, m.groups()) if g), "clave") if m else "clave"
        hallados.append({"nodo": nodo, "campo": campo, "que": que})
        return _tapa(que, v)

    def sub(m):
        que = next((q for (q, _p), g in zip(_SECRETOS, m.groups()) if g), "clave")
        hallados.append({"nodo": nodo, "campo": campo, "que": que})
        return _tapa(que, m.group(0))

    if not any(x in o for x in _PREFIJOS_SECRETO):
        return o
    return _RE_SECRETO.sub(sub, o)


def _json_o_nada(s: Any) -> Any:
    if isinstance(s, (dict, list)):
        return s
    if not isinstance(s, str) or not s.strip()[:1] in ("{", "["):
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def _r4(v: Any) -> Any:
    return round(v, 4) if isinstance(v, float) else v


def _registro_video(registro: Optional[str]) -> str:
    base = os.path.dirname(registro) if registro else recetas_dir()
    return os.path.join(base, "prompt_video.jsonl")


def _reparto_por_nombre(personajes: List[str], loras: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sin Reparto FreeFuse: a cada personaje, la única LoRA cargada cuyo nombre lleva su id (ALFA_… → alfa)."""
    out = []
    for p in personajes:
        pid, _, var = str(p).partition("/")
        cands = [l for l in loras if isinstance(l.get("lora"), str) and pid and
                 pid.lower() in os.path.basename(l["lora"]).lower()]
        if var and len(cands) > 1:
            c2 = [l for l in cands if f"{pid}_{var}".lower() in os.path.basename(l["lora"]).lower()]
            cands = c2 or cands
        if len(cands) == 1:
            out.append({"personaje": p, "lora": cands[0]["lora"], "fuerza": cands[0].get("fuerza"), "deducido": True})
        else:
            out.append({"personaje": p, "lora": None, "fuerza": None})
    return out


def _salidas_posibles(G: "_Grafo", dudosas: List[str]) -> List[Dict[str, Any]]:
    """De cada nodo que pudo guardar el archivo: su seed y su prompt. Se sacan en un grafo aparte para que no
    dejen avisos ni marcas en el de la receta."""
    H = _Grafo(G.g, G._wf, G.reg)
    H.momento = G.momento
    out = []
    for o in sorted(dudosas, key=_orden_id):
        p, otros = H.samplers_desde(o)
        if p is None:
            continue
        s = H.analizar_sampler(p)
        seed, _de = H.seed_efectiva(p, s, otros)
        t = H.cond(s["_pos"]).get("texto") if s["_pos"] is not None else None
        out.append({"nodo": H.etiqueta(o), "seed": seed, "prompt": t.strip() if isinstance(t, str) else None})
    return out


def _receta_comfy(grafo: Dict[str, Any], info: Dict[str, str], registro: Optional[str], datos: Dict[str, Any],
                  archivo: Optional[str], rec: Dict[str, Any]) -> None:
    G = _Grafo(grafo, info.get("workflow"), registro)
    G.momento = datos.get("mtime")
    rec["fuente"] = "comfyui"
    ex = rec["extra"]
    es_video = bool(datos.get("es_video"))

    # 1) el nodo que guardó el archivo y el sampler que lo produjo
    salida, otras = G.elegir_salida(archivo, es_video, info, datos)
    guardo = salida
    # si quedan varios nodos que pudieron guardarlo (mismo nombre y medidas), lo que cambia entre ellos no se sabe
    posibles = _salidas_posibles(G, G.dudosas) if G.dudosas else []
    seeds_distintas = len({p["seed"] for p in posibles}) > 1
    prompts_distintos = len({_norm_texto(p["prompt"]) for p in posibles}) > 1
    principal, otros_s = (G.samplers_desde(salida) if salida else (None, []))
    if salida and principal is None:
        alt = [o for o in otras if G.sampler_arriba(o)]
        if alt:
            alt.sort(key=lambda o: (G.es_salida_video(o) != es_video, "Preview" in G.tipo(o),
                                    -len(G.bfs(o)), _orden_id(o)))
            G.avisar(f"Este archivo lo guardó {G.etiqueta(salida)} sin pasar por ningún sampler (es una vista o un "
                     f"paso intermedio): la receta es la del resto del flujo, la que guarda {G.etiqueta(alt[0])}.")
            salida = alt[0]
            principal, otros_s = G.samplers_desde(salida)
    if principal is None:
        principal, otros_s = G.samplers_sueltos()
        if principal and not salida:
            G.avisar(f"El grafo no tiene nodo que guarde: se usa {G.etiqueta(principal)}.")
    if guardo:
        ex["salida"] = {"nodo": G.etiqueta(guardo)}
        pre = G._prefijo(guardo)
        if pre:
            ex["salida"]["prefijo"] = pre
        if salida != guardo:
            ex["salida"]["receta_de"] = G.etiqueta(salida)

    s: Dict[str, Any] = {}
    pos: Dict[str, Any] = {}
    neg: Dict[str, Any] = {}
    cm: Dict[str, Any] = {}
    neg_resuelto = False
    prompt_dicho = False
    prompt_rancio = False
    if principal:
        s = G.analizar_sampler(principal)
        for k in ("seed", "pasos", "cfg", "sampler", "scheduler", "denoise"):
            rec[k] = s[k]
        ex.update({k: v for k, v in s["extra"].items() if v is not None})
        # modelo
        if s["_modelo"] is not None:
            cm = G.cadena_modelo(s["_modelo"])
            rec["modelo"] = cm["modelo"]
            rec["shift"] = cm["shift"]
            if cm["shift_extra"]:
                ex["shift_extra"] = cm["shift_extra"]
            if cm["otros"]:
                ex["modelo_cadena"] = cm["otros"]
            if cm["a_cero"]:
                ex["loras_a_cero"] = cm["a_cero"]
            if not cm["completa"]:
                donde = G.etiqueta(cm["cortada"]) if cm["cortada"] in G.g else (f"#{cm['cortada']}" if cm["cortada"] else "")
                G.avisar("No se pudo seguir el modelo hasta su cargador" + (f" (se corta en {donde})." if donde else "."))
        # nodo «todo en uno»: el texto, el negativo y el tamaño van en el propio nodo
        if s.get("_texto_propio"):
            ins_p = G.ins(principal)
            for c in ("prompt", "text", "positive_prompt"):
                if c in ins_p:
                    t, f = G.texto(ins_p[c])
                    if isinstance(t, str):
                        rec["prompt"], rec["prompt_fuente"] = t.strip(), (G.tipo(principal) if f in (None, "literal") else f)
                    break
            for c in ("negative_prompt", "negative"):
                if c in ins_p:
                    t, _f = G.texto(ins_p[c])
                    if isinstance(t, str):
                        rec["negative"] = t.strip()
                        neg_resuelto = True
                    break
            w, h = G.entero(ins_p.get("width")), G.entero(ins_p.get("height"))
            if isinstance(w, int) and isinstance(h, int):
                rec["ancho"], rec["alto"] = w, h
        # la pasada final que no añade ruido (Wan 2.2 en dos pasadas…): la seed que cuenta es la de la anterior
        seed, de = G.seed_efectiva(principal, s, otros_s)
        if de != principal:
            if seed != rec["seed"] and not seeds_distintas:
                G.avisar(f"La seed es la de {G.etiqueta(de)}: la pasada final ({G.etiqueta(principal)}) no añade ruido.")
            rec["seed"] = seed
        if seeds_distintas:
            rec["seed"] = None
        # prompt positivo
        G.bloqueo = None
        G.rancio = False
        if s["_pos"] is not None:
            pos = G.cond(s["_pos"])
            if isinstance(pos.get("texto"), str):
                rec["prompt"] = pos["texto"].strip()
                rec["prompt_fuente"] = pos.get("fuente") or ""
                if pos.get("otros"):
                    ex["prompt_otros"] = pos["otros"]
            elif not info.get("h3_prompt") and not info.get("h3_manifest"):
                if G.bloqueo:
                    G.avisar(f"El prompt no está en el archivo: lo escribe {G.etiqueta(G.bloqueo)} al ejecutar.")
                    prompt_dicho = True
            rec["guidance"] = pos.get("guidance")
        if prompts_distintos:
            rec["prompt"], rec["prompt_fuente"] = "", ""
            ex.pop("prompt_otros", None)
        prompt_rancio = G.rancio
        G.rancio = False
        # registro de Studio por el prompt usado (sin ambigüedad: escena, negativo y personajes de esa llamada); no
        # con un texto de la vez anterior, que casaría con la llamada anterior, ni con uno que ya salió de una fila
        # del registro elegida por sus entradas (se «encontraría» a sí misma: certeza que no hay)
        if rec["prompt"] and not prompt_rancio and rec["prompt_fuente"] != "registro":
            G.prompt_usado = rec["prompt"]
            hits = filas_por_texto(rec["prompt"], registro)
            if hits:
                G.reg_exacto = antes_de(hits, G.momento) if len(hits) > 1 else hits[0]
                G.reg_exacto = G.reg_exacto or hits[-1]
        # negativo
        G.bloqueo = None
        if s["_neg"] is not None:
            neg = G.cond(s["_neg"])
            if isinstance(neg.get("texto"), str):
                rec["negative"] = neg["texto"].strip()
                neg_resuelto = True
                if neg.get("cero"):
                    ex["negativo"] = "a cero (ConditioningZeroOut)"
        elif s.get("extra", {}).get("guider") == "BasicGuider":
            neg_resuelto = True  # sin negativo
        # CLIP, VAE, tamaño
        if pos.get("nodo") and "clip" in G.ins(pos["nodo"]):
            rec["clip"], skip = G.cadena_clip(G.ins(pos["nodo"])["clip"])
            if skip is not None:
                ex["clip_skip"] = skip
        rec["vae"], vae_audio = G.vae_de(salida)
        if vae_audio:
            ex["vae_audio"] = vae_audio
        t = G.tamano(s["_lat"]) if s["_lat"] is not None else None
        if t and rec["ancho"] is None:
            rec["ancho"], rec["alto"], rec["lote"] = t["ancho"], t["alto"], t["lote"]
            if t.get("fotogramas"):
                ex["_fotogramas_grafo"] = t["fotogramas"]
            if rec["ancho"] is None and t.get("pedida"):
                ex["resolucion_pedida"] = t["pedida"]
    if (rec["ancho"] is None or rec["alto"] is None) and salida == guardo and datos.get("ancho") and datos.get("alto"):
        rec["ancho"], rec["alto"] = datos["ancho"], datos["alto"]
        ex["resolucion_de"] = "el propio archivo (el flujo la calcula al ejecutar)"
    if G.controlnets:
        ex["controlnet"] = G.controlnets

    # 2) Prompt Studio, Claude Prompt Generator y escena
    arriba = G.bfs(pos["nodo"]) if pos.get("nodo") else {}
    studios = sorted([n for n in arriba if G.tipo(n) in STUDIO_CLASSES], key=lambda n: (arriba[n], _orden_id(n)))
    if not studios and not pos.get("nodo"):
        studios = sorted([n for n in G.g if G.tipo(n) in STUDIO_CLASSES], key=_orden_id)
    if studios:
        nid = studios[0]
        ins = G.ins(nid)
        if len(studios) > 1:
            G.avisar(f"Hay {len(studios)} nodos de Prompt Studio por encima del prompt; se usa el {nid}.")
        rec["origen"] = "studio"
        rec["escena"] = ins.get("escena") if isinstance(ins.get("escena"), str) else ""
        rec["base"] = ins.get("base", "") if isinstance(ins.get("base"), str) else ""
        rec["personajes"] = [ins[k] for k in ("personaje_1", "personaje_2", "personaje_3", "personaje_4")
                             if isinstance(ins.get(k), str) and ins[k] != NINGUNO]
        rep = reparto_del_grafo(G.g, ins.get("reparto"))
        if rep:
            rec["personajes"] = rep
        hit, n, por = G.reg_de_studio(nid)
        if hit and n > 1:
            G.avisar(G._aviso_varios(n))
        # la escena: literal; si no, la de la llamada exacta del registro; la que da el grafo (Elegir idea con la
        # lista que se ve en su visor); la del registro por entradas; el historial de Ideas; el registro ambiguo
        esc_reg = str((hit.get("inputs") or {}).get("escena") or "") if hit else ""
        # si el prompt salió de esa misma fila (Puerta fuera de producción), su escena va con él aunque la fila se
        # eligiera por entradas: prompt y escena de la misma llamada
        del_prompt = bool(hit and rec["prompt_fuente"] == "registro"
                          and _norm_texto(hit.get("prompt")) == _norm_texto(rec["prompt"]))
        if not rec["escena"] and hit and (por == "prompt" or del_prompt):
            rec["escena"] = esc_reg
        if not rec["escena"] and G.es_enlace(ins.get("escena")):
            t, _f = G.texto(ins.get("escena"))
            if isinstance(t, str) and t.strip():
                rec["escena"] = t.strip()
        if not rec["escena"] and hit and n == 1:
            rec["escena"] = esc_reg
        if not rec["escena"]:
            esc, av = escena_desde_ideas(G.g, ins.get("escena"))
            if esc:
                rec["escena"] = esc
            if av:
                G.avisar(av)
        if not rec["escena"] and hit:
            rec["escena"] = esc_reg
        if hit:
            if hit.get("personajes"):
                rec["personajes"] = list(hit["personajes"])
            if not rec["prompt"] and not prompts_distintos:
                rec["prompt"] = hit.get("prompt", "") or ""
                rec["prompt_fuente"] = "registro"
            if not neg_resuelto:
                rec["negative"] = hit.get("negative", "") or ""
            rec["origen"] = "studio+registro"
            ex["registro"] = {"ts": hit.get("ts"), "nodo": hit.get("nodo"), "coincide_por": por, "coincidencias": n}
            if n > 1:
                ex["registro"]["elegida"] = ("la última escrita antes de la fecha del archivo" if G._studio_por_fecha
                                             else "la más reciente")
        elif not rec["prompt"]:
            G.avisar("Prompt Studio sin registro para esta imagen (anterior al registro o generada en otro pod): se usa "
                     "la escena como intención.")
        ex["studio"] = {k: ins[k] for k in ("modelo_claude", "creatividad", "seed", "estilo", "nsfw", "encuadre",
                                             "lexico", "extra") if k in ins and not G.es_enlace(ins[k])}
        ex["studio"]["nodo"] = G.etiqueta(nid)
    else:
        cpg = sorted([n for n in arriba if G.tipo(n) == "ClaudePromptGenerator"], key=lambda n: arriba[n])
        if not cpg and not pos.get("nodo"):
            cpg = [n for n in G.g if G.tipo(n) == "ClaudePromptGenerator"]
        if cpg:
            ins = G.ins(cpg[0])
            if isinstance(ins.get("scene"), str):
                rec["escena"] = ins["scene"]
            ex["generador"] = {k: ins[k] for k in ("mode", "target_model", "claude_model", "extra_directives",
                                                   "seed", "nsfw", "framing") if k in ins and not G.es_enlace(ins[k])}
            ex["generador"]["nodo"] = G.etiqueta(cpg[0])

    # 3) texto literal de los encoders (grafos sin camino al sampler: imágenes viejas o grafos a medias), salvo los que
    # van a parar a lo que se guarda sin pasar por un sampler: los de SAM 3 (buscar «head», «man»… para las máscaras)
    textos_ajenos: List[str] = []
    if not rec["prompt"] and not pos.get("nodo") and not info.get("h3_prompt"):
        textos = []
        for nid, n in G.g.items():
            if n.get("class_type") in TEXT_ENCODERS:
                ins = n.get("inputs") or {}
                otro_uso = G.uso_del_texto(nid) == "otro"
                for k in ("text", "prompt", "t5xxl", "clip_l"):
                    tx = _resolver_literal(G.g, ins.get(k))
                    if tx and tx.strip():
                        if not otro_uso:
                            textos.append((tx.strip(), n.get("class_type")))
                        elif tx.strip() not in textos_ajenos:
                            textos_ajenos.append(tx.strip())
        if textos:
            textos.sort(key=lambda x: len(x[0]), reverse=True)
            rec["prompt"], rec["prompt_fuente"] = textos[0]
        elif textos_ajenos:
            muestra = ", ".join(f"«{t[:40]}»" for t in sorted(textos_ajenos, key=_orden_id)[:4])
            G.avisar(f"Los textos del grafo ({muestra}{'…' if len(textos_ajenos) > 4 else ''}) no llegan a ningún "
                     "sampler: son de otro uso (p. ej. buscar objetos para las máscaras) y no se toman como prompt.")

    # 4) LoRAs y reparto
    if cm.get("completa") or cm.get("loras"):
        rec["loras"] = cm.get("loras") or []
        usadas = {l.get("nodo") for l in rec["loras"]}
        sueltas = []
        for nid in sorted(G.g, key=_orden_id):
            ls = G.loras_nodo(nid) if G.tipo(nid) != "RafaRepartoFreeFuse" else None
            for l in ls or []:
                if l.get("nodo") not in usadas and l.get("fuerza") != 0:
                    sueltas.append(l["lora"])
        if sueltas and cm.get("completa"):
            ex["loras_sin_usar"] = sueltas
    else:
        cero = []
        for nid in sorted(G.g, key=_orden_id):  # sin cadena: todas las del grafo (como antes), salvo las de fuerza 0
            for l in G.loras_nodo(nid) or []:
                if l.get("fuerza") == 0:
                    cero.append(l["lora"])
                else:
                    rec["loras"].append(l)
        cero = _a_cero(cero, rec["loras"])
        if cero:
            ex["loras_a_cero"] = cero
    if cm.get("reparto"):
        rec["reparto"] = cm["reparto"]
    else:
        rep_n = None
        for nid in studios:
            e = G.enlace(G.ins(nid).get("reparto"))
            if e and G.tipo(e[0]) == "RafaRepartoFreeFuse":
                rep_n = e[0]
                break
        if rep_n:
            rec["reparto"] = G.reparto_de(rep_n)
        elif rec["personajes"]:
            rec["reparto"] = _reparto_por_nombre(rec["personajes"], rec["loras"])
    if not rec["personajes"] and rec["reparto"]:
        rec["personajes"] = [f["personaje"] for f in rec["reparto"]]

    # 5) cadenas H3 (lo que el flujo calcula al ejecutar lo guarda el propio vídeo)
    _h3(info, rec, G)

    # 6) vídeo
    if es_video or (salida and G.es_salida_video(salida)) or any(k.startswith("h3_") for k in info):
        v: Dict[str, Any] = {}
        fps_g = G.fps_de(salida)
        v["fps"] = datos.get("fps") or fps_g
        v["fotogramas"] = datos.get("fotogramas") or ex.get("_fotogramas_grafo")
        v["duracion_s"] = datos.get("duracion_s") or (round(v["fotogramas"] / v["fps"], 3)
                                                      if v.get("fotogramas") and v.get("fps") else None)
        rec["video"] = v
    ex.pop("_fotogramas_grafo", None)
    if rec["video"] is not None or any(G.tipo(n) == "RafaPromptVideo" for n in G.g):
        _registro_de_video(rec, G, registro, prompt_rancio)

    # 7) samplers y entradas
    if principal and otros_s:
        lat_principal = G.enlace(s.get("_lat"))
        previos = G.bfs(lat_principal[0]) if lat_principal else {}
        lista = []
        for nid in [principal] + otros_s:
            a = G.analizar_sampler(nid)
            d = {"id": nid, "tipo": a["tipo"], "titulo": a["titulo"],
                 "papel": "principal" if nid == principal else ("anterior" if nid in previos else "auxiliar"),
                 "seed": a["seed"], "pasos": a["pasos"], "cfg": a["cfg"], "sampler": a["sampler"],
                 "scheduler": a["scheduler"], "denoise": a["denoise"]}
            d.update({k: v for k, v in a["extra"].items() if k != "guider"})
            if nid != principal and a["_modelo"] is not None:
                m = G.cadena_modelo(a["_modelo"]).get("modelo")
                if m and m != rec["modelo"]:
                    d["modelo"] = m
            lista.append({k: v for k, v in d.items() if v not in (None, "")})
        rec["samplers"] = lista
    ent = G.entradas(salida)
    if ent:
        ex["entradas"] = ent

    # 8) avisos de lo que falta
    if G.dudosas:
        nodos_d = ", ".join(f"{G.tipo(o)} #{o}" for o in sorted(G.dudosas, key=_orden_id))
        sin_seed = seeds_distintas and rec["seed"] is None
        sin_prompt = prompts_distintos and not rec["prompt"]
        if sin_seed or sin_prompt:
            ex["salidas_posibles"] = posibles
            que = ("su seed y su prompt: no se sabe cuáles son los de este archivo y se dejan" if sin_seed and sin_prompt
                   else "su seed: no se sabe cuál es la de este archivo y se deja" if sin_seed
                   else "su prompt: no se sabe cuál es el de este archivo y se deja")
            G.avisar(f"Este archivo pudo guardarlo cualquiera de {len(G.dudosas)} nodos ({nodos_d}) y cada uno lleva "
                     f"{que} en blanco (los de cada nodo, en «Salidas posibles»).")
        else:
            G.avisar(f"Hay {len(G.dudosas)} nodos que pudieron guardar este archivo y salen de samplers distintos: "
                     f"se usa {G.etiqueta(guardo)}.")
    if principal is None:
        G.avisar("No hay ningún sampler en el grafo: no se sabe la seed ni los pasos.")
    else:
        if rec["seed"] is None and not s.get("extra", {}).get("ruido") and not (seeds_distintas and posibles):
            e = G.enlace(s.get("_seed_v"))
            G.avisar("La seed no está en el archivo" + (f": la calcula {G.etiqueta(e[0])} al ejecutar." if e else "."))
        if rec["pasos"] is None:
            e = G.enlace(s.get("_pasos_v"))
            G.avisar("Los pasos no están en el archivo" + (f": los da {G.etiqueta(e[0])} al ejecutar." if e else
                                                           ": los calcula el flujo al ejecutar."))
    if rec["origen"] == "ninguno" and (rec["prompt"] or (prompts_distintos and posibles)):
        rec["origen"] = "grafo"
    if rec["origen"] == "ninguno" and not prompt_dicho and not textos_ajenos:
        G.avisar("No se encontró ni Prompt Studio ni texto en el grafo.")
    rec["nodos"] = G.nodos()
    rec["avisos"] += G.avisos


def _h3(info: Dict[str, str], rec: Dict[str, Any], G: "_Grafo") -> None:
    ex = rec["extra"]
    p = info.get("h3_prompt")
    if isinstance(p, str) and p.strip():
        rec["prompt"] = p.strip()
        rec["prompt_fuente"] = "h3_prompt"
    sd = str(info.get("h3_seed") or "").strip()
    if re.match(r"^-?\d+$", sd):
        rec["seed"] = int(sd)
    plan, man = _json_o_nada(info.get("h3_plan")), _json_o_nada(info.get("h3_manifest"))
    if plan is not None:
        ex["h3_plan"] = plan
    if man is not None:
        ex["h3_manifest"] = man
    if isinstance(plan, dict) and sd:
        shots = [x for x in (plan.get("shots") or (plan.get("editor_plan") or {}).get("shots") or []) if isinstance(x, dict)]
        sin = info.get("synopsis")
        por_seed = [x for x in shots if str(x.get("seed")) == sd]
        sh = (por_seed[0] if len(por_seed) == 1 else
              next((x for x in por_seed or shots if sin and x.get("prompt_hash") == sin), None))
        if sh:
            ex["h3_tramo"] = {k: sh.get(c) for k, c in (("id", "id"), ("indice", "index"), ("seed", "seed"),
                                                        ("pasos", "steps"), ("fotogramas", "delivered_frames"))
                              if sh.get(c) is not None}
            if rec["pasos"] is None and isinstance(sh.get("steps"), int):
                rec["pasos"] = sh["steps"]
    if isinstance(man, dict):
        segs = [x for x in man.get("segments") or [] if isinstance(x, dict)]
        if segs:
            ex["h3_tramos"] = [{k: x.get(c) for k, c in (("id", "id"), ("seed", "seed"), ("pasos", "steps"),
                                                         ("fotogramas", "delivered_frames")) if x.get(c) is not None}
                               for x in segs]
            seeds = [x.get("seed") for x in segs if x.get("seed") is not None]
            if rec["seed"] is None and seeds:
                rec["seed"] = seeds[0]
                if len(segs) > 1:
                    G.avisar(f"Vídeo de {len(segs)} tramos, cada uno con su seed ({', '.join(str(x) for x in seeds)}): "
                             "se muestra la del primero.")
            pasos = {x.get("steps") for x in segs}
            if rec["pasos"] is None and len(pasos) == 1 and isinstance(next(iter(pasos)), int):
                rec["pasos"] = next(iter(pasos))
            if not rec["prompt"] and isinstance(segs[0].get("prompt"), str):
                rec["prompt"] = segs[0]["prompt"].strip()
                rec["prompt_fuente"] = "h3_manifest"
                if len(segs) > 1:
                    G.avisar(f"Cada uno de los {len(segs)} tramos lleva su prompt: se muestra el del primero (todos, "
                             "en extra → h3_manifest).")
    etiquetas = {}
    for k in ("title", "comment", "description", "synopsis", "AIGC", "date", "creation_time"):
        v = info.get(k)
        if isinstance(v, str) and v.strip() and _norm_texto(v) != _norm_texto(rec["prompt"]):
            etiquetas[k] = v
    if etiquetas and (plan is not None or man is not None or p):
        ex["etiquetas"] = etiquetas


def _registro_de_video(rec: Dict[str, Any], G: "_Grafo", registro: Optional[str], rancio: bool = False) -> None:
    """Guion, diálogos y acción vista de «Prompt de vídeo (Rafa)»: la fila de prompt_video.jsonl con el mismo
    texto que el prompt (único); si el prompt lo escribió Claude al ejecutar (no está en el grafo), la de la misma
    imagen, seed y modo del nodo."""
    path = _registro_video(registro)
    if not os.path.isfile(path):
        return
    hit, n, por, por_fecha = None, 0, "", False
    if rec["prompt"] and not rancio:
        hits = filas_por_texto(rec["prompt"], path, campo="prompt_h3")
        if hits:
            cerca = antes_de(hits, G.momento) if len(hits) > 1 else None
            hit, n, por, por_fecha = (cerca or hits[-1]), len(hits), "prompt", cerca is not None
    if not hit:
        for nid in sorted(G.g, key=_orden_id):
            if G.tipo(nid) != "RafaPromptVideo":
                continue
            ins = G.ins(nid)
            modo, seed = G.valor(ins.get("modo")), G.valor(ins.get("seed"))
            imagen = None
            e = G.enlace(ins.get("receta"))
            if e and G.tipo(e[0]) == "RafaCargarReceta":
                x = G.valor(G.ins(e[0]).get("image"))
                imagen = os.path.basename(x) if isinstance(x, str) else None
            filas = [f for f in _jsonl(path) if f.get("modo") == modo and f.get("seed") == seed
                     and (imagen is None or f.get("imagen") == imagen)]
            if filas:
                cerca = antes_de(filas, G.momento) if len(filas) > 1 else None
                hit, n, por = (cerca or filas[-1]), len(filas), "imagen, seed y modo"
                por_fecha = cerca is not None
                break
    if not hit:
        return
    v = rec["video"] if isinstance(rec.get("video"), dict) else {}
    for k, c in (("guion", "guion"), ("dialogos", "dialogos"), ("accion_vista", "accion_vista"),
                 ("negativo_video", "negativo")):
        if hit.get(c) not in (None, "", []):
            v[k] = hit[c]
    rec["video"] = v
    rec["extra"]["prompt_video"] = {"ts": hit.get("ts"), "modo": hit.get("modo"), "modelo": hit.get("modelo"),
                                    "imagen": hit.get("imagen"), "coincide_por": por, "coincidencias": n}
    if n > 1:
        rec["extra"]["prompt_video"]["elegida"] = "la última antes de la fecha del archivo" if por_fecha else "la más reciente"
    cual = ("se usa la última escrita antes de la fecha del archivo" if por_fecha else "se usa la más reciente")
    if por != "prompt":
        G.avisar(f"Guion y diálogos del registro de vídeo, por {por}" + (f": {n} entradas encajan y {cual}." if n > 1 else "."))
        if (not rec["prompt"] or rancio) and hit.get("prompt_h3"):
            if rancio:  # el aviso de la Puerta (texto de la vez anterior) ya no vale
                G.avisos[:] = [a for a in G.avisos if not a.startswith("El prompt sale del texto aprobado de la Puerta")]
                G.avisar("El prompt es el que apuntó «Prompt de vídeo» para este vídeo (la Puerta guardaba el de la vez "
                         "anterior).")
            rec["prompt"] = hit["prompt_h3"]
            rec["prompt_fuente"] = "registro de vídeo"
    elif n > 1:
        G.avisar(f"{n} entradas del registro de vídeo tienen este mismo prompt: {cual}.")


# ---------- Draw Things ----------

def _receta_drawthings(info: Dict[str, str], rec: Dict[str, Any]) -> bool:
    d = None
    for k in ("XMP:exif:UserComment", "EXIF:UserComment"):
        s = info.get(k)
        if isinstance(s, str) and s.lstrip().startswith("{"):
            try:
                x = json.loads(s)
            except Exception:
                continue
            if isinstance(x, dict) and ("c" in x or "v2" in x) and ("sampler" in x or "steps" in x or "v2" in x):
                d = x
                break
    creador = str(info.get("XMP:xmp:CreatorTool") or info.get("EXIF:Software") or "")
    desc = info.get("XMP:dc:description") or ""
    if d is None and not ("draw things" in creador.lower() and desc):
        return False
    rec["fuente"] = rec["origen"] = rec["prompt_fuente"] = "drawthings"
    ex = rec["extra"]
    if d is None:
        _desde_parametros(desc, rec, drawthings=True)
        return True
    v2 = d.get("v2") if isinstance(d.get("v2"), dict) else {}

    def pick(a, b=None):
        x = d.get(a)
        return x if x is not None else (v2.get(b) if b else None)

    rec["prompt"] = str(pick("c", "prompt") or "").strip()
    rec["negative"] = str(pick("uc", "negativePrompt") or "").strip()
    rec["modelo"] = pick("model", "model")
    loras = d.get("lora") if isinstance(d.get("lora"), list) else [
        {"model": x.get("file"), "weight": x.get("weight")} for x in v2.get("loras") or [] if isinstance(x, dict)]
    rec["loras"] = [{"lora": x.get("model") or x.get("file"), "fuerza": _r4(x.get("weight"))}
                    for x in loras if isinstance(x, dict) and (x.get("model") or x.get("file"))]
    sm = d.get("sampler")
    rec["sampler"] = sm if isinstance(sm, str) else None
    rec["pasos"] = pick("steps", "steps")
    rec["cfg"] = _r4(pick("scale", "guidanceScale"))
    rec["shift"] = _r4(pick("shift", "shift"))
    rec["seed"] = pick("seed", "seed")
    rec["denoise"] = _r4(pick("strength", "strength"))
    m = re.match(r"^\s*(\d+)\s*x\s*(\d+)\s*$", str(d.get("size") or ""))
    if m:
        rec["ancho"], rec["alto"] = int(m.group(1)), int(m.group(2))
    elif isinstance(v2.get("width"), int):
        rec["ancho"], rec["alto"] = v2.get("width"), v2.get("height")
    rec["lote"] = v2.get("batchSize")
    prof = d.get("profile") if isinstance(d.get("profile"), dict) else {}
    dt = {"modo_seed": d.get("seed_mode"), "guidance_embed": _r4(v2.get("guidanceEmbed")),
          "clip_skip": v2.get("clipSkip"), "hires_fix": v2.get("hiresFix") or None,
          "refiner": v2.get("refinerModel"), "refiner_desde": _r4(v2.get("refinerStart")) if v2.get("refinerModel") else None,
          "mask_blur": _r4(d.get("mask_blur")), "lotes": v2.get("batchCount"),
          "tiempo_s": round(prof["duration"], 1) if isinstance(prof.get("duration"), (int, float)) else None}
    ex["drawthings"] = {k: v for k, v in dt.items() if v not in (None, "", False)}
    if creador:
        ex["drawthings"]["programa"] = creador
    return True


# ---------- A1111 / Forge ----------

_RE_PARAM = re.compile(r'\s*(\w[\w \-/]+):\s*("(?:\\.|[^\\"])+"|[^,]*)(?:,|$)')


def _desde_parametros(texto: str, rec: Dict[str, Any], drawthings: bool = False) -> None:
    lineas = texto.strip().split("\n")
    ult = lineas[-1].strip() if lineas and re.match(r"^Steps: \d+", lineas[-1].strip()) else ""
    resto = lineas[:-1] if ult else lineas
    prompt, neg, en_neg = [], [], False
    for l in resto:
        if l.startswith("Negative prompt:"):
            en_neg = True
            l = l[len("Negative prompt:"):].strip()
        (neg if en_neg else prompt).append(l)
    params: Dict[str, Any] = {}
    for m in _RE_PARAM.finditer(ult):
        k, v = m.group(1).strip(), m.group(2).strip()
        if v.startswith('"') and v.endswith('"'):
            try:
                v = json.loads(v)
            except Exception:
                v = v[1:-1]
        params[k] = v

    def n(x):
        try:
            f = float(x)
            return int(f) if f.is_integer() and "." not in str(x) else f
        except (TypeError, ValueError):
            return None

    rec["prompt"] = "\n".join(prompt).strip()
    rec["negative"] = "\n".join(neg).strip()
    usados = set()

    def toma(clave, destino, conv=n):
        if clave in params:
            rec[destino] = conv(params[clave])
            usados.add(clave)

    toma("Steps", "pasos")
    toma("Sampler", "sampler", str)
    toma("Schedule type", "scheduler", str)
    toma("CFG scale", "cfg")
    toma("Guidance Scale", "cfg")
    toma("Seed", "seed")
    toma("Model", "modelo", str)
    toma("VAE", "vae", str)
    toma("Denoising strength", "denoise")
    toma("Strength", "denoise")
    toma("Distilled CFG Scale", "guidance")
    toma("Shift", "shift")
    toma("Batch size", "lote")
    m = re.match(r"^(\d+)x(\d+)$", str(params.get("Size", "")))
    if m:
        rec["ancho"], rec["alto"] = int(m.group(1)), int(m.group(2))
        usados.add("Size")
    loras = []
    for nombre, peso in re.findall(r"<lora:([^:>]+):([-\d.]+)[^>]*>", rec["prompt"]):
        loras.append({"lora": nombre, "fuerza": n(peso)})
    i = 1
    while f"LoRA {i} Model" in params:  # Draw Things
        loras.append({"lora": params[f"LoRA {i} Model"], "fuerza": n(params.get(f"LoRA {i} Weight"))})
        usados.update({f"LoRA {i} Model", f"LoRA {i} Weight"})
        i += 1
    rec["loras"] = loras
    resto_p = {k: v for k, v in params.items() if k not in usados}
    if resto_p:
        rec["extra"]["drawthings" if drawthings else "a1111"] = resto_p


def _receta_a1111(texto: str, rec: Dict[str, Any]) -> None:
    rec["fuente"] = rec["origen"] = "a1111"
    rec["prompt_fuente"] = "parameters"
    _desde_parametros(texto, rec)


# ---------- entrada ----------

def _extraer(info: Dict[str, str], registro: Optional[str] = None, datos: Optional[Dict[str, Any]] = None,
             archivo: Optional[str] = None) -> Dict[str, Any]:
    rec = _receta_vacia()
    datos = datos or {}
    info = info or {}
    # 1) receta explícita (la escribirá la app)
    if info.get("rafa_receta"):
        try:
            r = json.loads(info["rafa_receta"])
            if isinstance(r, dict):
                rec.update({k: v for k, v in r.items() if k != "avisos"})
                rec["origen"] = "receta"
                if rec.get("fuente") in (None, "", "ninguna"):
                    rec["fuente"] = "comfyui"
                return _limpio(_sin_secretos(rec))
        except Exception:
            rec["avisos"].append("El chunk rafa_receta no es JSON válido.")
    texto = info.get("prompt")
    grafo = None
    if isinstance(texto, str) and texto.strip():
        if texto.lstrip()[:1] == "{":
            try:
                grafo = json.loads(texto)
            except Exception:
                rec["avisos"].append("El grafo de ComfyUI (chunk 'prompt') no se puede leer: no es JSON válido.")
        else:  # otros programas guardan el prompt en texto plano con esa misma clave
            rec["prompt"], rec["prompt_fuente"], rec["origen"] = texto.strip(), "etiqueta prompt", "texto"
    if isinstance(grafo, dict) and grafo:
        _receta_comfy(grafo, info, registro, datos, archivo, rec)
    elif _receta_drawthings(info, rec):
        pass
    elif isinstance(info.get("parameters"), str) and info["parameters"].strip():
        _receta_a1111(info["parameters"], rec)
    elif info.get("workflow") and grafo is None and not rec["prompt"]:
        wf = _json_o_nada(info["workflow"])
        if isinstance(wf, dict):
            rec["nodos"] = [{"id": str(n.get("id")), "tipo": n.get("type"), "titulo": n.get("title") or "",
                             "valores": {"widgets": n.get("widgets_values")}}
                            for n in wf.get("nodes") or [] if isinstance(n, dict)]
        rec["fuente"] = "comfyui"
        rec["avisos"].append("Solo trae el workflow (el de la interfaz), sin el grafo que se ejecutó: no se puede "
                             "sacar la receta con seguridad; los nodos están en 'nodos'.")
    elif not rec["avisos"] and not rec["prompt"]:
        rec["avisos"].append("El archivo no trae receta de generación (ni ComfyUI, ni Draw Things, ni A1111).")
    return _limpio(_sin_secretos(rec))


def _sin_secretos(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Tapa las claves y tokens de 'nodos' y 'extra' (hallazgo V2.5): la app enseña los nodos y deja copiarlos. Lo
    que se tape queda en extra.claves_tapadas ({nodo, campo, que}) y en un aviso: el archivo las lleva enteras."""
    hallados: List[Dict[str, str]] = []
    nodos = rec.get("nodos")
    if isinstance(nodos, list):
        rec["nodos"] = [dict(n, valores=_tapar_secretos(n.get("valores"), hallados, f"{n.get('tipo')} #{n.get('id')}"))
                        if isinstance(n, dict) else n for n in nodos]
    if isinstance(rec.get("extra"), dict):
        rec["extra"] = _tapar_secretos(rec["extra"], hallados)
    vistos, unicos = set(), []
    for h in hallados:
        k = (h["nodo"], h["campo"], h["que"])
        if k not in vistos:
            vistos.add(k)
            unicos.append(h)
    if unicos:
        rec.setdefault("extra", {})["claves_tapadas"] = unicos
        donde = "; ".join(f"{h['que']} en {h['nodo'] or 'la receta'}" + (f", campo «{h['campo']}»" if h["campo"] else "")
                          for h in unicos[:3])
        rec.setdefault("avisos", []).append(
            (f"El archivo lleva una clave de API o token ({donde}): aquí sale tapada, pero el archivo la lleva entera"
             if len(unicos) == 1 else
             f"El archivo lleva {len(unicos)} claves de API o tokens ({donde}{'…' if len(unicos) > 3 else ''}): aquí "
             "salen tapadas, pero el archivo las lleva enteras")
            + " en sus metadatos (el prompt y el workflow). Antes de compartirlo, haz una copia sin metadatos.")
    return rec


def extraer_receta(info: Dict[str, str], registro: Optional[str] = None) -> Dict[str, Any]:
    """Receta a partir de los textos del archivo (leer_info). Claves de siempre: origen, escena, prompt, negative,
    personajes, base, seed, loras, avisos. Nuevas (vacío o None = no se sabe): fuente, prompt_fuente, reparto,
    modelo, clip, vae, sampler, scheduler, pasos, cfg, guidance, shift, denoise, ancho, alto, lote, video, samplers,
    extra, nodos."""
    return _extraer(info, registro)


def receta_de_archivo(path: str, registro: Optional[str] = None, *, nombre: Optional[str] = None,
                      momento: Optional[float] = None) -> Dict[str, Any]:
    """La receta de un archivo de cualquier formato admitido (PNG, JPEG, WebP, MP4/MOV/M4V, WebM/MKV).
    'nombre' y 'momento' son el nombre y la fecha (mtime) del archivo de verdad cuando 'path' es una copia de trabajo
    (la app «Metadatos» la saca de un PNG reducido en una carpeta temporal): con el nombre se elige el nodo que lo
    guardó y con la fecha, la fila de los registros escrita justo antes. Sin ellos, los del propio 'path'."""
    info, datos = leer_archivo(path)
    if momento is not None:
        datos["mtime"] = momento
    nombre = os.path.basename(nombre) if nombre else os.path.basename(path)
    rec = _extraer(info, registro, datos, nombre)
    for e in datos.get("errores") or []:
        rec["avisos"].append(f"No se pudo leer todo el archivo: {e}.")
    rec["archivo"] = nombre
    return rec


def receta_de_png(path: str, registro: Optional[str] = None) -> Dict[str, Any]:
    return receta_de_archivo(path, registro)
