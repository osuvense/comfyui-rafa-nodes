# -*- coding: utf-8 -*-
"""Tests locales de la receta y de Prompt de video (Rafa) (sin API ni ComfyUI).
Uso:  python3 tests/test_video.py
"""
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import test_prompt_studio as base_t
import rafa_prompt_studio as rps
import rafa_receta as rr
import rafa_video as rv

PERF = base_t.make_dir()
REG_DIR = tempfile.mkdtemp()
os.environ["RAFA_RECETAS_DIR"] = REG_DIR
REG = os.path.join(REG_DIR, "prompt_studio.jsonl")

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        raise AssertionError(msg)
    OK += 1


STUDIO_INPUTS = dict(escena="Alfa se folla a Gamma en un sofa", base="basea", lexico="ninguno",
                     personaje_1="alfa", personaje_2="gamma", personaje_3="ninguno", usar_estetica=True,
                     nsfw="explicit", encuadre="auto", estilo="caption", variantes=1, creatividad=0.8, seed=7,
                     modelo_claude="claude-sonnet-4-6", extra="", nombrar_rasgos_fijos=True)


def grafo(studio_inputs, extra_nodes=None):
    g = {"3": {"class_type": "RafaPromptStudio", "inputs": dict(studio_inputs, api_key="")},
         "4": {"class_type": "CLIPTextEncode", "inputs": {"text": ["3", 0], "clip": ["1", 1]}},
         "5": {"class_type": "KSampler", "inputs": {"seed": 1234, "model": ["1", 0]}},
         "6": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "FRYPEX_KREA1.safetensors",
                                                               "strength_model": 0.9}}}
    g.update(extra_nodes or {})
    return {"prompt": json.dumps(g)}


# ---------- receta: registro y busqueda ----------
rr.registrar_studio("RafaPromptStudio", STUDIO_INPUTS, "PROMPT-A", "")
rr.registrar_studio("RafaPromptStudio", dict(STUDIO_INPUTS, seed=8), "PROMPT-B", "")
rec = rr.extraer_receta(grafo(STUDIO_INPUTS))
check(rec["origen"] == "studio+registro", rec)
check(rec["prompt"] == "PROMPT-A", rec)
check(rec["escena"].startswith("Alfa"), rec)
check(rec["personajes"] == ["alfa", "gamma"], rec)
check(rec["seed"] == 1234 and rec["loras"][0]["fuerza"] == 0.9, rec)

# escena enlazada (Elegir idea): se recupera del registro
linked = dict(STUDIO_INPUTS, escena=["9", 0])
rec = rr.extraer_receta(grafo(linked))
check(rec["prompt"] in ("PROMPT-A",), rec)
check(rec["escena"].startswith("Alfa"), "escena recuperada del registro")
# dos registros que solo cambian la escena -> ambiguo, el mas reciente y aviso
rr.registrar_studio("RafaPromptStudio", dict(STUDIO_INPUTS, escena="otra escena"), "PROMPT-C", "")
rec = rr.extraer_receta(grafo(linked))
check(rec["prompt"] == "PROMPT-C" and any("registros encajan" in a for a in rec["avisos"]), rec)

# escena desde el historial de Ideas + reparto (imagen antigua sin registro)
IDEAS_DIR = tempfile.mkdtemp(); os.environ["RAFA_IDEAS_DIR"] = IDEAS_DIR
with open(os.path.join(IDEAS_DIR, "historial.jsonl"), "w") as fh:
    fh.write(json.dumps({"peticion": "dame 2", "seed": 1, "ideas": [{"titulo": "a", "escena": "ESC1"},
                                                                   {"titulo": "b", "escena": "ESC2"}]}) + "\n")
g_old = dict(STUDIO_INPUTS, escena=["52", 0], seed=555, reparto=["9", 3])
extra = {"52": {"class_type": "RafaElegirIdea", "inputs": {"numero": 2, "ideas": ["50", 0]}},
         "50": {"class_type": "RafaIdeas", "inputs": {"peticion": "dame 2", "seed": 1}},
         "9": {"class_type": "RafaRepartoFreeFuse", "inputs": {"personaje_1": "frypex", "personaje_2": "n1ku",
                                                               "personaje_3": "ninguno", "personaje_4": "ninguno"}}}
rec = rr.extraer_receta(grafo(g_old, extra))
check(rec["escena"] == "ESC2" and rec["personajes"] == ["frypex", "n1ku"], rec)
check(any("historial de Ideas" in a for a in rec["avisos"]), rec["avisos"])
extra["9"]["inputs"].update(personaje_3="ahatly", cuantos=2)  # 03/12: el hueco 3 no entra
rec = rr.extraer_receta(grafo(g_old, extra))
check(rec["personajes"] == ["frypex", "n1ku"], rec)

# sin registro -> escena como intencion
rec = rr.extraer_receta(grafo(dict(STUDIO_INPUTS, seed=99)))
check(rec["origen"] == "studio" and rec["prompt"] == "" and rec["escena"], rec)

# sin Studio: texto literal del encoder (el mas largo = positivo)
g = {"1": {"class_type": "CLIPTextEncode", "inputs": {"text": "a man on a bed, explicit, long prompt here"}},
     "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry"}}}
rec = rr.extraer_receta({"prompt": json.dumps(g)})
check(rec["origen"] == "grafo" and rec["prompt"].startswith("a man"), rec)

# receta explicita (la app)
rec = rr.extraer_receta({"rafa_receta": json.dumps({"escena": "E", "prompt": "P"})})
check(rec["origen"] == "receta" and rec["prompt"] == "P", rec)

# PNG real con chunks
from PIL import Image, PngImagePlugin
png = os.path.join(REG_DIR, "x.png")
meta = PngImagePlugin.PngInfo()
meta.add_text("prompt", grafo(STUDIO_INPUTS)["prompt"])
Image.new("RGB", (8, 8)).save(png, pnginfo=meta)
rec = rr.receta_de_png(png)
check(rec["prompt"] == "PROMPT-A" and rec["archivo"] == "x.png", rec)

# ---------- prompt de vídeo para MiniMax H3 (v2, 25/12/2026) ----------
import numpy as np

check(rv.terminos_bloqueados("un chaval") == ["chaval"], "bloqueo ES")
check("young" in rv.terminos_bloqueados("young man"), "bloqueo EN")
check("chiquillo" in rv.terminos_bloqueados("ven aquí, chiquillo"), "chiquillo bloqueado")
check(rv.terminos_bloqueados("ven aquí, quiyo") == [], "quiyo no se bloquea")
check(rv.terminos_bloqueados("a woman with breasts") == ["breasts", "woman"], "femenino bloqueado en positivos")

# rejilla de H3 y tiempos
check([rv.fotogramas_h3(s) for s in (5, 10, 15, 20, 30)] == [124, 243, 362, 481, 719], "rejilla 17n+5")
check(rv.en_rejilla_abajo(130) == 124 and rv.en_rejilla_abajo(4) == 0, "rejilla hacia abajo")
check(rv.mmss(5.0) == "00:05.000" and rv.mmss(65.25) == "01:05.250", "mmss")
mu = rv.muestrear_clip(124, 24, 6)
check(len(mu) == 6 and mu[0] == (0, 0.0) and mu[-1][0] == 123, mu)

# negativo
neg = rv.montar_negativo("woman, extra arms")
check(neg.startswith("woman, extra arms, young") and neg.count("woman") == 1 and "new face" in neg, neg)

# plantillas
check(rv.plantilla(rv.I2V).startswith(rv.PRIMERA_LINEA_I2V), "plantilla I2V")
check(rv.plantilla(rv.REF2VA).startswith("prompt_h3 holds ONLY the details") and "body_swap: subject_definitions:" in rv.plantilla(rv.REF2VA),
      "plantilla Ref2VA: solo los detalles, dentro de la plantilla del autor")

BUENO = (rv.PRIMERA_LINEA_I2V + "\n\n"
         "integrated_multimodal_description: [Shot 1] Live-action, photorealistic, phone-camera look: a heavyset older man "
         "with a shaved head and a mustache sits naked on a sofa. He leans back and strokes his belly slowly, his chest "
         "rising with each breath. The camera holds a static shot. At 00:05.000, he looks at the camera and the heavyset "
         "older man (S1) whispers: <d>[Spanish] ¿Qué tá ehtá' hoy?… quiyo</d> His lips move with his words, and he keeps "
         "stroking his belly. " + rv.FRASE_ADULTOS + "\n"
         "overall_soundscape: Quiet living room ambience, his slow breathing.\n"
         "non_diegetic_music: N/A")
t, err, av = rv.validar_formato(BUENO, rv.I2V, 10.0, rv.MUSICA_NINGUNA, "", "fija")
check(t == BUENO and not err and not av, (err, av))

ROTO = ("overall_soundscape: Room tone.\n"
        "integrated_multimodal_description: [Shot 1] A man sits. At 00:12.000, (S2) says: <d>Hola\n"
        "non_diegetic_music: soft piano")
t, err, av = rv.validar_formato(ROTO, rv.I2V, 10.0, rv.MUSICA_NINGUNA, "", "")
check(t.startswith(rv.PRIMERA_LINEA_I2V + "\n\n"), t[:120])
check(any("out of order" in e for e in err), err)
check(any("Unbalanced" in e for e in err), err)
check(any("past the end" in e for e in err), err)
check(any("(S1), (S2)" in e for e in err), err)
check("non_diegetic_music: N/A" in t and any("Música quitada" in a for a in av), (t, av))
tr = rv._tramo(t, "integrated_multimodal_description")
check(t[tr[0]:tr[1]].rstrip().endswith(rv.FRASE_ADULTOS), t)

_, err2, _ = rv.validar_formato(rv.PRIMERA_LINEA_I2V + "\n\nintegrated_multimodal_description: [Shot 1] x <d>hola</d>. "
                                + rv.FRASE_ADULTOS + "\noverall_soundscape: x\nnon_diegetic_music: N/A", rv.I2V, 10.0)
check(any("language tag" in e for e in err2), err2)
_, err3, _ = rv.validar_formato("integrated_multimodal_description: [Shot 1] At 00:05.000, a. At 00:02.000, b. "
                                + rv.FRASE_ADULTOS + "\noverall_soundscape: x\nnon_diegetic_music: N/A", rv.T2V, 10.0)
check(any("increase" in e for e in err3), err3)
t4, _, av4 = rv.validar_formato("integrated_multimodal_description: [Shot 1] Two men kiss.\noverall_soundscape: x\n"
                                "non_diegetic_music: N/A", rv.T2V, 5.0, camara="fija")
check(("The camera holds a static shot. " + rv.FRASE_ADULTOS) in t4 and any("Cámara fija" in a for a in av4), t4)

VIG = ("subject_definitions: <Video 1> is the source video for the editing task. <Picture 1> is a frame of the target "
       "video from [Shot 1]. <Subject 1> is a heavyset older man as shown in <Picture 1>.\n"
       "summary: [video editing + audio reuse] The target video is an edited version of <Video 1>, with <Subject 1> "
       "replacing the performer.\n"
       "retention_analysis: <Video 1> (motion, camera and timing): fully_preserved.\n"
       "detailed_description: Live-action. [Shot 1] <Subject 1> rides slowly. " + rv.FRASE_ADULTOS + "\n"
       "overall_soundscape: The sound of <Video 1>.\n"
       "non_diegetic_music: N/A")
VIG_OK = VIG.replace(", with <Subject 1> replacing the performer", "")
_, err5, _ = rv.validar_formato(VIG, rv.VIGGLE, 5.17)
check(any("never give orders" in e and "replacing" in e for e in err5), err5)
_, err6, _ = rv.validar_formato(VIG_OK, rv.VIGGLE, 5.17)
check(not err6, err6)
t7, err7, av7 = rv.validar_formato(rv.plantilla_alis("Male, older man", "<Picture 1>"), rv.REF2VA, 5.17)
check(t7.startswith("body_swap: subject_definitions:") and not err7 and not av7, (err7, av7))  # la plantilla fija no se toca


def JH(prompt, guion="0-10 s: se recuesta y susurra.", **extra):
    d = {"accion_vista": "x", "personas": 1, "prompt_h3": prompt, "negative_extra": "", "guion": guion,
         "dialogos": [], "razonamiento": "ok"}
    d.update(extra)
    return json.dumps(d)


receta = rr.extraer_receta(grafo(STUDIO_INPUTS))


def run(replies, fake_cls=None, **over):
    fake = (fake_cls or base_t.FakeClient)(replies)
    rps.anthropic = types.SimpleNamespace(Anthropic=lambda api_key: fake)
    args = dict(modo=rv.I2V, peticion="", dialogo="", hablar=rv.SOLO_SONIDOS, acento=rv.SEGUN_FICHA, camara="fija",
                intensidad="media", nsfw="explicit", duracion_s=10.0, tiempos=rv.MARCAS_AUTO, musica=rv.MUSICA_NINGUNA,
                creatividad=0.7, seed=0, imagen=None, receta=json.dumps(receta), api_key="k",
                modelo_claude="claude-sonnet-4-6")
    args.update(over)
    return rv.RafaPromptVideo().generar(**args), fake


out, fake = run([JH(BUENO)])
p, neg, frames, guion, raz = out
check(p == BUENO and frames == 243 and guion.startswith("0-10") and "young" in neg, out)
regs = [json.loads(l) for l in open(os.path.join(REG_DIR, "prompt_video.jsonl"))]
check(regs[-1]["prompt_h3"] == p and regs[-1]["modo"] == rv.I2V, "registro de prompts")
check("Sin imagen conectada" in raz and "No hay perfil video/h3_10eros.md" in raz, raz)
sys_txt = fake.calls[0]["system"][0]["text"]
check("MiniMax H3" in sys_txt and "MODE: imagen a vídeo" in sys_txt and rv.PRIMERA_LINEA_I2V in sys_txt, sys_txt[:300])
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("243 frames" in pet and "every 5 seconds" in pet and "No words at all" in pet
      and "Rafa's original scene request" in pet, pet)
check("CHARACTERS" in pet and "Alfa" in pet and fake.calls[0]["max_tokens"] == rv.MAX_TOKENS, pet)

# formato roto -> vuelve a Claude una vez y se queda el bueno; si sigue roto, sale reparado con aviso
out, fake = run([JH(ROTO), JH(BUENO)])
check(len(fake.calls) == 2 and out[0] == BUENO, "reintento por formato")
check("out of order" in fake.calls[1]["messages"][-1]["content"], fake.calls[1]["messages"][-1]["content"])
out, fake = run([JH(ROTO), JH(ROTO)])
check("Formato sin arreglar" in out[4] and out[0].startswith(rv.PRIMERA_LINEA_I2V), out[4])

# bloqueo: «young» en la voz -> reintenta y luego falla; «niño» dentro de <d> se corrige al reintentar
young = BUENO.replace("the heavyset older man (S1) whispers", "the young-sounding man (S1) whispers")
try:
    run([JH(young), JH(young)])
    check(False, "debía bloquear")
except RuntimeError as e:
    check("bloqueado" in str(e), str(e))
nino = BUENO.replace("¿Qué tá ehtá' hoy?… quiyo", "ven, niño")
out, fake = run([JH(nino), JH(BUENO)])
check(len(fake.calls) == 2 and "niño" not in out[0], "reintento corrige")
try:
    run([JH(BUENO)], dialogo="hola chaval")
    check(False, "debía rechazar")
except ValueError:
    OK += 1
try:
    run([JH(BUENO)], modo=rv.T2V)
    check(False, "texto a vídeo sin petición")
except ValueError:
    OK += 1

# trigger nombrado -> aviso
out, _ = run([JH(BUENO.replace("a heavyset older man", "Alfa, a heavyset older man"))])
check("nombra «Alfa»" in out[4], out[4])

# rechazo de la API -> error claro
try:
    run([(JH(BUENO), "refusal")])
    check(False, "refusal")
except RuntimeError as e:
    check("no ha querido" in str(e), str(e))

# fallback del servidor en los 5.x, sin temperatura; si la API no lo admite, se reintenta sin él y se recuerda
out, fake = run([JH(BUENO)], modelo_claude="claude-sonnet-5-5")
k0 = fake.calls[0]
check(k0.get("extra_headers", {}).get("anthropic-beta") == rv.BETA_FALLBACK and k0["extra_body"]["fallbacks"] == "default"
      and "temperature" not in k0, list(k0))


class Rechaza(base_t.FakeClient):
    def create(self, **kw):
        if "extra_headers" in kw:
            self.calls.append(kw)
            raise Exception("Error 400: fallbacks is not supported for this model")
        return super().create(**kw)


out, fake = run([JH(BUENO)], fake_cls=Rechaza, modelo_claude="claude-sonnet-5-5")
check(len(fake.calls) == 2 and "extra_headers" not in fake.calls[1] and out[0] == BUENO, [list(c) for c in fake.calls])
check("claude-sonnet-5-5" in rv._SIN_FALLBACK, "recordado")
rv._SIN_FALLBACK.clear()

# voz y acento desde la ficha; el acento elegido manda; las frases de Rafa mandan sobre «hablar»
open(os.path.join(PERF, "personajes", "delta.md"), "w").write(
    "---\nid: delta\ntrigger: Delta\nclass: heavyset older man\nvoz: \"a deep voice\"\nacento: andaluz\n"
    "habla: \"de Huelva\"\n---\n# Delta\n")
rd = json.dumps({"escena": "x", "personajes": ["delta"]})
out, fake = run([JH(BUENO)], receta=rd)
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
# 27/12: la frase de voz lleva de dónde es su español (sin «from Spain», el andaluz de P2 sonó sudamericano)
check("voice phrase «a deep voice, with a strong Andalusian accent from southern Spain»" in pet and "de Huelva" in pet, pet)
out, fake = run([JH(BUENO)], receta=rd, acento=rv.CASTELLANO)
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("Castilian" in pet and "with a Castilian Spanish accent from Spain»" in pet, "acento forzado")
out, fake = run([JH(BUENO)], receta=rd, acento=rv.INGLES)
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("voice phrase «a deep voice»" in pet and "Spain" not in pet.split("voice phrase")[1][:60], "inglés sin acento de España")
out, fake = run([JH(BUENO)], dialogo="S1, susurrando: No pares", hablar=rv.SOLO_SONIDOS)
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("S1, susurrando: No pares" in pet and "No words at all" not in pet, pet)
out, fake = run([JH(BUENO)], hablar=rv.PROPONE)
check("Propose a few short lines" in fake.calls[0]["messages"][0]["content"][-1]["text"], "propone")

# 27/12: el nivel NSFW es un techo (Rafa); «continúa y escala» lo desarrolla
check(rv.MODELO_DEFECTO == "claude-opus-5-5", rv.MODELO_DEFECTO)
check("CEILING, not an order" in rv.SYSTEM_CORE and "never invent a new act" in rv.SYSTEM_CORE, "techo en el system")
out, fake = run([JH(BUENO)])
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("add no new act" in pet and "a ceiling and not an order" in pet and "CONTINUE AND ESCALATE" not in pet, pet)
check("LENGTH: the main field has about 101-222 words" in pet, "longitud pedida a 10 s")
out, fake = run([JH(BUENO)], peticion="Continúa y escala lo que está haciendo")
check("CONTINUE AND ESCALATE" in fake.calls[0]["messages"][0]["content"][-1]["text"], "salida para escalar")
out, fake = run([JH(BUENO)], peticion="continua y escala", nsfw="suggestive")
check("CONTINUE AND ESCALATE" not in fake.calls[0]["messages"][0]["content"][-1]["text"], "sin escalar fuera de explicit")
# lo que no cabe se deja fuera y se dice; los gemidos con su (S#); sin «jajaja» en las frases de Rafa
check("WHAT FITS" in rv.SYSTEM_CORE and "(S1) moans: <d>[Spanish] Mmm… ahh…</d>" in rv.SYSTEM_CORE
      and 'the line starts with "jajaja"' not in rv.SYSTEM_CORE and 'never add "jajaja"' in rv.SYSTEM_CORE, "system 27/12")
out, fake = run([JH(BUENO)])
check("he (S1) moans: <d>[Spanish] Mmm… ahh…</d>" in fake.calls[0]["messages"][0]["content"][-1]["text"], "ejemplo con (S1)")

# 27/12: un <d> sin su (S#) y una voz en off sin labios cerrados vuelven a Claude
SIN_S = BUENO.replace("the heavyset older man (S1) whispers", "the heavyset older man whispers")
_, e10, _ = rv.validar_formato(SIN_S, rv.I2V, 10.0, camara="fija")
check(any("speaker tag" in e for e in e10), e10)
OFF = BUENO.replace("the heavyset older man (S1) whispers:", "a man (S1) says in an off-screen voiceover:").replace(
    "His lips move with his words, and he keeps", "He keeps")
_, e11, _ = rv.validar_formato(OFF, rv.I2V, 10.0, camara="fija")
check(any("lips remain closed" in e for e in e11), e11)
_, e12, _ = rv.validar_formato(OFF.replace("He keeps", "His lips remain closed, and he keeps"), rv.I2V, 10.0, camara="fija")
check(not any("lips remain closed" in e for e in e12), e12)
out, fake = run([JH(SIN_S), JH(BUENO)])
check(len(fake.calls) == 2 and out[0] == BUENO and "speaker tag" in fake.calls[1]["messages"][-1]["content"], "reintento (S#)")

# 27/12: en clips de 7 s o menos el prompt largo vuelve a Claude; en los largos, solo aviso
relleno = " He breathes slowly and keeps looking at the camera with a calm, steady, warm expression." * 20
LARGO = BUENO.replace("The camera holds a static shot.", "The camera holds a static shot." + relleno)
LARGO5 = LARGO.replace("At 00:05.000, he", "Then he")
r5 = rv.postprocesar(json.loads(JH(LARGO5)), rv.I2V, [], [], 124 / 24, camara="fija")
check(any("main field has" in e for e in r5["errores"]), r5["errores"])
r10 = rv.postprocesar(json.loads(JH(LARGO)), rv.I2V, [], [], 243 / 24, camara="fija")
check(not any("main field has" in e for e in r10["errores"]) and any("Campo principal" in a for a in r10["avisos"]),
      (r10["errores"], r10["avisos"]))
# los diálogos que no caben en la duración avisan
FRASE = "Hola, guapo. ¿Qué tá ehtá' hoy? Ven aquí, que te ehtaba ehperando dehde hase un rato, quiyo, de verdad."
DIAL = BUENO.replace("At 00:05.000, he", "Then he").replace("¿Qué tá ehtá' hoy?… quiyo", FRASE)
r6 = rv.postprocesar(json.loads(JH(DIAL)), rv.I2V, [], [], 124 / 24, camara="fija")
check(any("Los diálogos suman" in a for a in r6["avisos"]), r6["avisos"])
r7 = rv.postprocesar(json.loads(JH(BUENO)), rv.I2V, [], [], 243 / 24, camara="fija")
check(not any("Los diálogos suman" in a for a in r7["avisos"]), r7["avisos"])

# imagen -> JPEG en el mensaje, antes del texto
out, fake = run([JH(BUENO)], imagen=np.zeros((1, 16, 16, 3), dtype="float32"))
c = fake.calls[0]["messages"][0]["content"]
check(c[0]["type"] == "image" and c[0]["source"]["media_type"] == "image/jpeg" and c[-1]["type"] == "text", "imagen")

# swap con Viggle: 6 fotogramas del clip y el pintado; fotogramas del clip; sonido, a quién y boca en la petición
clip = np.zeros((124, 48, 80, 3), dtype="float32")
ref = np.zeros((1, 64, 40, 3), dtype="float32")
out, fake = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=clip, fps=24.0, ref_1=ref, personajes="alfa", receta="",
                a_quien="el que está tumbado", boca="00:01.500")
c = fake.calls[0]["messages"][0]["content"]
check(len([x for x in c if x["type"] == "image"]) == 7 and out[2] == 124, out[2])
pet = c[-1]["text"]
check("<Picture 1> is the image shown after the frames" in pet and "kept: <Audio 1>" in pet and "MOUTH TIMINGS" in pet
      and "el que está tumbado" in pet and "frame at 00:05.125" in pet, pet)
check("MODE: swap con Viggle" in fake.calls[0]["system"][0]["text"], "system Viggle")
try:
    run([JH(VIG_OK)], modo=rv.VIGGLE, receta="")
    check(False, "swap sin clip")
except ValueError:
    OK += 1
out, _ = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=np.zeros((130, 48, 80, 3), dtype="float32"), fps=30.0,
             personajes="alfa", receta="")
check(out[2] == 124 and "130 fotogramas" in out[4] and "30 fps" in out[4], out[4])
# Ref2VA: Claude escribe solo los detalles y el código los mete en la plantilla fija del autor (revisor, 25/12)
DET = "Male, older man, very heavyset obese build, huge round hairy belly, shaved head, thick gray mustache, completely naked"
out, fake = run([JH(DET + ".")], modo=rv.REF2VA, clip_guia=clip, ref_1=ref, ref_2=ref, ref_3=ref, ref_4=ref,
                personajes="alfa", receta="", a_quien="el del sillón")
check(out[0] == rv.plantilla_alis(DET, rv.fotos_alis(4)) and "Formato sin arreglar" not in out[4], out[0][:160])
check("four views of the same man" in out[0] and out[0].endswith(rv.FRASE_ADULTOS) and "\n" not in out[0], out[0][-120:])
check("<Picture 1> to <Picture 4>" in fake.calls[0]["messages"][0]["content"][-1]["text"], "vistas en la petición")
out, _ = run([JH(rv.plantilla_alis(DET, "<Picture 1>"))], modo=rv.REF2VA, clip_guia=clip, ref_1=ref, personajes="alfa",
             receta="")
check(out[0] == rv.plantilla_alis(DET, "<Picture 1>") and "plantilla entera" in out[4], out[4])
try:
    run([JH(DET)], modo=rv.REF2VA, clip_guia=clip, personajes="alfa", receta="")
    check(False, "Ref2VA sin vistas")
except ValueError:
    OK += 1
# en el swap no se piden cámara ni intensidad, ni se inserta la cámara fija; a quién se cambia, bien dicho
out, fake = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=clip, ref_1=ref, personajes="alfa", receta="", camara="fija",
                a_quien="el tumbado")
pet = fake.calls[0]["messages"][0]["content"][-1]["text"]
check("CAMERA AND MOTION: exactly as in the clip" in pet and "INTENSITY" not in pet and "static shot" not in out[0]
      and "WHICH MAN OF THE CLIP IS REPLACED" in pet and "el tumbado" in pet, pet)
out, fake = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=clip, personajes="alfa", receta="")
check("NO PICTURES" in fake.calls[0]["messages"][0]["content"][-1]["text"], "Viggle sin pintado")
# los fotogramas del clip llevan los segundos de la línea de 24 fps aunque el clip vaya a 30
out, fake = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=clip, fps=30.0, ref_1=ref, personajes="alfa", receta="")
check("frame at 00:05.125" in fake.calls[0]["messages"][0]["content"][-1]["text"], "segundos a 24 fps")
# los gemidos dentro de <d> llevan su etiqueta en los ejemplos
check("<d>[Spanish] Mmm… ahh…</d>" in rv.SYSTEM_CORE and "respell those same words" in rv.SYSTEM_CORE, "ejemplos con etiqueta")

# perfiles de video/ desde .md; un perfil de otro modo avisa
os.makedirs(os.path.join(PERF, "video"), exist_ok=True)
open(os.path.join(PERF, "video", "h3_10eros.md"), "w").write(
    "---\nnombre: H3 perfil\nmodo: [imagen a vídeo, texto a vídeo]\n---\nREGLAS DEL PERFIL\n## Historial\n- nada\n")
out, fake = run([JH(BUENO)])
s = fake.calls[0]["system"][0]["text"]
check("REGLAS DEL PERFIL" in s and "Historial" not in s and "H3 perfil" in s, s[-300:])
out, _ = run([JH(VIG_OK)], modo=rv.VIGGLE, clip_guia=clip, personajes="alfa", receta="", perfil_video="h3_10eros")
check("no para «swap con Viggle»" in out[4], out[4])

# entradas: los valores por defecto que eligió Rafa (25/12) y las salidas
it = rv.RafaPromptVideo.INPUT_TYPES()
req, opt = it["required"], it["optional"]
check(req["hablar"][1]["default"] == rv.SOLO_SONIDOS and req["acento"][1]["default"] == rv.SEGUN_FICHA
      and req["musica"][1]["default"] == rv.MUSICA_NINGUNA and opt["audio_clip"][1]["default"] == rv.CONSERVAR,
      "defectos de Rafa")
check(opt["perfil_video"][0][0] == rv.AUTO and "h3_10eros" in opt["perfil_video"][0], opt["perfil_video"][0])
check(rv.RafaPromptVideo.RETURN_NAMES == ("prompt_h3", "negativo", "fotogramas", "guion", "razonamiento"), "salidas")

# primer y último fotograma (FL2VA) y solo el último (L2VA), con la primera línea exacta de la guía
check(rv.submodo(1, None) == rv.I2VA and rv.submodo(1, 1) == rv.FL2VA and rv.submodo(None, 1) == rv.L2VA, "submodos")
FL = rv.primera_linea(rv.FL2VA, 243 / 24)
check(FL.endswith("Picture 2 (from Shot 1) aligns with the 10.12-second mark of the target video."), FL)  # 243/24 = 10,125 → «10.12» (formato .2f)
cuerpo = BUENO[len(rv.PRIMERA_LINEA_I2V):]
t8, _, av8 = rv.validar_formato(rv.PRIMERA_LINEA_I2V + cuerpo, rv.I2V, 243 / 24, sub=rv.FL2VA)
check(t8.startswith(FL + "\n\n") and any("Primera línea" in a for a in av8), t8[:200])
t9, _, _ = rv.validar_formato(cuerpo.replace("[Shot 1]", "[Shot 1]") + " [Shot 2] At 00:06.000, the camera cuts to him.",
                              rv.I2V, 10.0, sub=rv.L2VA, camara="")
check(t9.startswith(rv.primera_linea(rv.L2VA, 10.0, 2)), t9[:160])
img2 = np.zeros((1, 16, 16, 3), dtype="float32")
out, fake = run([JH(BUENO)], imagen=img2, imagen_final=img2)
c = fake.calls[0]["messages"][0]["content"]
check(len([x for x in c if x["type"] == "image"]) == 2 and out[0].startswith(FL) and "FL2VA" in out[4], out[0][:120])
check("(FL2VA)" in fake.calls[0]["system"][0]["text"] and "Picture 2" in c[-1]["text"], "FL2VA en el system")
out, fake = run([JH(BUENO)], imagen_final=img2)
check(out[0].startswith(rv.primera_linea(rv.L2VA, 243 / 24)) and "LAST frame" in fake.calls[0]["messages"][0]["content"][-1]["text"],
      out[0][:120])

# 27/12: reutilizar el último prompt sin llamar a la API, independiente de la Puerta
it = rv.RafaPromptVideo.INPUT_TYPES()
check(list(it["optional"])[-1] == "reutilizar" and it["optional"]["reutilizar"][1]["default"] == rv.NO_REUTILIZAR
      and it["hidden"] == {"grafo": "PROMPT", "uid": "UNIQUE_ID"}, "reutilizar al final y entradas ocultas")


def grafo_con_puerta(modo_puerta, aprobado, uid="6"):
    return {uid: {"class_type": "RafaPromptVideo", "inputs": {}},
            "9": {"class_type": "PromptApprovalGate",
                  "inputs": {"prompt": [uid, 0], "mode": modo_puerta, "approved_text": aprobado}}}


check(rv.puerta_de(grafo_con_puerta("revisar y editar", "X"), "6") == ("revisar y editar", "X"), "puerta_de")
check(rv.puerta_de(grafo_con_puerta("revisar y editar", "X"), "7") == ("", ""), "puerta de otro nodo")
check(rv.puerta_de(None, "6") == ("", ""), "sin grafo")
rv.RafaPromptVideo._ULTIMO.clear()
# 1) una pasada normal guarda la salida del nodo
out, fake = run([JH(BUENO)], uid="6", grafo=grafo_con_puerta("revisar y editar", ""))
check(len(fake.calls) == 1 and rv.RafaPromptVideo._ULTIMO["6"]["prompt_h3"] == BUENO
      and rv.RafaPromptVideo._ULTIMO["6"]["fotogramas"] == 243, "guarda la última salida")
regs = [json.loads(l) for l in open(os.path.join(REG_DIR, "prompt_video.jsonl"))]
check(regs[-1]["fotogramas"] == 243, "registro con fotogramas")
# 2) reutilizar con la Puerta guardando el texto retocado: sale el retocado, sin API
RETOCADO = BUENO.replace("strokes his belly slowly", "strokes his chest slowly")
out, fake = run([], uid="6", grafo=grafo_con_puerta("seguir sin parar (prompt nuevo)", RETOCADO),
                reutilizar=rv.SI_REUTILIZAR)
check(len(fake.calls) == 0 and out[0] == RETOCADO and out[2] == 243 and "no corresponde" in out[3]
      and "no llama a la API" in out[4], out)
# 3) reutilizar sin texto en la Puerta: la última salida del nodo, con su guion
out, fake = run([], uid="6", grafo=grafo_con_puerta("revisar y editar", ""), reutilizar=rv.SI_REUTILIZAR)
check(len(fake.calls) == 0 and out[0] == BUENO and out[3].startswith("0-10"), out[3])
# 4) otra duración: aviso de que los tiempos no se ajustan
out, fake = run([], uid="6", reutilizar=rv.SI_REUTILIZAR, duracion_s=5.0)
check(out[2] == 124 and "no se ajustan" in out[4], out[4])
# 5) la Puerta en producción: el nodo no llama a la API aunque «reutilizar» esté en «no»
out, fake = run([JH(BUENO)], uid="6", grafo=grafo_con_puerta("produccion (bucle)", RETOCADO))
check(len(fake.calls) == 0 and out[0] == RETOCADO and "produccion (bucle)" in out[4], out[4])
# 6) tras reiniciar ComfyUI (memoria vacía), del registro
rv.RafaPromptVideo._ULTIMO.clear()
out, fake = run([], uid="6", reutilizar=rv.SI_REUTILIZAR)
check(len(fake.calls) == 0 and out[0] == regs[-1]["prompt_h3"], "del registro")
# 7) nada que reutilizar
os.rename(os.path.join(REG_DIR, "prompt_video.jsonl"), os.path.join(REG_DIR, "prompt_video.jsonl.bak"))
try:
    run([], uid="6", reutilizar=rv.SI_REUTILIZAR)
    check(False, "debía fallar sin prompt anterior")
except ValueError as e:
    check("No hay ningún prompt anterior" in str(e), str(e))
os.rename(os.path.join(REG_DIR, "prompt_video.jsonl.bak"), os.path.join(REG_DIR, "prompt_video.jsonl"))
# 8) un reutilizado con términos prohibidos no sale
try:
    run([], uid="6", grafo=grafo_con_puerta("seguir sin parar (prompt nuevo)", BUENO.replace("older man", "young man")),
        reutilizar=rv.SI_REUTILIZAR)
    check(False, "debía bloquear")
except RuntimeError as e:
    check("bloqueado" in str(e), str(e))
# 9) la caché de ComfyUI se entera si retocas el texto guardado en la Puerta
h1 = rv.RafaPromptVideo.IS_CHANGED(reutilizar=rv.SI_REUTILIZAR, grafo=grafo_con_puerta("revisar y editar", "A"), uid="6")
h2 = rv.RafaPromptVideo.IS_CHANGED(reutilizar=rv.SI_REUTILIZAR, grafo=grafo_con_puerta("revisar y editar", "B"), uid="6")
h3 = rv.RafaPromptVideo.IS_CHANGED(reutilizar=rv.NO_REUTILIZAR, grafo=grafo_con_puerta("revisar y editar", "A"), uid="6")
h4 = rv.RafaPromptVideo.IS_CHANGED(reutilizar=rv.NO_REUTILIZAR, grafo=grafo_con_puerta("revisar y editar", "B"), uid="6")
check(h1 != h2 and h3 == h4, "IS_CHANGED con reutilizar")

# Prompt Studio registra la receta al generar
before = sum(1 for _ in open(REG))
base_t.run_node([base_t.J("[P1] lying on a bed.")])
lines = open(REG).read().strip().splitlines()
check(len(lines) == before + 1 and json.loads(lines[-1])["nodo"] == "RafaPromptStudio", "registro Studio")

print(f"OK {OK}")
