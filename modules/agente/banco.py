"""
Banco de pruebas: corre la función original y la propuesta con los mismos datos, compara resultados y tiempo.
Vive en su propio proceso y solo recibe funciones que autocodigo.es_pura() dio por inofensivas
(sin archivos, red, programas ni estado).  Lee un JSON por la entrada:  python -m modules.agente.banco
"""

import copy
import importlib
import json
import os
import sys
import time

RONDAS = 7


def _correr(f, args):
    args = copy.deepcopy(args)
    try:
        return "ok", repr(f(*args)), repr(args)
    except Exception as e:
        return "error", type(e).__name__, repr(args)


def _tiempo(f, casos, veces):
    lotes = [copy.deepcopy(casos) for _ in range(veces)]
    t = time.perf_counter()
    for lote in lotes:
        for args in lote:
            f(*args)
    return time.perf_counter() - t


def main():
    d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    sys.path.insert(0, os.getcwd())
    from utils.logger import logger
    logger.log_file = os.devnull            # lo de aquí no es historia de Éter

    modulo = importlib.import_module(d["modulo"])
    clase, _, nombre = d["funcion"].rpartition(".")
    dueno = getattr(modulo, clase) if clase else modulo
    vieja = dueno.__dict__[nombre]
    espacio = dict(modulo.__dict__)
    exec(compile(d["codigo"], "<propuesta>", "exec"), espacio)
    nueva = espacio[nombre]

    def llamable(f):
        if isinstance(f, staticmethod):
            return f.__func__
        if isinstance(f, classmethod):
            return f.__func__.__get__(dueno)
        return f.__get__(object.__new__(dueno)) if clase else f

    vieja, nueva = llamable(vieja), llamable(nueva)
    utiles, distintos, arreglados = [], [], 0
    for args in d["casos"]:
        a, b = _correr(vieja, args), _correr(nueva, args)
        if a[0] == b[0] == "error" and a[1] in ("TypeError", "AttributeError"):
            continue                        # el caso no tenía sentido para esta función
        if a == b:
            utiles.append(args) if a[0] == "ok" else None
        elif a[0] == "error" and b[0] == "ok":
            arreglados += 1
        else:
            distintos.append({"datos": repr(args)[:200], "antes": a[1][:200], "ahora": b[1][:200]})
    r = {"iguales": len(utiles), "distintos": distintos[:3], "arreglados": arreglados}
    if utiles and not distintos:
        veces = max(1, min(20000, int(0.02 / max(_tiempo(vieja, utiles, 1), 1e-7))))
        pares = [(_tiempo(vieja, utiles, veces), _tiempo(nueva, utiles, veces)) for _ in range(RONDAS)]
        r["antes_us"] = min(p[0] for p in pares) / veces / len(utiles) * 1e6
        r["ahora_us"] = min(p[1] for p in pares) / veces / len(utiles) * 1e6
    print("RESULTADO " + json.dumps(r), flush=True)
    os._exit(0)


if __name__ == "__main__":
    main()
