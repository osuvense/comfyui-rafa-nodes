# comfyui-rafa-nodes

Custom nodes para ComfyUI. Categoría `rafa` en el menú de nodos.

## Instalación

```bash
cd /ruta/a/ComfyUI/custom_nodes
git clone https://github.com/osuvense/comfyui-rafa-nodes.git
```

En RunPod (LoraPilot):
```bash
cd /workspace/apps/comfy/custom_nodes
git clone https://github.com/osuvense/comfyui-rafa-nodes.git
```

Reiniciar ComfyUI tras la instalación. Los nodos con frontend JS (carpeta `web/`) requieren **reinicio completo del pod** al instalarse o actualizarse — no basta reiniciar solo el proceso de ComfyUI.

**Dependencias Python** (se instalan automáticamente vía `requirements.txt` en LoraPilot):
```
anthropic>=0.105.2
```

---

## Prompt Studio (Rafa) y Resolución (Rafa) — v2 (30/10/2026)

Lo que cambia con el tiempo vive en perfiles `.md` **fuera del repo**, en `RAFA_PERFILES_DIR` (por defecto `/workspace/perfiles_prompt`):

```
modelos/<id>.md      cómo escribir para cada base, si usa negative, resoluciones
lexicos/<id>.md      vocabulario de un finetune o merge
personajes/<id>.md   trigger, class, LoRAs por base, acabado (con variantes opcionales)
estetica.md          estética por defecto
```

Cada perfil lleva cabecera YAML entre `---` y cuerpo markdown; los archivos que empiezan por `_` se ignoran. Un perfil nuevo aparece al refrescar las definiciones de nodos.

- **Prompt Studio (Rafa)** (`RafaPromptStudio`, `rafa_prompt_studio.py`): escena + base + léxico + hasta tres personajes → `prompt`, `negative` y `razonamiento` (con avisos). Claude escribe la escena con marcadores `[P1]`-`[P3]` y el código pone el trigger y la class de cada personaje. Bloqueo duro de términos que sugieran menores. Caché por hash de inputs y del contenido de los perfiles; prompt caching de Anthropic; sin widgets dinámicos de display.
- **Resolución (Rafa)** (`RafaResolution`, `rafa_resolution.py`; v3.2 del 25/12/2026): desplegable con las `resoluciones` de los perfiles de `modelos/` y de `video/` (`[ancho, alto]` o `[ancho, alto, "nombre"]`; si el nombre dice «fija», como Viggle a 832×480, el lienzo no se adapta a la entrada) y orientación tal cual / vertical / horizontal / según la entrada. El ancho y el alto salen de la etiqueta, y `VALIDATE_INPUTS` acepta cualquier etiqueta con la forma «— ancho×alto», aunque ya no esté en la lista: un workflow guardado no se para porque falte el perfil en ese pod.
  - **Lo que declara el modelo en su perfil** (claves de la cabecera): `multiplo` (H3 y Viggle, 32; sin ella, el que se deduce de la resolución, y si el perfil falta, `info` lo avisa), `rejilla_fotogramas` ([17, 5] en H3: 17·n + 5) con `fotogramas_max` y `fotogramas_min` opcionales (Viggle: 345 y 90). Un vídeo que entra se corta al mayor número de fotogramas de la rejilla que quepa, y la salida `fotogramas` lo dice (Viggle exige que el clip tenga exactamente los fotogramas de `frames`).
  - **Puente con la entrada:** con una imagen, o los fotogramas de un vídeo, en `imagen`, el lienzo sigue su orientación. Ajustes:
    - «lienzo a la entrada»: toma su proporción, con los megapíxeles de la resolución elegida y los lados en el múltiplo del modelo. Solo se pierden los píxeles del redondeo.
    - «cortar al lienzo»: se queda la resolución elegida y recorta por donde diga `encuadre`.
    - «rellenar con negro» y «rellenar difuminado»: la entrada entera, sin recortar, con bandas que el modelo verá.
  - **Control del recorte:** `encuadre` (centro, arriba, abajo, izquierda, derecha o «según la máscara», que centra el recorte en la persona de `mascara`, unión de todos los fotogramas para que no se mueva). La salida `vista_previa` enseña el primer fotograma con lo que se queda en verde, lo que se corta oscurecido y la persona en amarillo. `info` avisa si se pierde más de un 5 % de un lado o si la persona no cabe entera. La salida `mascara` es la conectada, con el mismo recorte y al tamaño del lienzo.
  - **El mismo lienzo para varias entradas:** `ancho_fijo` y `alto_fijo` (conectados al `width` y `height` de otro nodo Resolución) fuerzan ese lienzo exacto, para que el último fotograma, un fotograma fijado o un pintado caigan en el mismo lienzo que el primero.
  - La salida `imagen` es la entrada ajustada al lienzo, sin estirar: la que va al nodo de vídeo. H3 estira la imagen de partida al lienzo, y Viggle recorta por su cuenta el clip que no le llega a 832×480. Las referencias no pasan por aquí: H3 y Viggle las escalan sin recortar, pero redondean cada lado a 32 px (deforma un 1-3 %). El lote se procesa por tramos de 16 fotogramas.

Tests locales, sin API: `python3 tests/test_prompt_studio.py`, `python3 tests/test_resolution.py` y `python3 tests/test_video.py`.

## Prompt Studio FreeFuse, Spans FreeFuse, Ideas y Elegir idea (02/11/2026)

- **Prompt Studio FreeFuse (Rafa)** (`RafaPromptStudioFreeFuse`, `rafa_prompt_studio_freefuse.py`): para apilar personajes con [FreeFuse](https://github.com/yaoliliu/FreeFuse). Igual que Prompt Studio, pero con hasta cuatro personajes y el prompt montado por bloques en orden fijo: `entorno. P1 con todo lo suyo. P2 … acabado`. Cada personaje aparece una sola vez por su trigger; dentro del bloque de uno, los demás se nombran por posición. Salida extra `freefuse_info`. Prompt Studio normal no cambia.
- **Spans FreeFuse (Rafa)** (`RafaFreeFuseSpans`): detrás de `PromptApprovalGate`. Recalcula desde el prompt aprobado `span_1`-`span_4` y `fondo` (literales, como los pide FreeFuse) para cablearlos a `FreeFuseConceptMap` (`concept_text_N`, `background_text`). Editar en la puerta no rompe los spans.
- **Ideas (Rafa)** (`RafaIdeas`, `rafa_ideas.py`): le pides a Claude una tanda de ideas de escena, como a un chat, y devuelve una lista numerada (y la lista, para lanzarlas en lote). Guarda un historial (`output/ideas/historial.jsonl`, o `RAFA_IDEAS_DIR`) para no repetir y para encadenar con `a_partir_de` («más como la 3, pero en un garaje»). Opción `para_freefuse`: cada personaje en su zona. Bloqueo duro de términos que sugieran menores, también en español.
- **Reparto FreeFuse (Rafa)** (`RafaRepartoFreeFuse`): el único sitio donde se eligen los personajes. Cuatro huecos con personaje + LoRA + fuerza («ninguno» = no entra; los huecos vacíos se compactan). Carga los LoRAs con `FreeFuseLoRALoader` (adapter `txr_<id>`) y saca `reparto`, que se conecta a Prompt Studio FreeFuse e Ideas (manda sobre sus desplegables). Spans FreeFuse saca además `adapter_1`-`adapter_4` para `FreeFuseConceptMap`: nada de nombres a mano ni de orden que mantener.
- **Elegir idea (Rafa)** (`RafaElegirIdea`): saca la escena número N de la lista, sin llamar a la API, para la `escena` de Prompt Studio.

## Vídeo: Cargar imagen con receta y Prompt de vídeo (07/11/2026; para MiniMax H3 desde el 25/12/2026)

Para animar una imagen que ya gusta, o meter a un personaje en un clip, sin escribir el prompt de vídeo a mano.

- **Receta** (`rafa_receta.py`, sin nodo; v2 del 31/12/2026, la usa la app Metadatos): `receta_de_archivo(path)` lee PNG, JPEG, WebP, MP4/MOV/M4V y WebM/MKV (este con ffprobe) sin Pillow ni paquetes, y saca la receta de ComfyUI, Draw Things o A1111. En ComfyUI recorre el grafo desde el nodo que guardó el archivo hasta el sampler que lo produjo: seed (siguiendo PrimitiveInt, Seed…), pasos, sampler, scheduler, cfg, modelo con su cadena de LoRAs (las que cargan de verdad, con fuerza; el Reparto FreeFuse con el LoRA de cada personaje desde el Elenco), CLIP, VAE, shift, tamaño y, en vídeo, fps, fotogramas y duración. El prompt es el que se usó: el `approved_text` de PromptApprovalGate en «produccion (bucle)» (en los otros modos el archivo guarda el de la vez anterior), el literal de los encoders o el de los registros. Prompt Studio y Prompt Studio FreeFuse apuntan cada prompt en `output/recetas/prompt_studio.jsonl` (o `RAFA_RECETAS_DIR`) y Prompt de vídeo, en `prompt_video.jsonl`: la fila se busca por el texto del prompt y, si no se puede, por las entradas del nodo, quedándose con la última escrita antes de la fecha del archivo. Lo que el flujo calcula al ejecutar queda en `avisos`, y todo el grafo, en `nodos`. `receta_de_png` es la misma función. Un chunk `rafa_receta` (lo escribirá la app) manda sobre todo lo demás. Pruebas: `tests/test_receta_archivos.py` (sin Pillow: `/usr/bin/python3 -I`).
- **Cargar imagen con receta (Rafa)** (`RafaCargarReceta`, `rafa_video.py`): como Load Image (sube el PNG tal cual, con sus metadatos) y saca además `receta` (JSON), `escena` y `prompt_original`.
- **Prompt de vídeo (Rafa)** (`RafaPromptVideo`, v2 del 25/12/2026, para MiniMax H3; hasta el 20/12 escribía para Wan 2.2 y MMAudio, que salieron del frente): un solo texto estructurado para imagen y sonido, en el formato de las guías oficiales de H3. Modos: «imagen a vídeo» y «texto a vídeo» (10Eros-Max), «swap con Viggle» y «swap con Ref2VA» (Alissonerdx). En imagen a vídeo, con `imagen_final` conectada, primer y último fotograma (FL2VA) o, sin `imagen`, solo el último (L2VA), con la primera línea exacta de la guía oficial (el código pone el plano final y la duración). Claude ve lo que va a ver H3: la imagen ya pasada por Resolución, o 6 fotogramas del clip guía con su segundo y las referencias (`ref_1`-`ref_4`) en el orden en que entran a H3.
  - **Entradas:** `peticion` (en español; admite tiempos), `dialogo` (frases literales, una por línea; van tal cual), `hablar` (solo sonidos, las frases, o que Claude proponga), `acento` (según la ficha del personaje, castellano, andaluz escrito como se pronuncia o inglés), cámara, intensidad, NSFW, `duracion_s` (4-30 s), `tiempos` (marcas cada 5 s si pasa de 7 s), `musica`; en el swap, `a_quien`, `audio_clip` (conservar el sonido del clip o rehacerlo), `transcripcion` y `boca` (segundos en que el actor abre la boca).
  - **Salidas:** `prompt_h3` (al `prompt` del nodo de H3), `fotogramas` (al `length`: la duración en la rejilla 17·n + 5; en el swap, la del clip), `guion` (en español, tramo a tramo, para leerlo y para el visor), `negativo` (el bloque de adultos; con `BasicGuider`, el de los flujos de H3, no actúa) y `razonamiento` (con los avisos).
  - **El código valida y repara** el formato: la primera línea de imagen a vídeo, los campos o las seis secciones y su orden, `<d>` cerrado y con su etiqueta de idioma, los hablantes (S1), (S2) en orden, las marcas de tiempo crecientes y dentro de la duración, la frase «All the people in the scene are adult men.» al final del campo principal, la música y el prefijo `body_swap: ` de Alissonerdx. En Viggle no admite órdenes («replace», «swap»…). Lo que no repara vuelve una vez a Claude. Bloqueo de términos que sugieran menores o mujeres, en inglés y en español, también dentro del diálogo. Si la API rechaza la petición (refusal), lo dice; en los modelos 5.x pide el fallback del servidor (`server-side-fallback-2026-07-01`) y, si no se admite, sigue sin él.
  - **Perfiles** fuera del repo: `perfiles_prompt/video/<id>.md` (lo propio de cada modelo: `h3_10eros`, `h3_viggle`, `h3_ref2va_alissonerdx`; «auto» elige el del modo) y la voz de cada personaje en `personajes/<id>.md` (`voz`, `acento`, `habla`). El nodo de resoluciones lee de los mismos perfiles el múltiplo y la rejilla.
  - Valores por defecto (Rafa, 25/12/2026): sin diálogo escrito, solo gemidos y respiración; acento según la ficha; en el swap con Viggle se queda el sonido del clip; sin música. Modelo de Claude por defecto: `claude-sonnet-5-5`.


## Cargar modelo sin carga dinámica (Rafa) (31/12/2026)

- **Cargar modelo sin carga dinámica (Rafa)** (`RafaCargarModeloSinDinamica`, `rafa_cargar_modelo.py`): el «Load Diffusion Model» (UNETLoader) de siempre, con los mismos widgets en el mismo orden (`unet_name`, `weight_dtype`), pero ese modelo se carga sin la carga dinámica de memoria de ComfyUI (dynamic VRAM, comfy-aimdo): como con `--disable-dynamic-vram`, solo para él. El resto de modelos del pod sigue con la carga dinámica y no hay que reiniciar ComfyUI.
  - **Para qué:** FreeFuse en un pod de la plantilla de vídeo (ComfyUI 0.49.3). Medido el 31/12/2026 en una RTX 5090 con 3 personajes a 1024×1360: con UNETLoader, 20 s por paso y la GPU al 6 %; con este nodo, 0,97 s por paso (12 s la imagen entera con el modelo ya cargado) y la misma escena. Krea 2 sin FreeFuse va igual con los dos (0,3 s por paso) y H3 no cambia (1,65 s por paso antes y después). La causa exacta dentro de la ruta dinámica de la 0.49.3 no está aislada (la 0.34.0 también arranca con la carga dinámica y allí FreeFuse va bien).
  - **Cómo:** el parámetro oficial `disable_dynamic` de `comfy.sd.load_diffusion_model` (el que usa ComfyUI para TorchCompileModel, el multi-GPU y los hooks). Si la ComfyUI no lo admite, carga igual que UNETLoader. Tras cargar comprueba `is_dynamic()` y lo dice en el registro (aviso si el modelo sigue dinámico).
  - Para cambiarlo en un flujo: sustituir el nodo «Load Diffusion Model» por este; los valores guardados valen tal cual.

Test local, sin ComfyUI: `python3 tests/test_cargar_modelo.py`.

## Vídeo: swap pintado — Instrucción de la frase, Frase y Prompts (31/12/2026)

Para el flujo «Vídeo · swap pintado»: se pinta el primer fotograma del clip con AnyPaint y la LoRA del personaje, y Viggle Remake hace el vídeo con ese pintado fijado en el fotograma 0. Estos tres nodos (`rafa_swap_pintado.py`, sin API ni dependencias) hacen dentro del grafo lo que en la tanda t3 del 27-28/12/2026 hacía el lanzador en Python, con el mismo texto letra a letra.

- **Instrucción de la frase del swap (Rafa)** (`RafaInstruccionFraseSwap`): sin entradas. Saca la instrucción de t3 para el VLM (Qwen3.5 9B con `TextGenerateV2`, que ve el recorte del actor y tres fotogramas del clip): describir al hombre que se cambia en cuatro líneas, `quien`, `accion`, `cabeza` y `cuerpo`.
- **Frase del swap (Rafa)** (`RafaFraseSwap`): entra la respuesta del VLM (`texto_vlm`) tal cual, sin `RegexReplace` delante: la limpieza la hace el nodo, línea a línea. Quita las palabras vetadas (young, youth, apparent age y variantes), cambia por «adult» las de menores (boy, teen, kid, lad…; la misma lista que «Vídeo · swap automático»), parte las cuatro líneas (admite viñetas, negritas, tildes y etiquetas en inglés) y recorta `quien` a 12 palabras. Como en t3, solo `accion` es imprescindible: si falta, se queda vacía al limpiarla o copia el ejemplo de la instrucción, para con un error que dice por qué y cómo seguir; si falta `quien`, `cabeza` o `cuerpo`, sigue y lo avisa en el informe (el pintado va sin esa oración, como en t3; `quien` no entra en ningún prompt). Salidas: `frase` (las cuatro líneas limpias; la que falte, solo con su etiqueta), `accion`, `cabeza`, `cuerpo` e `informe`. No hace la comprobación con SAM de t3: el actor sale de la máscara del fotograma 0.
- **Prompts del swap pintado (Rafa)** (`RafaPromptsSwapPintado`): entran `frase`, `personaje` (Frypex, el de t3: su disparador y descriptor abren los dos prompts), `orientacion` (solo va al informe: en t3 el clip vertical llevó la misma plantilla) y, opcionales, `boca` y `fotogramas`. Salidas:
  - `prompt_pintado`, para AnyPaint: el personaje, la acción, la cabeza y el cuerpo del VLM, la frase de desnudo y de luz, y al final «All the people in the scene are adult men.».
  - `prompt_viggle`, para Viggle Remake: sus seis secciones, con la acción del VLM; la frase de adultos cierra `detailed_description`.
  - `informe`, en español.
  - **Boca** (opcional): los segundos en que el actor abre o cierra la boca, cada tiempo con su verbo, delante o detrás, y separados por comas, punto y coma, líneas o «y» («1.625 abre, 2.708 cierra, 4.792 abre», «abre 1.625, cierra 2.708»; el orden puede cambiar de un tramo a otro; también MM:SS.mmm, «opens/closes» o la lista de `boca_t3.json`; sin verbo, abre). Si no se sabe de qué tiempo es un verbo («1.625 abre cierra 2.708»), para con un error. Solo cambia el prompt de Viggle y, como en t3, la lista va dos veces. Vacía, no se añade nada. `fotogramas` (124 por defecto, a 24 fps) sirve para comprobar que los tiempos caen dentro del clip.
  - Si la frase (escrita a mano, por ejemplo) trae una palabra vetada (young, apparent age… o las de menores: boy, teen, kid…), no la limpia: para con un error.

Test local, sin ComfyUI: `python3 tests/test_swap_pintado.py` (con las frases de t3 tienen que salir sus prompts letra a letra).

## Nodo 1 — Tamaño del nodo (menú contextual)

Añade **"Tamaño del nodo..."** al menú contextual (click derecho) de cualquier nodo.

Permite fijar ancho y alto con valores numéricos exactos. Muestra el tamaño actual, el mínimo calculado por LiteGraph, y avisa si el valor introducido está por debajo del mínimo.

**Uso:** Click derecho sobre cualquier nodo → Tamaño del nodo...

- Muestra ancho y alto actual
- Muestra el tamaño mínimo calculado por LiteGraph para ese nodo
- Aviso naranja si el valor introducido está por debajo del mínimo (LiteGraph lo ignoraría)
- Al aplicar, clampea automáticamente al mínimo si el valor es menor
- Enter para aplicar, Escape o clic fuera para cerrar

**Notas:** Solo nodos — no afecta a grupos ni reroutes. Requiere ComfyUI con soporte de extensiones JS (frontend ≥ v1.x). Es puro JS, no requiere Python.

---

## Nodo 2 — Resolución Preset (legacy)

> En la categoría `rafa/legacy` desde el 30/10/2026. Lo sustituye **Resolución (Rafa)**; se conserva porque lo usan workflows guardados y el bot.

Selector de resoluciones estándar para FLUX, ZIT y WAN. Outputs: `width` y `height` como INT, listos para conectar directamente a cualquier nodo que los necesite.

| Preset | Vertical | Horizontal |
|--------|----------|------------|
| FLUX — Retrato (1024×1024) | 1024 × 1024 | 1024 × 1024 |
| FLUX — Cuerpo entero (832×1216) | 832 × 1216 | 1216 × 832 |
| ZIT — Retrato (1024×1024) | 1024 × 1024 | 1024 × 1024 |
| ZIT — Cuerpo entero (832×1248) | 832 × 1248 | 1248 × 832 |
| ZIT 1536 — Retrato (1536×1536) | 1536 × 1536 | 1536 × 1536 |
| ZIT 1536 — Cuerpo entero (1248×1872) | 1248 × 1872 | 1872 × 1248 |
| WAN — 480p (480×832) | 480 × 832 | 832 × 480 |
| WAN — 720p (720×1280) | 720 × 1280 | 1280 × 720 |
| WAN — Cuadrado (1024×1024) | 1024 × 1024 | 1024 × 1024 |

---

## Nodo 3 — Claude Prompt Generator (legacy)

> En la categoría `rafa/legacy` desde el 30/10/2026. Lo sustituye **Prompt Studio (Rafa)**; clase, firma e inputs intactos porque lo importa el bot.

**Meganodo** de generación de prompts vía Claude API (refactor paradigm-shift-aware, jun 2026). Tres ejes de control:

**1. Modo:**

| Modo | Comportamiento |
|------|---------------|
| `LoRA solo` | Comportamiento clásico por toggles de LoRA. El paradigma lo da cada LoRA (pre-shift describe todo; post-shift enmascara). NO inyecta taste profile |
| `Improvisacion sin LoRA` | Ignora los toggles; el LLM monta el prompt desde una idea vaga + taste profile (si está activo). Para probar modelos a pelo |
| `LoRA + improvisacion` | Triggers de LoRA + taste profile combinados |

**2. Modelo destino** — cambia las reglas de prompting que se le dan al LLM:

| Target | Reglas |
|--------|--------|
| `Z-Image Turbo` | Prosa single-encoder Qwen3-4B |
| `Klein / FLUX.2` | Prosa single-encoder Qwen3-8B, CFG real, usa `negative` |
| `FLUX.1 legacy` | Dual encoder — rellena `clip_l` + `t5xxl` por separado |
| `Chroma1-HD` | Prosa + tags de calidad, usa `negative` |

**3. Taste profile** — ADN estético embebido (destilado de los captions de producción), activable. Solo actúa en los modos de improvisación; `taste_profile_override` permite sustituirlo puntualmente in-canvas sin tocar código.

**LoRAs soportadas:** `ceylan` / `lexte` / `yum` (pre-shift ZIT: el prompt describe todo con su vocabulario) y `ceyblan` (**post-shift**: su trigger absorbe la identidad → el nodo NO describe rasgos invariantes — calva, barriga, vello, bigote, pies, genitales — solo lo variable: escena, pose, ropa, luz, cámara). No combinar `ceyblan` con `ceylan` (mismo personaje).

**Outputs:** `prompt`, `razonamiento`, `clip_l`, `t5xxl`, `negative`. Los tres últimos solo se rellenan cuando el target los usa.

**Dials:** `nsfw` (explicit / suggestive / sfw), `framing` (auto / portrait / upper body / full body / genital close-up), `variants` (1–6, van al campo `razonamiento`), `creativity` (mapea a temperature), `seed` (cache buster: fijo = reutiliza cache sin gastar tokens; randomize/increment = fuerza variante nueva), `extra_directives`.

**Compatibilidad:** un workflow viejo carga con los defaults (`LoRA solo` + `Z-Image Turbo`) y se comporta idéntico al nodo original. Modelo de Claude por defecto: `claude-sonnet-4-6` (editable).

**Coste (10 jun 2026):** los LoRAs pre-shift llevan **caption digests embebidos** (destilado medido de su corpus de training: anclas léxicas con tasas, estructura del caption tipo, cobertura y sesgos) en lugar de cargar los captions completos de disco — se eliminó `claude_context_*.txt` y con ello ~8-45k tokens de input por llamada. Además el system prompt usa **prompt caching de Anthropic** (bloque estable cacheado 5 min → re-llamadas por seed a ~0.1x), hay fallback automático si el modelo depreca `temperature`, y el usage (in/out/cache) se imprime en consola por llamada.

---

## Nodo 3b — Prompt Approval Gate (Rafa)

Checkpoint humano entre el Prompt Generator y la inferencia, **con UI inline en el propio nodo** (sin ventana emergente). Resuelve el flujo: generar un prompt → revisarlo/editarlo → correr la inferencia solo cuando guste → generar imágenes en bucle con ese mismo prompt sin volver a llamar a la API.

| Modo | Comportamiento |
|------|---------------|
| `revisar y editar` | Pausa el workflow al llegar aquí: el prompt entrante cae en el campo `approved_text` del nodo, el nodo se resalta y su botón pasa a "⏸ APROBAR Y GENERAR (pausado)". Editas en el campo y pulsas el botón → continúa con el texto editado (1 imagen). |
| `produccion (bucle)` | NO pausa: emite directamente `approved_text` (el prompt ya aprobado). Con **Auto Queue** + seed del KSampler en `randomize`, genera en bucle sin re-pedir a la API. Con `approved_text` vacío corta la ejecución con un mensaje útil (ExecutionBlocker). |

**Reglas de oro del bucle:** seed del **generador** en `fixed` (si está en randomize, cada imagen re-pide a la API); seed del **KSampler** en `randomize` + Auto Queue. Conexión: `Generator → Gate → encoder/KSampler`. Inputs `negative`/`clip_l`/`t5xxl` pasan tal cual (en v1 solo se edita el prompt positivo).

Robustez: Cancel nativo de ComfyUI respetado (tick 0,3 s), refresh de página con pausa viva recupera el estado (GET `/rafa/prompt_gate/pending`), `execution_interrupted`/`error` limpian el estado. Nodo con `web/` → **reinicio completo del pod** al instalar/actualizar.

---

# Sistema de captioning post-shift (nodos 4 → 5 → 6)

Pipeline de captioneo para LoRA training bajo el **paradigma de enmascarado** (masked captioning): lo que el caption DESCRIBE no se aprende como identidad; lo que DEJA SIN DESCRIBIR queda anclado al trigger word. El sistema decide por observación qué es invariante en cada dataset (→ se enmascara) y qué varía (→ se describe), sin nada hardcodeado por personaje.

Flujo en un solo Queue: **Dataset Profiler** (analiza el dataset como conjunto, propone) → **Profile Review Pause** (el operador revisa/edita el perfil — la máquina propone, el operador decide) → **Caption Generator** (captiona imagen a imagen aplicando el perfil validado).

Conexiones: `dataset_profile` del Profiler ⇒ input del Pause ⇒ input `dataset_profile` del Captioner (convertir el widget a input: click derecho → Convert widget to input).

---

## Nodo 4 — Claude Dataset Profiler (Rafa)

Primer nodo del sistema: mira el dataset **como conjunto** y emite un Dataset Profile en Markdown (inglés) con: invariantes propuestos a enmascarar (Confident / Borderline con tasas de presencia), rasgos variables a describir, vocabulario canónico de escena (consistencia léxica) y reporte de curación (familias de frames de vídeo, sospechas de origen IA, overlays/watermarks, baja calidad).

**Diseño barato:** submuestreo determinista por stride uniforme (`sample_size`, 12 por defecto) + baja resolución (768 px lado largo). Una sola llamada API por dataset (~céntimos). Cada imagen va precedida de su `Filename:` real para que las referencias de curación sean mapeables.

**El perfil es una PROPUESTA:** el modelo marca lo dudoso como "operator must verify" y nunca finaliza decisiones de keep/discard. La revisión humana es el nodo 5.

**Parámetros:**

| Parámetro | Tipo | Default | Notas |
|-----------|------|---------|-------|
| `image_folder` | STRING | — | Carpeta del dataset (jpg, jpeg, png, webp, bmp) |
| `caption_mode` | dropdown | Identidad-persona | Debe coincidir con el del Captioner; determina qué clase de invariante se busca |
| `sample_size` | INT | 12 | Imágenes a muestrear (stride determinista) |
| `model` | STRING | claude-opus-4-8 | Editable |
| `temperature` | FLOAT | 0.20 | Opus 4.8/4.7 la deprecan → el nodo la omite solo si el modelo la rechaza (muestreo por `effort`) |
| `effort` | dropdown | high | `output_config.effort` de la API (low/medium/high/xhigh/max) |
| `thinking` | dropdown | adaptive | adaptive = default de producción (mejor razonamiento estado-vs-identidad); disabled = más rápido/barato |
| `prompt_caching` | BOOLEAN | True | Cachea el system prompt; surfacea `cache_w`/`cache_r` en el log |
| `output_profile_path` | STRING | — | Relleno → además escribe el perfil a fichero (.md) como documentación del dataset |
| `api_key` | STRING | — | Vacío = variable de entorno `ANTHROPIC_API_KEY` |

**Outputs:** `dataset_profile` (el perfil completo) y `log` (muestra, tokens, cache).

---

## Nodo 5 — Profile Review Pause (Rafa)

Checkpoint humano del sistema: se coloca **entre el Profiler y el Captioner** y pausa el workflow en un solo Queue para revisar/editar el Dataset Profile antes de que llegue al Captioner.

**Mecánica:** el backend empuja el perfil al navegador (WebSocket `rafa.profile_review`) y bloquea; el frontend (`web/js/profile-review-pause.js`) abre un modal con el perfil en un textarea editable; **Reanudar** devuelve el texto editado (POST `/rafa/profile_review/resume`) y desbloquea. El output `dataset_profile` emite la versión editada.

**Controles del modal:**
- **Reanudar** (o Ctrl+Enter) — envía el texto tal cual esté y reanuda el workflow
- **Cancelar workflow** — aborta la ejecución entera (el Captioner no corre, no gasta API)
- **Minimizar** (o Esc) — oculta el modal SIN perder la edición; queda un botón flotante "Revisión pendiente" para reabrirlo
- Click fuera del panel NO cierra (no se pierde una edición larga por un misclick)

**Robustez:**
- El Cancel nativo de ComfyUI también libera la pausa (check de interrupt cada 0.3 s)
- Refresh de página con pausa viva: el modal se reabre solo (GET `/rafa/profile_review/pending`)
- Dos nodos Pause en un workflow: las revisiones se encolan y se muestran una a una
- Si el workflow se interrumpe o falla, el modal se cierra solo

**Parámetros:**

| Parámetro | Tipo | Default | Notas |
|-----------|------|---------|-------|
| `dataset_profile` | STRING (input) | — | Conexión desde el Profiler |
| `enabled` | BOOLEAN | True | OFF = passthrough sin pausa (vía exprés / re-runs con perfil ya validado) |

Sin llamadas a la API de Claude: es un nodo de control puro. Al actualizarlo aplica el gotcha de nodos con `web/`: **reinicio completo del pod**.

---

## Nodo 6 — Claude Caption Generator (Rafa)

Captiona datasets de LoRA training con **Claude API con visión**, imagen a imagen a resolución plena, aplicando el paradigma de enmascarado. Recibe una carpeta, itera internamente y guarda un `.txt` por imagen (mismo nombre base). Sin dependencias de nodos externos de carga de imágenes.

**Formato de salida:** prosa pura en inglés (single-encoder Qwen3), rango de palabras configurable (35–80 por defecto), trigger word antepuesto con case canónico forzado por código (`_enforce_trigger`, no depende del modelo).

**`caption_mode`** (debe coincidir con el del Profiler):

| Modo | Qué enmascara | Qué describe |
|------|--------------|--------------|
| `Identidad-persona` | Identidad facial/corporal permanente del personaje (incl. genitales si es consistentemente la misma persona) | Escena, pose, ropa, luz, cámara, expresión |
| `Anatomía-sujeto-específico` | La anatomía permanente del sujeto (identidad: forma/tamaño característicos) | El ESTADO, por ser controlable: erección, posición del prepucio, agarre, ángulo, luz — descripción clínica |
| `Concepto-acción-pose` | El concepto/acción que se enseña (lo absorbe el trigger) | La anatomía (varía entre sujetos) y todo lo demás |
| `Estilo` | El estilo (lo absorbe el trigger) | El contenido de la imagen |
| `Custom` | Lo que digan `invariant_traits` + `extra_instructions` | — |

**Fuentes del perfil (precedencia):** `invariant_traits` y `canonical_vocabulary` rellenos MANDAN; vacíos + `dataset_profile` conectado → se extraen del perfil (solo invariantes **Confident**; los Borderline se reportan pero no se enmascaran solos).

**Reglas de observación embebidas:** el system prompt incluye las mitigaciones de observación de nivel imagen (14 reglas), p. ej. describir solo lo visible, no inventar acabado/esmalte de uñas (regla 14), estado ≠ identidad.

**Parámetros:**

| Parámetro | Tipo | Default | Notas |
|-----------|------|---------|-------|
| `image_folder` | STRING | — | Carpeta del dataset |
| `trigger_word` | STRING | — | Se antepone a cada caption con su case exacto |
| `caption_mode` | dropdown | Identidad-persona | Ver tabla |
| `nsfw` | BOOLEAN | True | Mode-aware: difiere siempre a `invariant_traits` (en Identidad-persona los genitales siguen enmascarados aunque esté ON) |
| `min_words` / `max_words` | INT | 35 / 80 | Rango de palabras post-shift |
| `model` | STRING | claude-opus-4-8 | Editable |
| `temperature` | FLOAT | 0.20 | Opus 4.8/4.7 la deprecan → se omite automáticamente si el modelo la rechaza |
| `max_images` | INT | 0 | 0 = todas; 1 = modo prueba |
| `dataset_profile` | STRING | — | Perfil del Profiler (conexión nodo a nodo vía Pause, o pegado) |
| `invariant_traits` | STRING | — | Si está relleno, MANDA sobre el perfil |
| `canonical_vocabulary` | STRING | — | Si está relleno, MANDA sobre el perfil |
| `extra_instructions` | STRING | — | Instrucciones por sesión |
| `effort` | dropdown | high | Igual que el Profiler |
| `thinking` | dropdown | adaptive | Default de producción (mejor observación; la alucinación de detalle fino la corta la regla 14) |
| `prompt_caching` | BOOLEAN | True | El system prompt es idéntico en todo el batch → se cobra una vez |
| `output_dir` | STRING | — | Vacío = misma carpeta que las imágenes |
| `save_captions` | BOOLEAN | True | False = preview sin escribir |
| `skip_existing` | BOOLEAN | True | Salta imágenes con `.txt` existente — permite reanudar batches |
| `api_key` | STRING | — | Vacío = variable de entorno `ANTHROPIC_API_KEY` |

**Outputs:** `last_caption` (conectar a Show Text para preview) y `log` (estado por imagen OK/SKIP/ERROR + tokens + cache).

---

## Notas generales

- Probado en ComfyUI Desktop v0.16.4 (Mac) y ComfyUI en RunPod (RTX 4090 / RTX 5090)
- El nodo de menú contextual es puro JS, no requiere Python
- Los nodos Python requieren reinicio de ComfyUI tras la instalación; los que tocan `web/` (nodos 1, 3b y 5), **reinicio completo del pod**
- `ANTHROPIC_API_KEY` debe configurarse como **secret** en la plantilla de RunPod (no como variable normal)
- SDK mínimo: `anthropic>=0.105.2` (soporte nativo de `output_config`/`thinking`; con SDKs viejos los nodos hacen fallback vía `extra_body`)
- **Opus 4.8/4.7 deprecan `temperature`** (la API devuelve 400): los nodos lo detectan, reintentan sin ella y no la reenvían el resto del batch — el muestreo se controla con `effort`
- Gotcha para futuros nodos con side-effect de escritura: declarar `IS_CHANGED` (los nodos 4, 5 y 6 usan `NaN` para forzar re-ejecución en cada Queue) o ComfyUI los cachea y no los re-ejecuta
