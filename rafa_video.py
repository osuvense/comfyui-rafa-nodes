# -*- coding: utf-8 -*-
"""
rafa_video.py — Cargar imagen con receta (Rafa) + Prompt de vídeo (Rafa) para MiniMax H3
Parte del repo comfyui-rafa-nodes - github.com/osuvense/comfyui-rafa-nodes

v2 (25/12/2026): rehecho para MiniMax H3 (10Eros-Max) y sus swaps. Diseño, fuera del repo:
proyectos/video/_trabajo/nodo_prompt_h3/diseno.md. Hasta el 20/12 escribía para Wan 2.2
(movimiento y cámara) y, aparte, el sonido para MMAudio; los dos salieron del frente. H3 hace
imagen y sonido en la misma pasada con un solo texto estructurado:

  Cargar imagen con receta ─IMAGE─► Resolución (Rafa) ─imagen─► MiniMaxH3ImageToVideo.first_frame
           │ receta                       │ └ width / height ─────► width / height
           └───────────► Prompt de vídeo ◄┘ imagen (la misma que ve H3)
                            ├ prompt_h3 ─► prompt
                            ├ fotogramas ► length
                            ├ guion (en español, para leer) ► Show Text
                            └ negativo (solo si el flujo usa CFGGuider; con BasicGuider no actúa)

Modos: imagen a vídeo, texto a vídeo, swap con Viggle y swap con Ref2VA (Alissonerdx).
- Claude ve lo que va a ver H3: la imagen ya recortada por el nodo de resoluciones, o 6
  fotogramas del clip guía con su segundo y las referencias en el orden en que entran a H3.
- La receta (rafa_receta.py) da la intención; las fichas de personaje, el cuerpo y la voz
  (claves voz, acento y habla de personajes/<id>.md).
- Lo propio de cada modelo vive en perfiles .md fuera del repo:
    <RAFA_PERFILES_DIR>/video/<id>.md   (h3_10eros, h3_viggle, h3_ref2va_alissonerdx)
  El nodo de resoluciones lee de los mismos perfiles el múltiplo y la rejilla de fotogramas.
- El código valida y repara el formato (primera línea, campos y su orden, <d>, hablantes,
  marcas de tiempo, frase de adultos, música) y bloquea los términos prohibidos. Lo que no
  repara vuelve una vez a Claude; si sigue mal, sale con su aviso.
Valores por defecto (Rafa, 25/12/2026): sin diálogo escrito, solo gemidos y respiración;
acento según la ficha (Frypex, andaluz escrito como se pronuncia); en el swap con Viggle se
queda el sonido del clip; sin música de fondo.
v2.1 (27/12/2026, tras puntuar el bloque P):
- El nivel NSFW es un techo, no una orden (Rafa): sin petición, solo lo que ya enseña la
  imagen y lo que dice el diálogo; «continúa y escala» en la petición lo desarrolla.
- La frase de voz lleva de dónde es su español («from southern Spain»): sin eso, el andaluz
  escrito sonó sudamericano (P2); es lo que Rafa aprobó el 23/12.
- Lo que no cabe en la duración no se mete: Claude lo deja fuera y lo dice; la petición le da
  las palabras que caben; el código avisa si los diálogos no caben y, en clips de 7 s o menos,
  devuelve el prompt largo para acortarlo.
- Vuelve a Claude un <d> sin su (S#) o una voz en off sin «lips remain closed».
- Modelo por defecto: claude-opus-5-5 (Sonnet 5.5 se quedó corto en las pruebas del 25/12).
v2.2 (27/12/2026, Rafa probándolo en el pod: «deben ser independientes»):
- «reutilizar» (al final de las opcionales): «sí» saca el último prompt que salió por la Puerta
  (su approved_text, leído del grafo de la cola; si no hay, la última salida del nodo o del
  registro) sin llamar a la API. Con la Puerta en «produccion (bucle)» tampoco la llama: antes
  pedía un prompt nuevo en cada pasada y la Puerta lo tiraba.
- La Puerta tiene «seguir sin parar (prompt nuevo)» para lo contrario: prompt nuevo, sin pararse.

Lógica en funciones sin ComfyUI (construir_*, validar_formato, ...) para la app.
"""

import base64
import hashlib
import io
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from . import rafa_prompt_studio as rps
    from . import rafa_receta as rr
except ImportError:
    import rafa_prompt_studio as rps
    import rafa_receta as rr

LOG = "[RafaVideo]"
NINGUNO = rps.NINGUNO
AUTO = "auto"
MODELO_DEFECTO = "claude-opus-5-5"  # 27/12/2026: Sonnet 5.5 se quedó corto en las dos rondas con la API (25/12)
MAX_TOKENS = 16000  # con el razonamiento de los modelos 5.x, 2.048 se quedaba corto
FPS = 24

I2V, T2V, VIGGLE, REF2VA = "imagen a vídeo", "texto a vídeo", "swap con Viggle", "swap con Ref2VA"
MODOS = [I2V, T2V, VIGGLE, REF2VA]
SWAPS = (VIGGLE, REF2VA)
PERFIL_DEL_MODO = {I2V: "h3_10eros", T2V: "h3_10eros", VIGGLE: "h3_viggle", REF2VA: "h3_ref2va_alissonerdx"}

SOLO_SONIDOS, FRASES, PROPONE = "solo sonidos", "las frases de diálogo", "Claude propone frases"
HABLAR = [SOLO_SONIDOS, FRASES, PROPONE]
SEGUN_FICHA = "según ficha"
CASTELLANO, ANDALUZ, INGLES = "castellano", "andaluz escrito como se pronuncia", "inglés"
ACENTOS = [SEGUN_FICHA, CASTELLANO, ANDALUZ, INGLES]
_ACENTO_FICHA = {"andaluz": ANDALUZ, ANDALUZ: ANDALUZ, "castellano": CASTELLANO, "español": CASTELLANO,
                 "inglés": INGLES, "ingles": INGLES, "english": INGLES}
ACENTO_EN = {
    CASTELLANO: "Castilian Spanish from Spain, written normally, with the [Spanish] tag.",
    ANDALUZ: ("Andalusian Spanish written as it is pronounced, with the [Spanish] tag: dropped final s and aspirated s "
              "(«¿Qué tá ehtá' hoy?», «dehde hase un rato»), «quiyo» as a friendly filler between adult men."),
    INGLES: "English, with the [English] tag.",
}
# Lo que se añade a la frase de voz para que H3 no saque un español de América (25/12, P2):
# la frase del 23/12 que Rafa aprobó decía «with a strong Andalusian accent from southern Spain».
ACENTO_VOZ = {
    CASTELLANO: "with a Castilian Spanish accent from Spain",
    ANDALUZ: "with a strong Andalusian accent from southern Spain",
    INGLES: "",
}
PALABRAS_POR_SEGUNDO = 2.5  # 0,4 s por palabra (perfil h3_10eros, medido el 23/12)
# Reutilizar el prompt de la vez anterior sin llamar a la API (Rafa, 27/12: imágenes parecidas con el mismo prompt;
# independiente de si la Puerta se para a revisar o sigue sin parar)
NO_REUTILIZAR = "no: prompt nuevo (llama a la API)"
SI_REUTILIZAR = "sí: el último que salió (sin API)"
REUTILIZAR = [NO_REUTILIZAR, SI_REUTILIZAR]
PUERTA_PROD = "produccion (bucle)"  # el modo de la Puerta que emite el ya aprobado (prompt_approval_gate.MODE_PROD)
CONTINUAR_RE = re.compile(r"\bcontin[uú]a\w*\s+y\s+escal\w*", re.I)

CAMARAS = ["fija", "auto", "push-in lento", "pull-out lento", "paneo lento", "órbita lenta", "mano", "seguimiento", "POV"]
CAMARA_EN = {
    "fija": "The camera holds a static shot.",
    "auto": "",
    "push-in lento": "The camera pushes in with small amplitude at slow speed toward the action.",
    "pull-out lento": "The camera pulls out with small amplitude at slow speed.",
    "paneo lento": "The camera pans at slow speed, following the action.",
    "órbita lenta": "The camera makes a slow arc shot around the men.",
    "mano": "The handheld camera shakes slightly.",
    "seguimiento": "A tracking shot follows the action.",
    "POV": "A POV shot from the eyes of one of the men (say whose).",
}
NSFW_LEVELS = rps.NSFW_LEVELS
INTENSIDADES = ["suave", "media", "intensa"]
MARCAS_AUTO, MARCAS_5, SIN_MARCAS, CORTES = "auto", "marcas cada 5 s", "sin marcas", "cortes de plano"
TIEMPOS = [MARCAS_AUTO, MARCAS_5, SIN_MARCAS, CORTES]
MUSICA_NINGUNA, MUSICA_CLAUDE = "ninguna", "Claude elige"
MUSICAS = [MUSICA_NINGUNA, MUSICA_CLAUDE]
CONSERVAR, NUEVO = "conservar", "nuevo"
AUDIO_CLIP = [CONSERVAR, NUEVO]

FRASE_ADULTOS = "All the people in the scene are adult men."
PRIMERA_LINEA_I2V = ("For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) "
                     "is fully referenced.")
# Primer y último fotograma (FL2VA) y solo el último (L2VA): guía oficial base § 2.1. N es el plano final y S.SS la
# duración efectiva con dos decimales.
I2VA, FL2VA, L2VA = "I2VA", "FL2VA", "L2VA"
_FL2VA_FMT = ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second "
              "mark of the target video; Picture 2 (from Shot {n}) aligns with the {s:.2f}-second mark of the target video.")
_L2VA_FMT = ("How the reference pictures align with the target video — <Picture 1> (from [Shot {n}]) aligns with the "
             "{s:.2f}-second mark of the target video.")
CAMPOS_BASE = ["integrated_multimodal_description", "overall_soundscape", "non_diegetic_music"]
SECCIONES_REF = ["subject_definitions", "summary", "retention_analysis", "detailed_description",
                 "overall_soundscape", "non_diegetic_music"]
_TODOS_LOS_CAMPOS = "|".join(dict.fromkeys(CAMPOS_BASE + SECCIONES_REF))
_CAMPO_RE = re.compile(rf"(?m)^[ \t]*(?:body_swap:[ \t]*)?({_TODOS_LOS_CAMPOS}):")
_TS_RE = re.compile(r"\b(\d{2}):(\d{2})\.(\d{3})\b")
_AT_RE = re.compile(r"\bAt (\d{2}):(\d{2})\.(\d{3})\b")
_HABLANTE_RE = re.compile(r"\(S\d+(?:\s*,\s*S\d+)*\)")
_D_RE = re.compile(r"<d>(.*?)</d>", re.S)
_VOZ_OFF_RE = re.compile(r"\boff-screen voice-?over\b", re.I)
_LABIOS_CERRADOS_RE = re.compile(r"\blips\b[^.]{0,40}\b(remain|stay|kept|keep|are)\b[^.]{0,20}\b(closed|shut|still|sealed)\b",
                                 re.I)
_PLANO_RE = re.compile(r"\[Shot (\d+)\]")
_PRIMERAS = ("For the target video", "How the reference pictures align")
_ORDENES_RE = re.compile(r"\b(replac\w*|swap\w*|change[sd]? into|instead of|turn(?:s|ed)? into)\b", re.I)
_GENTE_NUEVA_RE = re.compile(r"\b(surround\w*|crowd|others|someone|somebody|another man (?:enters|approaches|arrives)|"
                             r"approach\w* from|enters? the frame)\b", re.I)
_CUERPO_INVENTADO = ("muscular", "athletic", "slim", "toned", "skinny", "lean", "ripped")
_FIJA_RE = re.compile(r"\b(static|fixed camera|locked-off|does not move)\b", re.I)

# Mismo bloqueo que Ideas, en inglés y en español (Rafa escribe la petición y las frases en español)
_BLOQUEO_ES_RE = re.compile(
    r"\b(j[oó]ven(es)?|chic[oa]s?|chaval(es)?|niñ[oa]s?|adolescentes?|menor(es)? de edad|juvenil(es)?|"
    r"crías?|muchach[oa]s?|imberbes?|chiquill[oa]s?)\b", re.I)

# En los textos POSITIVOS tampoco entran mujeres ni rasgos femeninos: el trabajo es solo entre hombres adultos
# (Rafa, 16/11: el WF 8 metió a una mujer que mutaba). No se aplica a los negativos, que sí los nombran.
_FEMENINO_RE = re.compile(
    r"\b(wom[ae]n|females?|feminine|girls?|lad(?:y|ies)|breasts?|boobs?|vaginas?|pussy|"
    r"mujer(es)?|chicas?|femenin[oa]s?|tetas?|pechos femeninos)\b", re.I)


def terminos_bloqueados(text: str) -> List[str]:
    t = text or ""
    return sorted(set(rps.terminos_bloqueados(t)) | {m.group(0).lower() for m in _BLOQUEO_ES_RE.finditer(t)}
                  | {m.group(0).lower() for m in _FEMENINO_RE.finditer(t)})


# Negativo fijo de adultos y solo hombres. Con BasicGuider (los flujos de H3) no actúa; se emite por la regla del frente.
NEG_ADULTOS = ("young, teen, teenager, adolescent, child, kid, boy, girl, youthful face, baby face, "
               "smooth hairless face, woman, female, feminine, breasts, vagina, long hair, wig, "
               "new person, extra person, new face, face appearing")


# ============================================================
# Tiempos
# ============================================================

def fotogramas_h3(duracion_s: float, fps: int = FPS, paso: int = 17, resto: int = 5) -> int:
    """La duración en la rejilla de H3 (17·n + 5 a 24 fps), al valor más cercano: 5 s → 124, 10 s → 243, 30 s → 719."""
    n = max(0, int(round((float(duracion_s) * fps - resto) / paso)))
    return n * paso + resto


def en_rejilla_abajo(n: int, paso: int = 17, resto: int = 5) -> int:
    """El mayor k·paso + resto que no pasa de n (0 si ni el primero cabe)."""
    return 0 if n < resto else (n - resto) // paso * paso + resto


def mmss(t: float) -> str:
    ms = int(round(max(0.0, float(t)) * 1000))
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{m:02d}:{s:02d}.{ms:03d}"


def _segundos(m) -> float:
    return int(m[0]) * 60 + int(m[1]) + int(m[2]) / 1000.0


def muestrear_clip(n: int, fps: float = FPS, k: int = 6) -> List[Tuple[int, float]]:
    """k fotogramas repartidos de un clip de n fotogramas: (índice, segundo)."""
    if n <= 0:
        return []
    if n == 1 or k <= 1:
        return [(0, 0.0)]
    k = min(k, n)
    idx = sorted({int(round(i * (n - 1) / (k - 1))) for i in range(k)})
    return [(i, i / float(fps or FPS)) for i in idx]


# ============================================================
# Perfiles y personajes
# ============================================================

def _perfil(sub: str, pid: str) -> Tuple[Dict[str, Any], str]:
    raw = rps._read(os.path.join(sub, pid + ".md")) if pid and pid != NINGUNO else None
    if raw is None:
        return {}, ""
    meta, body = rps.parse_md(raw)
    return meta, rps.body_para_claude(body)


def opciones(sub: str, defecto: str) -> List[str]:
    ids = rps._list_ids(sub)
    return ids if ids else [defecto]


def perfil_de(modo: str, perfil_video: str) -> str:
    p = (perfil_video or "").strip()
    return PERFIL_DEL_MODO.get(modo, "h3_10eros") if p in ("", AUTO, NINGUNO) else p


def elegidos(receta: Dict[str, Any], personajes: str = "") -> List[str]:
    """Los personajes de la receta; si no trae, los ids escritos en 'personajes' (separados por comas)."""
    out = [str(c).strip() for c in ((receta or {}).get("personajes") or []) if str(c).strip()]
    if not out:
        out = [x.strip() for x in re.split(r"[,;\n]", personajes or "") if x.strip()]
    return out


def cargar_personajes(choices: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    perfiles, avisos = [], []
    for c in choices:
        try:
            perfiles.append(rps.load_personaje(c))
        except Exception as e:
            avisos.append(f"Personaje «{c}» sin perfil legible ({e}): Claude no tiene su cuerpo ni su voz.")
    return perfiles, avisos


def personajes_info(perfiles: List[Dict[str, Any]]) -> List[str]:
    """Cómo es cada personaje (class con su refuerzo y rasgos fijos del perfil), con su trigger como etiqueta."""
    out = []
    for p in perfiles:
        cls = " ".join(x for x in (p.get("class_prefijo"), p.get("class")) if x).strip()
        fijos = [f["frase"] for f in p.get("fijos", []) if f.get("frase")]
        out.append(f"{p['trigger']}: {cls or 'man'}" + (f", with {', '.join(fijos)}" if fijos else ""))
    return out


def acento_de(p: Optional[Dict[str, Any]], acento: str) -> str:
    if acento != SEGUN_FICHA:
        return acento
    a = str(((p or {}).get("meta") or {}).get("acento") or "").strip().lower()
    return _ACENTO_FICHA.get(a, CASTELLANO)


def voz_info(perfiles: List[Dict[str, Any]], acento: str) -> List[str]:
    out = []
    for p in perfiles:
        meta = p.get("meta") or {}
        voz = str(meta.get("voz") or "").strip() or "a deep adult male voice"
        habla = str(meta.get("habla") or "").strip()
        ac = acento_de(p, acento)
        extra_voz = ACENTO_VOZ.get(ac, "")
        if extra_voz and "spain" not in voz.lower():
            voz = f"{voz.rstrip(',.')}, {extra_voz}"
        out.append(f"{p['trigger']}: voice phrase «{voz}»; speech: {ACENTO_EN[ac]}"
                   + (f" ({habla})" if habla else ""))
    return out


def triggers_de(perfiles: List[Dict[str, Any]], choices: List[str]) -> List[str]:
    out = [p["trigger"] for p in perfiles if p.get("trigger")]
    vistos = {p.get("id") for p in perfiles}
    out += [c.partition("/")[0] for c in choices if c.partition("/")[0] not in vistos]
    return [t for t in out if t]


# ============================================================
# Plantillas e instrucciones de sistema
# ============================================================

def primera_linea(sub: str, segundos: float, n_planos: int = 1) -> str:
    if sub == FL2VA:
        return _FL2VA_FMT.format(n=max(1, n_planos), s=segundos)
    if sub == L2VA:
        return _L2VA_FMT.format(n=max(1, n_planos), s=segundos)
    return PRIMERA_LINEA_I2V


def submodo(imagen, imagen_final) -> str:
    """En imagen a vídeo: I2VA (solo la primera), FL2VA (primera y última) o L2VA (solo la última)."""
    if imagen_final is not None:
        return FL2VA if imagen is not None else L2VA
    return I2VA


def fotos_alis(n_refs: int) -> str:
    """Cómo nombra la plantilla del Character Swap las vistas del personaje (como en la prueba del 22/12)."""
    n = max(1, min(4, int(n_refs or 1)))
    if n == 1:
        return "<Picture 1>"
    nombres = [f"<Picture {i}>" for i in range(1, n + 1)]
    cuantas = {2: "two", 3: "three", 4: "four"}[n]
    return ", ".join(nombres[:-1]) + f" and {nombres[-1]}, {cuantas} views of the same man"


def plantilla_alis(detalles: str, fotos: str) -> str:
    """La plantilla de activación del Character Swap v1.1 de Alissonerdx, tal cual (docs/character-swap.md: «Use this
    template as it is, on one line… Do not modify any part except {details}»); la misma del 22/12 (plan_swap.py). Lleva
    «clothing» en su frase fija; «completely naked» va en los detalles."""
    return ("body_swap: subject_definitions: <Subject 1> is the " + detalles + " shown in " + fotos + ", whose identity, "
            "face, head, hair or fur, skin, body shape, proportions and clothing define the character in the target video. "
            "The guide video provides the scene and the performance: its background, environment, lighting, camera, framing, "
            "body pose, hand and arm movement, head rotation, gaze direction, lip movement and facial expression, frame by "
            "frame; only the main subject of the guide video is replaced: its face, hair, body and clothing become "
            "<Subject 1>.  summary: [video generation + reference] Replace the guide subject with <Subject 1>, keeping the "
            "scene, camera and the complete motion and performance of the guide video.  detailed_description: [Shot 1] "
            "<Subject 1> takes the exact place of the guide subject and moves with the same timing, body pose, gestures, "
            "head motion, gaze, speech and facial expressions, while keeping the complete identity from " + fotos + ": "
            "facial structure, hair or fur, skin, body shape and clothing stay stable in every frame. The background, "
            "lighting, colors and camera of the guide video are preserved. Prevent identity drift, clothing changes, "
            "texture crawling and flicker. " + FRASE_ADULTOS)


def plantilla(modo: str, prefijo: str = "", sub: str = I2VA, segundos: float = 10.0) -> str:
    if modo == I2V:
        return (primera_linea(sub, segundos) + "\n\n"
                "integrated_multimodal_description: [Shot 1] <the style and the first frame in one or two sentences>, "
                "<then the action in order, with the camera, who speaks and how, and each line in <d>[Language] …</d>>. "
                + FRASE_ADULTOS + "\n"
                "overall_soundscape: <the place, the sounds of the action, the wordless human sounds>\n"
                "non_diegetic_music: N/A")
    if modo == T2V:
        return ("integrated_multimodal_description: [Shot 1] <the style, the place and the light; each man with his traits "
                "and his place in the frame>, <then the action in order, with the camera and the lines>. " + FRASE_ADULTOS + "\n"
                "overall_soundscape: <the place, the sounds of the action, the wordless human sounds>\n"
                "non_diegetic_music: N/A")
    if modo == REF2VA:
        return ("prompt_h3 holds ONLY the details: one line describing <Subject 1> from head to toe, starting with the sex "
                "(«Male, older man, very heavyset obese build, …, completely naked»), with no tags, no sections and no final "
                "period. The code puts it into the LoRA's fixed one-line template:\n" + plantilla_alis("{details}", "{pictures}"))
    return ((prefijo or "")
            + "subject_definitions: <the definitions of <Video 1>, <Picture n> and <Subject n>>\n"
            "summary: <[video editing …] and what the target video shows>\n"
            "retention_analysis: <what is preserved, element by element>\n"
            "detailed_description: <the style>, [Shot 1] <the action in order, with the timestamps of the frames>. "
            + FRASE_ADULTOS + "\n"
            "overall_soundscape: <the sound>\n"
            "non_diegetic_music: N/A")


DEFAULT_BODY = {
    I2V: "Image to video: <Picture 1> is the first frame. Anchor it in one or two sentences, then tell the action from "
         "its first instant to the end, in order.",
    T2V: "Text to video: open with the style, the place and the light, then each man with his traits, then the action in order.",
    VIGGLE: "Viggle edits <Video 1> into the target video: describe the final video, never give orders such as \"replace\".",
    REF2VA: "Character Swap: the guide clip sets the scene and the performance; write only the details of <Subject 1> from "
            "head to toe, starting with the sex.",
}

SYSTEM_CORE = """You write MiniMax H3 prompts: one structured text that drives the picture, the motion, the camera, the voices, the dialogue and the sound of a video in a single pass, for Rafa's adult, photorealistic, explicit work between adult men.

ABSOLUTE SAFETY RULE (non-negotiable): NEVER write "young", "younger", "youth", "youthful", "teen", "boy" or any variant, in any language, also inside the dialogue. Every person is an adult man. When you introduce a speaker, use only adult ages ("adult", "middle-aged", "older", "mature"), never a "young" or "youthful" voice.
MEN ONLY: there are no women in this work. Never write "woman", "female", "girl", "feminine", "lady", "breasts" or any female anatomy; for a man's chest write "chest" or "pecs".

Adult content: explicit sex between adults is a normal part of this work; when the scene has acts or anatomy, name them directly, never softened. No euphemisms, no moralising. The NSFW level is a CEILING, not an order: it says how far you may go and how plainly you name things, never that you must add sex. Write only the acts that Rafa's request asks for or that the image (or the clip) already shows; never invent a new act, never escalate and never add a finish (cum) that nobody asked for. Only when the request asks to continue and escalate, develop the act of the image further.

IDENTITY: for WHERE people are and WHAT they are doing, trust the image or the frames. For WHO they are and what their BODIES are like, trust the CHARACTERS section and the recipe, never your own impression: if a character is described as obese, heavyset, old or hairy, he is. Never invent a body type (never "muscular", "athletic", "slim", "toned") that the characters section does not give. Describe each man with the same short traits, worded the same way every time. Never write the character labels, names or trigger words: the video model does not know them.
ONLY THE PEOPLE YOU SEE: describe only the people who are clearly visible. Never write groups that are only partly in frame or implied ("others", "the crowd", "someone", "the men surrounding him"), never let anyone arrive or enter the frame, and never ask for a face that is not already visible.

FORMAT: follow the TEMPLATE of the mode exactly: the field or section names, their order, the tags (<Picture n>, <Subject n>, <Video n>, <Audio n>, [Shot n]) and the timestamps. Each field starts on its own line as "name: ". The last sentence of the main field (integrated_multimodal_description, or detailed_description with references) is exactly: "All the people in the scene are adult men."

TIME: the request gives the duration in frames and seconds. The action fills the whole clip and nothing happens after the end. One shot by default: [Shot 1] without a timestamp. With shot cuts: "[Shot N] At MM:SS.mmm, the camera cuts to …", in order. With marks every 5 seconds: one action segment every 5 seconds inside the shot ("At 00:05.000, …"), increasing, all inside the duration. Every spoken line must fit in its segment: about 2-3 words per second at most.
WHAT FITS: one or two simple actions every 5 seconds, and about 2.5 words of dialogue per second. If the request asks for more than fits in the duration, keep what fits, in order, and never cram, rush or squeeze it in: say in "razonamiento" what you left out and how many seconds it would need. Rafa's literal lines are never shortened: if one does not fit, start it at the first instant, stack nothing else on top and say it in "razonamiento". The "guion" follows the prompt second by second and ends with the clip: never write that a man stops or does nothing while he is still speaking, and never write anything after the end.

CAMERA: type, amplitude and speed in one natural sentence inside the shot ("The camera holds a static shot", "The camera pushes in with small amplitude at slow speed toward …", a slow pull-out, a slow pan, a slow arc shot around, a slightly shaking handheld camera, a tracking shot, a POV shot).

VOICE AND DIALOGUE: each speaker carries (S1), (S2) in the order he is first heard, and (S1,S2) when they speak at once; who does not speak carries no number. Outside <d>: who speaks (his visible traits and adult age) and HOW he says it, with the verb ("whispers", "moans", "says while laughing", "says, stressing the word …", "shouts"): that is what H3 obeys. Describing the tone, the timbre or the masculinity changes nothing: use the short voice phrase given for the character exactly as given (it already says where his Spanish is from, for example "with a strong Andalusian accent from southern Spain": keep that part, because without it the Spanish comes out Latin American), and nothing more about the voice. Inside <d>: only the language tag ([Spanish] or [English]) and the literal line, for example <d>[Spanish] …</d>. Rafa's lines keep their words exactly as he wrote them: never translated, never changed, nothing added or removed. When a character's speech is written as it is pronounced (Andalusian), respell those same words the way they sound (for example «estás» → «ehtá'»), and only that. Every <d>, moans included, goes right after its speaker's tag, which follows his name and comes before the verb: "the kneeling man (S1) moans: <d>[Spanish] Mmm… ahh…</d>". Moans can go inside <d> like that or be described between lines; breathing, panting and laughter go in overall_soundscape. To speak while laughing, use the verb ("says while laughing") and describe the laugh outside <d>; never add "jajaja" or any other word to Rafa's lines. Off-screen voice: "says in an off-screen voiceover:" and then that his lips stay closed. When a man speaks, say that his lips move with his words.

SOUND AND MUSIC: overall_soundscape has 1 to 4 sentences with the place, the sounds of the action and the wordless human sounds; "N/A" only if silence is asked for. non_diegetic_music is "N/A" unless music is asked for.

OUTPUT FORMAT: reply ONLY with valid JSON, no text before or after, no markdown fences:
{
  "accion_vista": "one sentence in Spanish: what is happening in the image or the clip",
  "personas": 2,
  "prompt_h3": "the whole H3 prompt, with its line breaks written as \\n",
  "negative_extra": "extra negative terms in English for this scene, comma-separated (can be empty)",
  "guion": "the script in Spanish, segment by segment, each with its second and its lines, for Rafa to read",
  "dialogos": [{"hablante": "S1", "desde": "00:02.000", "texto": "the literal line"}],
  "razonamiento": "a brief explanation in Spanish of your choices"
}"""


def construir_system(modo: str, meta: Dict[str, Any], body: str, sub: str = I2VA) -> str:
    nota = {FL2VA: "\nFIRST AND LAST FRAME: the first line names the two pictures exactly as shown; the code writes the final "
                   "shot number and the duration in it. Prefer a single shot.",
            L2VA: "\nLAST FRAME ONLY: <Picture 1> is the last frame of the video; the code writes the final shot number "
                  "and the duration in the first line."}.get(sub, "") if modo == I2V else ""
    parts = [SYSTEM_CORE,
             f"# MODE: {modo}" + (f" ({sub})" if modo == I2V else "") + nota
             + "\n\nTEMPLATE (field names, their order and the tags exactly like this):\n"
             + plantilla(modo, str(meta.get("prefijo") or ""), sub),
             f"# VIDEO MODEL: {meta.get('nombre') or 'MiniMax H3'}\n\n{body or DEFAULT_BODY[modo]}"]
    return ("\n\n" + "=" * 50 + "\n\n").join(parts)


def _tiempos_efectivos(tiempos: str, segundos: float) -> str:
    if tiempos == MARCAS_AUTO:
        return MARCAS_5 if segundos > 7 else SIN_MARCAS
    return tiempos


def construir_peticion(modo: str, receta: Dict[str, Any], perfiles: List[Dict[str, Any]], peticion: str,
                       dialogo: str, hablar: str, acento: str, camara: str, intensidad: str, nsfw: str,
                       fotogramas: int, tiempos: str, musica: str, a_quien: str = "", audio_clip: str = CONSERVAR,
                       transcripcion: str = "", muestras: Optional[List[Tuple[int, float]]] = None, n_refs: int = 0,
                       boca: str = "", extra: str = "", sub: str = I2VA) -> str:
    L = [f"MODE: {modo}" + (f" ({sub})" if modo == I2V else "")]
    if modo == I2V and sub == FL2VA:
        L.append("FRAMES: the first image you are shown is the first frame (Picture 1) and the second is the last frame "
                 "(Picture 2): the action starts on the first and ends exactly on the last.")
    elif modo == I2V and sub == L2VA:
        L.append("FRAMES: the image you are shown is the LAST frame of the video (<Picture 1>): invent how the action "
                 "gets there and end exactly on it.")
    esc = (receta or {}).get("escena") or ""
    pr = (receta or {}).get("prompt") or ""
    if modo == I2V:
        if esc or pr:
            L.append("RECIPE OF THE IMAGE (the intention of the scene)")
            if esc:
                L.append(f"Rafa's original scene request: {esc}")
            if pr:
                L.append(f"Image prompt: {pr}")
        else:
            L.append("RECIPE OF THE IMAGE: none (work from the image you see).")
    elif esc or pr:
        L.append(f"SCENE FROM THE RECIPE: {esc or pr}")
    info = personajes_info(perfiles)
    if info:
        L.append("CHARACTERS (how they really look; never write these labels, describe them with these traits): "
                 + " | ".join(info))
    voces = voz_info(perfiles, acento)
    if voces:
        L.append("VOICES (use the voice phrase as given and nothing more about the voice; write each line in its speech): "
                 + " | ".join(voces))
    else:
        L.append("SPEECH: " + ACENTO_EN[acento if acento != SEGUN_FICHA else CASTELLANO])
    defecto = {I2V: "(none: animate only what the image already shows, the same act or pose with its natural motion, "
                    "and what the dialogue says; add no new act, no escalation and no finish)",
               T2V: "(none)",
               VIGGLE: "(none: the new man does exactly what the performer does in the clip)",
               REF2VA: "(none: the new man does exactly what the performer does in the clip)"}
    L.append(f"\nRAFA'S REQUEST (Spanish): {(peticion or '').strip() or defecto[modo]}")
    lineas = [x.strip() for x in (dialogo or "").splitlines() if x.strip()]
    if lineas:
        L.append("DIALOGUE (Rafa's literal lines, one per line, maybe with who, when and how; each one goes inside "
                 "<d>[Language] …</d> EXACTLY as written, never translated or corrected):\n" + "\n".join(lineas))
    elif hablar == PROPONE:
        L.append("DIALOGUE: none written. Propose a few short lines that fit the action, in the speech given for each "
                 "character, and put them inside <d>.")
    else:
        L.append("DIALOGUE: none. No words at all: only moans, groans, heavy breathing and other wordless sounds "
                 "(moans may go inside <d> as sounds, right after their speaker's tag: «he (S1) moans: "
                 "<d>[Spanish] Mmm… ahh…</d>»).")
    L.append(f"NSFW LEVEL: {nsfw}, a ceiling and not an order." + (
        " Explicit acts and anatomy are allowed and are named plainly when the request, the recipe or the image has "
        "them; never add an act that none of them gives." if nsfw == "explicit" else
        " Nudity or tension, no explicit acts." if nsfw == "suggestive" else " No nudity, no sexual content."))
    if nsfw == "explicit" and modo == I2V and CONTINUAR_RE.search(peticion or ""):
        L.append("CONTINUE AND ESCALATE: Rafa asks to continue the act the image shows and escalate it within the "
                 "duration (more intensity or the next natural step of the same act), still only with the men shown.")
    seg = fotogramas / float(FPS)
    if modo in SWAPS:
        L.append("CAMERA AND MOTION: exactly as in the clip; do not add any camera movement or change the pace.")
        L.append(f"DURATION: {fotogramas} frames at 24 fps = {seg:.2f} seconds (the clip ends at {mmss(seg)}).")
        L.append("TIMING: follow the clip: tell the action in order using the timestamps of the frames you were shown "
                 "(they are on the target video's 24 fps timeline); a single shot, no cuts.")
    else:
        L.append(f"INTENSITY OF THE MOTION: {intensidad} "
                 + {"suave": "(slow, sensual)", "media": "(natural pace)", "intensa": "(fast, vigorous, energetic)"}
                 .get(intensidad, ""))
        cam = CAMARA_EN.get(camara, "")
        L.append("CAMERA: " + (f"{cam} (one sentence inside the shot)." if cam
                               else "choose what suits the action; prefer a static shot unless motion helps."))
        L.append(f"DURATION: {fotogramas} frames at 24 fps = {seg:.2f} seconds (the clip ends at {mmss(seg)}).")
        bloques = max(1.0, seg / 5.0)  # la misma medida que postprocesar: así sale corto a la primera (27/12)
        L.append(f"LENGTH: the main field has about {int(50 * bloques)}-{int(110 * bloques)} words in all, dialogue "
                 "included; no more.")
        L.append({MARCAS_5: "TIMING: one action segment every 5 seconds inside the single shot, written «At 00:05.000, …», "
                            "increasing, all inside the duration.",
                  SIN_MARCAS: "TIMING: a single shot, the action told in order, with no timestamps.",
                  CORTES: "TIMING: shot cuts allowed: «[Shot N] At MM:SS.mmm, the camera cuts to …», in order and inside "
                          "the duration."}[_tiempos_efectivos(tiempos, seg)])
    L.append("MUSIC: none: write «non_diegetic_music: N/A»." if musica == MUSICA_NINGUNA
             else "MUSIC: choose a short background music description that fits the scene, in non_diegetic_music.")
    if modo in SWAPS:
        L.append("WHICH MAN OF THE CLIP IS REPLACED (Rafa's words, in Spanish): "
                 f"{(a_quien or '').strip() or 'the main performer of the clip'}.")
        if modo == VIGGLE:
            L.append("SOUND OF THE CLIP: " + ("kept: <Audio 1> is the sound of <Video 1>, reused (fully_copy), and the new "
                                             "man's mouth moves with it." if audio_clip == CONSERVAR else
                                             "new: H3 makes a new soundtrack from this prompt; there is no <Audio 1>."))
        if (transcripcion or "").strip():
            L.append(f"WHAT IS SAID IN THE CLIP (transcription): {transcripcion.strip()}")
        else:
            L.append("WHAT IS SAID IN THE CLIP: unknown (you cannot hear it); do not invent what the clip says.")
        if muestras:
            L.append("FRAMES OF THE CLIP you are shown, in order: " + ", ".join(f"frame at {mmss(t)}" for _, t in muestras))
        if not n_refs:
            L.append("NO PICTURES: there is no <Picture n> in this video; never write <Picture n>, and define <Subject 1> "
                     "only with the characters section.")
        if n_refs:
            if modo == VIGGLE:
                L.append("<Picture 1> is the image shown after the frames: the painted first frame of the target video.")
            else:
                L.append(f"<Picture 1> to <Picture {n_refs}> are the reference views shown after the frames, in this order "
                         "(full-body front, face, profile, three-quarter).")
        if (boca or "").strip():
            L.append(f"MOUTH TIMINGS of the performer: {boca.strip()}. For each one write «<Subject 1> opens his mouth only "
                     "at about MM:SS.mmm.» in detailed_description.")
    if (extra or "").strip():
        L.append("EXTRA INSTRUCTIONS FROM RAFA (take priority over defaults):\n" + extra.strip())
    return "\n".join(L)


# ============================================================
# Validación y reparación del formato (sin red; testeable)
# ============================================================

def _campos(texto: str) -> List[Tuple[str, int, int]]:
    """(nombre, inicio de la línea, fin de la etiqueta) de cada campo conocido, en orden."""
    return [(m.group(1), m.start(), m.end()) for m in _CAMPO_RE.finditer(texto)]


def _tramo(texto: str, campo: str) -> Optional[Tuple[int, int]]:
    """(inicio, fin) del cuerpo de un campo: de detrás de «campo:» al siguiente campo o al final."""
    cs = _campos(texto)
    for i, (n, _, fin_etq) in enumerate(cs):
        if n == campo:
            return fin_etq, (cs[i + 1][1] if i + 1 < len(cs) else len(texto))
    return None


def _cerrar_frase(t: str) -> str:
    t = t.rstrip()
    return t if not t or t[-1] in ".!?…»\")" else t + "."


def anclar_adultos(texto: str, campo: str) -> Tuple[str, bool]:
    """La última frase del campo principal es exactamente FRASE_ADULTOS (regla del frente)."""
    tr = _tramo(texto, campo)
    if tr is None:
        return texto, False
    ini, fin = tr
    cuerpo = texto[ini:fin]
    limpio = cuerpo.rstrip()
    if limpio.endswith(FRASE_ADULTOS):
        return texto, False
    nuevo = re.sub(r"[ \t]{2,}", " ", limpio.replace(FRASE_ADULTOS, "")).rstrip()
    nuevo = _cerrar_frase(nuevo) + " " + FRASE_ADULTOS
    cola = cuerpo[len(limpio):] or ("\n" if fin < len(texto) else "")
    return texto[:ini] + nuevo + cola + texto[fin:], True


def insertar_antes_de_adultos(texto: str, campo: str, frase: str) -> str:
    tr = _tramo(texto, campo)
    if tr is None:
        return texto
    ini, fin = tr
    cuerpo = texto[ini:fin]
    k = cuerpo.rfind(FRASE_ADULTOS)
    if k < 0:
        return texto
    antes = _cerrar_frase(cuerpo[:k]) + " " + frase + " "
    return texto[:ini] + antes + cuerpo[k:] + texto[fin:]


def validar_formato(texto: str, modo: str, segundos: float, musica: str = MUSICA_NINGUNA, prefijo: str = "",
                    camara: str = "", sub: str = I2VA) -> Tuple[str, List[str], List[str]]:
    """(texto reparado, errores que vuelven a Claude, avisos para Rafa). Lo fijo lo repara el código."""
    t = (texto or "").replace("\r\n", "\n").strip()
    errores: List[str] = []
    avisos: List[str] = []
    base = modo in (I2V, T2V)
    campos = CAMPOS_BASE if base else SECCIONES_REF
    principal = "integrated_multimodal_description" if base else "detailed_description"
    if modo == REF2VA:
        return t, errores, avisos  # la plantilla fija la monta el código (postprocesar): no hay secciones que validar
    if modo == I2V:
        planos = [int(x) for x in _PLANO_RE.findall(t)]
        primera = primera_linea(sub, segundos, max(planos) if planos else 1)
        if not t.startswith(primera):
            lineas = t.split("\n")
            if lineas and lineas[0].lstrip().startswith(_PRIMERAS):
                lineas = lineas[1:]
            t = primera + "\n\n" + "\n".join(lineas).lstrip("\n")
            avisos.append("Primera línea de imagen a vídeo puesta por el código.")
        elif not t[len(primera):].startswith("\n\n"):
            t = primera + "\n\n" + t[len(primera):].lstrip()

    if musica == MUSICA_NINGUNA:
        if re.search(r"(?m)^[ \t]*non_diegetic_music:", t):
            t2 = re.sub(r"(?m)^([ \t]*non_diegetic_music:).*$", r"\1 N/A", t)
            if t2 != t and not re.search(r"(?m)^[ \t]*non_diegetic_music:[ \t]*(N/A|None\.?)[ \t]*$", t):
                avisos.append("Música quitada por el código (pedida «ninguna»).")
            t = t2
        else:
            t = t.rstrip() + "\nnon_diegetic_music: N/A"

    nombres = [n for n, _, _ in _campos(t) if n in campos]
    faltan = [c for c in campos if c not in nombres]
    if faltan:
        errores.append("Missing fields or sections: " + ", ".join(faltan) + ".")
    elif [nombres.index(c) for c in campos] != sorted(nombres.index(c) for c in campos) or len(nombres) != len(set(nombres)):
        errores.append("Fields out of order or repeated: they must be, once each and in this order: " + ", ".join(campos) + ".")

    abiertos, cerrados = t.count("<d>"), t.count("</d>")
    if abiertos != cerrados:
        errores.append(f"Unbalanced dialogue tags: {abiertos} <d> and {cerrados} </d>.")
    fin_anterior = 0
    for m in _D_RE.finditer(t):
        if not re.match(r"\s*\[[A-Za-z]+\]", m.group(1)):
            errores.append(f"Dialogue without a language tag: <d>{m.group(1)[:40]}</d> must start with [Spanish] or [English].")
        # su (S#) va entre el <d> anterior (o el principio) y este, y cerca: «the kneeling man (S1) moans: <d>»
        antes = t[max(fin_anterior, m.start() - 250):m.start()]
        if not _HABLANTE_RE.search(antes):
            errores.append(f"Dialogue without its speaker tag: «<d>{m.group(1)[:40]}</d>» needs (S1), (S2)… right after "
                           "the speaker's name and before the verb, moans included.")
        fin_anterior = m.end()
    if _VOZ_OFF_RE.search(t) and not _LABIOS_CERRADOS_RE.search(t):
        errores.append("After an off-screen voiceover line, say that the visible man's lips remain closed.")

    vistos: List[int] = []
    for m in _HABLANTE_RE.finditer(t):
        for num in re.findall(r"S(\d+)", m.group(0)):
            if int(num) not in vistos:
                vistos.append(int(num))
    if vistos and vistos != list(range(1, len(vistos) + 1)):
        errores.append("Speakers must be numbered (S1), (S2)… in the order they are first heard.")

    todos = [_segundos(x) for x in _TS_RE.findall(t)]
    fuera = [x for x in todos if x > segundos + 0.05]
    if fuera:
        errores.append(f"Timestamps past the end of the clip ({segundos:.2f} s): " + ", ".join(mmss(x) for x in fuera) + ".")
    marcas = [_segundos(x) for x in _AT_RE.findall(t)]
    if any(b < a for a, b in zip(marcas, marcas[1:])):
        errores.append("The «At MM:SS.mmm» timestamps must increase in order.")

    t, puesta = anclar_adultos(t, principal)
    if puesta:
        avisos.append("Frase de adultos puesta al final del campo principal por el código.")
    if camara == "fija" and base:
        tr = _tramo(t, principal)
        if tr and not _FIJA_RE.search(t[tr[0]:tr[1]]):
            t = insertar_antes_de_adultos(t, principal, CAMARA_EN["fija"])
            avisos.append("Cámara fija añadida por el código (Claude no la escribió).")

    if modo == VIGGLE:
        ords = sorted({m.group(0).lower() for m in _ORDENES_RE.finditer(t)})
        if ords:
            errores.append("Viggle: describe the final video and never give orders; remove: " + ", ".join(ords) + ".")
    return t, errores, avisos


def puerta_de(grafo: Any, uid: Any) -> Tuple[str, str]:
    """(modo, approved_text) de la Puerta que recibe el prompt_h3 de este nodo, leídos del grafo de la cola."""
    if not isinstance(grafo, dict) or uid is None:
        return "", ""
    for n in grafo.values():
        if not isinstance(n, dict) or n.get("class_type") != "PromptApprovalGate":
            continue
        ins = n.get("inputs") or {}
        p = ins.get("prompt")
        if isinstance(p, (list, tuple)) and len(p) >= 2 and str(p[0]) == str(uid) and str(p[1]) == "0":
            return str(ins.get("mode") or ""), str(ins.get("approved_text") or "")
    return "", ""


def ultimo_registrado(modo: str) -> Optional[Dict[str, Any]]:
    """La última salida apuntada en <recetas>/prompt_video.jsonl para este modo (tras reiniciar ComfyUI)."""
    try:
        ruta = os.path.join(rr.recetas_dir(), "prompt_video.jsonl")
        if not os.path.isfile(ruta):
            return None
        with open(ruta, encoding="utf-8") as fh:
            lineas = fh.readlines()[-200:]
        for l in reversed(lineas):
            try:
                d = json.loads(l)
            except Exception:
                continue
            if d.get("modo") == modo and str(d.get("prompt_h3") or "").strip():
                return d
    except Exception as e:
        print(f"{LOG} no pude leer el registro de prompts: {e}")
    return None


def montar_negativo(extra: str) -> str:
    extra = (extra or "").strip().strip(",")
    vistos = {x.strip().lower() for x in re.split(r"[,，]", extra) if x.strip()}
    fijos = [x for x in NEG_ADULTOS.split(", ") if x.lower() not in vistos]
    return ", ".join(([extra] if extra else []) + fijos)


def _palabras(texto: str, campo: str) -> int:
    tr = _tramo(texto, campo)
    return len(texto[tr[0]:tr[1]].split()) if tr else 0


def postprocesar(data: Dict[str, Any], modo: str, perfiles: List[Dict[str, Any]], choices: List[str], segundos: float,
                 musica: str = MUSICA_NINGUNA, prefijo: str = "", camara: str = "", sub: str = I2VA,
                 n_refs: int = 0) -> Dict[str, Any]:
    texto = str(data.get("prompt_h3") or "").replace("\\n", "\n").strip()
    avisos_ref: List[str] = []
    if modo == REF2VA:
        detalles = re.sub(r"\s+", " ", texto).strip().rstrip(".").strip()
        if detalles.lower().startswith("body_swap:") or "subject_definitions:" in detalles:
            m = re.search(r"<Subject 1> is the (.+?) shown in <Picture", detalles)
            detalles = m.group(1).strip() if m else detalles
            avisos_ref.append("Claude devolvió la plantilla entera: el código se queda con los detalles.")
        if not detalles.lower().startswith("male"):
            avisos_ref.append("Los detalles no empiezan por el sexo («Male, …»), como pide el autor del LoRA. Revísalo.")
        texto = plantilla_alis(detalles, fotos_alis(n_refs))
    texto, errores, avisos = validar_formato(texto, modo, segundos, musica, prefijo, camara, sub)
    avisos = avisos_ref + avisos
    base = modo in (I2V, T2V)
    principal = "integrated_multimodal_description" if base else "detailed_description"
    cuerpos = " ".join(personajes_info(perfiles)).lower()
    for mal in _CUERPO_INVENTADO:
        if re.search(r"\b" + mal + r"\b", texto, re.I) and mal not in cuerpos:
            avisos.append(f"El prompt dice «{mal}», que no sale en los perfiles de los personajes. Revísalo.")
    for trig in triggers_de(perfiles, choices):
        if re.search(r"\b" + re.escape(trig) + r"\b", texto, re.I):
            avisos.append(f"El prompt nombra «{trig}»: H3 no conoce los triggers de Krea. Revísalo.")
    m = _GENTE_NUEVA_RE.search(texto)
    if m:
        avisos.append(f"«{m.group(0)}» puede hacer aparecer gente o caras nuevas. Revísalo.")
    n = _palabras(texto, principal)
    if base:
        bloques = max(1.0, segundos / 5.0)
        lo, hi = int(50 * bloques), int(110 * bloques)
        if n and n > 110 * bloques * 1.4 and segundos <= 7.0:
            # 27/12: en clips cortos el aviso solo saltó 9 de 20 veces sin que nadie actuara: vuelve a Claude
            errores.append(f"The main field has {n} words; for a clip of {segundos:.2f} s it should have about {lo}-{hi}. "
                           "Shorten it: keep the anchor, the action and the lines, and cut repeated traits and adjectives.")
        elif n and (n < 50 * bloques * 0.6 or n > 110 * bloques * 1.4):
            avisos.append(f"Campo principal de {n} palabras (lo esperado, unas {lo}-{hi}).")
    elif modo == REF2VA:
        pass  # la plantilla del autor es fija: no se mide su longitud
    if base:
        palabras_d = sum(len(re.sub(r"^\s*\[[A-Za-z]+\]", "", x).split()) for x in _D_RE.findall(texto))
        necesita = palabras_d / PALABRAS_POR_SEGUNDO
        if palabras_d and necesita > segundos + 0.25:
            avisos.append(f"Los diálogos suman {palabras_d} palabras: a unas {PALABRAS_POR_SEGUNDO:g} por segundo piden "
                          f"unos {necesita:.1f} s y el clip dura {segundos:.1f} s. Alarga la duración o acorta la frase.")
    dialogos = data.get("dialogos") if isinstance(data.get("dialogos"), list) else []
    if dialogos and len(dialogos) != texto.count("<d>"):
        avisos.append(f"{len(dialogos)} diálogos en la lista y {texto.count('<d>')} en el prompt.")
    guion = str(data.get("guion") or "").strip()
    bloqueados = terminos_bloqueados(texto + " " + guion)  # solo positivos: el negativo los nombra a propósito
    return {"prompt_h3": texto, "negativo": montar_negativo(str(data.get("negative_extra") or "")),
            "guion": guion, "dialogos": dialogos,
            "accion_vista": str(data.get("accion_vista") or "").strip(),
            "razonamiento": str(data.get("razonamiento") or "").strip(),
            "errores": errores, "avisos": avisos, "bloqueados": bloqueados}


# ============================================================
# Imágenes y API
# ============================================================

def imagen_a_b64(imagen, lado_max: int = 1024, indice: int = 0) -> Optional[str]:
    """IMAGE de ComfyUI (tensor [B,H,W,C] 0-1) -> JPEG base64 de un fotograma."""
    if imagen is None:
        return None
    import numpy as np
    from PIL import Image
    arr = imagen[indice].cpu().numpy() if hasattr(imagen, "cpu") else np.asarray(imagen)[indice]
    im = Image.fromarray(np.clip(arr[..., :3] * 255.0, 0, 255).astype("uint8"))
    im.thumbnail((lado_max, lado_max))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _bloque_imagen(b64: str) -> Dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}}


def leer_receta_input(receta: Any) -> Dict[str, Any]:
    if isinstance(receta, dict):
        return receta
    if isinstance(receta, str) and receta.strip():
        try:
            r = json.loads(receta)
            return r if isinstance(r, dict) else {}
        except Exception:
            return {"escena": receta.strip(), "origen": "texto"}
    return {}


# Fallback del servidor ante un rechazo (refusal) en los modelos 5.x: «default» deja que la API elija el modelo
# de respaldo por la categoría del rechazo. Si la API o el SDK no lo admiten, se reintenta sin él y se recuerda.
BETA_FALLBACK = "server-side-fallback-2026-07-01"
_PREFIJOS_FALLBACK = ("claude-sonnet-5", "claude-opus-5", "claude-fable")
_SIN_FALLBACK: set = set()


def kwargs_api(model: str, system: str, messages: List[Dict[str, Any]], creatividad: float) -> Dict[str, Any]:
    kw: Dict[str, Any] = dict(model=model, max_tokens=MAX_TOKENS, temperature=max(0.0, min(1.0, float(creatividad))),
                              system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                              messages=messages)
    if model.startswith(_PREFIJOS_FALLBACK) and model not in _SIN_FALLBACK:
        kw["extra_headers"] = {"anthropic-beta": BETA_FALLBACK}
        kw["extra_body"] = {"fallbacks": "default"}
    return kw


def llamar(client, kw: Dict[str, Any]):
    try:
        msg = rps.create_with_fallback(client, kw)
    except Exception as e:
        if "extra_headers" in kw and "fallback" in str(e).lower():
            _SIN_FALLBACK.add(str(kw.get("model")))
            kw2 = {k: v for k, v in kw.items() if k != "extra_headers"}
            eb = {k: v for k, v in (kw.get("extra_body") or {}).items() if k != "fallbacks"}
            kw2.pop("extra_body", None)
            if eb:
                kw2["extra_body"] = eb
            print(f"{LOG} el fallback del servidor no se admite con {kw.get('model')}: se reintenta sin él.")
            msg = rps.create_with_fallback(client, kw2)
        else:
            raise
    if getattr(msg, "stop_reason", None) == "refusal":
        det = getattr(msg, "stop_details", None)
        cat = getattr(det, "category", None) if det is not None else None
        raise RuntimeError("Claude no ha querido escribir este prompt (refusal" + (f", {cat}" if cat else "")
                           + "). Prueba con otro modelo en «modelo_claude» o cambia la petición.")
    return msg


# ============================================================
# Nodos
# ============================================================

class RafaCargarReceta:
    """Como Load Image, pero además lee del PNG la receta (escena, prompt, personajes)."""

    @classmethod
    def INPUT_TYPES(cls):
        import folder_paths
        d = folder_paths.get_input_directory()
        files = [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
        files = folder_paths.filter_files_content_types(files, ["image"])
        return {"required": {"image": (sorted(files), {"image_upload": True})}}

    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("imagen", "receta", "escena", "prompt_original")
    FUNCTION = "cargar"
    CATEGORY = "rafa/video"

    def cargar(self, image):
        import folder_paths
        import numpy as np
        import torch
        from PIL import Image, ImageOps
        path = folder_paths.get_annotated_filepath(image)
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            t = torch.from_numpy(np.array(im).astype(np.float32) / 255.0)[None, ...]
        rec = rr.receta_de_png(path)
        for a in rec.get("avisos", []):
            print(f"{LOG} {a}")
        print(f"{LOG} receta de {rec.get('archivo')}: origen={rec.get('origen')}")
        return (t, json.dumps(rec, ensure_ascii=False), rec.get("escena") or "", rec.get("prompt") or "")

    @classmethod
    def IS_CHANGED(cls, image):
        import folder_paths
        h = hashlib.sha256()
        with open(folder_paths.get_annotated_filepath(image), "rb") as fh:
            h.update(fh.read())
        reg = rr.registro_path()
        if os.path.isfile(reg):
            h.update(str(os.path.getmtime(reg)).encode())
        return h.hexdigest()

    @classmethod
    def VALIDATE_INPUTS(cls, image):
        import folder_paths
        if not folder_paths.exists_annotated_filepath(image):
            return f"No existe la imagen: {image}"
        return True


class RafaPromptVideo:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "modo": (MODOS, {"default": I2V, "tooltip": "Imagen a vídeo y texto a vídeo (10Eros-Max), swap con Viggle o "
                                                         "swap con Ref2VA (Alissonerdx). Cada modo usa su perfil de video/."}),
                "peticion": ("STRING", {"multiline": True, "default": "",
                                        "tooltip": "Qué tiene que pasar, en español. Admite tiempos («a los 10 s se da la "
                                                   "vuelta»). Vacía: en imagen a vídeo sigue la acción de la imagen; en el "
                                                   "swap, lo que hace el clip. En texto a vídeo hace falta."}),
                "dialogo": ("STRING", {"multiline": True, "default": "",
                                       "tooltip": "Frases literales, una por línea, con quién y, si quieres, cuándo y cómo "
                                                  "(«S1, susurrando: No pares…»). Van tal cual, sin traducir. Si escribes "
                                                  "algo aquí, manda sobre «hablar»."}),
                "hablar": (HABLAR, {"default": SOLO_SONIDOS,
                                    "tooltip": "Sin frases escritas: solo gemidos y respiración, o que Claude proponga frases."}),
                "acento": (ACENTOS, {"default": SEGUN_FICHA,
                                     "tooltip": "«según ficha»: el de cada personaje (Frypex, andaluz escrito como se "
                                                "pronuncia). Lo demás manda para todos."}),
                "camara": (CAMARAS, {"default": "fija"}),
                "intensidad": (INTENSIDADES, {"default": "media"}),
                "nsfw": (NSFW_LEVELS, {"default": "explicit"}),
                "duracion_s": ("FLOAT", {"default": 10.0, "min": 4.0, "max": 30.0, "step": 0.5,
                                         "tooltip": "Imagen y texto a vídeo (hasta 30 s, medido el 23/12). En el swap la "
                                                    "pone el clip guía."}),
                "tiempos": (TIEMPOS, {"default": MARCAS_AUTO,
                                      "tooltip": "«auto»: marcas cada 5 s si el vídeo pasa de 7 s. «cortes de plano»: "
                                                 "permite cambios de plano."}),
                "musica": (MUSICAS, {"default": MUSICA_NINGUNA}),
                "creatividad": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.05,
                                          "tooltip": "Temperatura. Los modelos 5.x no la admiten y se ignora."}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xffffffffffffffff,
                                 # Explícito, como el KSampler: sin esto el frontend (migrateWidgetsValues,
                                 # 1.49) cree que el workflow es antiguo y se come un valor al cargar (03/12/2026).
                                 "control_after_generate": True,
                                 "tooltip": "Fijo = caché (no llama a la API). Cámbialo para otra versión."}),
            },
            "optional": {
                "imagen": ("IMAGE", {"tooltip": "Imagen a vídeo: la que entra en H3, ya pasada por Resolución (Rafa), "
                                                "para que Claude vea lo mismo que H3."}),
                "receta": ("STRING", {"forceInput": True,
                                      "tooltip": "Salida «receta» de Cargar imagen con receta (o una escena a mano)."}),
                "imagen_final": ("IMAGE", {"tooltip": "Imagen a vídeo: el último fotograma (la que va al last_frame de H3, "
                                                      "pasada por Resolución con el lienzo de la primera). Con imagen y "
                                                      "imagen_final, primer y último fotograma; solo con esta, el último."}),
                "clip_guia": ("IMAGE", {"tooltip": "Swap: los fotogramas del clip guía, ya pasados por Resolución (Rafa)."}),
                "fps": ("FLOAT", {"default": 24.0, "min": 1.0, "max": 120.0, "step": 0.001,
                                  "tooltip": "Swap: los fps del clip guía (salida de Get Video Components)."}),
                "ref_1": ("IMAGE", {"tooltip": "Swap: el fotograma pintado (Viggle) o la primera vista (Ref2VA)."}),
                "ref_2": ("IMAGE", {"tooltip": "Ref2VA: la segunda vista (cara)."}),
                "ref_3": ("IMAGE", {"tooltip": "Ref2VA: la tercera vista (perfil)."}),
                "ref_4": ("IMAGE", {"tooltip": "Ref2VA: la cuarta vista (tres cuartos)."}),
                "a_quien": ("STRING", {"default": "", "tooltip": "Swap: a quién se cambia, en español («el que está "
                                                                 "tumbado boca abajo»)."}),
                "personajes": ("STRING", {"default": "", "tooltip": "Ids de perfil separados por comas, cuando no hay "
                                                                    "receta (swap, texto a vídeo): p. ej. «frypex»."}),
                "audio_clip": (AUDIO_CLIP, {"default": CONSERVAR,
                                            "tooltip": "Swap con Viggle: «conservar» sigue el sonido del clip; «nuevo» lo "
                                                       "rehace H3."}),
                "transcripcion": ("STRING", {"multiline": True, "default": "",
                                             "tooltip": "Swap: lo que se dice en el clip guía (Claude no oye el audio)."}),
                "boca": ("STRING", {"default": "", "tooltip": "Swap: los segundos en que el actor abre la boca, separados "
                                                              "por comas (MM:SS.mmm)."}),
                "perfil_video": ([AUTO] + opciones("video", "h3_10eros"), {"default": AUTO,
                                                                           "tooltip": "«auto»: el perfil del modo."}),
                "api_key": ("STRING", {"default": "", "tooltip": "Vacío = ANTHROPIC_API_KEY."}),
                "modelo_claude": ("STRING", {"default": MODELO_DEFECTO}),
                "extra": ("STRING", {"multiline": True, "default": ""}),
                # Al final, para que los flujos guardados antes no corran sus valores (27/12/2026)
                "reutilizar": (REUTILIZAR, {"default": NO_REUTILIZAR,
                                            "tooltip": "«sí»: no llama a la API y saca el último prompt que salió por la "
                                                       "Puerta (con tus retoques), para imágenes parecidas. La duración la "
                                                       "pone este nodo; el texto no se adapta a la imagen nueva. Con la "
                                                       "Puerta en «produccion (bucle)» tampoco llama a la API."}),
            },
            "hidden": {"grafo": "PROMPT", "uid": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("STRING", "STRING", "INT", "STRING", "STRING")
    RETURN_NAMES = ("prompt_h3", "negativo", "fotogramas", "guion", "razonamiento")
    FUNCTION = "generar"
    CATEGORY = "rafa/video"

    @classmethod
    def IS_CHANGED(cls, modo=I2V, perfil_video=AUTO, personajes="", reutilizar=NO_REUTILIZAR, grafo=None, uid=None,
                   **kwargs):
        # El resto de entradas ya entra en la caché de ComfyUI; aquí, el contenido de los perfiles.
        h = hashlib.sha256()
        # Reutilizando, lo que se saca es el texto guardado en la Puerta: si lo retocas, el nodo tiene que enterarse
        modo_p, aprobado = puerta_de(grafo, uid)
        if reutilizar == SI_REUTILIZAR or modo_p == PUERTA_PROD:
            h.update(("reutilizar::" + aprobado).encode("utf-8"))
        h.update((rps._read(os.path.join("video", perfil_de(modo, perfil_video) + ".md")) or "<missing>").encode("utf-8"))
        # Todas las fichas de personaje: los de la receta solo se saben al ejecutar (revisor, 25/12/2026)
        for pid in rps._list_ids("personajes"):
            h.update((rps._read(os.path.join("personajes", pid + ".md")) or "").encode("utf-8"))
        return h.hexdigest()

    @staticmethod
    def preparar(modo, receta, peticion, dialogo, hablar, acento, camara, intensidad, nsfw, duracion_s, tiempos, musica,
                 clip_guia=None, fps=24.0, refs=None, a_quien="", personajes="", audio_clip=CONSERVAR,
                 transcripcion="", boca="", perfil_video=AUTO, extra="", sub=I2VA) -> Dict[str, Any]:
        rec = leer_receta_input(receta)
        pid = perfil_de(modo, perfil_video)
        meta, body = _perfil("video", pid)
        avisos = []
        if not body:
            avisos.append(f"No hay perfil video/{pid}.md: reglas por defecto del código.")
        meta_modos = meta.get("modo") or []
        if meta_modos and modo not in meta_modos:
            avisos.append(f"El perfil video/{pid}.md es para {', '.join(map(str, meta_modos))}, no para «{modo}».")
        avisos += [f"Receta: {a}" for a in rec.get("avisos", [])]
        choices = elegidos(rec, personajes)
        perfiles, av = cargar_personajes(choices)
        avisos += av
        if modo == I2V and not rec:
            avisos.append("Sin receta: Claude solo tiene la imagen y tu petición.")
        muestras: List[Tuple[int, float]] = []
        if modo in SWAPS:
            n = int(clip_guia.shape[0]) if clip_guia is not None else 0
            fotogramas = en_rejilla_abajo(n)
            if fotogramas != n:
                avisos.append(f"El clip guía tiene {n} fotogramas: H3 usa {fotogramas} (17·n + 5). Pásalo antes por "
                              "Resolución (Rafa), que lo corta igual para todos los nodos.")
            if abs(float(fps) - FPS) > 0.01:
                avisos.append(f"El clip va a {float(fps):g} fps y H3 genera a 24: pásalo antes a 24 fps o el movimiento "
                              "cambiará de velocidad.")
            muestras = muestrear_clip(n, FPS)  # H3 genera a 24: los segundos de la línea del vídeo nuevo
        else:
            fotogramas = fotogramas_h3(duracion_s)
        n_refs = len([r for r in (refs or []) if r is not None])
        prefijo = str(meta.get("prefijo") or ("body_swap: " if modo == REF2VA else ""))
        return {"receta": rec, "meta": meta, "perfil": pid, "avisos": avisos, "perfiles": perfiles, "choices": choices,
                "fotogramas": fotogramas, "muestras": muestras, "n_refs": n_refs, "prefijo": prefijo, "sub": sub,
                "system": construir_system(modo, meta, body, sub),
                "peticion": construir_peticion(modo, rec, perfiles, peticion, dialogo, hablar, acento, camara, intensidad,
                                               nsfw, fotogramas, tiempos, musica, a_quien, audio_clip, transcripcion,
                                               muestras, n_refs, boca, extra, sub)}

    # La última salida de cada nodo (por su id en el grafo), para reutilizarla sin la API mientras ComfyUI siga vivo
    _ULTIMO: Dict[str, Dict[str, Any]] = {}

    def reutilizar_ultimo(self, modo, duracion_s, clip_guia, aprobado, uid, por_produccion=False):
        """Sin llamar a la API: el último prompt que salió por la Puerta (con los retoques de Rafa) o, si no hay
        Puerta, la última salida de este nodo (en memoria o en el registro)."""
        previo = self._ULTIMO.get(str(uid)) if uid is not None else None
        if previo is None or previo.get("modo") != modo:
            previo = ultimo_registrado(modo)
        texto = (aprobado or "").strip()
        fuente = "el último que salió por la Puerta"
        if not texto and previo:
            texto = str(previo.get("prompt_h3") or "").strip()
            fuente = "la última salida de este nodo"
        if not texto:
            raise ValueError("No hay ningún prompt anterior que reutilizar: genera uno con «reutilizar» en «no».")
        bloqueados = terminos_bloqueados(texto)
        if bloqueados:
            raise RuntimeError("Prompt bloqueado (regla del project): contiene " + ", ".join(bloqueados) + ". No se emite.")
        if modo in SWAPS:
            if clip_guia is None:
                raise ValueError("El swap necesita el clip guía conectado en «clip_guia».")
            fotogramas = en_rejilla_abajo(int(clip_guia.shape[0]))
        else:
            fotogramas = fotogramas_h3(duracion_s)
        mismo = bool(previo) and str(previo.get("prompt_h3") or "").strip() == texto
        guion = str(previo.get("guion") or "") if mismo else (
            "(Prompt reutilizado y retocado en la Puerta: el guion de la primera vez ya no corresponde.)")
        negativo = str(previo.get("negativo") or "") if mismo and previo.get("negativo") else montar_negativo("")
        avisos = []
        f_previo = previo.get("fotogramas") if mismo else None
        if f_previo and int(f_previo) != fotogramas:
            avisos.append(f"El prompt reutilizado se escribió para {f_previo} fotogramas y ahora son {fotogramas}: sus "
                          "tiempos no se ajustan. Para otra duración, pon «reutilizar» en «no».")
        motivo = ("La Puerta está en «produccion (bucle)», que emite el prompt ya aprobado: el nodo no llama a la API."
                  if por_produccion else "Reutilizado: el nodo no llama a la API.")
        info = (("AVISOS:\n" + "\n".join("- " + a for a in avisos) + "\n\n----\n\n") if avisos else "") + (
            f"{motivo} Saca {fuente}. El texto no se adapta a la imagen nueva: para una imagen distinta, «reutilizar» "
            f"en «no».\n\n----\n\n{fotogramas} fotogramas ({mmss(fotogramas / float(FPS))})")
        print(f"{LOG} reutilizado sin API ({fuente}), {fotogramas} fotogramas")
        return (texto, negativo, fotogramas, guion, info)

    def generar(self, modo, peticion, dialogo, hablar, acento, camara, intensidad, nsfw, duracion_s, tiempos, musica,
                creatividad, seed, imagen=None, receta="", imagen_final=None, clip_guia=None, fps=24.0, ref_1=None,
                ref_2=None, ref_3=None, ref_4=None, a_quien="", personajes="", audio_clip=CONSERVAR, transcripcion="",
                boca="", perfil_video=AUTO, api_key="", modelo_claude=MODELO_DEFECTO, extra="",
                reutilizar=NO_REUTILIZAR, grafo=None, uid=None):
        entrada = " ".join(str(x or "") for x in (peticion, dialogo, extra, a_quien, transcripcion))
        if terminos_bloqueados(entrada):
            raise ValueError("La petición contiene términos prohibidos (regla del project): "
                             + ", ".join(terminos_bloqueados(entrada)) + ". Usa man / adult man.")
        modo_puerta, aprobado = puerta_de(grafo, uid)
        if reutilizar == SI_REUTILIZAR or modo_puerta == PUERTA_PROD:
            return self.reutilizar_ultimo(modo, duracion_s, clip_guia, aprobado, uid, modo_puerta == PUERTA_PROD
                                          and reutilizar != SI_REUTILIZAR)
        if rps.anthropic is None:
            raise RuntimeError("Falta el SDK anthropic (requirements.txt del repo)")
        key = api_key or os.getenv("ANTHROPIC_API_KEY", "")
        if not key:
            raise ValueError("No hay API key: ANTHROPIC_API_KEY o el input api_key.")
        if modo == T2V and not (peticion or "").strip():
            raise ValueError("En texto a vídeo hace falta la petición: qué pasa, dónde y con quién.")
        if modo in SWAPS and clip_guia is None:
            raise ValueError("El swap necesita el clip guía conectado en «clip_guia».")
        refs = [ref_1, ref_2, ref_3, ref_4]
        if modo == REF2VA and not any(r is not None for r in refs):
            raise ValueError("El swap con Ref2VA necesita al menos una vista del personaje en «ref_1».")
        sub = submodo(imagen, imagen_final) if modo == I2V else I2VA
        prep = self.preparar(modo, receta, peticion, dialogo, hablar, acento, camara, intensidad, nsfw, duracion_s,
                             tiempos, musica, clip_guia, fps, refs, a_quien, personajes, audio_clip, transcripcion, boca,
                             perfil_video, extra, sub)
        content: List[Dict[str, Any]] = []
        if modo == I2V:
            for etiqueta, img in (("First frame (Picture 1):", imagen if sub != L2VA else None),
                                  ("Last frame (" + ("Picture 2" if sub == FL2VA else "<Picture 1>") + "):", imagen_final)):
                b64 = imagen_a_b64(img)
                if b64:
                    if sub != I2VA:
                        content.append({"type": "text", "text": etiqueta})
                    content.append(_bloque_imagen(b64))
            if not content:
                prep["avisos"].append("Sin imagen conectada: Claude no ve la composición.")
        if modo in SWAPS:
            for i, t in prep["muestras"]:
                content.append({"type": "text", "text": f"Frame of the guide clip at {mmss(t)}:"})
                content.append(_bloque_imagen(imagen_a_b64(clip_guia, 768, i)))
            k = 0
            for r in refs:
                if r is None:
                    continue
                k += 1
                content.append({"type": "text", "text": f"<Picture {k}>:"})
                content.append(_bloque_imagen(imagen_a_b64(r, 1024, 0)))
        content.append({"type": "text", "text": prep["peticion"]})
        client = rps.anthropic.Anthropic(api_key=key)
        model = (modelo_claude or "").strip() or MODELO_DEFECTO
        messages = [{"role": "user", "content": content}]
        segundos = prep["fotogramas"] / float(FPS)
        res = None
        for intento in (1, 2):
            msg = llamar(client, kwargs_api(model, prep["system"], messages, creatividad))
            raw = rps.extract_text(msg)
            u = getattr(msg, "usage", None)
            if u is not None:
                print(f"{LOG} seed={seed} intento={intento} in:{u.input_tokens} out:{u.output_tokens}")
            try:
                data = rps.parse_json(raw)
            except Exception as e:
                if intento == 1:
                    messages = messages + [{"role": "assistant", "content": raw},
                                           {"role": "user", "content": "Reply again with ONLY the JSON object."}]
                    continue
                raise RuntimeError(f"La respuesta no es JSON válido ({e}): {raw[:300]}")
            res = postprocesar(data, modo, prep["perfiles"], prep["choices"], segundos, musica, prep["prefijo"],
                               camara if modo not in SWAPS else "", prep["sub"], prep["n_refs"])
            problemas = list(res["errores"])
            if res["bloqueados"]:
                problemas.append("It contains forbidden terms: " + ", ".join(res["bloqueados"]) + ". Every person is an adult man.")
            if not problemas or intento == 2:
                break
            messages = messages + [{"role": "assistant", "content": raw},
                                   {"role": "user", "content": "Rewrite the JSON fixing these problems of prompt_h3:\n- "
                                    + "\n- ".join(problemas)}]
        if res is None:
            raise RuntimeError("Sin respuesta válida de la API.")
        if res["bloqueados"]:
            raise RuntimeError("Prompt bloqueado (regla del project): contiene " + ", ".join(res["bloqueados"])
                               + ". No se emite.")
        avisos = prep["avisos"] + res["avisos"] + [f"Formato sin arreglar: {e}" for e in res["errores"]]
        registrar_prompts(prep["receta"], seed, modo, model, res, avisos, prep["fotogramas"])
        if uid is not None:
            self._ULTIMO[str(uid)] = {"modo": modo, "prompt_h3": res["prompt_h3"], "guion": res["guion"],
                                      "negativo": res["negativo"], "fotogramas": prep["fotogramas"]}
        partes = []
        if avisos:
            partes.append("AVISOS:\n" + "\n".join("- " + a for a in avisos))
        if res["accion_vista"]:
            partes.append("Lo que ve: " + res["accion_vista"])
        if res["razonamiento"]:
            partes.append(res["razonamiento"])
        partes.append(f"Perfil: video/{prep['perfil']}.md · {prep['fotogramas']} fotogramas ({mmss(segundos)})"
                      + (f" · {prep['sub']}" if modo == I2V else "") + f" · receta: {prep['receta'].get('origen', 'ninguna')}")
        for a in avisos:
            print(f"{LOG} AVISO: {a}")
        return (res["prompt_h3"], res["negativo"], prep["fotogramas"], res["guion"], "\n\n----\n\n".join(partes))


def registrar_prompts(receta: Dict[str, Any], seed: Any, modo: str, modelo: str, res: Dict[str, Any],
                      avisos: List[str], fotogramas: Optional[int] = None) -> Optional[str]:
    """Apunta cada salida de «Prompt de vídeo» en <recetas>/prompt_video.jsonl."""
    import time
    fila = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "imagen": (receta or {}).get("archivo", ""), "seed": seed,
            "modo": modo, "modelo": modelo, "fotogramas": fotogramas, "prompt_h3": res.get("prompt_h3"), "guion": res.get("guion"),
            "negativo": res.get("negativo"), "dialogos": res.get("dialogos"), "accion_vista": res.get("accion_vista"),
            "avisos": avisos}
    try:
        d = rr.recetas_dir()
        os.makedirs(d, exist_ok=True)
        ruta = os.path.join(d, "prompt_video.jsonl")
        with open(ruta, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(fila, ensure_ascii=False) + "\n")
        return ruta
    except Exception as e:
        print(f"{LOG} no pude registrar los prompts: {e}")
        return None


# «Elegir tramo» y «Refinado Krea» (vídeo largo encadenando tramos de Wan) se retiraron el 20/12/2026: Wan salió del frente.
NODE_CLASS_MAPPINGS = {"RafaCargarReceta": RafaCargarReceta, "RafaPromptVideo": RafaPromptVideo}
NODE_DISPLAY_NAME_MAPPINGS = {"RafaCargarReceta": "Cargar imagen con receta (Rafa)",
                              "RafaPromptVideo": "Prompt de vídeo (Rafa)"}
