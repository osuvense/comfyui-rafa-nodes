# -*- coding: utf-8 -*-
"""Tests locales de Prompt Approval Gate (Rafa), sin ComfyUI (servidor y ejecución simulados).
Uso:  python3 tests/test_gate.py
27/12/2026: modo «seguir sin parar (prompt nuevo)» y salida «ui» con lo emitido (approved_text).
"""
import os
import sys
import threading
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))


class _Rutas:
    def post(self, _ruta):
        return lambda f: f

    def get(self, _ruta):
        return lambda f: f


class _Servidor:
    enviados = []

    def send_sync(self, evento, datos):
        _Servidor.enviados.append((evento, datos))


class _PromptServer:
    instance = types.SimpleNamespace(routes=_Rutas(), send_sync=_Servidor().send_sync)


class _Interrumpido(Exception):
    pass


class _Bloqueo:
    def __init__(self, msg):
        self.msg = msg


sys.modules["server"] = types.SimpleNamespace(PromptServer=_PromptServer)
sys.modules.setdefault("aiohttp", types.SimpleNamespace(web=types.SimpleNamespace(json_response=lambda d: d)))
comfy = types.ModuleType("comfy")
comfy.model_management = types.SimpleNamespace(throw_exception_if_processing_interrupted=lambda: None,
                                               InterruptProcessingException=_Interrumpido)
sys.modules["comfy"] = comfy
sys.modules["comfy.model_management"] = comfy.model_management
ce = types.ModuleType("comfy_execution")
ce.graph = types.SimpleNamespace(ExecutionBlocker=_Bloqueo)
sys.modules["comfy_execution"] = ce
sys.modules["comfy_execution.graph"] = ce.graph

import prompt_approval_gate as pg  # noqa: E402
import rafa_video as rv  # noqa: E402

G = pg.PromptApprovalGate
OK = 0


def check(cond, msg):
    global OK
    if not cond:
        raise AssertionError(msg)
    OK += 1


# los modos: revisar sigue siendo el primero (el de por defecto) y producción conserva su texto exacto
check(pg.MODES == [pg.MODE_REVIEW, pg.MODE_AUTO, pg.MODE_PROD] and pg.MODE_PROD == "produccion (bucle)", pg.MODES)
check(G.INPUT_TYPES()["required"]["mode"][1]["default"] == pg.MODE_REVIEW, "por defecto, revisar")
check(rv.PUERTA_PROD == pg.MODE_PROD, "el nodo de vídeo reconoce el modo producción de la Puerta")

# sin parar: deja pasar el prompt que llega y lo devuelve en «ui» para guardarlo en approved_text
r = G().gate("PROMPT NUEVO", pg.MODE_AUTO, negative="neg", approved_text="VIEJO", node_id="9")
check(r["result"] == ("PROMPT NUEVO", "neg", "", "") and r["ui"] == {"approved_text": ["PROMPT NUEVO"]}, r)
# sin parar y sin prompt que llegue: el aprobado; sin nada: corta la inferencia
r = G().gate("", pg.MODE_AUTO, approved_text="VIEJO", node_id="9")
check(r["result"][0] == "VIEJO", r)
r = G().gate("", pg.MODE_AUTO, approved_text="", node_id="9")
check(isinstance(r[0], _Bloqueo), r)
check(G.IS_CHANGED(mode=pg.MODE_AUTO, approved_text="a") == G.IS_CHANGED(mode=pg.MODE_AUTO, approved_text="b"),
      "sin parar: la caché la decide el prompt que llega, no el aprobado")

# producción: igual que antes (emite el aprobado, sin «ui»)
r = G().gate("PROMPT NUEVO", pg.MODE_PROD, approved_text="APROBADO", node_id="9")
check(r == ("APROBADO", "", "", ""), r)


# revisar: pausa, Rafa edita y aprueba; sale lo editado, también en «ui»
def aprobar_luego():
    import time
    for _ in range(100):
        if G.pending_list():
            G.resolve("9", "resume", "EDITADO")
            return
        time.sleep(0.01)


threading.Thread(target=aprobar_luego).start()
r = G().gate("PROMPT NUEVO", pg.MODE_REVIEW, node_id="9")
check(r["result"][0] == "EDITADO" and r["ui"] == {"approved_text": ["EDITADO"]}, r)
check(_Servidor.enviados and _Servidor.enviados[-1][1]["prompt"] == "PROMPT NUEVO", _Servidor.enviados)

print(f"OK {OK}")
