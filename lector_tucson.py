"""
lector_tucson.py — DendroLen

Lectura de archivos Tucson (.rwl), copiada del lector de DPI 2.5.0
(modulo_codatacion.py) para que los dos programas lean exactamente las mismas
series de un mismo archivo. DendroLen tenía tres lectores propios —el de la
serie maestra, el de unir archivos y el de retomar una medición— y ninguno
leía como DPI.

El lector procesa bien cuatro defectos de archivos reales que antes se leían
mal y sin avisar: el ID pegado al año, dos registros en una misma línea, un
espacio de más que corre los campos y un mismo ID usado por dos cores. Y lee
los valores como DPI: la precisión de cada serie sale de su marcador de fin,
el 998 es el 999 codificado y un ancho de cero es un anillo ausente, no un
año sin dato.

El código se aparta de la copia en un solo punto: `_lineas_tucson` salta
también las líneas que empiezan con `;`, como hacían los lectores anteriores
de DendroLen.
"""

import os
import re
import logging

import pandas as pd

from constantes import (
    TUCSON_SAMPLE_ID_WIDTH as TUCSON_MAX_CHARS_ID,
    TUCSON_TERMINATOR as TUCSON_VALOR_FIN,
    TUCSON_VALOR_FALTANTE, TUCSON_VALOR_999, TUCSON_DIVISOR,
)

logger = logging.getLogger(__name__)


_TUCSON_ANIO = re.compile(r"\s*(-?\d{1,4})\s*")
_TUCSON_ENTERO = re.compile(r"-?\d+")
_TUCSON_4DIG = re.compile(r"\d{4}")


def _partir_registros_tucson(linea: str, ids_validos=None):
    """Parte una línea Tucson en registros: [(id_serie, año, valores)].

    El formato es de ancho fijo —columnas 1-8 el ID, 9-12 el año del registro,
    luego hasta diez campos de 6— y así se lee primero. Pero los archivos
    reales traen tres defectos que la lectura estricta procesa MAL Y EN
    SILENCIO, que es lo peligroso:

    1. **Falta el espacio entre el ID y el año.** `AM21FAH1818` se leía como
       serie `AM21FAH1` en el año 818: una serie fantasma mil años antes, y la
       serie real perdiendo su primer registro. Se reintenta con el ID en 1-7.

    2. **Dos registros pegados en una línea** (falta un salto de línea). Al
       leer solo los diez primeros campos, el segundo registro se descartaba:
       en CLL.TXT eso borraba los años 1960-1969 de CLL500A sin avisar.

    3. **Un espacio de más que corre los campos.** En RFO.txt una línea con un
       espacio extra hacía que el tercer campo quedara `"0    0"`, que no es
       número: la lectura cortaba ahí e inventaba una serie en el año 120.
       Se detecta porque aparece un "segundo registro" cuyo ID no encabeza
       ninguna línea del archivo, y entonces la línea se relee separando por
       espacios en vez de por columnas.

    Los valores se devuelven CRUDOS, con su marcador de fin incluido: quién
    corta y con qué divisor es decisión de quien llama, que es donde está la
    tabla de precisiones.

    `ids_validos` es el conteo de cuántas líneas encabeza cada ID del archivo
    (ver `_ids_que_encabezan`). Hace falta para los casos 1 y 3, que se
    reconocen por cuántas veces aparece un ID; sin él solo se corrige el 2.
    """
    out, o = [], 0
    while o < len(linea) and linea[o:].strip():
        sid, base = linea[o:o + TUCSON_MAX_CHARS_ID].rstrip(), o + 12
        m = _TUCSON_ANIO.fullmatch(linea[o + 8:o + 12])
        if m and _pegado_al_id(linea, o, ids_validos):
            m = None          # defecto 1: la lectura de 8 "funciona" pero miente
        if not m:
            # Defecto 1: el ID ocupa 7 y el año empieza en la columna 8.
            sid, base = linea[o:o + 7].rstrip(), o + 11
            m = _TUCSON_ANIO.fullmatch(linea[o + 7:o + 11])
            if not m:
                break
        anio, vals, p = int(m.group(1)), [], base
        while p < len(linea) and len(vals) < 10:
            tok = linea[p:p + 6].strip()
            if not tok or not _TUCSON_ENTERO.fullmatch(tok):
                break
            vals.append(int(tok))
            p += 6
        if not sid or not vals:
            break
        out.append((sid, anio, vals))
        while p < len(linea) and linea[p] == " ":
            p += 1
        o = p
    # Defecto 3: un "segundo registro" con ID desconocido delata que los
    # campos están corridos, no que haya dos registros.
    if len(out) > 1 and ids_validos is not None:
        if any(r[0] not in ids_validos for r in out[1:]):
            return _registros_por_espacios(linea)
    return out


def _pegado_al_id(linea: str, o: int, ids_validos) -> bool:
    """¿El año viene pegado al ID, sin el espacio separador?

    `AM21FAH1818` se lee por ancho fijo como serie `AM21FAH1` en el año 818, y
    esa lectura NO falla: hay que detectarla por otra vía. Dos señales que solo
    coinciden en el caso pegado:

    * Las columnas 8-11 son cuatro dígitos seguidos. En una línea bien escrita
      la columna 8 es el separador, así que ahí hay un espacio (`" 182"`).
    * El ID de 8 aparece en una sola línea del archivo, mientras su prefijo de
      7 encabeza varias. Es decir, el ID largo no existe como serie: es el
      corto con el primer dígito del año encima.

    Sin la tabla de IDs no se puede comprobar la segunda, y se deja pasar: más
    vale no corregir que corregir de más.
    """
    if ids_validos is None or o != 0:
        return False
    if not _TUCSON_4DIG.fullmatch(linea[o + 7:o + 11]):
        return False
    largo = linea[o:o + TUCSON_MAX_CHARS_ID].rstrip()
    corto = linea[o:o + 7].rstrip()
    if not largo or largo == corto:
        return False
    return ids_validos.get(largo, 0) <= 1 and ids_validos.get(corto, 0) > 1


def _registros_por_espacios(linea: str):
    """Lee una línea separando por espacios, para cuando los campos de 6 no
    calzan. El ID se sigue tomando por ancho fijo porque puede llevar espacios
    internos (p. ej. `CUY1 33A`)."""
    sid = linea[:TUCSON_MAX_CHARS_ID].rstrip()
    toks = linea[TUCSON_MAX_CHARS_ID:].split()
    if not sid or not toks or not _TUCSON_ENTERO.fullmatch(toks[0]):
        return []
    anio, vals = int(toks[0]), []
    for t in toks[1:]:
        if len(vals) >= 10 or not _TUCSON_ENTERO.fullmatch(t):
            break
        vals.append(int(t))
    return [(sid, anio, vals)] if vals else []


def _ids_que_encabezan(lineas) -> dict:
    """Cuántas líneas encabeza cada ID, en las dos alineaciones posibles.

    Son conteos y no un conjunto porque `_pegado_al_id` necesita distinguir un
    ID que aparece una sola vez de uno que encabeza media serie.
    """
    ids: dict = {}
    for ln in lineas:
        for sid in (ln[:TUCSON_MAX_CHARS_ID].rstrip(), ln[:7].rstrip()):
            if sid:
                ids[sid] = ids.get(sid, 0) + 1
    return ids


def _lineas_tucson(ruta: str):
    """Líneas útiles de un archivo Tucson, sin saltos ni comentarios.

    Se lee como UTF-8, que es como escribe DPI, y solo si el archivo no lo es
    se cae a latin-1. Leerlo siempre en latin-1 rompía el ancho fijo: una Ñ
    en UTF-8 son dos bytes, el ID `ÑIR001A` pasaba a ocupar nueve caracteres
    y la serie entera desaparecía sin aviso.
    """
    try:
        # utf-8-sig descarta además la marca BOM que dejan algunos editores
        # de Windows, que también correría las columnas de la primera línea.
        with open(ruta, "r", encoding="utf-8-sig") as f:
            texto = f.read()
    except UnicodeDecodeError:
        with open(ruta, "r", encoding="latin-1") as f:
            texto = f.read()
    # `;` es comentario en los lectores anteriores de DendroLen; DPI solo
    # reconoce `#`.
    return [ln.rstrip("\r") for ln in texto.split("\n")
            if ln.strip() and not ln.startswith(("#", ";"))]


def nombre_repetido(sid: str, n: int, ocupados) -> str:
    """Nombre para la aparición `n` (2, 3, …) de un ID de serie repetido.

    Tiene que caber en las 8 columnas del ID Tucson y no chocar con ningún
    nombre de `ocupados`. Antes se agregaba `_2` y al escribir se recortaba a
    8: `CLL402A_2` salía como `CLL402A_`, un ID de 8 volvía a quedar igual al
    original, y al unir archivos el bucle que buscaba un nombre libre no
    terminaba nunca.

        ELA14b    -> ELA14b_2    hay lugar: el sufijo de siempre
        CLL402A   -> CLL402A2    no cabe el _: el número va pegado al radio
        ELA020BX  -> ELA020B2    ID de 8: el número reemplaza la última letra
        ELA02001  -> ELA020_2    termina en dígito: pegado sería otro árbol

    `agrupar_por_arbol` reconoce las tres primeras por el nombre. La última
    pierde dígitos del número de árbol, así que la reconoce por el ID del
    archivo (`df.attrs["id_archivo"]`) o, en un archivo ya unido, porque es
    el único ID de 8 de la lista que empieza igual.

    Si el candidato está ocupado se prueba el número siguiente. Termina
    siempre: los números de un mismo largo dan candidatos distintos entre sí,
    y con números más largos llega a haber más candidatos que ocupados.
    """
    ancho = TUCSON_MAX_CHARS_ID
    sid = str(sid)
    while True:
        num = str(n)
        if len(sid) + 1 + len(num) <= ancho:
            cand = f"{sid}_{num}"
        else:
            base = sid[:max(ancho - len(num), 0)]
            if not base[-1:].isalpha():
                base = sid[:max(ancho - len(num) - 1, 0)] + "_"
            cand = base + num
        if cand not in ocupados:
            return cand
        n += 1


def detectar_precision_tucson(ruta: str) -> dict:
    """Precisión de cada serie de un archivo Tucson, según SU terminador.

    El formato Tucson no declara la precisión: se deduce del marcador de fin
    de cada serie, que es el ÚLTIMO valor escrito. Es la regla que usa dplR en
    `src/readloop.c`:

        terminador  999  ->  las mediciones están en 0,01 mm  (dividir por 100)
        terminador -9999 ->  en 0,001 mm                      (dividir por 1000)
        sin terminador   ->  sin escalar

    Y es POR SERIE, no por archivo: un mismo archivo puede mezclar precisiones
    si se armó juntando mediciones de distintas épocas o equipos.

    DPI dividía siempre por 1000. Con un archivo en centésimas —lo habitual en
    material antiguo y en buena parte de la ITRDB— eso deja todos los anchos
    diez veces más chicos. No se nota en la correlación, porque es un factor
    constante, pero arruina cualquier cifra en milímetros: crecimiento medio,
    incremento en área basal, comparaciones entre sitios.
    """
    ultimo: dict[str, int] = {}
    try:
        lineas = _lineas_tucson(ruta)
        ids = _ids_que_encabezan(lineas)
        for ln in lineas:
            for id_serie, _anio, vals in _partir_registros_tucson(ln, ids):
                if vals:
                    ultimo[id_serie] = vals[-1]
    except Exception:
        return {}
    prec = {}
    for k, v in ultimo.items():
        prec[k] = 100.0 if v == 999 else (1000.0 if v == -9999 else 1.0)
    return prec


def leer_tucson_multi(ruta: str, avisos: list | None = None) -> dict[str, pd.DataFrame]:
    """Lee un .rwl Tucson con UNA o VARIAS series. Devuelve dict {id: DataFrame}.

    Un mismo ID usado por DOS CORES DISTINTOS —bloques de años que se solapan—
    se separa en series propias, renombradas con `nombre_repetido`
    (`ELA14b_2`, `CLL402A2`), que caben en el ID Tucson y que
    `agrupar_por_arbol` reconoce como el mismo árbol. El ID tal como está en
    el archivo queda en `df.attrs["id_archivo"]`, y el divisor con que se
    leyó, en `df.attrs["divisor"]`. Antes el segundo bloque
    sobrescribía al primero año por año y no quedaba rastro: en ELA.txt eso
    fundía dos cores de `ELA531A` en una sola serie de 650 años y hacía
    desaparecer 190 años de uno de los dos.

    Si se pasa una lista en `avisos`, se le agregan los problemas encontrados
    para que quien llama pueda mostrarlos. Sin ella solo se registran en el
    log: lo que no se hace nunca es callarlos.
    """
    # Precisión por serie, deducida de su marcador de fin (ver
    # detectar_precision_tucson). Antes se dividía siempre por 1000.
    _prec = detectar_precision_tucson(ruta)
    lineas = _lineas_tucson(ruta)
    ids = _ids_que_encabezan(lineas)

    bruto: dict[str, list] = {}
    for ln in lineas:
        for id_serie, anio_base, vals in _partir_registros_tucson(ln, ids):
            div = _prec.get(id_serie, TUCSON_DIVISOR)
            limpios = []
            for valor in vals:
                if valor in (TUCSON_VALOR_FIN, TUCSON_VALOR_FALTANTE):
                    break
                if valor == 999 and div == 100.0:
                    break
                if valor == TUCSON_VALOR_999:
                    valor = 999
                limpios.append(valor / div)
            if limpios:
                bruto.setdefault(id_serie, []).append((anio_base, limpios))

    series_dict: dict[str, dict[int, float]] = {}
    origen: dict[str, str] = {}
    repetidos: list[str] = []
    # Los renombres no pueden pisar ningún ID que ya traiga el archivo.
    ocupados = set(bruto)
    for sid, registros in bruto.items():
        # Cada core se escribe de corrido y hacia adelante, así que un salto
        # de año HACIA ATRÁS marca donde empieza otro core. Un salto hacia
        # adelante es solo un hueco de medición y no parte la serie.
        # No se intenta reunir tramos: cada salto hacia atrás abre una serie
        # nueva y ahí queda. Adivinar que dos tramos sin años comunes son el
        # mismo core mezclaba cores distintos — en ELA531A dejaba un core con
        # 1825-2017 y el otro con 1368-2014, cuando son 1825-2014 y 1368-2017.
        # Si un core viniera escrito en dos partes del archivo, quedará
        # partido, pero eso se avisa; mezclarlo no se vería.
        grupos: list[dict[int, float]] = []
        prox = None
        for anio, vals in registros:
            if prox is None or anio < prox:
                grupos.append({})
            grupos[-1].update({anio + i: v for i, v in enumerate(vals)})
            prox = anio + len(vals)
        nombres = [sid]
        for k in range(2, len(grupos) + 1):
            nombres.append(nombre_repetido(sid, k, ocupados))
            ocupados.add(nombres[-1])
        for nombre, g in zip(nombres, grupos):
            series_dict[nombre] = g
            origen[nombre] = sid
        if len(grupos) > 1:
            tramos = "; ".join(f"{nombre} {min(g)}-{max(g)}"
                               for nombre, g in zip(nombres, grupos))
            repetidos.append(f"{sid}: {len(grupos)} cores con el mismo ID ({tramos})")

    if repetidos:
        aviso = (f"{os.path.basename(ruta)}: {len(repetidos)} ID de serie "
                 f"usados por más de un core; se separaron en series aparte")
        logger.warning("%s\n  %s", aviso, "\n  ".join(repetidos))
        if avisos is not None:
            avisos.append(aviso)
            avisos.extend(repetidos)

    resultado: dict[str, pd.DataFrame] = {}
    for sid, anios_vals in series_dict.items():
        if not anios_vals:
            continue
        df = pd.DataFrame({
            "Anio": list(anios_vals.keys()),
            "Ancho_mm": list(anios_vals.values()),
        })
        df = df.groupby("Anio").mean()
        df.sort_index(inplace=True)
        df.attrs["id_archivo"] = origen[sid]
        df.attrs["divisor"] = _prec.get(origen[sid], TUCSON_DIVISOR)
        resultado[sid] = df

    if not resultado:
        raise ValueError(f"No se encontraron series válidas en: {os.path.basename(ruta)}")
    return resultado


def leer_tucson_milesimas(ruta: str, avisos: list | None = None) -> dict[str, pd.Series]:
    """Las mismas series que `leer_tucson_multi`, en milésimas de mm enteras.

    Es la escala en que DendroLen mide y escribe, y la que usan unir archivos
    y retomar una medición. Una serie en centésimas pasa a milésimas, como
    queda al escribirla con terminador -9999. Una serie sin terminador no se
    escaló al leerla, porque no hay de dónde deducir su precisión, y se
    devuelve con sus valores tal como están en el archivo.
    """
    out: dict[str, pd.Series] = {}
    for sid, df in leer_tucson_multi(ruta, avisos).items():
        factor = 1.0 if df.attrs.get("divisor") == 1.0 else TUCSON_DIVISOR
        s = (df["Ancho_mm"] * factor).round().astype(int)
        s.index = s.index.astype(int)
        out[sid] = s
    return out
