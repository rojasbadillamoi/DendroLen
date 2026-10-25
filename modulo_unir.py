"""
modulo_unir.py — Diálogo de unión de archivos .rwl Tucson para DendroLen
Adaptado de DPI/modulo_unir.py para usar las constantes de DendroLen.

Funcionalidades:
  - Selección de archivos vía botón o drag & drop sobre la lista
  - Vista previa por archivo: cantidad de series, rango de años
  - Detección automática de IDs duplicados entre archivos
  - Estrategias de resolución de conflictos (renombrar / primero / combinar)
  - Exportación en formato Tucson .rwl (estándar dendrocronológico)
  - Exportación en Excel: UNA hoja con series en columnas y años como índice
"""

from __future__ import annotations

import os
import re
import pandas as pd

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QColor, QBrush
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QFileDialog, QMessageBox,
    QComboBox, QFrame, QLineEdit, QGroupBox, QRadioButton, QCheckBox,
    QButtonGroup, QApplication,
)

from constantes import (
    TUCSON_SAMPLE_ID_WIDTH, TUCSON_TERMINATOR, TUCSON_VALUES_PER_LINE,
    cargar_ruta, guardar_ruta, RUTA_UNIR,
)
from tema_manager import tema as _tema_mgr
from lector_tucson import leer_tucson_milesimas, nombre_repetido


# =============================================================================
# Helpers
# =============================================================================

def _clave_orden_natural(texto: str) -> list:
    """Genera una clave de orden alfanumérico natural.
    Permite que ['a1','a2','a10'] se ordenen correctamente en vez de
    como ['a1','a10','a2'] (orden lexicográfico)."""
    partes = re.split(r'(\d+)', texto)
    return [int(p) if p.isdigit() else p.lower() for p in partes]


def clave_codigo_dendro(codigo: str) -> tuple:
    """Ordena códigos dendrocronológicos por sitio, árbol y radio.

    Un código como QLH107A se lee como tres cosas distintas, no como una
    cadena: el SITIO (QLH), el número de ÁRBOL (107) y el RADIO o dígito
    verificador (A). Ordenar alfabéticamente mezcla los tres y produce
    secuencias como COS1, COS10, COS2; ordenar solo por número natural pone
    juntos radios de árboles distintos cuando los sufijos difieren en largo.

    Esta clave separa las tres partes y ordena por sitio, después por número
    de árbol como NÚMERO, y por último por radio. Así QLH107A, QLH107B,
    QLH108A quedan en el orden en que uno los mira en la mesa.

    Casos que cubre:
      QLH107A   -> ('QLH', 107, 'A')          radio simple
      COS300    -> ('COS', 300, '')           sin radio
      QLP006bA  -> ('QLP', 6, 'BA')           radio compuesto
      SAN001C_2 -> ('SAN', 1, 'C_2')          renombrado por duplicado
      raro-01   -> ('RARO-', 1, '')           cualquier prefijo con símbolos

    Si el código no trae número, cae al final del grupo de su sitio, con el
    resto ordenado de forma natural.
    """
    txt = str(codigo).strip()
    m = re.match(r"^(.*?)(\d+)(.*)$", txt)
    if not m:
        return (txt.upper(), 10 ** 9, "", _clave_orden_natural(txt))
    prefijo, numero, sufijo = m.group(1), int(m.group(2)), m.group(3)
    return (prefijo.upper(), numero, sufijo.upper(),
            _clave_orden_natural(txt))


def ordenar_series(series_dict: dict) -> dict:
    """Devuelve el mismo diccionario con las series ordenadas por código."""
    return {k: series_dict[k]
            for k in sorted(series_dict, key=clave_codigo_dendro)}


def leer_tucson_multi(ruta: str, avisos: list | None = None) -> dict:
    """
    Lee un archivo Tucson .rwl con UNA o MÚLTIPLES series.
    Devuelve {serie_id: DataFrame(Anio, Valor)} donde Valor es entero, en
    milésimas de mm: la escala en que se escribe el archivo unido.

    Lee con el mismo lector que DPI (`lector_tucson`). Un ID usado por dos
    cores sale como dos series, la segunda renombrada con `nombre_repetido`
    (…_2, o CLL402A2 si el _ no cabe), y se avisa en `avisos`.
    """
    try:
        series = leer_tucson_milesimas(ruta, avisos)
    except ValueError:          # el archivo no trae ninguna serie
        return {}
    return {sid: pd.DataFrame({"Anio": s.index.to_numpy(int),
                               "Valor": s.to_numpy(int)})
            for sid, s in series.items()}


def _escribir_tucson_serie(codigo: str, anio_inicio: int,
                           valores_int: list, buffer: list,
                           anios: list | None = None) -> None:
    """Agrega líneas Tucson de UNA serie al buffer (formato estándar DendroLen).

    `anios` da el año de cada valor. Si la serie tiene huecos, cada tramo
    empieza su propia línea en el año en que sigue, que es como el lector
    reconoce un hueco. Antes los valores se escribían seguidos desde
    `anio_inicio` y todo lo que venía después de un hueco quedaba corrido de
    año. Un valor que no cabe en las 6 columnas del campo no se escribe: se
    avisa con un error en vez de dejar el archivo ilegible.
    """
    codigo = codigo[:TUCSON_SAMPLE_ID_WIDTH]
    if anios is None:
        anios = range(anio_inicio, anio_inicio + len(valores_int))
    anios = [int(a) for a in anios]
    # Un ancho de 999 se escribe 998, como en tucson_writer: 999 es el
    # terminador de los archivos en centésimas.
    valores_int = [998 if v == 999 else int(v) for v in valores_int]
    for v in valores_int:
        if not -99999 <= v <= 999999:
            raise ValueError(
                f"La serie {codigo} tiene un valor ({v}) que no cabe en las "
                f"6 columnas de un campo Tucson.")

    # Una línea nueva en cada década, y también donde la serie sigue tras un
    # hueco. Sin huecos queda igual que antes: primera línea parcial hasta la
    # década y luego líneas de 10.
    lineas_serie: list[str] = []
    fila, previo, en_fila = "", None, 0
    for anio, v in zip(anios, valores_int):
        if previo is None or anio != previo + 1 or anio % 10 == 0 \
                or en_fila == TUCSON_VALUES_PER_LINE:
            if fila:
                lineas_serie.append(fila)
            fila, en_fila = f"{codigo:<{TUCSON_SAMPLE_ID_WIDTH}}{anio:4d}", 0
        fila += f"{v:6d}"
        en_fila += 1
        previo = anio
    if fila:
        lineas_serie.append(fila)

    # Marcador fin de serie
    if not valores_int:
        lineas_serie = [f"{codigo:<{TUCSON_SAMPLE_ID_WIDTH}}{anio_inicio:4d}{TUCSON_TERMINATOR:6d}"]
    elif en_fila >= TUCSON_VALUES_PER_LINE:
        lineas_serie.append(
            f"{codigo:<{TUCSON_SAMPLE_ID_WIDTH}}{previo + 1:4d}{TUCSON_TERMINATOR:6d}")
    else:
        lineas_serie[-1] += f"{TUCSON_TERMINATOR:6d}"

    buffer.extend(lineas_serie)


def escribir_tucson_merge(series_dict: dict, ruta: str) -> dict:
    """Escribe un archivo Tucson .rwl con todas las series.

    Un nombre de más de 8 caracteres se recorta, y si el recorte choca con
    otro código se renombra con `nombre_repetido`: antes dos series podían
    quedar en el archivo con el mismo ID. Devuelve {nombre: código escrito}
    de los que cambiaron, para que quien llama los muestre.
    """
    if not ruta.lower().endswith((".rwl", ".txt")):
        ruta += ".rwl"

    # Los nombres que caben se escriben tal cual y no se pueden tomar.
    propios = {s for s in series_dict if len(str(s)) <= TUCSON_SAMPLE_ID_WIDTH}
    usados = set(propios)
    cambiados: dict[str, str] = {}

    buffer: list[str] = []
    for sid, df in series_dict.items():
        codigo = str(sid)
        if codigo not in propios:
            codigo = codigo[:TUCSON_SAMPLE_ID_WIDTH]
            if codigo in usados:
                codigo = nombre_repetido(codigo, 2, usados)
            usados.add(codigo)
            cambiados[sid] = codigo
        if "Anio" in df.columns:
            df_local = df.set_index("Anio")
        else:
            df_local = df
        # Un año sin dato es un hueco, no un anillo de ancho cero.
        df_local = df_local.sort_index()
        df_local = df_local[pd.notna(df_local["Valor"])]
        if df_local.empty:
            continue
        anio_inicio = int(df_local.index.min())
        valores = [int(round(v)) for v in df_local["Valor"].tolist()]
        _escribir_tucson_serie(codigo, anio_inicio, valores, buffer,
                               anios=list(df_local.index))

    with open(ruta, "w", encoding="utf-8", newline="\r\n") as f:
        for ln in buffer:
            f.write(ln.rstrip() + "\n")
    return cambiados


def escribir_excel_merge(series_dict: dict, ruta: str) -> None:
    """Escribe todas las series en una hoja Excel.
    Estructura: columna A = Año, columnas B+ = una por serie."""
    if not ruta.lower().endswith((".xlsx", ".xls")):
        ruta += ".xlsx"

    todos_anios = set()
    for sid, df in series_dict.items():
        if "Anio" in df.columns:
            todos_anios.update(df["Anio"].tolist())
        else:
            todos_anios.update(df.index.tolist())

    if not todos_anios:
        return

    anios_ord = sorted(int(a) for a in todos_anios)
    cols = {}
    for sid, df in series_dict.items():
        if "Anio" in df.columns:
            df_local = df.set_index("Anio")
        else:
            df_local = df
        cols[sid] = df_local["Valor"]

    merged = pd.DataFrame(cols, index=anios_ord)
    merged.index.name = "Año"
    merged.to_excel(ruta)


# =============================================================================
# Análisis de archivos cargados
# =============================================================================

class _InfoArchivo:
    """Estructura simple para guardar información de un archivo cargado."""

    def __init__(self, ruta: str):
        self.ruta = ruta
        self.nombre = os.path.basename(ruta)
        self.series: dict[str, pd.DataFrame] = {}
        self.avisos: list[str] = []
        self.error: str | None = None
        self.anio_min: int | None = None
        self.anio_max: int | None = None

        try:
            self.series = leer_tucson_multi(ruta, self.avisos)
            if self.series:
                todos_anios = []
                for df in self.series.values():
                    if "Anio" in df.columns:
                        todos_anios.extend(df["Anio"].tolist())
                    else:
                        todos_anios.extend(df.index.tolist())
                if todos_anios:
                    self.anio_min = int(min(todos_anios))
                    self.anio_max = int(max(todos_anios))
        except Exception as e:
            self.error = str(e)

    def es_valido(self) -> bool:
        return self.error is None and bool(self.series)

    def resumen(self) -> str:
        if self.error:
            return f"✗ {self.nombre}  —  Error: {self.error}"
        n = len(self.series)
        if n == 0:
            return f"⚠ {self.nombre}  —  sin series válidas"
        rango = f"{self.anio_min}–{self.anio_max}" if self.anio_min is not None else "?"
        txt = f"✓ {self.nombre}  —  {n} serie{'s' if n != 1 else ''}, años {rango}"
        if self.avisos:
            txt += f"  ·  ⚠ {self.avisos[0].split(': ', 1)[-1]}"
        return txt


# =============================================================================
# Lista de archivos con drag & drop
# =============================================================================

class ListaArchivosDrop(QListWidget):
    """QListWidget que acepta archivos arrastrados desde el explorador."""

    archivos_arrastrados = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            rutas = []
            for url in event.mimeData().urls():
                ruta = url.toLocalFile()
                if ruta:
                    rutas.append(ruta)
            if rutas:
                self.archivos_arrastrados.emit(rutas)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


# =============================================================================
# Diálogo principal
# =============================================================================

class DialogoUnirRwl(QDialog):
    """Diálogo modal para unir archivos .rwl Tucson en uno solo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Unir archivos .rwl")
        self.setMinimumSize(700, 600)

        self._archivos: list[_InfoArchivo] = []
        self._construir_ui()
        self._aplicar_tema()
        self._actualizar_resumen()

    def _aplicar_tema(self):
        """Aplica el tema actual al diálogo."""
        t = _tema_mgr.t
        self.setStyleSheet(f"""
            QDialog {{ background-color: {t['BG']}; color: {t['TEXT']}; }}
            QLabel {{ color: {t['TEXT']}; background: transparent; }}
            QGroupBox {{
                color: {t['TEXT_TITLE']};
                font-weight: 700;
                border: 1px solid {t['BORDER']};
                border-radius: 6px;
                margin-top: 12px;
                padding-top: 8px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }}
            QPushButton {{
                background-color: {t['BG_CARD']};
                color: {t['TEXT_TITLE']};
                border: 1px solid {t['BORDER']};
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                border: 1px solid {t['BLUE']};
                background-color: {t['BORDER_SOFT']};
            }}
            QPushButton:disabled {{
                background-color: {t['BG_BAR']};
                color: {t['TEXT_DIM']};
            }}
            QListWidget {{
                background-color: {t['BG_CARD']};
                color: {t['TEXT']};
                border: 1px solid {t['BORDER']};
                border-radius: 4px;
            }}
            QLineEdit, QComboBox {{
                background-color: {t['BG_CARD']};
                color: {t['TEXT_TITLE']};
                border: 1px solid {t['BORDER']};
                border-radius: 4px;
                padding: 4px 8px;
                min-height: 28px;
            }}
            QLineEdit:focus, QComboBox:focus {{
                border: 2px solid {t['BLUE']};
            }}
            QRadioButton {{
                color: {t['TEXT']};
                background: transparent;
                padding: 3px;
            }}
        """)

    def _construir_ui(self):
        t = _tema_mgr.t
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        # Título
        titulo = QLabel("🔗  Unir archivos Tucson .rwl")
        titulo.setStyleSheet(
            f"font-size: 18px; font-weight: 700; color: {t['TEXT_TITLE']};"
            f"font-family: 'Sora','Segoe UI',sans-serif;"
        )
        layout.addWidget(titulo)

        descripcion = QLabel(
            "Selecciona múltiples archivos .rwl y se unirán en un solo archivo. "
            "Puedes arrastrar archivos directamente sobre la lista."
        )
        descripcion.setWordWrap(True)
        descripcion.setStyleSheet(f"color: {t['TEXT_DIM']}; font-style: italic;")
        layout.addWidget(descripcion)

        # Lista de archivos
        grupo_archivos = QGroupBox("Archivos a unir")
        v_archivos = QVBoxLayout(grupo_archivos)

        self.lista_archivos = ListaArchivosDrop()
        self.lista_archivos.archivos_arrastrados.connect(self._agregar_archivos)
        self.lista_archivos.setMinimumHeight(150)
        v_archivos.addWidget(self.lista_archivos)

        fila_botones_lista = QHBoxLayout()
        btn_agregar = QPushButton("➕  Agregar archivos")
        btn_agregar.clicked.connect(self._dialog_agregar)
        fila_botones_lista.addWidget(btn_agregar)

        btn_quitar = QPushButton("➖  Quitar seleccionados")
        btn_quitar.clicked.connect(self._quitar_seleccionados)
        fila_botones_lista.addWidget(btn_quitar)

        btn_limpiar = QPushButton("🗑  Limpiar lista")
        btn_limpiar.clicked.connect(self._limpiar_lista)
        fila_botones_lista.addWidget(btn_limpiar)
        fila_botones_lista.addStretch()
        v_archivos.addLayout(fila_botones_lista)
        layout.addWidget(grupo_archivos)

        # Resumen
        self.lbl_resumen = QLabel()
        self.lbl_resumen.setWordWrap(True)
        self.lbl_resumen.setStyleSheet(
            f"QLabel {{ background-color: {t['BG_CARD']}; "
            f"color: {t['TEXT']}; padding: 10px; border-radius: 4px; "
            f"border: 1px solid {t['BORDER']}; }}"
        )
        layout.addWidget(self.lbl_resumen)

        # Estrategia para IDs duplicados
        grupo_dup = QGroupBox("Si hay IDs de series duplicados entre archivos")
        v_dup = QVBoxLayout(grupo_dup)
        self.grupo_radio_dup = QButtonGroup(self)

        self.rb_renombrar = QRadioButton(
            "Renombrar agregando sufijo (_2, _3, ...) — recomendado")
        self.rb_renombrar.setToolTip(
            "El nombre nuevo cabe siempre en los 8 caracteres del ID Tucson: "
            "si el _ no cabe, el número va pegado (CLL402A → CLL402A2).")
        self.rb_renombrar.setChecked(True)
        self.grupo_radio_dup.addButton(self.rb_renombrar)
        v_dup.addWidget(self.rb_renombrar)

        self.rb_primero = QRadioButton(
            "Mantener solo la primera aparición (descarta el resto)")
        self.grupo_radio_dup.addButton(self.rb_primero)
        v_dup.addWidget(self.rb_primero)

        self.rb_combinar = QRadioButton(
            "Combinar valores por año (promediar) — útil si son re-mediciones")
        self.grupo_radio_dup.addButton(self.rb_combinar)
        v_dup.addWidget(self.rb_combinar)

        v_dup.addSpacing(6)
        self.chk_ordenar = QCheckBox(
            "Ordenar las series por código (sitio, número de árbol, radio)")
        self.chk_ordenar.setChecked(True)
        self.chk_ordenar.setToolTip(
            "Reordena la salida como QLH107A, QLH107B, QLH108A…\n\n"
            "Sirve también para ordenar un archivo YA UNIDO: cárgalo solo y\n"
            "vuelve a exportarlo con esta casilla marcada.\n\n"
            "Sin marcar, las series salen en el orden en que aparecen en los\n"
            "archivos de entrada.")
        v_dup.addWidget(self.chk_ordenar)

        layout.addWidget(grupo_dup)

        # Formato y destino
        grupo_salida = QGroupBox("Formato y archivo de salida")
        v_salida = QVBoxLayout(grupo_salida)

        fila_formato = QHBoxLayout()
        fila_formato.addWidget(QLabel("Formato:"))
        self.combo_formato = QComboBox()
        self.combo_formato.addItems([
            "Tucson .rwl  —  estándar dendrocronológico",
            "Excel .xlsx  —  series en columnas, años como filas",
            "Ambos formatos  —  genera .rwl y .xlsx al mismo tiempo",
        ])
        self.combo_formato.currentIndexChanged.connect(self._actualizar_extension_destino)
        fila_formato.addWidget(self.combo_formato, 1)
        v_salida.addLayout(fila_formato)

        fila_destino = QHBoxLayout()
        fila_destino.addWidget(QLabel("Archivo:"))
        self.input_destino = QLineEdit()
        self.input_destino.setPlaceholderText("(elige el archivo de salida)")
        fila_destino.addWidget(self.input_destino, 1)
        btn_examinar = QPushButton("📁  Examinar...")
        btn_examinar.clicked.connect(self._elegir_destino)
        fila_destino.addWidget(btn_examinar)
        v_salida.addLayout(fila_destino)
        layout.addWidget(grupo_salida)

        # Botones de acción
        fila_accion = QHBoxLayout()
        fila_accion.addStretch()
        btn_cancelar = QPushButton("Cancelar")
        btn_cancelar.clicked.connect(self.reject)
        fila_accion.addWidget(btn_cancelar)

        self.btn_unir = QPushButton("✓  Unir archivos")
        self.btn_unir.setDefault(True)
        self.btn_unir.setStyleSheet(
            f"QPushButton {{ background-color: {t['GREEN']}; color: white; "
            f"font-weight: 700; padding: 8px 18px; border-radius: 6px; "
            f"border: none; }}"
            f"QPushButton:hover {{ background-color: #2ecc71; }}"
            f"QPushButton:disabled {{ background-color: {t['BG_BAR']}; "
            f"color: {t['TEXT_DIM']}; }}"
        )
        self.btn_unir.clicked.connect(self._ejecutar_merge)
        fila_accion.addWidget(self.btn_unir)
        layout.addLayout(fila_accion)

    # ── Gestión de archivos ────────────────────────────────────────────────

    def _dialog_agregar(self):
        carpeta_inicial = (os.path.dirname(self._archivos[-1].ruta)
                           if self._archivos else cargar_ruta(RUTA_UNIR))
        rutas, _ = QFileDialog.getOpenFileNames(
            self, "Seleccionar archivos .rwl", carpeta_inicial,
            "Tucson (*.rwl *.RWL *.txt *.TXT *.crn *.CRN);;Todos los archivos (*)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if rutas:
            guardar_ruta(RUTA_UNIR, rutas[0])
            self._agregar_archivos(rutas)

    def _agregar_archivos(self, rutas: list):
        rutas_existentes = {a.ruta for a in self._archivos}
        agregados = 0
        for ruta in rutas:
            if not os.path.isfile(ruta) or ruta in rutas_existentes:
                continue
            self._archivos.append(_InfoArchivo(ruta))
            agregados += 1
        if agregados == 0:
            return
        self._archivos.sort(key=lambda a: _clave_orden_natural(a.nombre))
        self.lista_archivos.clear()
        for info in self._archivos:
            self._agregar_item_lista(info)
        self._actualizar_resumen()

    def _agregar_item_lista(self, info: _InfoArchivo):
        t = _tema_mgr.t
        item = QListWidgetItem(info.resumen())
        if info.error or not info.series:
            item.setForeground(QBrush(QColor(t['RED'])))
        elif info.anio_min is None or info.avisos:
            item.setForeground(QBrush(QColor(t['ORANGE'])))
        item.setData(Qt.ItemDataRole.UserRole, info.ruta)
        item.setToolTip("\n".join([info.ruta] + info.avisos))
        self.lista_archivos.addItem(item)

    def _quitar_seleccionados(self):
        items_sel = self.lista_archivos.selectedItems()
        if not items_sel:
            return
        rutas_quitar = {it.data(Qt.ItemDataRole.UserRole) for it in items_sel}
        self._archivos = [a for a in self._archivos if a.ruta not in rutas_quitar]
        self.lista_archivos.clear()
        for info in self._archivos:
            self._agregar_item_lista(info)
        self._actualizar_resumen()

    def _limpiar_lista(self):
        if not self._archivos:
            return
        if QMessageBox.question(
            self, "Confirmar", "¿Quitar todos los archivos de la lista?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self._archivos.clear()
        self.lista_archivos.clear()
        self._actualizar_resumen()

    def _actualizar_resumen(self):
        t = _tema_mgr.t
        validos = [a for a in self._archivos if a.es_valido()]

        if not validos:
            self.lbl_resumen.setText(
                "📊 <b>Resumen:</b> ningún archivo válido cargado todavía."
            )
            self.btn_unir.setEnabled(False)
            return

        n_total_series = sum(len(a.series) for a in validos)
        anios_min = [a.anio_min for a in validos if a.anio_min is not None]
        anios_max = [a.anio_max for a in validos if a.anio_max is not None]
        anio_min_g = min(anios_min) if anios_min else None
        anio_max_g = max(anios_max) if anios_max else None

        contador_id: dict[str, int] = {}
        for a in validos:
            for sid in a.series.keys():
                contador_id[sid] = contador_id.get(sid, 0) + 1
        ids_dup = [sid for sid, n in contador_id.items() if n > 1]

        l1 = (f"📊 <b>{n_total_series} series totales</b> en "
              f"<b>{len(validos)} archivo{'s' if len(validos) != 1 else ''}</b>")
        if anio_min_g is not None:
            n_anios = anio_max_g - anio_min_g + 1
            l2 = f"<br>📅 Rango de años: <b>{anio_min_g}–{anio_max_g}</b> ({n_anios} años)"
        else:
            l2 = ""

        if ids_dup:
            preview = ", ".join(ids_dup[:5])
            extras = f" y {len(ids_dup) - 5} más" if len(ids_dup) > 5 else ""
            l3 = (f"<br>⚠ <b>{len(ids_dup)} ID{'s' if len(ids_dup) != 1 else ''} "
                  f"duplicado{'s' if len(ids_dup) != 1 else ''}</b> entre archivos: "
                  f"<i>{preview}{extras}</i>")
            l3 += f"<br><span style='color:{t['TEXT_DIM']}'>Se aplicará la estrategia seleccionada abajo.</span>"
        else:
            l3 = "<br>✓ Sin conflictos de IDs duplicados."

        self.lbl_resumen.setText(l1 + l2 + l3)
        self.btn_unir.setEnabled(True)

    def _actualizar_extension_destino(self):
        texto = self.input_destino.text().strip()
        if not texto:
            return
        base, _ = os.path.splitext(texto)
        idx = self.combo_formato.currentIndex()
        if idx == 0:
            self.input_destino.setText(base + ".rwl")
        elif idx == 1:
            self.input_destino.setText(base + ".xlsx")
        else:
            self.input_destino.setText(base)

    def _elegir_destino(self):
        idx_f = self.combo_formato.currentIndex()
        if idx_f == 0:
            filtro = "Tucson (*.rwl);;Todos los archivos (*)"
            ext_default = ".rwl"
        elif idx_f == 1:
            filtro = "Excel (*.xlsx);;Todos los archivos (*)"
            ext_default = ".xlsx"
        else:
            filtro = "Todos los archivos (*)"
            ext_default = ""

        carpeta_inicial = cargar_ruta(
            RUTA_UNIR,
            os.path.dirname(self._archivos[0].ruta) if self._archivos else "")
        nombre_sugerido = "unido" + ext_default

        ruta, _ = QFileDialog.getSaveFileName(
            self, "Archivo de salida",
            os.path.join(carpeta_inicial, nombre_sugerido),
            filtro,
            options=(
                QFileDialog.Option.DontUseNativeDialog
                # `DontConfirmOverwrite` evita la confirmación interna de
                # Qt ("X already exists. Do you want to replace it?") que
                # aparece en INGLÉS aunque la app tenga traducción al
                # español cargada. Tenemos nuestra propia confirmación
                # en `_ejecutar_merge`, que SÍ está en español y además
                # maneja el caso "ambos formatos" (dos archivos).
                | QFileDialog.Option.DontConfirmOverwrite
            ),
        )
        if ruta:
            if ext_default and not ruta.lower().endswith(ext_default):
                ruta += ext_default
            guardar_ruta(RUTA_UNIR, ruta)
            self.input_destino.setText(ruta)

    def _ejecutar_merge(self):
        validos = [a for a in self._archivos if a.es_valido()]
        if not validos:
            QMessageBox.warning(self, "Sin archivos",
                                "No hay archivos válidos para unir.")
            return

        ruta_destino = self.input_destino.text().strip()
        if not ruta_destino:
            QMessageBox.warning(self, "Sin destino",
                                "Indica el archivo de salida primero.")
            return

        idx_formato = self.combo_formato.currentIndex()
        if idx_formato == 0:
            rutas_escribir = [(ruta_destino, "tucson")]
        elif idx_formato == 1:
            rutas_escribir = [(ruta_destino, "excel")]
        else:
            base, _ = os.path.splitext(ruta_destino)
            rutas_escribir = [(base + ".rwl", "tucson"), (base + ".xlsx", "excel")]

        for ruta, _ in rutas_escribir:
            if os.path.exists(ruta):
                if QMessageBox.question(
                    self, "Sobrescribir",
                    f"El archivo ya existe:\n{ruta}\n\n¿Sobrescribirlo?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            series_finales = self._combinar_series(validos)
            archivos_escritos = []
            cambiados: dict[str, str] = {}
            for ruta, tipo in rutas_escribir:
                if tipo == "tucson":
                    cambiados = escribir_tucson_merge(series_finales, ruta)
                else:
                    escribir_excel_merge(series_finales, ruta)
                archivos_escritos.append(ruta)
            QApplication.restoreOverrideCursor()

            n = len(series_finales)
            if len(archivos_escritos) == 1:
                msg = (f"✓ Se unieron <b>{n}</b> series en:<br>"
                       f"<i>{archivos_escritos[0]}</i>")
            else:
                lista_html = "<br>".join(f"<i>{r}</i>" for r in archivos_escritos)
                msg = (f"✓ Se unieron <b>{n}</b> series en <b>{len(archivos_escritos)} archivos</b>:"
                       f"<br>{lista_html}")
            if cambiados:
                lista = ", ".join(f"{a} → {b}"
                                  for a, b in list(cambiados.items())[:10])
                mas = len(cambiados) - 10
                msg += (f"<br><br>⚠ {len(cambiados)} códigos no cabían en los "
                        f"8 caracteres del ID Tucson y se escribieron como: "
                        f"{lista}" + (f" y {mas} más" if mas > 0 else ""))
            QMessageBox.information(self, "Archivos unidos", msg)
            self.accept()

        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Error al unir archivos",
                                 f"Ocurrió un error:\n\n{e}")

    def _combinar_series(self, archivos: list) -> dict:
        if self.rb_renombrar.isChecked():
            estrategia = "renombrar"
        elif self.rb_primero.isChecked():
            estrategia = "primero"
        else:
            estrategia = "combinar"

        resultado: dict[str, pd.DataFrame] = {}
        # Un renombre no puede tomar el ID de una serie de otro archivo.
        todos = {sid for info in archivos for sid in info.series}
        for info in archivos:
            for sid, df in info.series.items():
                if sid not in resultado:
                    resultado[sid] = df.copy()
                    continue
                if estrategia == "primero":
                    continue
                elif estrategia == "renombrar":
                    # Antes: while f"{sid}_{n}"[:8] in resultado, que con un
                    # ID de 8 caracteres recortaba siempre al mismo ID y no
                    # terminaba nunca.
                    nuevo_sid = nombre_repetido(sid, 2, todos | set(resultado))
                    resultado[nuevo_sid] = df.copy()
                else:  # combinar
                    df_existente = resultado[sid]
                    df_b = df.set_index("Anio") if "Anio" in df.columns else df
                    df_a = (df_existente.set_index("Anio")
                            if "Anio" in df_existente.columns else df_existente)
                    combinado = pd.concat([df_a, df_b])
                    combinado = combinado.groupby(combinado.index).mean()
                    combinado.index.name = "Anio"
                    resultado[sid] = combinado

        if getattr(self, "chk_ordenar", None) is not None \
                and self.chk_ordenar.isChecked():
            resultado = ordenar_series(resultado)
        return resultado
