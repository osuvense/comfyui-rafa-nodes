# -*- coding: utf-8 -*-
"""Tests locales de los nodos del swap pintado (rafa_swap_pintado.py), sin ComfyUI.
Con las frases que escribió el VLM en la tanda t3 (27-28/12/2026) tienen que salir, letra a letra, los prompts de t3.
Uso:  python3 tests/test_swap_pintado.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import rafa_swap_pintado as sp  # noqa: E402

OK = 0


def check(cond, msg):
    global OK
    if not cond:
        raise AssertionError(msg)
    OK += 1


def falla(fn, *args, contiene="", **kw):
    """fn(*args) tiene que dar ValueError y su mensaje contener «contiene»."""
    try:
        fn(*args, **kw)
    except ValueError as e:
        check(contiene in str(e), "el mensaje no dice «%s»: %s" % (contiene, e))
        return str(e)
    raise AssertionError("debía fallar: %s %r" % (getattr(fn, "__name__", fn), args))


# ---------------------------------------------------------------- lo de t3
# Las frases del VLM de t3, como las guardó post_frase (prueba_20261224_swap_sin_sesgo/registros/frase_t3.json)
FRASES_T3 = {
    "solo": dict(quien="the large man reclining on a white fur-covered couch",
                 accion="reclines on a couch with one arm extended",
                 cabeza="his head is tilted back slightly with eyes closed",
                 cuerpo="his torso, arms, legs, and genitals are visible without clothes"),
    "c0680": dict(quien="the older man lying face down on a massage table",
                  accion="receives a massage on his back and shoulders",
                  cabeza="his head is turned to the side, looking toward the camera",
                  cuerpo="his back, shoulders, and arms are visible without clothes"),
    "dad": dict(quien="the overweight man lying on his back on a bed",
                accion="lies on his back with his legs spread apart",
                cabeza="his head is tilted back with his eyes closed",
                cuerpo="his torso, arms, and legs are visible without clothes, and his genitals are visible"),
}
ORIENTACION_T3 = {"solo": "horizontal", "c0680": "horizontal", "dad": "vertical"}
# La boca de dad en t3: boca_t3.json = [[1.625, "opens"], [2.708, "closes"], [4.792, "opens"]]
BOCA_T3 = {"dad": "1.625 abre, 2.708 cierra, 4.792 abre"}
BOCA_T3_LISTA = [[1.625, "opens"], [2.708, "closes"], [4.792, "opens"]]

# Los prompts de los pintados de t3: plan.prompt_pintado_t3 (prueba_20261224_swap_sin_sesgo/plan.py:635) con esas frases,
# calculados el 31/12/2026 con el código de la tanda (los grafos de pintado guardados llevan «<frase VLM>» en su lugar)
PINTADO_T3 = {
    "solo": (
        "Frypex, a naked heavyset older man with a shaved head and a thick gray mustache reclines on a couch "
        "with one arm extended. His head is tilted back slightly with eyes closed. His torso, arms, legs, and "
        "genitals are visible without clothes. He is wearing nothing at all. Natural skin tones, sharp focus, "
        "same lighting and camera angle as the room. All the people in the scene are adult men."),
    "c0680": (
        "Frypex, a naked heavyset older man with a shaved head and a thick gray mustache receives a massage on "
        "his back and shoulders. His head is turned to the side, looking toward the camera. His back, shoulders, "
        "and arms are visible without clothes. He is wearing nothing at all. Natural skin tones, sharp focus, "
        "same lighting and camera angle as the room. All the people in the scene are adult men."),
    "dad": (
        "Frypex, a naked heavyset older man with a shaved head and a thick gray mustache lies on his back with "
        "his legs spread apart. His head is tilted back with his eyes closed. His torso, arms, and legs are "
        "visible without clothes, and his genitals are visible. He is wearing nothing at all. Natural skin "
        "tones, sharp focus, same lighting and camera angle as the room. All the people in the scene are adult "
        "men."),
}

# Los prompts de Viggle que salieron: el «prompt» de RemakeConditioning de los grafos de VP de t3
# (exacto_t3_vp_<clip>_s42.api.json; los de VBk y VBl llevan el mismo). En dad la boca va dos veces: así se mandó.
VIGGLE_T3 = {
    "solo": (
        "subject_definitions: <Subject 1> is Frypex, a naked heavyset older man with a shaved head and a thick "
        "gray mustache, as shown in <Picture 1>, a repainted frame of <Video 1>. <Video 1> is the source video "
        "being edited; its camera, room, lighting, other people and timing are the fixed structure of the target "
        "video.\n"
        "summary: [video editing] The target video is <Video 1> with its main performer shown as <Subject 1>, "
        "frame for frame, with the same camera, room, lighting and timing.\n"
        "retention_analysis: <Video 1> (camera, room, lighting, other people, timing): fully_preserved. The main "
        "performer of <Video 1>: partially_preserved, body position, pose, movement and timing are kept exactly "
        "and the whole appearance is that of <Subject 1>.\n"
        "detailed_description: [Shot 1] From 00:00, <Subject 1> reclines on a couch with one arm extended, "
        "exactly as in <Video 1>. He is completely naked; his face, shaved head, mustache, body and skin stay "
        "those of <Picture 1> in every frame. All the people in the scene are adult men.\n"
        "overall_soundscape: The original sound of <Video 1>.\n"
        "non_diegetic_music: None."),
    "c0680": (
        "subject_definitions: <Subject 1> is Frypex, a naked heavyset older man with a shaved head and a thick "
        "gray mustache, as shown in <Picture 1>, a repainted frame of <Video 1>. <Video 1> is the source video "
        "being edited; its camera, room, lighting, other people and timing are the fixed structure of the target "
        "video.\n"
        "summary: [video editing] The target video is <Video 1> with its main performer shown as <Subject 1>, "
        "frame for frame, with the same camera, room, lighting and timing.\n"
        "retention_analysis: <Video 1> (camera, room, lighting, other people, timing): fully_preserved. The main "
        "performer of <Video 1>: partially_preserved, body position, pose, movement and timing are kept exactly "
        "and the whole appearance is that of <Subject 1>.\n"
        "detailed_description: [Shot 1] From 00:00, <Subject 1> receives a massage on his back and shoulders, "
        "exactly as in <Video 1>. He is completely naked; his face, shaved head, mustache, body and skin stay "
        "those of <Picture 1> in every frame. All the people in the scene are adult men.\n"
        "overall_soundscape: The original sound of <Video 1>.\n"
        "non_diegetic_music: None."),
    "dad": (
        "subject_definitions: <Subject 1> is Frypex, a naked heavyset older man with a shaved head and a thick "
        "gray mustache, as shown in <Picture 1>, a repainted frame of <Video 1>. <Video 1> is the source video "
        "being edited; its camera, room, lighting, other people and timing are the fixed structure of the target "
        "video.\n"
        "summary: [video editing] The target video is <Video 1> with its main performer shown as <Subject 1>, "
        "frame for frame, with the same camera, room, lighting and timing.\n"
        "retention_analysis: <Video 1> (camera, room, lighting, other people, timing): fully_preserved. The main "
        "performer of <Video 1>: partially_preserved, body position, pose, movement and timing are kept exactly "
        "and the whole appearance is that of <Subject 1>.\n"
        "detailed_description: [Shot 1] From 00:00, <Subject 1> lies on his back with his legs spread apart, "
        "exactly as in <Video 1>. He is completely naked; his face, shaved head, mustache, body and skin stay "
        "those of <Picture 1> in every frame. <Subject 1> opens his mouth only at about 00:01.625. <Subject 1> "
        "closes his mouth only at about 00:02.708. <Subject 1> opens his mouth only at about 00:04.792. <Subject "
        "1> opens his mouth only at about 00:01.625. <Subject 1> closes his mouth only at about 00:02.708. "
        "<Subject 1> opens his mouth only at about 00:04.792. All the people in the scene are adult men.\n"
        "overall_soundscape: The original sound of <Video 1>.\n"
        "non_diegetic_music: None."),
}

# La instrucción del VLM de t3 (prueba_20261224_swap_sin_sesgo/quien.py:51-60)
INSTRUCCION_T3 = (
    "The first picture is a close crop around the man who will be replaced; the other three pictures are "
    "frames from the start, the middle and the end of the video. Describe only that man, in plain English, "
    "with exactly four lines, each one starting with its label and a colon, and nothing else (no "
    "introduction, no bullet points, no extra lines):\n"
    "quien: at most 12 words, in the form \"the <distinguishing trait> man <posture and place in the frame>\", "
    "for example \"the dark-haired tattooed man standing beside a window on the right\".\n"
    "accion: a verb phrase without a subject, starting with a third-person present verb, for example \"walks "
    "slowly across a sunlit kitchen carrying a towel over one shoulder\".\n"
    "cabeza: how his head is held and where he is looking.\n"
    "cuerpo: which parts of his body are visible without clothes, and whether his genitals are visible.")

ADULTOS = "All the people in the scene are adult men."
FRASE = sp.RafaFraseSwap()
PROMPTS = sp.RafaPromptsSwapPintado()


def respuesta(f, etiquetas=("quien", "accion", "cabeza", "cuerpo")):
    """Las cuatro líneas tal como las escribe el VLM."""
    return "\n".join("%s: %s" % (e, f[k]) for e, k in zip(etiquetas, ("quien", "accion", "cabeza", "cuerpo")))


def prompts(frase, clip="solo", **kw):
    kw.setdefault("orientacion", ORIENTACION_T3[clip])
    return PROMPTS.generar(frase, kw.pop("personaje", "frypex"), **kw)


def detailed(prompt):
    return [l for l in prompt.split("\n") if l.startswith("detailed_description:")][0]


# ---------------------------------------------------------------- pruebas
def test_instruccion():
    check(sp.RafaInstruccionFraseSwap.INPUT_TYPES() == {"required": {}}, "la instrucción no lleva entradas")
    check(sp.RafaInstruccionFraseSwap().sacar() == (INSTRUCCION_T3,), "la instrucción no es la de t3")


def test_t3_letra_a_letra():
    for clip, f in FRASES_T3.items():
        frase, accion, cabeza, cuerpo, informe = FRASE.leer(respuesta(f))
        check(frase == respuesta(f) and (accion, cabeza, cuerpo) == (f["accion"], f["cabeza"], f["cuerpo"]),
              "%s: la frase cambia al leerla" % clip)
        check("válida" in informe and "vetadas" not in informe, "%s: informe %r" % (clip, informe))
        pintado, viggle, informe = prompts(frase, clip, boca=BOCA_T3.get(clip, ""))
        check(pintado == PINTADO_T3[clip], "%s: el prompt del pintado no es el de t3:\n%s" % (clip, pintado))
        check(viggle == VIGGLE_T3[clip], "%s: el prompt de Viggle no es el de t3:\n%s" % (clip, viggle))
        # la orientación no cambia el texto (dad, vertical, llevó en t3 la misma plantilla)
        otra = "horizontal" if ORIENTACION_T3[clip] == "vertical" else "vertical"
        check(prompts(frase, clip, orientacion=otra, boca=BOCA_T3.get(clip, ""))[:2] == (pintado, viggle),
              "%s: la orientación cambia el texto" % clip)


def test_respuesta_con_formato():
    """Viñetas, negritas, tildes, etiquetas en inglés, punto final y mayúscula: mismos prompts que t3."""
    f = FRASES_T3["solo"]
    texto = ("Here is the description:\r\n**Quién:** %s.\r\n- **Acción:** %s.\r\n* head: %s\r\n• Cuerpo: %s."
             % (f["quien"], f["accion"][:1].upper() + f["accion"][1:], f["cabeza"], f["cuerpo"]))
    frase, accion, _, _, _ = FRASE.leer(texto)
    check(accion == "Reclines on a couch with one arm extended", "acción con formato: %r" % accion)
    pintado, viggle, _ = prompts(frase, "solo")
    check(pintado == PINTADO_T3["solo"] and viggle == VIGGLE_T3["solo"], "con formato no salen los prompts de t3")
    # el sujeto delante de la acción se quita, como en t3 («The man in the white armchair strokes himself»)
    g = dict(f, accion="The man in the white armchair strokes himself")
    check(prompts(FRASE.leer(respuesta(g))[0])[0].startswith(sp.FX_FRYPEX + " strokes himself. "), "sujeto delante")


def test_validacion_acepta_y_limpia():
    f = FRASES_T3["c0680"]
    # palabras vetadas: se quitan, como en t3, y el informe lo dice
    g = dict(f, quien="the young-looking older man lying face down on a massage table",
             cabeza="his head is turned to the side, apparent age 50, looking toward the camera")
    frase, _, cabeza, _, informe = FRASE.leer(respuesta(g))
    check(sp.PROHIBIDAS_PROMPT.search(frase) is None, "quedan palabras vetadas: %r" % frase)
    check(cabeza == "his head is turned to the side, looking toward the camera", "cabeza limpia: %r" % cabeza)
    check(frase == respuesta(f), "limpia, tiene que quedar la de t3 (sin «-looking» suelto): %r" % frase)
    # una vetada al final de una línea, o «apparent age» sin coma detrás, no se come la línea siguiente
    g = dict(f, quien="the older man lying face down on a massage table, apparent age 60", accion=f["accion"] + " young")
    check(FRASE.leer(respuesta(g))[0] == respuesta(f), "la limpieza cruza de una línea a otra")
    check("young" in informe and "apparent age" in informe, "el informe no dice lo quitado: %r" % informe)
    check(prompts(frase, "c0680")[:2] == (PINTADO_T3["c0680"], VIGGLE_T3["c0680"]), "limpia no da los de t3")
    # «quien» de más de 12 palabras se recorta
    g = dict(f, quien="the older man lying face down on a massage table in the middle of a warm bright room")
    frase, _, _, _, informe = FRASE.leer(respuesta(g))
    check(frase.splitlines()[0] == "quien: the older man lying face down on a massage table in the", "quien: %r" % frase)
    check("12 palabras" in informe, "informe del recorte")


def test_validacion_rechaza():
    f = FRASES_T3["dad"]
    falla(FRASE.leer, "", contiene="no ha devuelto texto")
    falla(FRASE.leer, "  \n ", contiene="no ha devuelto texto")
    e = falla(FRASE.leer, "I'm sorry, but I can't help with that.", contiene="falta «accion:», la única línea imprescindible")
    check("Tampoco trae «quien:», «cabeza:», «cuerpo:»." in e, "el error no dice qué más falta: %s" % e)
    # solo «accion» es imprescindible, como en t3 (_accion_t3); sin las otras tres sigue, con aviso (test_frase_solo_accion)
    falla(FRASE.leer, "\n".join("%s: %s" % (k, v) for k, v in f.items() if k != "accion"), contiene="falta «accion:»")
    falla(FRASE.leer, respuesta(dict(f, accion="")), contiene="falta «accion:»")
    # la acción que copia un ejemplo de la instrucción no vale (t3 la anulaba)
    falla(FRASE.leer, respuesta(dict(f, accion="walks slowly across a sunlit kitchen carrying a towel over one shoulder")),
          contiene="copia el ejemplo")
    falla(FRASE.leer, respuesta(dict(f, quien="the dark-haired tattooed man standing beside a window on the right")),
          contiene="copia el ejemplo")
    # una línea hecha solo de palabras vetadas se queda vacía: no sirve
    falla(FRASE.leer, respuesta(dict(f, accion="youthful")),
          contiene="«accion:» se ha quedado vacía al quitar las palabras vetadas (youthful), y es la única")
    # el nodo de prompts no limpia: si la frase (escrita a mano) trae una palabra vetada, para; también las de menores de
    # «swap automático», que la Frase del swap cambia por «adult»
    falla(prompts, respuesta(dict(f, accion="lies on a young man's bed")), "dad", contiene="palabra prohibida")
    falla(prompts, respuesta(dict(f, cuerpo="his youthful chest is visible")), "dad", contiene="«youthful»")
    falla(prompts, respuesta(dict(f, accion="lies on his back next to a Teen")), "dad", contiene="«Teen»")
    falla(prompts, respuesta(dict(f, cuerpo="his boyish chest is visible")), "dad", contiene="«boyish»")
    falla(prompts, "lies on his back", contiene="no trae «accion»")
    falla(prompts, respuesta(f), personaje="otro", contiene="personaje desconocido")
    falla(prompts, respuesta(f), orientacion="cuadrada", contiene="orientación desconocida")


def test_adultos():
    for clip, f in FRASES_T3.items():
        for boca in ("", "1.625 abre, 2.708 cierra"):
            pintado, viggle, _ = prompts(respuesta(f), clip, boca=boca)
            check(pintado.endswith(ADULTOS), "%s: el pintado no acaba en la frase de adultos" % clip)
            # Viggle: seis secciones; la frase de adultos cierra la principal (detailed_description), como en t3
            check(viggle.count(ADULTOS) == 1 and detailed(viggle).endswith(ADULTOS), "%s: Viggle sin adultos" % clip)
            check(viggle.endswith("\nnon_diegetic_music: None."), "%s: Viggle no acaba en la música" % clip)
    # con una frase mínima (solo «accion»), también; sin cabeza ni cuerpo el pintado va sin esas oraciones, como en t3
    pintado, _, informe = prompts("accion: lies on his back")
    check(pintado == sp.FX_FRYPEX + " lies on his back. He is wearing nothing at all. Natural skin tones, sharp focus, "
          "same lighting and camera angle as the room. " + ADULTOS, "pintado mínimo: %r" % pintado)
    check("Sin «cabeza» ni «cuerpo»" in informe, "informe mínimo: %r" % informe)


def test_boca_vacia_no_anade_nada():
    f = FRASES_T3["dad"]
    sin_boca = VIGGLE_T3["solo"].replace(FRASES_T3["solo"]["accion"], f["accion"])
    for boca in ("", "   \n  ", None):
        kw = {} if boca is None else {"boca": boca}
        pintado, viggle, informe = prompts(respuesta(f), "dad", **kw)
        check(viggle == sin_boca and "mouth" not in viggle, "la boca vacía añade algo: %r" % boca)
        check(pintado == PINTADO_T3["dad"], "la boca toca el pintado")
        check("Boca: vacía" in informe, "informe sin boca")
    # con boca, el pintado tampoco cambia
    check(prompts(respuesta(f), "dad", boca=BOCA_T3["dad"])[0] == PINTADO_T3["dad"], "la boca cambia el pintado")


def test_boca_formatos():
    f = respuesta(FRASES_T3["dad"])
    for boca in ("1.625 abre, 2.708 cierra, 4.792 abre",
                 "abre 00:01.625\ncierra 00:02.708\nabre 00:04.792",
                 "[[1.625, \"opens\"], [2.708, \"closes\"], [4.792, \"opens\"]]",
                 "1,625 abre; 2,708 cierra; 4,792 abre",
                 "00:01.625 opens, 00:02.708 closes, 00:04.792 opens",
                 "a los 1.625 s abre la boca, a los 2.708 la cierra y a los 4.792 la abre"):
        check(sp.leer_boca(boca) == BOCA_T3_LISTA, "boca mal leída: %r → %r" % (boca, sp.leer_boca(boca)))
        _, viggle, informe = prompts(f, "dad", boca=boca)
        check(viggle == VIGGLE_T3["dad"], "boca %r: no sale el prompt de t3" % boca)
        check("00:01.625 abre, 00:02.708 cierra, 00:04.792 abre" in informe and "dos veces" in informe, informe)
    check(sp.leer_boca("1.6, 4.8") == [[1.6, "opens"], [4.8, "opens"]], "sin verbo = abre")
    check(sp.leer_boca("6 abre", fotogramas=200) == [[6.0, "opens"]], "6 s caben en 200 fotogramas")


def test_boca_errores():
    f = respuesta(FRASES_T3["dad"])
    falla(prompts, f, "dad", boca="abre y cierra", contiene="no hay ningún tiempo")
    falla(prompts, f, "dad", boca="2.708 cierra, 1.625 abre", contiene="en orden")
    falla(prompts, f, "dad", boca="6 abre", contiene="fuera del clip")        # 124 fotogramas a 24 fps = 5,167 s
    falla(prompts, f, "dad", boca="625 abre", contiene="fuera del clip")
    falla(prompts, f, "dad", boca="1.625 abre", fotogramas=24, contiene="fuera del clip")


# ---------------------------------------------------------------- arreglos de la revisión del 31/12 (hallazgos 1 y 8)
def _oracion(s):
    return s[:1].upper() + s[1:] + "."


def test_frase_solo_accion():
    """Hallazgo 1: como en t3, solo «accion» es imprescindible (post_frase seguía sin las otras; solo paraba _accion_t3).
    Sin «quien», «cabeza» o «cuerpo» (sin la línea, con la línea vacía o vacía al quitar lo vetado) la frase sigue, con
    aviso, y los prompts salen como los montaba t3: el pintado sin esas oraciones y Viggle igual (solo usa la acción)."""
    import itertools
    for clip, f in FRASES_T3.items():
        for n in (1, 2, 3):
            for faltan in itertools.combinations(("quien", "cabeza", "cuerpo"), n):
                for modo in ("sin línea", "vacía", "vetada"):
                    g = dict(f, **{k: "" for k in faltan})
                    vlm = dict(g, **{k: "apparent age 50" for k in faltan}) if modo == "vetada" else g
                    texto = "\n".join("%s: %s" % (k, vlm[k]) for k in sp.LINEAS
                                      if not (k in faltan and modo == "sin línea"))
                    frase, accion, cabeza, cuerpo, informe = FRASE.leer(texto)
                    donde = "%s, sin %s (%s)" % (clip, "/".join(faltan), modo)
                    check(frase == "\n".join(("%s: %s" % (k, g[k])).rstrip() for k in sp.LINEAS), "%s: %r" % (donde, frase))
                    check((accion, cabeza, cuerpo) == (g["accion"], g["cabeza"], g["cuerpo"]), donde)
                    check("trae «accion», la única imprescindible" in informe, "%s: informe %r" % (donde, informe))
                    for k in faltan:
                        aviso = ("«%s:» se ha quedado vacía al quitar las palabras vetadas (apparent age): " % k
                                 if modo == "vetada" else "Falta «%s:»: " % k)
                        check(aviso in informe, "%s: el informe no avisa de «%s»: %r" % (donde, k, informe))
                    check(("se ha quedado vacía" in informe) == (modo == "vetada"), "%s: %r" % (donde, informe))
                    pintado, viggle, inf_p = prompts(frase, clip, boca=BOCA_T3.get(clip, ""))
                    esperado = PINTADO_T3[clip]
                    for k in ("cabeza", "cuerpo"):
                        if k in faltan:
                            check(esperado.count(" " + _oracion(f[k])) == 1, "%s: la oración de %s" % (donde, k))
                            esperado = esperado.replace(" " + _oracion(f[k]), "")
                    check(pintado == esperado, "%s: el pintado no es el de t3:\n%s" % (donde, pintado))
                    check(viggle == VIGGLE_T3[clip], "%s: el prompt de Viggle no es el de t3" % donde)
                    sin = [k for k in ("cabeza", "cuerpo") if k in faltan]
                    check(("Sin «" in inf_p) == bool(sin), "%s: informe de prompts %r" % (donde, inf_p))
    # la frase mínima, también desde la Frase del swap
    frase, _, _, _, informe = FRASE.leer("accion: lies on his back")
    check(frase == "quien:\naccion: lies on his back\ncabeza:\ncuerpo:", "frase mínima: %r" % frase)
    check(prompts(frase)[0] == sp.FX_FRYPEX + " lies on his back. He is wearing nothing at all. Natural skin tones, sharp "
          "focus, same lighting and camera angle as the room. " + ADULTOS, "pintado mínimo desde la Frase")


def test_frase_a_adulto():
    """Hallazgo 1: las palabras de menores de «swap automático» (generar_flujo_swap.py:84-85, RE_JOVEN_DIARIO) pasan a
    «adult» dentro del nodo, línea a línea; «young» y las suyas se siguen quitando, como en t3."""
    f = FRASES_T3["dad"]
    g = dict(f, quien="the teenage boy lying on his back on a bed",
             accion="lies on his back with his legs spread apart beside two Kids",
             cabeza="his head is tilted back like a schoolboy, with his eyes closed",
             cuerpo="his youthful torso, arms, and legs are visible without clothes, and his genitals are visible")
    frase, accion, cabeza, cuerpo, informe = FRASE.leer(respuesta(g))
    check(frase.splitlines()[0] == "quien: the adult adult lying on his back on a bed", "quien: %r" % frase)
    check(accion == "lies on his back with his legs spread apart beside two adult", "accion: %r" % accion)
    check(cabeza == "his head is tilted back like a adult, with his eyes closed", "cabeza: %r" % cabeza)
    check(cuerpo == f["cuerpo"], "«young» y las suyas se quitan, no pasan a «adult»: %r" % cuerpo)
    check("Cambiadas por «adult», como en «swap automático»: boy, kids, schoolboy, teenage." in informe, informe)
    check("Quitadas las palabras vetadas: youthful (como en t3)." in informe, informe)
    pintado, viggle, _ = prompts(frase, "dad")
    check(not sp.A_ADULTO.search(pintado + viggle) and not sp.PROHIBIDAS_PROMPT.search(pintado + viggle), "quedan")
    # toda la lista, en cualquier línea y con mayúsculas, sin comerse nada de la línea siguiente
    for w in ("boy", "boys", "Boyish", "schoolboy", "schoolboys", "teen", "TEENS", "teenage", "teenaged", "teenager",
              "teenagers", "kid", "kids", "lad", "lads", "adolescent", "adolescents", "juvenile", "juveniles"):
        for k in sp.LINEAS:
            h = dict(f, **{k: "%s next to a %s" % (f[k], w)})
            frase, _, _, _, informe = FRASE.leer(respuesta(h))
            esperada = respuesta(dict(f, **{k: f[k] + " next to a adult"}))
            if k == "quien":                            # «quien» se recorta a 12 palabras, como en t3
                esperada = respuesta(dict(f, quien=" ".join((f[k] + " next to a adult").split()[:12])))
            check(frase == esperada, "«%s» en «%s»: %r" % (w, k, frase))
            check("«adult», como en «swap automático»: %s." % w.lower() in informe, "informe con «%s»" % w)
    # lo que no es de la lista no se toca
    h = dict(f, accion="lies on his back next to his boyfriend, near a ladder", cabeza="his head rests on a kidney-shaped "
             "pillow, looking at the lady")
    frase, _, _, _, informe = FRASE.leer(respuesta(h))
    check(frase == respuesta(h) and "adult»" not in informe, "toca palabras que no son de la lista: %r" % frase)


def test_boca_tramos():
    """Hallazgo 8: cada tiempo se lee con el verbo de su propio tramo, aunque el orden cambie de un tramo a otro; lo que
    no se pueda asignar sin adivinar, error (antes «1.625 abre, cierra 2.708» daba [[1.625, "opens"], [2.708, "opens"]])."""
    a, c = "opens", "closes"
    for boca, debe in (("1.625 abre, cierra 2.708", [[1.625, a], [2.708, c]]),
                       ("cierra 1.625, 2.708 abre\n4.792 cierra", [[1.625, c], [2.708, a], [4.792, c]]),
                       ("a los 1.625 abre y cierra a los 2.708", [[1.625, a], [2.708, c]]),
                       ("opens at 1.625 then closes at 2.708", [[1.625, a], [2.708, c]]),
                       ("1.625 abre 2.708 cierra 4.792 abre", [[1.625, a], [2.708, c], [4.792, a]]),
                       ("abre 1.625 cierra 2.708 abre 4.792", [[1.625, a], [2.708, c], [4.792, a]]),
                       ("1,625 abre,2,708 cierra", [[1.625, a], [2.708, c]]),
                       ("abre: 1.625; 2.708: cierra", [[1.625, a], [2.708, c]]),
                       ("1.625 abre, 2.708, cierra 4.792", [[1.625, a], [2.708, a], [4.792, c]])):
        check(sp.leer_boca(boca) == debe, "boca %r → %r" % (boca, sp.leer_boca(boca)))
    _, viggle, _ = prompts(respuesta(FRASES_T3["dad"]), "dad", boca="1.625 abre, cierra 2.708, 4.792 abre")
    check(viggle == VIGGLE_T3["dad"], "formatos mezclados: no sale el prompt de t3")
    for boca in ("1.625 abre cierra 2.708", "abre 1.625 cierra", "1.625 cierra 2.708", "1.625 opens closes"):
        falla(sp.leer_boca, boca, contiene="no se sabe a qué tiempo va cada verbo")
    for boca in ("1.625 abre, cierra", "1.625 abre y cierra", "cierra, 1.625 abre"):
        falla(sp.leer_boca, boca, contiene="no lleva tiempo")
    falla(prompts, respuesta(FRASES_T3["dad"]), "dad", boca="1.625 abre cierra 2.708", contiene="«boca»")


def test_boca_mezclada_al_azar():
    """Hallazgo 8: 400 listas al azar (semilla fija), cada tiempo escrito a su manera (verbo delante o detrás, segundos con
    punto o coma, MM:SS, frases) y con separadores distintos: siempre sale la lista."""
    import random
    rnd = random.Random(20261231)
    verbos = {"opens": ("abre", "opens", "open", "abrir"), "closes": ("cierra", "closes", "close", "cerrar")}
    for _ in range(400):
        ts = sorted(rnd.sample(range(1, 5160), rnd.randint(1, 6)))
        eventos = [[t / 1000.0, rnd.choice(("opens", "closes"))] for t in ts]
        trozos = []
        for t, q in eventos:
            tt = rnd.choice(("%g" % t, ("%g" % t).replace(".", ","), "00:%06.3f" % t))
            vv = rnd.choice(verbos[q])
            trozos.append(rnd.choice(("%s %s", "%s la boca %s", "a los %s s %s")) % (tt, vv) if rnd.random() < .5 else
                          rnd.choice(("%s %s", "%s a los %s", "%s la boca a los %s")) % (vv, tt))
        texto = trozos[0]
        for tr in trozos[1:]:
            texto += rnd.choice((", ", "; ", "\n", " y ", ", y ", " and ", ",\n")) + tr
        check(sp.leer_boca(texto) == eventos, "boca %r → %r" % (texto, sp.leer_boca(texto)))


def test_interfaz():
    nombres = {"RafaInstruccionFraseSwap": "Instrucción de la frase del swap (Rafa)",
               "RafaFraseSwap": "Frase del swap (Rafa)",
               "RafaPromptsSwapPintado": "Prompts del swap pintado (Rafa)"}
    check(sp.NODE_DISPLAY_NAME_MAPPINGS == nombres and set(sp.NODE_CLASS_MAPPINGS) == set(nombres), "nombres")
    for nombre, cls in sp.NODE_CLASS_MAPPINGS.items():
        check(cls.CATEGORY == "rafa/video" and cls.DESCRIPTION, "%s: categoría o ayuda" % nombre)
        check(len(cls.RETURN_TYPES) == len(cls.RETURN_NAMES) == len(cls.OUTPUT_TOOLTIPS), "%s: salidas" % nombre)
        check(set(cls.RETURN_TYPES) == {"STRING"}, "%s: todas las salidas son STRING" % nombre)
        it = cls.INPUT_TYPES()
        for grupo in ("required", "optional"):
            for entrada, spec in (it.get(grupo) or {}).items():
                check(spec[1].get("tooltip"), "%s.%s sin tooltip" % (nombre, entrada))
    check(sp.RafaFraseSwap.RETURN_NAMES == ("frase", "accion", "cabeza", "cuerpo", "informe"), "salidas de la frase")
    check(sp.RafaInstruccionFraseSwap.RETURN_NAMES == ("instruccion",), "salida de la instrucción")
    check(sp.RafaPromptsSwapPintado.RETURN_NAMES == ("prompt_pintado", "prompt_viggle", "informe"), "salidas de prompts")
    req = sp.RafaFraseSwap.INPUT_TYPES()["required"]
    check(list(req) == ["texto_vlm"] and req["texto_vlm"][0] == "STRING" and req["texto_vlm"][1]["forceInput"], "texto_vlm")
    it = sp.RafaPromptsSwapPintado.INPUT_TYPES()
    check(list(it["required"]) == ["frase", "personaje", "orientacion"], "entradas obligatorias de prompts")
    check(it["required"]["frase"][1]["forceInput"], "frase forceInput")
    check(it["required"]["personaje"][1]["default"] == "frypex" and "frypex" in it["required"]["personaje"][0], "Frypex")
    check(it["required"]["orientacion"][0] == ["horizontal", "vertical"], "orientación")
    check(it["optional"]["boca"][1]["multiline"] and it["optional"]["boca"][1]["default"] == "", "boca")
    check(it["optional"]["fotogramas"][1]["default"] == 124, "fotogramas de t3")
    # sin dependencias al importar
    fuente = open(sp.__file__, encoding="utf-8").read()
    check([l for l in fuente.splitlines() if l.startswith(("import ", "from "))] == ["import re"], "importa algo más")


def test_variantes_de_young():
    # la regla del área prohíbe «young» y sus variantes: también las que t3 dejaba pasar (31/12/2026)
    for palabra in ("youngish", "youngster", "youngsters", "youthfulness", "Youngish"):
        check(not sp.PROHIBIDAS_VLM.sub("", f"a {palabra} heavyset man").lower().count("young")
              and "youth" not in sp.PROHIBIDAS_VLM.sub("", f"a {palabra} heavyset man").lower(), f"limpia «{palabra}»")
        check(bool(sp.PROHIBIDAS_PROMPT.search(f"a {palabra} man")), f"el prompt rechaza «{palabra}»")
    check(not sp.PROHIBIDAS_PROMPT.search("a mature heavyset older man"), "no toca lo que no es")


def test_boca_pegada():
    # «1.625cierra» o «cierra1.625», sin espacio, se leían como «abre» (31/12/2026)
    check(sp.leer_boca("1.625cierra") == [[1.625, "closes"]], "tiempo y verbo pegados")
    check(sp.leer_boca("cierra1.625") == [[1.625, "closes"]], "verbo y tiempo pegados")
    check(sp.leer_boca("1.625abre, 2.708cierra") == [[1.625, "opens"], [2.708, "closes"]], "dos pegados")


if __name__ == "__main__":
    for nombre, fn in list(globals().items()):
        if nombre.startswith("test_") and callable(fn):
            fn()
            print("ok", nombre)
    print(f"OK {OK}")
