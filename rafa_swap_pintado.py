# -*- coding: utf-8 -*-
"""
Swap pintado (Rafa) — rafa_swap_pintado.py (31/12/2026)

Tres nodos de texto para el flujo «Vídeo · swap pintado»: pintar el primer fotograma del clip con AnyPaint y la LoRA
de Frypex, y después Viggle Remake con ese pintado fijado en el fotograma 0. Hacen dentro del grafo lo que en la tanda
t3 (27-28/12/2026) hacía el lanzador en Python, con el mismo texto letra a letra:

- Instrucción de la frase del swap (Rafa): la instrucción que t3 daba al VLM (Qwen3.5 9B con TextGenerateV2, el
  recorte del actor y tres fotogramas del clip) para que describa al hombre que se cambia en cuatro líneas.
- Frase del swap (Rafa): lee la respuesta del VLM tal cual (sin RegexReplace delante), quita las palabras vetadas,
  cambia por «adult» las de menores (boy, teen, kid…: la lista de «swap automático») y parte las cuatro líneas (quien,
  accion, cabeza, cuerpo). Como en t3, solo «accion» es imprescindible: sin ella para con un error que dice por qué; si
  falta otra línea, sigue y lo dice en el informe.
- Prompts del swap pintado (Rafa): con esa frase, el prompt de AnyPaint (el pintado) y el de Viggle Remake, este con
  los tiempos de la boca si se le dan.

De dónde sale cada pieza (scripts de la tanda en el Mac de Rafa, fuera del repo; PS = comfyui/proyectos/video/
prueba_20261224_swap_sin_sesgo/): la instrucción, la limpieza y el reparto en líneas, de PS/quien.py (l. 47-60, 445,
603-622 y 625-672); los prompts, de PS/plan.py (l. 56 y 596-658) y de la plantilla de Viggle de
prueba_20261222_swap_todas/plan_swap.py (l. 43 y 87-101); la boca, de PS/grafos_viggle2.py (l. 201-218).

Lo que no se porta: la comprobación de post_frase con SAM (la IoU entre la máscara que SAM saca de la línea «quien» y
la del actor) y su frase de reserva por posición, porque necesitan máscaras; en el flujo nuevo el actor sale de la
máscara elegida en el fotograma 0, no de la frase. Lo que cambia a propósito (con las frases de t3 no cambia ningún
texto): la frase sin acción (o con la acción que copia el ejemplo de la instrucción) para con un error en vez de seguir
marcada; la limpieza de palabras vetadas va línea a línea y con la lista completa primero; después, también línea a
línea, las palabras de menores de «swap automático» pasan a «adult» (ver leer_frase), y el nodo de prompts rechaza
también esas palabras. La boca: cada tiempo se lee con el verbo de su propio tramo (ver leer_boca).

Sin dependencias al importar (solo re): así se prueba sin ComfyUI (tests/test_swap_pintado.py).
"""
import re

CATEGORIA = "rafa/video"

# ================================================================ copiado de la tanda t3, al pie de la letra
# PS/plan.py:56 (en plan_swap.py:16 la misma frase va con un espacio delante)
ADULTOS = "All the people in the scene are adult men."

# prueba_20261222_swap_todas/plan_swap.py:43: disparador y descriptor de Frypex (la identidad va por la LoRA y este texto)
FX_FRYPEX = "Frypex, a naked heavyset older man with a shaved head and a thick gray mustache"

# PS/quien.py:51-60
INSTRUCCION_FRASE = (
    "The first picture is a close crop around the man who will be replaced; the other three pictures are frames from the "
    "start, the middle and the end of the video. Describe only that man, in plain English, with exactly four lines, each "
    "one starting with its label and a colon, and nothing else (no introduction, no bullet points, no extra lines):\n"
    "quien: at most 12 words, in the form \"the <distinguishing trait> man <posture and place in the frame>\", for example "
    "\"the dark-haired tattooed man standing beside a window on the right\".\n"
    "accion: a verb phrase without a subject, starting with a third-person present verb, for example "
    "\"walks slowly across a sunlit kitchen carrying a towel over one shoulder\".\n"
    "cabeza: how his head is held and where he is looking.\n"
    "cuerpo: which parts of his body are visible without clothes, and whether his genitals are visible.")

# PS/grafos_alis_aptech.py:46: el patrón del RegexReplace «limpio» del grafo frase_vlm (PS/quien.py:445,
# case_insensitive, count 0), que pasaba por el texto entero antes de partirlo
PROHIBIDAS_GRAFO = r"\b(?:apparent age[^,]*|young(?:er)?|youth(?:ful)?)\b\s*"
# PS/quien.py:47: la lista completa, que analizar_texto quita campo a campo
# Ampliada el 31/12/2026 a toda palabra que empiece por «young» o «youth» (youngish, youngster, youthfulness…): la regla
# del área prohíbe «young» y sus variantes, y t3 dejaba pasar «youngish». Con las frases de t3 no cambia nada.
PROHIBIDAS_VLM = re.compile(r"\b(?:young\w*|youth\w*)\b(?:-\w+)?\s*|\bapparent\s+age\b[^,]*", re.I)
# PS/plan.py:620: la comprobación final de cada prompt (_sin_prohibidas), ampliada igual
PROHIBIDAS_PROMPT = re.compile(r"\b(?:young\w*|youth\w*)\b|\bapparent\s+age\b", re.I)
# PS/quien.py:49: si el VLM copia un ejemplo de la instrucción, su acción no vale (sería la misma en cualquier clip)
EJEMPLOS_INSTRUCCION = ("sunlit kitchen", "towel over one shoulder", "tattooed man standing beside a window")

# comfyui/proyectos/video/flujos/generar_flujo_swap.py:84-85 (RE_JOVEN_DIARIO, el flujo «Vídeo · swap automático», 30/12):
# lo que sus RegexReplace cambian por «adult» en los textos de Qwen, sin distinguir mayúsculas: «young» y sus variantes y
# las palabras de menores que la revisión vio sin cubrir (boy, teen, kid, lad…). Aquí «young» y las suyas ya se han
# quitado antes, como en t3, así que lo que pasa a «adult» es el resto. No toca «boyfriend», «kidney» ni «ladder».
RE_JOVEN_DIARIO = (r"\b(?:young|younger|youngest|youth|youthful|youths|boys?|boyish|schoolboys?|teens?|teenage|teenaged|"
                   r"teenagers?|kids?|lads?|adolescents?|juveniles?)\b")
A_ADULTO = re.compile(RE_JOVEN_DIARIO, re.I)

LINEAS = ("quien", "accion", "cabeza", "cuerpo")
# Lo que pasa si el VLM no da una línea que no sea «accion» (la única imprescindible, como en t3)
SIN_LINEA = {
    "quien": "no entra en ningún prompt (en t3 servía para comprobar con SAM al actor), así que no cambia nada",
    "cabeza": "el pintado va sin esa oración, como hacía t3 (el prompt de Viggle no la usa)",
    "cuerpo": "el pintado va sin esa oración, como hacía t3 (el prompt de Viggle no la usa)",
}

# Personajes del swap: el descriptor que abre los dos prompts (disparador de su LoRA + rasgos) y lo que la plantilla de
# Viggle dice que se queda «de <Picture 1>» (plan_swap.py:98-99). Frypex, el de t3. Uno nuevo = una entrada más aquí.
PERSONAJES = {
    "frypex": dict(descriptor=FX_FRYPEX, rasgos_viggle="his face, shaved head, mustache, body and skin"),
}
PERSONAJE_DEFECTO = "frypex"

# El lienzo de Viggle y de los pintados (PS/plan.py:570, LIENZO_V). Solo va al informe: ningún texto de t3 dependía de él.
ORIENTACIONES = {"horizontal": (832, 480), "vertical": (480, 832)}
FOTOGRAMAS_T3 = 124      # los del clip guía de t3 (17·7 + 5)
FPS = 24.0               # el clip guía de Viggle va a 24 fps (t3: 124 fotogramas a 24 fps)


# ================================================================ la frase del VLM
def analizar_texto(texto, quitar_prohibidas=True, avisos=None):
    """PS/quien.py:603-622: parte las cuatro líneas «quien/accion/cabeza/cuerpo». Quita viñetas y asteriscos y las
    palabras vetadas; «quien» se recorta a 12 palabras. Campo que no sale = cadena vacía. Dos añadidos que no cambian el
    resultado de t3: «quitar_prohibidas» (False en el nodo de prompts, que no limpia: rechaza) y «avisos» (para el
    informe)."""
    campos = {"quien": "", "accion": "", "cabeza": "", "cuerpo": ""}
    for linea in str(texto or "").splitlines():
        m = re.match(r"^[\s\-\*\u2022#>]*\**\s*(qui[eé]n|accion|acci[oó]n|action|cabeza|head|cuerpo|body)\s*\**\s*:\s*\**\s*(.*)$",
                     linea, re.I)
        if m:
            base = m.group(1).lower().replace("ó", "o").replace("é", "e")
            k = {"action": "accion", "head": "cabeza", "body": "cuerpo"}.get(base, base)
            val = re.sub(r"\*+", "", m.group(2)).strip()
            if not campos[k]:
                campos[k] = val
    for k, v in campos.items():
        if quitar_prohibidas:
            v = re.sub(PROHIBIDAS_VLM, "", v)
        v = re.sub(r"(\s*,)+", ",", v)                  # «a, apparent age 40, b» deja «a, , b» al quitar lo vetado
        v = re.sub(r"\s+", " ", v).strip().strip(",").strip().rstrip(".,;:")
        if k == "quien":
            if avisos is not None and len(v.split()) > 12:
                avisos.append("«quien» recortada a 12 palabras, como en t3.")
            v = " ".join(v.split()[:12])
        campos[k] = v
    return campos


def _muestra(texto, n=500):
    t = str(texto or "").strip()
    return t if len(t) <= n else t[:n] + " […]"


def leer_frase(texto_vlm):
    """Lo que t3 hacía con la respuesta del VLM: el RegexReplace del grafo (PS/quien.py:445), analizar_texto y lo que
    post_frase (PS/quien.py:625-672) podía hacer sin máscaras: anular la acción que copia un ejemplo de la instrucción
    (l. 631-634). Además, el cambio a «adult» de «swap automático» (A_ADULTO). Devuelve (campos, avisos).
    Como en t3, solo «accion» es imprescindible: post_frase seguía con los demás campos vacíos y solo marcaba
    frase_sin_accion (l. 668-670), y lo único que paraba era _accion_t3 (PS/plan.py:625-632). Así que sin acción (falta,
    queda vacía al quitar lo vetado o copia el ejemplo) da ValueError con el porqué; si falta otra línea, un aviso."""
    texto = "" if texto_vlm is None else str(texto_vlm)
    if not texto.strip():
        raise ValueError("Frase del swap: el VLM no ha devuelto texto. Mira que le lleguen el recorte del actor y los "
                         "fotogramas, y la instrucción.")
    avisos = []
    vetadas = sorted({m.group(0).strip().lower() for m in PROHIBIDAS_PROMPT.finditer(texto)})
    # Tres cambios respecto a t3, que con sus frases no cambian nada (no traían palabras vetadas): (1) la limpieza va línea
    # a línea; en t3 el RegexReplace pasaba por el texto entero, y PROHIBIDAS_GRAFO se comía la línea siguiente con
    # «apparent age» sin coma detrás ([^,]* cruza el salto) o con la palabra al final de la línea (\s* se come el salto);
    # (2) primero la lista completa (PROHIBIDAS_VLM) y después la del grafo: en t3 iba al revés, y de «young-looking»
    # quedaba «-looking», que es justo lo que la revisión del 27/12 quería quitar (PS/quien.py:47-48); (3) después, las
    # palabras de menores de «swap automático» pasan a «adult», también en la misma línea (antes lo hacía un RegexReplace
    # del grafo sobre el texto entero, detrás del de t3).
    lineas, adultas = [], set()
    for linea in texto.splitlines():
        linea = re.sub(PROHIBIDAS_GRAFO, "", PROHIBIDAS_VLM.sub("", linea), flags=re.I)
        adultas.update(m.group(0).lower() for m in A_ADULTO.finditer(linea))
        lineas.append(A_ADULTO.sub("adult", linea))
    campos = analizar_texto("\n".join(lineas), avisos=avisos)
    salida = ("Para seguir: prueba con el otro VLM o escribe tú las líneas («accion: …», y si quieres «quien: …», "
              "«cabeza: …», «cuerpo: …») en un nodo de texto y conéctalo a «frase» de «Prompts del swap pintado (Rafa)».")
    copiado = [e for e in EJEMPLOS_INSTRUCCION if e in (campos["accion"] + " " + campos["quien"]).lower()]
    if copiado:
        raise ValueError("Frase del swap: la respuesta del VLM no sirve: copia el ejemplo de la instrucción («%s»), y su "
                         "acción sería la misma en cualquier clip (t3 la anulaba). Lo que llegó:\n%s\n%s"
                         % (copiado[0], _muestra(texto), salida))
    # la línea que venía con texto y se ha quedado vacía solo puede haberse vaciado al quitar lo vetado (lo demás no vacía)
    crudos = analizar_texto(texto, quitar_prohibidas=False)
    vaciada = "«%s:» se ha quedado vacía al quitar las palabras vetadas (" + ", ".join(vetadas) + ")"
    if not campos["accion"]:
        otras = [k for k in LINEAS if k != "accion" and not campos[k]]
        tampoco = (" Tampoco trae %s." % ", ".join("«%s:»" % k for k in otras)) if otras else ""
        raise ValueError("Frase del swap: la respuesta del VLM no sirve: %s la única línea imprescindible (sin ella no "
                         "hay prompt, como en t3).%s Lo que llegó:\n%s\n%s"
                         % ((vaciada % "accion") + ", y es" if crudos["accion"] else "falta «accion:»,", tampoco,
                            _muestra(texto), salida))
    for k in LINEAS:
        if not campos[k]:
            avisos.append("%s: %s." % (vaciada % k if crudos[k] else "Falta «%s:»" % k, SIN_LINEA[k]))
    juntas = " ".join(campos[k] for k in LINEAS)
    resto = PROHIBIDAS_PROMPT.search(juntas) or A_ADULTO.search(juntas)
    if resto:                                           # no debería pasar: las limpiezas cubren las dos listas enteras
        raise ValueError("Frase del swap: queda una palabra prohibida tras limpiar: «%s»." % resto.group(0))
    if vetadas:
        avisos.append("Quitadas las palabras vetadas: %s (como en t3)." % ", ".join(vetadas))
    if adultas:
        avisos.append("Cambiadas por «adult», como en «swap automático»: %s." % ", ".join(sorted(adultas)))
    return campos, avisos


def texto_frase(campos):
    """Las cuatro líneas limpias, en el formato que lee el nodo de prompts (la que falte, solo con su etiqueta)."""
    return "\n".join(("%s: %s" % (k, campos.get(k, ""))).rstrip() for k in LINEAS)


# ================================================================ los prompts
def _frase_oracion(s):
    """PS/plan.py:596-599: un campo de la frase del VLM como oración: sin saltos de línea, primera letra en mayúscula y
    punto final."""
    s = " ".join(str(s).split()).strip().rstrip(".").strip()
    return (s[:1].upper() + s[1:] + ".") if s else ""


# PS/plan.py:609-612: el sujeto inicial se quita solo si lo que sigue parece un verbo en tercera persona («lies», «is
# lying»); con «The man in the white armchair strokes himself» se quita también su complemento de lugar hasta el verbo
_VERBO = (r"(?=(?:is|has|does|(?!(?:as|his|this|its|us|yes|was|towards|across|besides|always|perhaps|less|unless|thus|plus)\b)"
          r"[a-z]{2,}s)\b)")
_SUJETO = re.compile(r"^(?:he|the (?:(?!the\b)[\w-]+ ){0,3}man)\s+(?:(?:in|on|at|by|near|beside|with|under|over|behind|inside)\s+"
                     r"(?:[^,.]{0,50}?\s+)??)?" + _VERBO, re.I)


def _clausula(s):
    """PS/plan.py:602-615: un campo del VLM como cláusula que sigue a «<Subject 1> …»: sin punto final y sin sujeto
    inicial; si lo que queda no empieza por verbo, la cláusula se deja como estaba."""
    s = " ".join(str(s).split()).strip().rstrip(".").strip()
    m = _SUJETO.match(s)
    if m:
        s = s[m.end():]
    return s[:1].lower() + s[1:]


def _sin_prohibidas(texto, donde):
    """PS/plan.py:618-622 (el mensaje dice además qué palabra), y además las palabras de menores de «swap automático»
    (A_ADULTO): la Frase del swap ya las cambia por «adult», así que aquí solo llegan en una frase escrita a mano."""
    m = PROHIBIDAS_PROMPT.search(texto) or A_ADULTO.search(texto)
    if m:
        raise ValueError("Prompts del swap pintado: palabra prohibida en %s: «%s» (lo que escribió el VLM, o la frase "
                         "escrita a mano)." % (donde, m.group(0)))
    return texto


def _personaje(personaje):
    if personaje not in PERSONAJES:
        raise ValueError("Prompts del swap pintado: personaje desconocido «%s» (hay: %s)."
                         % (personaje, ", ".join(sorted(PERSONAJES))))
    return PERSONAJES[personaje]


def accion_de(campos):
    """PS/plan.py:625-632 (_accion_t3 con ACCION_AUTO = True, el valor de t3: PS/plan.py:573): la acción del VLM como
    cláusula."""
    a = _clausula(campos.get("accion") or "")
    if not a:
        raise ValueError("Prompts del swap pintado: la frase no trae «accion» (o la trae vacía), y sin ella no hay prompt. "
                         "Conecta la salida «frase» de «Frase del swap (Rafa)», o escribe las líneas «quien: …», "
                         "«accion: …», «cabeza: …» y «cuerpo: …».")
    return a


def prompt_pintado(campos, personaje=PERSONAJE_DEFECTO):
    """PS/plan.py:635-644 (prompt_pintado_t3): la plantilla de los pintados con los campos del VLM (acción, cabeza y
    cuerpo); el descriptor del personaje en lugar de plan_swap.FX. Acaba en ADULTOS."""
    p = _personaje(personaje)
    partes = [p["descriptor"] + " " + accion_de(campos) + "."]
    if campos.get("cabeza"):
        partes.append(_frase_oracion(campos["cabeza"]))
    if campos.get("cuerpo"):
        partes.append(_frase_oracion(campos["cuerpo"]))
    partes.append("He is wearing nothing at all. Natural skin tones, sharp focus, same lighting and camera angle as the "
                  "room. " + ADULTOS)
    return _sin_prohibidas(" ".join(partes), "el prompt del pintado")


def _plantilla_viggle(personaje, accion):
    """prueba_20261222_swap_todas/plan_swap.py:87-101 (_viggle): las seis secciones de Viggle (PROMPTING.md), con la acción
    del VLM en lugar de la de CLIP_INFO (lo que hace PS/plan.py:650-654) y el personaje en lugar de FX."""
    p = _personaje(personaje)
    return ("subject_definitions: <Subject 1> is " + p["descriptor"] + ", as shown in <Picture 1>, a repainted frame of "
            "<Video 1>. <Video 1> is the source video being edited; its camera, room, lighting, other people and timing are "
            "the fixed structure of the target video.\n"
            "summary: [video editing] The target video is <Video 1> with its main performer shown as <Subject 1>, frame for "
            "frame, with the same camera, room, lighting and timing.\n"
            "retention_analysis: <Video 1> (camera, room, lighting, other people, timing): fully_preserved. The main "
            "performer of <Video 1>: partially_preserved, body position, pose, movement and timing are kept exactly and the "
            "whole appearance is that of <Subject 1>.\n"
            "detailed_description: [Shot 1] From 00:00, <Subject 1> " + accion + ", exactly as in <Video 1>. He is "
            "completely naked; " + p["rasgos_viggle"] + " stay those of <Picture 1> in every frame. " + ADULTOS + "\n"
            "overall_soundscape: The original sound of <Video 1>.\n"
            "non_diegetic_music: None.")


def _con_boca(prompt, boca):
    """PS/grafos_viggle2.py:201-212 (con_boca, sin «voz»: t3 no la usó): «<Subject 1> opens his mouth only at about
    00:01.625.» por cada tiempo, al final de detailed_description, delante de la frase de adultos."""
    frases = []
    for t, que in boca:
        assert que in ("opens", "closes")
        frases.append("<Subject 1> %s his mouth only at about %02d:%06.3f." % (que, int(t // 60), t % 60))
    frase = " " + ADULTOS
    assert frase in prompt
    return prompt.replace(frase, " " + " ".join(frases) + frase)


def prompt_viggle(campos, personaje=PERSONAJE_DEFECTO, boca=None):
    """PS/plan.py:647-658 (prompt_viggle_t3) y lo que el grafo de VP añadía con boca. Con boca, la lista va DOS veces, como
    se mandó en t3: prompt_t3 ya la mete (PS/plan.py:655-656) y el tipo viggle_boca_prompt de dad (PS/plan.py:774) la
    vuelve a meter (PS/grafos_viggle2.py:215-218). Es la receta aprobada: PS/plan.py:401-403 (B2_BOCA_SIN_DUPLICAR =
    False: «la receta aprobada por Rafa» repite cada frase; una sola vez fue una decisión de Claude, descartada).
    ADULTOS cierra detailed_description, no el texto entero (detrás van el sonido y la música)."""
    base = _plantilla_viggle(personaje, accion_de(campos))
    if boca:
        base = _con_boca(base, boca)                    # prompt_t3 → prompt_viggle_t3
        base = _con_boca(base, boca)                    # viggle_boca_prompt, en el grafo
    assert ADULTOS in base
    return _sin_prohibidas(base, "el prompt de Viggle")


# ================================================================ la boca
# El verbo, delimitado solo por letras (no por \b): así «1.625cierra» o «cierra1.625», pegados, también se leen.
_FICHA_BOCA = re.compile(r"(?P<t>\d{1,2}:\d{1,2}(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
                         r"|(?P<v>(?<![^\W\d_])(?:abre|abrir|opens?|cierra|cerrar|closes?)(?![^\W\d_]))", re.I)
# La lista de boca_t3.json tal cual: cada par «[1.625, "opens"]» pasa a ser su propio tramo («1.625 opens;»)
_PAR_BOCA = re.compile(r"\[\s*(\d+(?:\.\d+)?)\s*,\s*[\"']?\s*([^\W\d_]+)\s*[\"']?\s*\]")
# Lo que separa un tramo (un tiempo con su verbo) del siguiente: salto de línea, punto y coma, la coma que no es decimal
# («1,625» no se parte) y «y», «and», «then», «luego», «después»
_TRAMOS_BOCA = re.compile(r"[\n\r;]|,(?!\d)|\b(?:y|and|then|luego|despu[eé]s)\b", re.I)
_COMO_BOCA = ("Pon cada tiempo con su verbo, delante o detrás, y sepáralos con comas, punto y coma o en líneas: p. ej. "
              "«1.625 abre, 2.708 cierra, 4.792 abre» (o «abre 1.625, cierra 2.708»). Sin verbo, abre.")


def _que_boca(verbo):
    return "closes" if verbo.lower().startswith("c") else "opens"


def _tramo_boca(tramo, entero=""):
    """Los [segundos, "opens"|"closes"] de un tramo. Con un tiempo, su verbo es el del tramo, delante o detrás. Con varios
    tiempos sin separar («1.625 abre 2.708 cierra»), los verbos van todos detrás de su tiempo o todos delante, según lo
    que abra el tramo, y si hay verbos, cada tiempo lleva el suyo. Lo que no se pueda asignar sin adivinar (un verbo sin
    tiempo, un tiempo con dos verbos, verbos delante y detrás, un tiempo sin verbo entre otros con verbo) → ValueError."""
    fichas = [(m.lastgroup, m.group(0)) for m in _FICHA_BOCA.finditer(tramo)]
    if not fichas:
        return []
    pos = [i for i, (k, _) in enumerate(fichas) if k == "t"]
    if not pos:
        raise ValueError("Prompts del swap pintado: en «boca» («%s»), «%s» no lleva tiempo. %s"
                         % (_muestra(entero, 120), fichas[0][1], _COMO_BOCA))
    mezcla = ValueError("Prompts del swap pintado: en «boca» no se sabe a qué tiempo va cada verbo en «%s». %s"
                        % (_muestra(tramo, 120), _COMO_BOCA))
    delante = fichas[0][0] == "v"
    if delante and fichas[-1][0] == "v":
        raise mezcla
    suyos = []
    for n, i in enumerate(pos):
        if delante:
            trozo = fichas[(pos[n - 1] + 1 if n else 0):i]
        else:
            trozo = fichas[i + 1:(pos[n + 1] if n + 1 < len(pos) else len(fichas))]
        suyos.append({_que_boca(v) for k, v in trozo if k == "v"})
    con_verbo = any(suyos)
    eventos = []
    for i, ques in zip(pos, suyos):
        if len(ques) > 1 or (con_verbo and not ques):
            raise mezcla
        eventos.append([_segundos(fichas[i][1]), ques.pop() if ques else "opens"])
    return eventos


def _segundos(ficha):
    ficha = ficha.replace(",", ".")
    if ":" in ficha:
        mm, ss = ficha.split(":", 1)
        return int(mm) * 60 + float(ss)
    return float(ficha)


def _mmss(t):
    return "%02d:%06.3f" % (int(t // 60), t % 60)


def leer_boca(texto, fotogramas=FOTOGRAMAS_T3, fps=FPS):
    """La caja «boca» → [[segundos, "opens"|"closes"], …], el formato de boca_t3.json (PS/plan.py:586-593). Cada tiempo en
    segundos («1.625», «1,625») o en MM:SS.mmm («00:01.625»), con su verbo delante o detrás («abre», «cierra»; también
    «opens», «closes»); sin verbo, «abre». Cada tiempo se lee con el verbo de su propio tramo (lo que va entre comas,
    puntos y comas, saltos de línea o «y»), así que el orden puede cambiar de un tramo a otro («1.625 abre, cierra
    2.708»); lo que no se pueda asignar sin adivinar para con un error (_tramo_boca). Sirve también la lista de
    boca_t3.json tal cual. Vacía = []. Los tiempos, en orden y dentro del clip (fotogramas / fps)."""
    texto = (texto or "").strip()
    if not texto:
        return []
    if not any(m.lastgroup == "t" for m in _FICHA_BOCA.finditer(texto)):
        raise ValueError("Prompts del swap pintado: en «boca» no hay ningún tiempo («%s»). Escribe p. ej. «1.625 abre, "
                         "2.708 cierra, 4.792 abre», o déjala vacía." % _muestra(texto, 120))
    eventos = []
    for tramo in _TRAMOS_BOCA.split(_PAR_BOCA.sub(r"\1 \2;", texto)):
        eventos += _tramo_boca(tramo, texto)
    duracion = fotogramas / float(fps)
    anterior = None
    for t, _ in eventos:
        if anterior is not None and t <= anterior:
            raise ValueError("Prompts del swap pintado: los tiempos de «boca» tienen que ir en orden, de menor a mayor "
                             "(%s va detrás de %s)." % (_mmss(t), _mmss(anterior)))
        if t > duracion + 1e-6:
            raise ValueError("Prompts del swap pintado: el tiempo %s de «boca» cae fuera del clip (%d fotogramas a %g fps "
                             "= %.3f s). Los decimales, con punto o con coma pegada («1.625» o «1,625»)."
                             % (_mmss(t), fotogramas, fps, duracion))
        anterior = t
    return eventos


# ================================================================ nodos
AYUDA_INSTRUCCION = (
    "La instrucción que la tanda t3 daba al VLM (Qwen3.5 9B con TextGenerateV2, el recorte del actor y tres fotogramas "
    "del clip) para que describa al hombre que se cambia en cuatro líneas: quien, accion, cabeza y cuerpo. Va al «prompt» "
    "de TextGenerateV2; su respuesta, a «Frase del swap (Rafa)».")

AYUDA_FRASE = (
    "Lee la respuesta del VLM como la tanda t3, línea a línea: quita las palabras vetadas (young, youth, apparent age…), "
    "cambia por «adult» las de menores (boy, teen, kid…, como «swap automático») y parte las cuatro líneas (quien, accion, "
    "cabeza, cuerpo; admite viñetas, negritas y tildes). Conéctale la salida del VLM tal cual, sin RegexReplace delante. "
    "Como en t3, solo «accion» es imprescindible: si falta, o copia el ejemplo de la instrucción, para con un error que "
    "dice por qué; si falta otra, sigue y lo dice en el informe. «frase» va a «Prompts del swap pintado (Rafa)».")

AYUDA_PROMPTS = (
    "Los dos prompts del swap pintado, los mismos que salieron en la tanda t3 con la misma frase: «prompt_pintado» para "
    "AnyPaint (el pintado del primer fotograma) y «prompt_viggle» para Viggle Remake (sus seis secciones), con los tiempos "
    "de la boca si se los das. Los dos llevan «All the people in the scene are adult men.». Solo hace falta la línea "
    "«accion»; sin «cabeza» o «cuerpo», el pintado va sin esa oración, como en t3. Si la frase trae una palabra vetada "
    "(young, boy, teen…), para. Ponles la Puerta delante para verlos y retocarlos.")


class RafaInstruccionFraseSwap:
    """Instrucción de la frase del swap (Rafa): el texto fijo de PS/quien.py:51-60."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("instruccion",)
    OUTPUT_TOOLTIPS = ("La instrucción para el «prompt» de TextGenerateV2 (en inglés, la de t3 letra a letra).",)
    FUNCTION = "sacar"
    CATEGORY = CATEGORIA
    DESCRIPTION = AYUDA_INSTRUCCION

    def sacar(self):
        return (INSTRUCCION_FRASE,)


class RafaFraseSwap:
    """Frase del swap (Rafa): la respuesta del VLM, limpia y validada."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "texto_vlm": ("STRING", {"forceInput": True,
                                         "tooltip": "La respuesta del VLM (salida «generated_text» de TextGenerateV2) a la "
                                                    "instrucción de «Instrucción de la frase del swap (Rafa)», tal cual: "
                                                    "la limpieza la hace este nodo, línea a línea."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("frase", "accion", "cabeza", "cuerpo", "informe")
    OUTPUT_TOOLTIPS = (
        "Las cuatro líneas limpias («quien: …», «accion: …», «cabeza: …», «cuerpo: …»; la que falte, solo con su "
        "etiqueta), para «Prompts del swap pintado».",
        "Lo que hace el hombre, tal como lo escribió el VLM (limpio).",
        "Cómo tiene la cabeza y adónde mira (vacía si el VLM no la da).",
        "Qué se le ve sin ropa (vacía si el VLM no lo da).",
        "Qué se ha quitado, cambiado o recortado y qué línea falta, en español.",
    )
    FUNCTION = "leer"
    CATEGORY = CATEGORIA
    DESCRIPTION = AYUDA_FRASE

    def leer(self, texto_vlm):
        campos, avisos = leer_frase(texto_vlm)
        completa = all(campos[k] for k in LINEAS)
        informe = ["Frase del VLM válida: %s." % ("cuatro líneas" if completa else "trae «accion», la única imprescindible")
                   ] + avisos + [
            "No se comprueba con SAM la línea «quien» (t3 lo hacía en post_frase): aquí el actor sale de la máscara del "
            "fotograma 0."]
        return (texto_frase(campos), campos["accion"], campos["cabeza"], campos["cuerpo"], "\n".join(informe))


class RafaPromptsSwapPintado:
    """Prompts del swap pintado (Rafa): el del pintado (AnyPaint) y el de Viggle Remake."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "frase": ("STRING", {"forceInput": True,
                                     "tooltip": "Salida «frase» de «Frase del swap (Rafa)» (o cuatro líneas escritas a "
                                                "mano: «quien: …», «accion: …», «cabeza: …», «cuerpo: …»; solo «accion» es "
                                                "imprescindible)."}),
                "personaje": (list(PERSONAJES), {"default": PERSONAJE_DEFECTO,
                                                 "tooltip": "Quién entra en el clip: su disparador y su descriptor abren "
                                                            "los dos prompts. Frypex = el de la tanda t3 (va con su LoRA "
                                                            "en el pintado)."}),
                "orientacion": (list(ORIENTACIONES), {"default": "horizontal",
                                                      "tooltip": "La del lienzo (horizontal 832×480, vertical 480×832). "
                                                                 "No cambia el texto: en t3 el clip vertical llevó la misma "
                                                                 "plantilla. Queda en el informe."}),
            },
            "optional": {
                "boca": ("STRING", {"multiline": True, "default": "",
                                    "tooltip": "Opcional. Los segundos en que el actor abre o cierra la boca, cada "
                                               "tiempo con su verbo (delante o detrás) y separados por comas, punto y "
                                               "coma o líneas, p. ej. «1.625 abre, 2.708 cierra, 4.792 abre» (también "
                                               "MM:SS.mmm, opens/closes o la lista de boca_t3.json; sin verbo = abre). Si "
                                               "no se sabe de qué tiempo es un verbo, para y lo dice. Solo cambia el "
                                               "prompt de Viggle, donde la lista va dos veces, como en t3. Vacía = no se "
                                               "añade nada."}),
                "fotogramas": ("INT", {"default": FOTOGRAMAS_T3, "min": 1, "max": 100000, "step": 1,
                                       "tooltip": "Los fotogramas del clip guía (a 24 fps; salida «fotogramas» de "
                                                  "Resolución). Solo para comprobar que los tiempos de la boca caen "
                                                  "dentro del clip."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("prompt_pintado", "prompt_viggle", "informe")
    OUTPUT_TOOLTIPS = (
        "Para AnyPaint (Krea2AnyPaintEncode), por la Puerta.",
        "Para Viggle Remake (RemakeConditioning), por la Puerta.",
        "Qué ha entrado en cada prompt, en español.",
    )
    FUNCTION = "generar"
    CATEGORY = CATEGORIA
    DESCRIPTION = AYUDA_PROMPTS

    def generar(self, frase, personaje=PERSONAJE_DEFECTO, orientacion="horizontal", boca="", fotogramas=FOTOGRAMAS_T3):
        if orientacion not in ORIENTACIONES:
            raise ValueError("Prompts del swap pintado: orientación desconocida «%s» (horizontal o vertical)." % orientacion)
        campos = analizar_texto(frase or "", quitar_prohibidas=False)
        eventos = leer_boca(boca, fotogramas)
        pintado = prompt_pintado(campos, personaje)
        viggle = prompt_viggle(campos, personaje, eventos)
        w, h = ORIENTACIONES[orientacion]
        informe = ["Personaje: %s. Lienzo %s (%d×%d): no cambia el texto." % (personaje, orientacion, w, h),
                   "Acción (sigue a «<Subject 1>» en Viggle): «%s»." % accion_de(campos)]
        sin = [k for k in ("cabeza", "cuerpo") if not campos.get(k)]
        if sin:
            informe.append("Sin %s: el pintado va sin %s, como hacía t3." % (" ni ".join("«%s»" % k for k in sin),
                                                                           "esa oración" if len(sin) == 1 else "esas oraciones"))
        if eventos:
            informe.append("Boca: %s (dentro de %.3f s); en el prompt de Viggle va dos veces, como en t3."
                           % (", ".join("%s %s" % (_mmss(t), "abre" if q == "opens" else "cierra") for t, q in eventos),
                              fotogramas / FPS))
        else:
            informe.append("Boca: vacía, no se añade nada.")
        informe.append("Los dos llevan «%s» (el del pintado al final; el de Viggle al final de detailed_description)."
                       % ADULTOS)
        return (pintado, viggle, "\n".join(informe))


NODE_CLASS_MAPPINGS = {
    "RafaInstruccionFraseSwap": RafaInstruccionFraseSwap,
    "RafaFraseSwap": RafaFraseSwap,
    "RafaPromptsSwapPintado": RafaPromptsSwapPintado,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "RafaInstruccionFraseSwap": "Instrucción de la frase del swap (Rafa)",
    "RafaFraseSwap": "Frase del swap (Rafa)",
    "RafaPromptsSwapPintado": "Prompts del swap pintado (Rafa)",
}
