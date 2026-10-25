# DendroLen — Registro de cambios

## 2.1.1 — 24 de octubre de 2026

Corrige la lectura de archivos Tucson. DendroLen tenía tres lectores propios
—el de la serie maestra, el de unir archivos y el de retomar una medición— y
ninguno leía como DPI. Ahora los tres usan una copia del lector de DPI 2.5.0,
en `lector_tucson.py`, y un mismo archivo da en los dos programas las mismas
series, valor por valor.

### Corregido

**Cuatro defectos de archivos reales se leían mal y sin avisar.** Son los
mismos que corrige DPI 2.5.0:

- **El ID pegado al año.** `AM21FAH1818` se leía como una serie `AM21FAH1` en
  el año 818, y la serie real perdía sus dos primeros años.
- **Dos registros en una misma línea**, por un salto de línea que falta. El
  segundo se descartaba: en `CLL.TXT` desaparecían los años 1960–1969 de
  `CLL500A`.
- **Un espacio de más que corre los campos.** Al unir archivos la serie se
  cortaba ahí: en `RFO.txt`, `RFO104` perdía 1842–1849, su 1841 quedaba en 7
  en vez de 70, y así se escribía en el archivo unido.
- **Un mismo ID usado por dos cores.** El segundo sobrescribía al primero año
  por año. Ahora cada core queda como serie propia, renombrada para que quepa
  en el ID Tucson (`ELA14b_2`, o `CLL402A2` cuando no cabe el `_`), y se
  avisa: en la etiqueta de la serie maestra y en la lista de unir archivos.

**Los valores se leen como en DPI.** Tres diferencias hacían que los dos
programas leyeran distinto incluso archivos bien formados, entre ellos cinco
de las seis cronologías de validación del artículo de DPI y DendroLen:

- Un ancho de cero es un anillo ausente y entra en la serie. La serie maestra
  lo descartaba como si fuera un año sin dato.
- 998 es como se escribe un ancho de 999, que choca con el terminador de los
  archivos en centésimas; DendroLen mismo lo escribe así. Ahora se lee como
  999: al retomar una medición, un anillo de 0,999 mm volvía como 0,998.
- La precisión de cada serie sale de su marcador de fin: `999` son
  centésimas, `-9999` milésimas. Unir archivos y retomar una medición tomaban
  un archivo en centésimas como si fuera de milésimas, con el 999 final como
  un anillo más; la serie maestra también agregaba ese anillo.

Medido sobre las seis cronologías, cada programa con su propio lector: la
cronología de DendroLen 2.1.0 se apartaba de la de DPI en 220 de las 270
combinaciones de tipo, método y agregación, hasta 0,40 en CMZ6. Con 2.1.1
las 270 dan diferencia exactamente cero.

**Un código con letras no ASCII en un archivo latin-1** (`ÑIR001A`) perdía
la letra y corría las columnas: el año y los valores salían mal. El archivo
se lee ahora como UTF-8, que es como escriben DendroLen y DPI, y si no lo es,
como latin-1.

**Unir archivos se colgaba al renombrar un ID de 8 caracteres.** Con la
estrategia «renombrar», el nombre libre se buscaba agregando `_2` y
recortando a 8: con un ID de 8 volvía siempre al mismo ID y el bucle no
terminaba, y con uno de 7 repetido en tres archivos tampoco, porque
`CLL402A_2` y `CLL402A_3` se recortan los dos a `CLL402A_`. Ahora un solo
criterio, el mismo de DPI, da nombres que caben en el ID y no chocan con
ningún otro: `ELA14b_2` cuando hay lugar, `CLL402A2` cuando el `_` no cabe y
`ELA020B2` para un ID de 8. Lo usan el lector, «renombrar» y el escritor, que
si recibe un nombre largo ya no puede dejar dos series con el mismo ID: lo
renombra y lo dice en el mensaje final. Unir `CLL.TXT` con `ELA.txt` y volver
a leer el resultado da las mismas series con los mismos nombres.

**Unir archivos corría de año las series con huecos.** El escritor ponía los
valores seguidos desde el primer año, así que todo lo que venía después de un
hueco quedaba corrido: en `ELA/ELA.txt`, `ELA181`, `ELA231`, `ELA291` y
`ELA321`. Ahora cada tramo empieza su línea en el año en que sigue, que es como
el lector reconoce un hueco. Y un valor que no cabe en las 6 columnas del campo
ya no deja el archivo ilegible: la unión se detiene con un error que nombra la
serie. Sin huecos, el archivo sale idéntico byte a byte al de antes.

Unir archivos escribe un ancho de 999 como 998, igual que al guardar una
medición.

Los archivos con milímetros decimales, que algunos programas escriben y DPI
no lee, la serie maestra los sigue leyendo con el lector anterior.

## 2.1.0 — 10 de octubre de 2026

Primera actualización desde la publicación inicial. Agrega construcción de
cronologías, edición de la serie durante la medición y más formatos de serie
maestra.

### Nuevo

**Construcción de cronologías** (`cronologia.py`). Estandarización y
cronologías estandarizadas sin salir del programa, en sus tres variantes
—cruda, estándar y residual— con spline de Cook y Peters, exponencial
negativa, recta, media móvil y media.

El código proviene de DPI para que ambos programas entreguen los mismos
índices y las mismas correlaciones. La cronología se construye igual que la
auto-cronología de DPI al cargar un archivo de referencia con varias series
—spline de Cook 32, residual, media biponderada—, que es la ruta equivalente,
no la pestaña Cronología de DPI con sus opciones ARSTAN.

Comprobado en dos niveles. El ajuste de tendencia devuelve la misma curva en
350 comparaciones sobre los cinco métodos, con diferencia exactamente cero,
incluidas series casi planas, con asíntota pegada a cero, cortas y con huecos.
Y la cronología completa coincide también con diferencia cero: 264
comparaciones sintéticas sobre tres tipos, cinco métodos y tres agregaciones,
más cinco colecciones reales de 19 a 82 series.

**Edición de la serie durante la medición.** Insertar y eliminar anillos en
cualquier posición, y desplazar la serie completa en el tiempo, sin
interrumpir la sesión ni volver a empezar.

**Persistencia de rutas.** La última carpeta usada se recuerda entre sesiones.

**Retomar una muestra existente.** El asistente de configuración abre un
archivo ya medido, lee su sidecar de anomalías y precarga los datos de la
muestra.

### Mejoras

- La serie maestra acepta más formatos y deduce la escala del archivo Tucson
  al leerlo, en vez de suponer una sola precisión.
- El ordenamiento de códigos al unir archivos sigue el orden natural de los
  códigos dendrocronológicos, no el alfabético.
- Los atajos de teclado se registran de forma centralizada.

### Corregido

- El archivo `.gitignore` del repositorio estaba subido con el nombre
  `.xdp-gitignore-xV6qzh`, que recibió del selector de archivos al copiarlo.
  Con ese nombre git no ignoraba nada.

**scipy pasa a ser dependencia obligatoria.** Era opcional, y el respaldo sin
scipy no era equivalente: el del spline sí daba el mismo resultado, pero el de
la exponencial negativa caía a un ajuste log-lineal, de modo que dos
instalaciones de DendroLen podían entregar cronologías distintas sin avisar.

Al verificarlo aparecieron tres divergencias más en el ajuste de tendencia,
que también se corrigieron: DendroLen aceptaba ajustes exponenciales
degenerados —asíntota pegada a cero o sin decaimiento, que ARSTAN rechaza—,
pasaba los huecos de la serie al spline en vez de ajustar solo sobre los años
con dato, y no forzaba ventana impar en la media móvil, lo que desplaza la
curva medio año.

**La cronología tenía otras cuatro.** Comparar el ajuste de tendencia no
alcanzaba: la cronología residual pasa además por un modelo autorregresivo y
una media robusta, y ahí los dos programas hacían cosas distintas. Medido
sobre cinco colecciones reales de 19 a 82 series, deshaciendo cada corrección
contra el código actual, en índices de media ≈ 1:

| diferencia | DendroLen tenía | error máximo |
|---|---|---|
| constante del biweight | 6 en vez de 9, y mínimo 3 en vez de 6 | 0,072–0,089 |
| años previos al inicio | los primeros p sin modelar | 0,018–0,084 |
| estimador AR | Yule-Walker en vez de Burg | 0,002–0,010 |
| orden AR agrupado | mediana de los órdenes por serie | 0,000 |

El retropronóstico importa porque sin él los primeros años quedan con el
índice crudo, y ese valor entra en la media de recentrado y desplaza la serie
entera.

El orden agrupado sale en cero porque el criterio corregido —ver abajo— elige
AR(1) en las cinco colecciones, y la mediana de los órdenes por serie también.
Coinciden en la práctica, pero el código tiene que coincidir igual: con el
criterio anterior esa misma fila llegaba a 0,233.

**El criterio del orden AR agrupado estaba mal en los dos**, y se corrigió en
DPI 2.4.1 y acá. Se elegía por el primer mínimo local del AIC con `n` igual a
la suma de los largos de todas las series; con eso la penalización queda nula,
la traza sale monótona y el orden lo termina decidiendo cuántas series tiene la
colección —AR(1) con 19 a 43 series, AR(10) con 70 a 82, con la misma
autocorrelación de primer orden—. Ahora es BIC sobre el largo mediano con
techo en el orden 3, el mismo criterio que la ruta por serie.

### Notas

Se agrega `requirements.txt`, que antes no existía: las dependencias solo
estaban anotadas en el README. Ahora incluye scipy y el chequeo de arranque
también verifica numpy, pandas y scipy, que no comprobaba.

---

## 2.0.0 — 8 de junio de 2026

Versión inicial pública. Medición en tiempo real con carro de medición
USB-serial, co-datación en vivo con serie maestra, registro de anomalías,
exportación al formato Tucson y unión de archivos `.rwl`.
