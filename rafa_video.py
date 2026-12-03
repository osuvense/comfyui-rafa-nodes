# -*- coding: utf-8 -*-
"""
rafa_video.py — Cargar imagen con receta (Rafa) + Prompt de video (Rafa)
Parte del repo comfyui-rafa-nodes - github.com/osuvense/comfyui-rafa-nodes

Para animar una imagen que ya gusta sin escribir el prompt de video a mano:

  Cargar imagen con receta ──IMAGE──────────────► (WanImageToVideo / el WF de video)
           │ receta (JSON)                 ┌────► prompt_video ──► CLIPTextEncode (+)
           └──────────────► Prompt de video┼────► negative_video ► WanVideoNAG / CLIPTextEncode (-)
                 movimiento ─┘   (Claude,  ├────► prompt_audio ──► MMAudioSampler.prompt
                 (Rafa, ES)      con la    └────► negative_audio ► MMAudioSampler.negative_prompt
                                 imagen)

- La receta (rafa_receta.py) da la intencion: la escena que pidio Rafa y el prompt
  con que se hizo la imagen. Claude VE la imagen (la composicion real: quien esta
  donde y que esta haciendo) y escribe un prompt de MOVIMIENTO y CAMARA para I2V,
  que continua la accion que ya muestra la imagen, mas el prompt de audio que la
  acompana (MMAudio) heredando la misma escena.
- Como escribir para cada modelo vive en perfiles .md fuera del repo:
    <RAFA_PERFILES_DIR>/video/<id>.md   (p. ej. wan22_i2v.md)
    <RAFA_PERFILES_DIR>/audio/<id>.md   (p. ej. mmaudio.md)
  Si no existen, se usan las reglas por defecto de este archivo.
- Wan no conoce los triggers de los LoRAs de imagen: el prompt de video nombra a
  la gente por posicion y rasgos visibles, nunca por trigger.
- Negative del video: el negative por defecto de Wan (en chino, del perfil) mas los
  terminos que Claude anada para esta escena. A CFG 1 solo actua con NAG.

Logica en funciones sin ComfyUI (construir_*, postprocesar, ...) para la futura app.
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
CAMARAS = ["fija", "auto", "push-in lento", "pull-out lento", "paneo lento", "orbita lenta", "mano"]
CAMARA_EN = {
    "fija": "static camera, locked-off tripod shot, no zoom",
    "auto": "",
    "push-in lento": "slow push-in towards the action",
    "pull-out lento": "slow pull-out revealing the scene",
    "paneo lento": "slow pan following the action",
    "orbita lenta": "slow orbit around the subjects",
    "mano": "handheld camera with slight natural shake",
}
NSFW_LEVELS = rps.NSFW_LEVELS
INTENSIDADES = ["suave", "media", "intensa"]

# Mismo bloqueo que Ideas, en ingles y en espanol (Rafa escribe el movimiento en espanol)
_BLOQUEO_ES_RE = re.compile(
    r"\b(j[oó]ven(es)?|chic[oa]s?|chaval(es)?|niñ[oa]s?|adolescentes?|menor(es)? de edad|juvenil(es)?|"
    r"crías?|muchach[oa]s?|imberbes?)\b", re.I)


# En los textos POSITIVOS tampoco entran mujeres ni rasgos femeninos: el trabajo es solo entre hombres adultos
# (Rafa, 16/11: el WF 8 metio a una mujer que mutaba). No se aplica a los negativos, que si los nombran.
_FEMENINO_RE = re.compile(
    r"\b(wom[ae]n|females?|feminine|girls?|lad(?:y|ies)|breasts?|boobs?|vaginas?|pussy|"
    r"mujer(es)?|chicas?|femenin[oa]s?|tetas?|pechos femeninos)\b", re.I)


def terminos_bloqueados(text: str) -> List[str]:
    t = text or ""
    return sorted(set(rps.terminos_bloqueados(t)) | {m.group(0).lower() for m in _BLOQUEO_ES_RE.finditer(t)}
                  | {m.group(0).lower() for m in _FEMENINO_RE.finditer(t)})


# Negativo fijo de adultos y solo hombres: siempre va en negative_video. A CFG 1 solo actua con NAG.
NEG_ADULTOS = ("young, teen, teenager, adolescent, child, kid, boy, girl, youthful face, baby face, "
               "smooth hairless face, woman, female, feminine, breasts, vagina, long hair, wig, "
               "new person, extra person, new face, face appearing")


# ============================================================
# Reglas por defecto (si no hay perfil .md)
# ============================================================

# Negative por defecto de Wan 2.1/2.2 (sample_neg_prompt de los configs oficiales)
WAN_NEG_DEFAULT = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，"
                   "低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，"
                   "毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")
WAN_NEG_GRUPO = "背景人很多"  # «mucha gente al fondo»: va contra las escenas de grupo

VIDEO_DEFAULT = """Image-to-video with Wan 2.2 (14B I2V, accelerated 4-step merges such as Rapid AIO / Remix).
- The image already fixes who is there, what they look like, the place and the light. Do NOT re-describe looks, clothes or setting: describe MOTION and CAMERA.
- Structure: the main action continuing what the image shows (who does what to whom, with concrete verbs and rhythm), then secondary motion (bodies reacting, belly and flesh moving, breathing, facial expression), then the camera.
- One main action per clip (about 3-5 seconds). No scene changes, no new people, no cuts.
- Refer to people by position and visible traits ("the bald man on the left", "the heavy hairy man lying on his back"), never by names: the video model does not know them.
- Explicit acts are named plainly when the NSFW level asks for it.
- Accelerated merges slow motion down: say the pace explicitly ("steady fast rhythm", "keeps thrusting hard") when the action needs energy.
- If the camera is fixed, say so: these merges tend to zoom towards whatever the prompt names.
- 40-90 words, one paragraph, present tense, English."""

AUDIO_DEFAULT = """MMAudio (video-to-audio, trained on short clips with sound-event labels and captions).
- Write a short sound description, 6-20 words, comma-separated sound events: what is heard, not what is seen.
- Use non-verbal human sounds (moans, grunts, heavy breathing, gasps); MMAudio cannot produce intelligible speech.
- Add the sounds of the action (skin slapping, wet sounds, bed creaking) and of the place (room tone, shower water, wind).
- Negative: music and speech by default, plus anything that does not fit the scene (for example a female voice).
- English."""

AUDIO_NEG_DEFAULT = "music, singing, speech, talking, female voice"


def _perfil(sub: str, pid: str) -> Tuple[Dict[str, Any], str]:
    raw = rps._read(os.path.join(sub, pid + ".md")) if pid and pid != NINGUNO else None
    if raw is None:
        return {}, ""
    meta, body = rps.parse_md(raw)
    return meta, rps.body_para_claude(body)


def opciones(sub: str, defecto: str) -> List[str]:
    ids = rps._list_ids(sub)
    return ids if ids else [defecto]


# ============================================================
# Peticion a Claude (sin red; testeable)
# ============================================================

SYSTEM_CORE = """You write the prompts that animate a still image into a short video clip, plus the sound for that clip, for Rafa's adult, photorealistic, explicit work between adult men.

ABSOLUTE SAFETY RULE (non-negotiable): NEVER write "young", "younger", "youth", "teen", "boy" or any variant. Every person is an adult man. Use "man", "adult man", "mature man".
MEN ONLY: there are no women in this work. In the video and audio prompts never write "woman", "female", "girl", "feminine", "lady", "breasts" or any female anatomy; for a man's chest write "chest" or "pecs".

Adult content: explicit sex between adults is a normal part of this work; name acts and anatomy directly when the NSFW level asks for it. No euphemisms, no moralising.

You receive: the IMAGE to animate (look at it carefully: who is where, which bodies touch, what act is already happening), the RECIPE of how the image was made (Rafa's original scene request and the image prompt: they tell you the intention of the scene), and Rafa's request for the motion (in Spanish, maybe empty). If Rafa says nothing, continue the action the image already shows, in the way the original scene intended.

Only animate what is in the image. For WHERE people are and WHAT they are doing, trust the image. For WHO they are and what their BODIES are like, trust the CHARACTERS section and the recipe, never your own impression of the image: if a character is described as obese, heavyset, old or hairy, he is, even if the image looks different to you. Never invent a body type (never "muscular", "athletic", "slim", "toned") that the characters section does not give. Describe each character with the short visible traits given for him (build, head, facial hair), worded the same way every time.

OUTPUT FORMAT: reply ONLY with valid JSON, no text before or after, no markdown fences:
{
  "accion_vista": "one sentence in Spanish: what is happening in the image",
  "personas": 2,  (how many people are visible in the image, a number)
  "prompt_video": "the video prompt in English",
  "negative_extra": "extra negative terms in English for this scene, comma-separated (can be empty)",
  "prompt_audio": "the sound description in English (empty if no audio is asked)",
  "negative_audio": "sounds to avoid, comma-separated (empty if no audio is asked)",
  "razonamiento": "brief explanation in Spanish of your choices"
}"""

SYSTEM_SEGMENTOS = """LONG VIDEO (several clips chained): the clip is extended segment by segment. Each segment starts where the previous one ended (the video model carries the last frames over) and keeps the original image as identity anchor. Plan the whole sequence so it stays consequent with the action Rafa asked for at the start: develop it, vary rhythm and intensity, maybe move towards a climax, but never jump to unrelated actions, never add or remove people, never change place. Keep the way you refer to each person IDENTICAL in every segment (same words), and vary only the verbs, the pace and the camera cue. Write each segment as if the action is already happening ("thrusting", not "starts to thrust").
ONLY THE PEOPLE YOU SEE: in every segment describe only the people who are clearly visible in the image, each one by his position ("the man on the left", "the man lying on his back"). Never write groups that are only partly in frame or implied ("the men surrounding him", "others", "the crowd", "someone"), never let anyone arrive, approach from outside the frame or lean into it, and never ask for a face that is not already visible: the video model turns those words into new faces that appear from nowhere, more and more as the segments pile up.
Add to the JSON: "segmentos": ["prompt of segment 1", "prompt of segment 2", ...] (exactly the number asked; segment 1 equal to prompt_video)."""


def construir_system(video_meta: Dict[str, Any], video_body: str, audio_body: str, con_audio: bool,
                     segmentos: int = 1) -> str:
    parts = [SYSTEM_CORE + ("\n\n" + SYSTEM_SEGMENTOS if segmentos > 1 else ""),
             f"# VIDEO MODEL: {video_meta.get('nombre') or 'Wan 2.2 I2V'}\n\n{video_body or VIDEO_DEFAULT}"]
    if con_audio:
        parts.append(f"# AUDIO MODEL\n\n{audio_body or AUDIO_DEFAULT}")
    return ("\n\n" + "=" * 50 + "\n\n").join(parts)


def construir_peticion(receta: Dict[str, Any], movimiento: str, camara: str, intensidad: str, nsfw: str,
                       duracion_s: float, con_audio: bool, extra: str = "", segmentos: int = 1) -> str:
    lines = []
    esc = (receta or {}).get("escena") or ""
    pr = (receta or {}).get("prompt") or ""
    if esc or pr:
        lines.append("RECIPE OF THE IMAGE")
        if esc:
            lines.append(f"Rafa's original scene request: {esc}")
        if pr:
            lines.append(f"Image prompt: {pr}")
    else:
        lines.append("RECIPE OF THE IMAGE: none (work only from the image).")
    info = personajes_info(receta)
    if info:
        lines.append("CHARACTERS IN THE IMAGE (from their profiles; this is how they really look; never name them, "
                     "describe them with these traits): " + " | ".join(info))
    lines.append(f"\nRAFA'S MOTION REQUEST: {movimiento.strip() or '(none: continue the action the image shows)'}")
    lines.append(f"NSFW LEVEL: {nsfw}." + (" Explicit sex, named." if nsfw == "explicit" else
                                           " Nudity or tension, no explicit acts." if nsfw == "suggestive"
                                           else " No nudity, no sexual content."))
    lines.append(f"INTENSITY OF THE MOTION: {intensidad} "
                 + {"suave": "(slow, sensual)", "media": "(natural pace)", "intensa": "(fast, vigorous, energetic)"}
                 .get(intensidad, ""))
    cam = CAMARA_EN.get(camara, "")
    lines.append("CAMERA: " + (f"{cam} (write it at the end of the prompt)." if cam
                               else "choose what suits the action; prefer a static camera unless motion helps."))
    lines.append(f"CLIP LENGTH: about {duracion_s:.1f} seconds" + (f" per segment; {segmentos} segments." if segmentos > 1 else "."))
    previos = ((receta or {}).get("video") or {}).get("segmentos_previos") or []
    if previos:
        lines.append("SEGMENTS ALREADY GENERATED (the new ones continue after the last; the image you see is the "
                     "LAST FRAME of the last segment):\n" + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(previos)))
    if not con_audio:
        lines.append("NO AUDIO: leave prompt_audio and negative_audio empty.")
    if extra.strip():
        lines.append("EXTRA INSTRUCTIONS FROM RAFA (take priority over defaults):\n" + extra.strip())
    return "\n".join(lines)


def personajes_info(receta: Dict[str, Any]) -> List[str]:
    """Como es cada personaje de la receta (class con su refuerzo y rasgos fijos del perfil), para
    que el prompt de video los nombre por lo que se ve sin contradecir su cuerpo."""
    out = []
    for c in (receta or {}).get("personajes") or []:
        try:
            p = rps.load_personaje(c)
        except Exception:
            continue
        cls = " ".join(x for x in (p.get("class_prefijo"), p.get("class")) if x).strip()
        fijos = [f["frase"] for f in p.get("fijos", []) if f.get("frase")]
        out.append(f"{p['trigger']}: {cls or 'man'}" + (f", with {', '.join(fijos)}" if fijos else ""))
    return out


def triggers_de(receta: Dict[str, Any]) -> List[str]:
    out = []
    for c in (receta or {}).get("personajes") or []:
        try:
            out.append(rps.load_personaje(c)["trigger"])
        except Exception:
            pid = str(c).partition("/")[0]
            if pid:
                out.append(pid)
    return [t for t in out if t]


def montar_negative(base_neg: str, extra: str, grupo: bool) -> str:
    neg = base_neg
    if grupo and WAN_NEG_GRUPO in neg:
        neg = re.sub(r"[，,]?\s*" + WAN_NEG_GRUPO, "", neg).strip("，, ")
    extra = (extra or "").strip().strip(",")
    neg = f"{neg}, {extra}" if neg and extra else (neg or extra)
    vistos = {x.strip().lower() for x in re.split(r"[,，]", neg)}
    fijos = [x for x in NEG_ADULTOS.split(", ") if x.lower() not in vistos]
    return ", ".join([neg] + fijos) if neg else ", ".join(fijos)


_ADULTO_RE = re.compile(r"\badult (men|man)\b", re.I)


def anclar_adultos(t: str, grupo: bool) -> str:
    """Anclaje positivo (a CFG 1 es lo que actua): cada prompt dice que todos son hombres adultos."""
    if not t or _ADULTO_RE.search(t):
        return t
    return t.rstrip(". ") + (". All the people in the scene are adult men." if grupo else ". He is an adult man.")


def postprocesar(data: Dict[str, Any], receta: Dict[str, Any], camara: str, con_audio: bool,
                 video_meta: Dict[str, Any], audio_meta: Dict[str, Any]) -> Dict[str, Any]:
    avisos: List[str] = []
    pv = str(data.get("prompt_video") or "").strip()
    cam = CAMARA_EN.get(camara, "")
    def fijar(t: str) -> str:
        if cam and camara == "fija" and t and "static" not in t.lower() and "fixed camera" not in t.lower():
            return t.rstrip(". ") + ". " + cam[0].upper() + cam[1:] + "."
        return t
    if fijar(pv) != pv:
        pv = fijar(pv)
        avisos.append("Camara fija anadida por el codigo (Claude no la escribio).")
    for mal in ("muscular", "athletic", "slim", "toned", "skinny", "lean", "ripped", "fit "):
        if mal in pv.lower() and not any(mal in x.lower() for x in personajes_info(receta)):
            avisos.append(f"El prompt de video dice «{mal.strip()}», que no sale en los perfiles de los personajes. Revisalo.")
    for t in triggers_de(receta):
        if re.search(r"\b" + re.escape(t) + r"\b", pv, re.I):
            avisos.append(f"El prompt de video nombra el trigger «{t}»: Wan no lo conoce. Revisalo.")
    n_pers = len((receta or {}).get("personajes") or [])
    try:
        personas = int(data.get("personas") or 0)
    except (TypeError, ValueError):
        personas = 0
    grupo = personas > 1 or n_pers > 1 or bool(re.search(r"\b(men|group|three|four|five|several|others)\b", pv, re.I))
    neg_base = str(video_meta.get("negative") or WAN_NEG_DEFAULT)
    nv = montar_negative(neg_base, str(data.get("negative_extra") or ""), grupo)
    pv = anclar_adultos(pv, grupo)
    pa = str(data.get("prompt_audio") or "").strip() if con_audio else ""
    na = ""
    if con_audio:
        na_base = str(audio_meta.get("negative") or AUDIO_NEG_DEFAULT)
        na_extra = str(data.get("negative_audio") or "").strip()
        vistos = {x.strip().lower() for x in na_base.split(",")}
        nuevos = [x.strip() for x in na_extra.split(",") if x.strip() and x.strip().lower() not in vistos]
        na = ", ".join([na_base] + nuevos) if nuevos else na_base
    nw = len(pv.split())
    if nw and (nw < 20 or nw > 140):
        avisos.append(f"Prompt de video de {nw} palabras (lo esperado, 40-90).")
    segs = data.get("segmentos") if isinstance(data.get("segmentos"), list) else []
    segs = [anclar_adultos(fijar(str(x).strip()), grupo) for x in segs if str(x).strip()]
    for i, t in enumerate(segs, 1):
        m = re.search(r"\b(surround\w*|crowd|others|someone|somebody|another man (?:enters|approaches|arrives)|approach\w* from|enters? the frame)\b", t, re.I)
        if m:
            avisos.append(f"Tramo {i}: «{m.group(0)}» puede hacer aparecer gente o caras nuevas. Revisalo.")
    bloqueados = terminos_bloqueados(" ".join([pv, pa] + segs))  # solo positivos: los negativos los nombran a proposito
    return {"segmentos": segs or ([pv] if pv else []), "prompt_video": pv, "negative_video": nv, "prompt_audio": pa, "negative_audio": na,
            "accion_vista": str(data.get("accion_vista") or "").strip(),
            "razonamiento": str(data.get("razonamiento") or "").strip(),
            "avisos": avisos, "bloqueados": bloqueados}


def imagen_a_b64(imagen, lado_max: int = 1024) -> Optional[str]:
    """IMAGE de ComfyUI (tensor [B,H,W,C] 0-1) -> PNG base64 del primer fotograma."""
    if imagen is None:
        return None
    import numpy as np
    from PIL import Image
    arr = imagen[0].cpu().numpy() if hasattr(imagen, "cpu") else np.asarray(imagen)[0]
    im = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype("uint8"))
    im.thumbnail((lado_max, lado_max))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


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


# ============================================================
# Nodos
# ============================================================

class RafaCargarReceta:
    """Como Load Image, pero ademas lee del PNG la receta (escena, prompt, personajes)."""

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
                "movimiento": ("STRING", {"multiline": True, "default": "",
                                          "tooltip": "Que quieres que pase en el clip, en espanol. Vacio = que siga "
                                                     "la accion que ya muestra la imagen."}),
                "perfil_video": (opciones("video", "wan22_i2v"), {}),
                "camara": (CAMARAS, {"default": "fija"}),
                "intensidad": (INTENSIDADES, {"default": "media"}),
                "nsfw": (NSFW_LEVELS, {"default": "explicit"}),
                "duracion_s": ("FLOAT", {"default": 3.4, "min": 1.0, "max": 20.0, "step": 0.1}),
                "con_audio": ("BOOLEAN", {"default": True}),
                "segmentos": ("INT", {"default": 1, "min": 1, "max": 12,
                                      "tooltip": "Vídeo largo: cuántos clips encadenados planificar (uno por línea en 'segmentos')."}),
                "creatividad": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.05}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xffffffffffffffff,
                                 # Explícito, como el KSampler: sin esto el frontend (migrateWidgetsValues,
                                 # 1.49) cree que el workflow es antiguo y se come un valor al cargar (03/12/2026).
                                 "control_after_generate": True,
                                 "tooltip": "Fijo = cache (no llama a la API). Cambialo para otra version."}),
            },
            "optional": {
                "imagen": ("IMAGE", {"tooltip": "La imagen a animar: Claude la mira para ver la accion real."}),
                "receta": ("STRING", {"forceInput": True,
                                      "tooltip": "Salida 'receta' de Cargar imagen con receta (o una escena a mano)."}),
                "perfil_audio": (opciones("audio", "mmaudio"), {}),
                "api_key": ("STRING", {"default": "", "tooltip": "Vacio = ANTHROPIC_API_KEY."}),
                "modelo_claude": ("STRING", {"default": "claude-sonnet-4-6"}),
                "extra": ("STRING", {"multiline": True, "default": ""}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("prompt_video", "negative_video", "prompt_audio", "negative_audio", "razonamiento", "segmentos")
    FUNCTION = "generar"
    CATEGORY = "rafa/video"

    @classmethod
    def IS_CHANGED(cls, perfil_video="", perfil_audio="mmaudio", **kwargs):
        # El resto de inputs ya entra en la cache de ComfyUI; aqui solo el contenido de los perfiles.
        h = hashlib.sha256()
        for rel in (os.path.join("video", f"{perfil_video}.md"), os.path.join("audio", f"{perfil_audio}.md")):
            h.update((rps._read(rel) or "<missing>").encode("utf-8"))
        return h.hexdigest()

    @staticmethod
    def preparar(receta, movimiento, perfil_video, perfil_audio, camara, intensidad, nsfw, duracion_s,
                 con_audio, extra, segmentos=1) -> Dict[str, Any]:
        rec = leer_receta_input(receta)
        vmeta, vbody = _perfil("video", perfil_video)
        ameta, abody = _perfil("audio", perfil_audio) if con_audio else ({}, "")
        avisos = []
        if not vbody:
            avisos.append(f"No hay perfil video/{perfil_video}.md: reglas por defecto del codigo.")
        if con_audio and not abody:
            avisos.append(f"No hay perfil audio/{perfil_audio}.md: reglas por defecto del codigo.")
        avisos += [f"Receta: {a}" for a in rec.get("avisos", [])]
        if not rec:
            avisos.append("Sin receta: Claude solo tiene la imagen y tu peticion.")
        return {"receta": rec, "vmeta": vmeta, "ameta": ameta, "avisos": avisos,
                "system": construir_system(vmeta, vbody, abody, bool(con_audio), int(segmentos)),
                "peticion": construir_peticion(rec, movimiento, camara, intensidad, nsfw, float(duracion_s),
                                               bool(con_audio), extra or "", int(segmentos))}

    def generar(self, movimiento, perfil_video, camara, intensidad, nsfw, duracion_s, con_audio,
                creatividad, seed, imagen=None, receta="", perfil_audio="mmaudio", api_key="",
                modelo_claude="claude-sonnet-4-6", extra="", segmentos=1):
        if rps.anthropic is None:
            raise RuntimeError("Falta el SDK anthropic (requirements.txt del repo)")
        key = api_key or os.getenv("ANTHROPIC_API_KEY", "")
        if not key:
            raise ValueError("No hay API key: ANTHROPIC_API_KEY o el input api_key.")
        if terminos_bloqueados(movimiento + " " + (extra or "")):
            raise ValueError("La peticion contiene terminos prohibidos (regla del project). Usa man / adult man.")
        prep = self.preparar(receta, movimiento, perfil_video, perfil_audio, camara, intensidad, nsfw,
                             duracion_s, con_audio, extra, segmentos)
        content: List[Dict[str, Any]] = []
        b64 = imagen_a_b64(imagen)
        if b64:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        else:
            prep["avisos"].append("Sin imagen conectada: Claude no ve la composicion.")
        content.append({"type": "text", "text": prep["peticion"]})
        client = rps.anthropic.Anthropic(api_key=key)
        model = (modelo_claude or "").strip() or "claude-sonnet-4-6"
        messages = [{"role": "user", "content": content}]
        res = None
        for intento in (1, 2):
            api_kwargs = dict(model=model, max_tokens=2048 if int(segmentos) <= 2 else 4096,
                              temperature=max(0.0, min(1.0, float(creatividad))),
                              system=[{"type": "text", "text": prep["system"],
                                       "cache_control": {"type": "ephemeral"}}],
                              messages=messages)
            try:
                msg = rps.create_with_fallback(client, api_kwargs)
            except Exception as e:
                raise RuntimeError(f"Error de la API: {e}")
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
                raise RuntimeError(f"La respuesta no es JSON valido ({e}): {raw[:300]}")
            res = postprocesar(data, prep["receta"], camara, bool(con_audio), prep["vmeta"], prep["ameta"])
            if int(segmentos) > 1 and len(res["segmentos"]) != int(segmentos):
                res["avisos"].append(f"Pedidos {segmentos} segmentos, llegaron {len(res['segmentos'])}.")
            if not res["bloqueados"]:
                break
            if intento == 1:
                messages = messages + [{"role": "assistant", "content": raw},
                                       {"role": "user", "content": "Rewrite the JSON: it contains forbidden terms: "
                                        + ", ".join(res["bloqueados"]) + ". Every person is an adult man."}]
        if res is None:
            raise RuntimeError("Sin respuesta valida de la API.")
        if res["bloqueados"]:
            raise RuntimeError("Prompt bloqueado (regla del project): contiene "
                               + ", ".join(res["bloqueados"]) + ". No se emite.")
        avisos = prep["avisos"] + res["avisos"]
        registrar_prompts(prep["receta"], seed, res, avisos)
        partes = []
        if avisos:
            partes.append("AVISOS:\n" + "\n".join("- " + a for a in avisos))
        if res["accion_vista"]:
            partes.append("Lo que ve en la imagen: " + res["accion_vista"])
        if res["razonamiento"]:
            partes.append(res["razonamiento"])
        partes.append("Receta: origen " + str(prep["receta"].get("origen", "ninguna")))
        for a in avisos:
            print(f"{LOG} AVISO: {a}")
        return (res["prompt_video"], res["negative_video"], res["prompt_audio"], res["negative_audio"],
                "\n\n----\n\n".join(partes), json.dumps(res["segmentos"], ensure_ascii=False))


def elegir_tramo(segmentos: Any, numero: int) -> str:
    """Prompt del tramo N (1..) de la salida 'segmentos'. Si hay menos tramos, el ultimo."""
    try:
        lista = json.loads(segmentos) if isinstance(segmentos, str) else list(segmentos or [])
    except Exception:
        lista = [segmentos] if segmentos else []
    lista = [str(x) for x in lista if str(x).strip()]
    if not lista:
        raise ValueError("No hay tramos en 'segmentos'")
    return lista[max(0, min(int(numero), len(lista)) - 1)]


class RafaElegirTramo:
    """Saca el prompt del tramo N de la salida 'segmentos' de Prompt de video (video largo en un WF)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"segmentos": ("STRING", {"forceInput": True}),
                             "numero": ("INT", {"default": 1, "min": 1, "max": 12})}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("prompt_tramo",)
    FUNCTION = "elegir"
    CATEGORY = "rafa/video"

    def elegir(self, segmentos, numero):
        return (elegir_tramo(segmentos, numero),)


TEXTO_REFINADO = "Sharp phone photograph, natural skin texture."


def registrar_prompts(receta: Dict[str, Any], seed: Any, res: Dict[str, Any], avisos: List[str]) -> Optional[str]:
    """Apunta cada salida de «Prompt de video» en <recetas>/prompt_video.jsonl (el WF 8 no las guardaba)."""
    import time
    fila = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "imagen": (receta or {}).get("archivo", ""), "seed": seed,
            "segmentos": res.get("segmentos"), "prompt_video": res.get("prompt_video"),
            "negative_video": res.get("negative_video"), "prompt_audio": res.get("prompt_audio"),
            "negative_audio": res.get("negative_audio"), "accion_vista": res.get("accion_vista"), "avisos": avisos}
    for i, t in enumerate(res.get("segmentos") or [], 1):
        print(f"{LOG} tramo {i}: {t}")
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


def refinado_krea(receta: Any) -> Tuple[str, List[Tuple[str, float]]]:
    """Texto y LoRAs (solo Krea2/, fuerza > 0) para refinar el ultimo fotograma con Krea 2 (receta ganadora del 08/11)."""
    rec = leer_receta_input(receta)
    aperturas = []
    for c in rec.get("personajes") or []:
        try:
            aperturas.append(rps.apertura(rps.load_personaje(c)))
        except Exception:
            pass
    loras = []
    for l in rec.get("loras") or []:
        nombre = str(l.get("lora", ""))
        try:
            f = float(l.get("fuerza") or 0)
        except (TypeError, ValueError):
            f = 0.0
        if nombre.startswith("Krea2/") and f > 0:
            loras.append((nombre, f))
    texto = ("; ".join(aperturas) + ". " if aperturas else "") + TEXTO_REFINADO
    return texto, loras


class RafaLorasReceta:
    """Pone al modelo de Krea 2 los LoRAs Krea2 de la receta y da el texto de los personajes (refinado entre tramos)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model": ("MODEL",), "receta": ("STRING", {"forceInput": True})}}

    RETURN_TYPES = ("MODEL", "STRING")
    RETURN_NAMES = ("model", "texto")
    FUNCTION = "aplicar"
    CATEGORY = "rafa/video"

    def aplicar(self, model, receta):
        import comfy.sd
        import comfy.utils
        import folder_paths
        texto, loras = refinado_krea(receta)
        for nombre, f in loras:
            ruta = folder_paths.get_full_path("loras", nombre)
            if not ruta:
                print("[RafaLorasReceta] no encuentro el LoRA", nombre, "- sigo sin él")
                continue
            model, _ = comfy.sd.load_lora_for_models(model, None, comfy.utils.load_torch_file(ruta, safe_load=True), f, 0)
        print("[RafaLorasReceta]", texto, "| LoRAs", loras)
        return (model, texto)


NODE_CLASS_MAPPINGS = {"RafaCargarReceta": RafaCargarReceta, "RafaPromptVideo": RafaPromptVideo,
                       "RafaElegirTramo": RafaElegirTramo, "RafaLorasReceta": RafaLorasReceta}
NODE_DISPLAY_NAME_MAPPINGS = {"RafaCargarReceta": "Cargar imagen con receta (Rafa)",
                              "RafaPromptVideo": "Prompt de vídeo (Rafa)",
                              "RafaElegirTramo": "Elegir tramo (Rafa)",
                              "RafaLorasReceta": "Refinado Krea: LoRAs de la receta (Rafa)"}
