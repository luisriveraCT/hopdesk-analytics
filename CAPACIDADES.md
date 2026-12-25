# Lo que la app sabe hacer

Este es el hilo de las capacidades del tablero: **qué puede hacer quien lo usa**
y **qué pieza del código lo sostiene**. Existe para que ningún desarrollo apague
una función por accidente. Ya pasó una vez: la métrica "Base sin IVA" seguía
viva pero escondida dentro de Ajustes, y nadie lo notó hasta que alguien la buscó.

**Las reglas:**

- Si agregas una capacidad, agrégala aquí, con sus piezas.
- Si quitas una, quítala de aquí **a propósito**, y di en el commit por qué.
- Si renombras una pieza, cámbiala aquí también.

`dashboard/verificar_capacidades.py` lee la columna **Piezas** y comprueba que
cada una siga existiendo. Corre en cada actualización. Si una pieza desaparece,
lo dice con el nombre de la capacidad que se perdió.

Cómo se escriben las piezas (entre comillas invertidas):

| Forma | Qué se comprueba |
|---|---|
| `nombre()` | que la función exista en `dashboard/plantilla.html` |
| `#id` | que el elemento con ese `id` exista en la plantilla |
| `t:clave` | que el texto exista en los dos idiomas |
| `css:selector` | que la regla de estilo exista en la plantilla |
| `ruta/archivo.py` | que el archivo exista en el repositorio |

---

## Facturación

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Ventas y Compras | Cambia la pestaña entera entre facturas a clientes (por cobrar) y de proveedores (por pagar), con los mismos filtros, gráficas, tabla y descargas. Conserva empresas, periodo y filtros al cambiar | `fijarTipo()` `#segTipo` `t:tipo.venta` `t:tipo.compra` |
| Toda la historia del ERP | Desde la primera factura que el ERP tenga. Abre en los últimos cinco años | `aplicarPeriodo()` `#segPer` `finanzas/erp/extraer_facturacion.py` |
| Memoria de corto plazo | Recuerda el tipo y el periodo elegidos durante 12 horas; después vuelve a ventas y cinco años | `recordar()` `recordado()` `restaurarPeriodo()` |
| Filtro por empresa | Burbujas por sigla, con nombre completo al pasar el cursor | `buildControls()` `#bubbles` |
| Intercompañía | Incluir, excluir o solo operaciones entre empresas del grupo, según el registro configurado (RFC y códigos de socio), nunca por nombre | `#segInterco` `t:f.interco` |
| Canceladas | Excluidas por omisión; se pueden incluir o ver solas. Los documentos de cancelación nunca se suman | `#segCancel` `t:f.canceladas` |
| Abiertas y cerradas | Las facturas con saldo pendiente de cobro o de pago, según el ERP el día de la extracción | `#segSituacion` `t:f.situacion` |
| Métrica global | Total MXN, Base sin IVA, número de facturas o Total USD, de golpe en todas las tarjetas | `fijarMetricaGlobal()` `#segMetrica` |
| Búsqueda | Por contraparte, RFC, folio, referencia (el folio del proveedor en compras), empresa o monto | `prepQuery()` `applyFilters()` `#q` |
| Menos filtros | Pliega todo menos la primera fila, y se recuerda por navegador | `aplicarColapso()` `#fColapsar` |
| Mosaicos de cifras | Total, base, facturas, ticket promedio, % intercompañía, USD, tipo de cambio ponderado, canceladas | `drawKpis()` `#kpis` |
| Serie mensual | Apilada por empresa o en 100%, por mes, trimestre o año | `drawSerie()` `#cardSerie` |
| Pronóstico | Cinco métodos, al extender "Hasta" al futuro. Los mismos parámetros que la medición de precisión | `calcularPronostico()` `pronosticoHolt()` `finanzas/precision_pronostico.py` |
| Tarjetas de análisis | Empresa, intercompañía vs. terceros, clientes o proveedores, tamaño de factura, exposición en dólares | `drawBarsH()` `drawInterco()` `drawHist()` `drawFx()` |
| Plazas | Aparece sola cuando el catálogo de sedes tenga datos (hoy viven en las líneas del documento, que no se extraen) | `aplicarCatalogos()` `#cardPlaza` |
| Tabla de detalle | Todas las facturas filtradas, virtualizada, ordenable por cualquier columna | `renderTable()` `columnasTabla()` `#mt` |
| Carga en dos tiempos | Pinta al instante con el resumen incrustado y completa con el detalle; si un archivo no llega, lo dice | `aggregateMeta()` `cargarTipo()` `pintarCarga()` |
| Moneda correcta | Los pesos y los dólares de cada factura vienen del ERP por separado; ninguno se calcula del otro | `finanzas/erp/sap_b1.py` `finanzas/verificar_datos.py` |

## Estados financieros, Dirección e Indicadores

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Balance y Estado de Resultados | Por empresa y periodo (mes, trimestre, semestre, año, del año a la fecha), con comparación | `fzConstruir()` `fzBalanceAgregado()` `fzResultadosAgregados()` |
| Consolidado del grupo | Con eliminaciones intercompañía, no una suma | `fzEmpresasDisponibles()` `finanzas/consolidacion.py` |
| Netear intercompañía | Ver solo el negocio con terceros de una empresa | `fzNetear()` `#fzNeteo` |
| Dirección | Cinco cifras, semáforo contra meta, tendencia de doce meses, comparación entre empresas | `kpConstruir()` `kpSemPintar()` `kpComparativo()` |
| Indicadores | Todas las razones por familia, DuPont del ROE y costo de capital abierto | `tfConstruir()` `tfDupont()` `tfWacc()` |
| Ventas y flujo | Ventas, su crecimiento contra el mismo periodo del año anterior, flujo de operación (la operación del estado de flujo de efectivo, cuadrado al peso con el cambio en caja y bancos) y flujo sobre ventas; en el mes, en doce meses y por cualquier periodicidad | `t:tf.fam.crecimiento` `finanzas/razones_financieras.py` `dashboard/exportar_kpis.py` |
| Nombres de los indicadores en dos idiomas | Cada indicador trae su nombre en inglés y todas las pantallas lo toman de un solo lugar | `kpNombreInd()` |
| Huecos honestos | Lo que no se puede calcular con honestidad no se muestra, y dice por qué | `kpAvisosDe()` `finanzas/razones_financieras.py` |
| Rentabilidad por función | Margen bruto por función y antes de D&A, semáforo de confianza del costo, costo registrado contra inferido, partidas no recurrentes e intercompañía del Grupo por causa | `kpRentPintar()` `#kpRent` `t:rc.t` `finanzas/detective_costos.py` |
| Cálculo de rentabilidad | De los ingresos a la utilidad neta por empresa, eliminación intercompañía y Grupo, con % sobre ingresos y confianza; cada renglón se abre en categoría → cuenta → regla (con su porqué y su lugar en el catálogo), abrir/cerrar todo, y al pie la comprobación contra el Estado de Resultados al peso | `rtPintar()` `rtArbol()` `#kpCalc` `t:rt.t` `finanzas/calculo_rentabilidad.py` |
| De dónde sale el costo | «Ver de dónde sale» lleva al Cálculo de rentabilidad con el costo del servicio abierto hasta cuenta y regla | `rtIrACosto()` `t:rc.ver` |
| Reglas de costo editables | Revisar y corregir las reglas del detective (incluida una corrección por cuenta), con bitácora; se aplican en la siguiente actualización de datos | `ajRenderReglas()` `ajMontarReglas()` `rcGuardar()` `finanzas/configuracion/configurar.py` |

## Análisis de indicadores (Avanzado)

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Vista propia | Se abre con Avanzado dentro de Indicadores o con `#analisis`; regresa con "← Indicadores" | `anPintar()` `#panelAnalisis` `#tfAvanzado` `t:an.titulo` |
| Los 31 indicadores | En una lista compacta: arriba los que tienen meta, abajo los demás, con el último valor de cada empresa vista | `anPintarLista()` `#anLista` `t:an.lista.conmeta` |
| Metas ahí mismo | Se editan en la lista y se guardan como en la hoja de captura: por empresa, por Grupo o en varias a la vez | `anPintarLista()` `#anGuardar` `#anPend` |
| Empresas y Grupo | Una o varias empresas en la misma gráfica; elegir el Grupo apaga las empresas | `anBarra()` `#anEntidades` |
| Periodicidad | El usuario escribe 12, 6, 4, 3, 2 o 1 datos por año; cada periodo se calcula con sus propias cifras, no promediando meses. Rechaza lo que no reparte el año | `#anP` `t:an.periodicidad.help` `dashboard/exportar_kpis.py` |
| 12 meses móviles o el mes | Por omisión, doce meses móviles; con periodicidad 12 se puede ver el dato del mes | `#anBase` `t:an.base.ttm` |
| Ventana | 12, 24, 36 periodos, toda la historia, o un rango en una barra cuyos pasos son los periodos de la periodicidad; el rango se conserva en las mismas fechas al cambiarla. Se mueve por los extremos, arrastrando la ventana entera, con clic en la pista o con el teclado | `#anVentana` `anPintarRango()` `#anRango` `t:an.rango.help` |
| Base honesta | "12 m móviles" se apaga en los indicadores que no tienen versión de doce meses (solo los saldos al cierre y el WACC), y el botón marcado es lo que se ve | `anPintarBase()` `t:an.base.sinttm` |
| Doce meses en todo lo que lleva un flujo | 24 de 30 indicadores con versión de doce meses: flujos sumados y saldos promediados en la misma ventana; el año completo por periodos cuadra con diciembre | `finanzas/razones_financieras.py` `finanzas/verificar_datos.py` |
| Modelo ARIMA / SARIMA | Automático (d y D por KPSS y STL, órdenes por AICc) o manual (p,d,q)(P,D,Q)ₛ, con log (bloqueado si hay valores ≤ 0), rezagos, horizonte y α. Se calcula en el servidor; sin servidor lo dice | `anPintarModelo()` `anModPreparar()` `#anModelo` `finanzas/modelos_series.py` |
| Pruebas de hipótesis del modelo | Coeficientes con error estándar, z, p e IC; ADF y KPSS sobre nivel y diferencias; STL; Ljung-Box, Jarque-Bera, varianza constante y raíces; validación fuera de muestra contra el pronóstico ingenuo | `anModResultados()` `t:an.mod.n.est` `t:an.mod.n.res` |
| Correlogramas | ACF y PACF de la serie diferenciada y ACF de los residuos, con su banda | `anCorrSVG()` `css:.ancorr` |
| Pronóstico en la gráfica | Capa "Modelo": ajuste punteado, pronóstico con intervalo, y el cursor los muestra | `anModVigente()` `anSiguiente()` `t:an.c.modelo` |
| Meses dudosos | Excluidos por omisión y reincorporables; en la gráfica salen huecos | `#anDudosos` `t:an.dudosos.help` |
| Capas | Serie, media móvil (SMA o EMA), banda P25–P75, percentil libre, tendencia MCO, tendencia robusta, meta y control; se prenden y apagan sin cambiar de gráfica y conservan sus parámetros | `anPintarCapas()` `#anCapas` `css:.ancapas .capagrp` |
| Cursor | Al pasar el cursor, el valor de cada capa en esa fecha | `anGrafica()` |
| Resumen y resultados | Arriba, cinco cifras; abajo, en letra pequeña, estadística, tendencia (pendiente, error estándar, valor p, R², IC, Theil-Sen, Mann-Kendall), media móvil, control y cumplimiento de meta | `anPintarResumen()` `anPintarResultados()` `anMCO()` `anTheilSen()` `anCuantil()` |
| Recuerda la elección | Empresas, indicador, periodicidad, ventana y capas, a corto plazo | `recordar()` `#anReset` |
| Dos ventanas | Lo que se guarda en una ventana aparece en la otra sin recargar | `enAplicarEstado()` `servidor/app.py` |

## Captura de entradas manuales

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Hoja de captura | Suministro de lo que el ERP no tiene; se abre desde Ajustes o con `#entradas` | `enConstruir()` `ajRenderEntradas()` `#panelEntradas` |
| Sobrescritura con candado | Reemplazar una cifra calculada exige quitar el candado y escribir el motivo | `enCapturar()` `#enCandado` |
| A qué empresas | Esta empresa, una selección o todas, con la regla "gana la más específica" | `enAmbitos()` `#enDestino` |
| Guardar | Guarda en el almacén (S3) al oprimir Guardar cuando la página corre en la aplicación —en Connect o con `actualizar.py --ver`—; si no, produce el archivo para aplicarlo | `enGuardar()` `enExportar()` `servidor/app.py` |
| Entrar con cuenta de HDA | Usuario y contraseña de un padrón propio en el almacén (scrypt, tope de intentos, cookie firmada de 12 h/24 h, candado, «Salir» que revoca); sin sesión la página es la de entrada, `/datos` da 401 y el websocket se cierra; no depende de la plataforma | `servidor/puerta.py` `servidor/alta_usuario.py` `servidor/prueba_puerta.py` |
| Escribir solo con identidad y permiso | Ninguna escritura del servidor (capturas, metas, reglas) procede sin sesión de HDA y sin el permiso del rol de la cuenta, que se vuelve a leer del padrón en cada escritura; lo rechazado queda en el registro y en la bitácora sin aplicarse; en local sigue como antes | `accMensaje()` `servidor/acceso.py` `servidor/prueba_acceso.py` |
| Datos sin bucket público | Las facturas por año y los estáticos los entrega la app (`datos/…`), leyéndolos de S3 con sus credenciales; el bucket puede ser privado y el enlace sigue igual; solo llaves permitidas bajo data/ | `servidor/datos.py` `servidor/prueba_datos.py` |
| Lo guardado se ve al recargar | Al abrir, la página pide al servidor entradas, metas, bitácora e indicadores vigentes y se repinta con ellos | `enAplicarEstado()` `enRegistrarRespuesta()` |
| Metas del semáforo | Fijarlas o quitarlas desde la hoja de captura, con validación, bitácora y escritura que no pisa a otros | `enTablaMetas()` `enCapturarMeta()` `t:en.metas.t` `finanzas/configuracion/configurar.py` |
| Metas por empresa y del Grupo | Cada empresa y el Grupo con sus propias metas; "Todas" las escribe en cada empresa y gana la última guardada. Cada semáforo se pinta contra la meta de su empresa | `metasDe()` `enMetaEntidades()` `t:en.grupo.soloMetas` |
| Bitácora en orden | Lo último arriba sin importar en qué máquina se escribió, y cada fecha en la hora local de quien mira | `enFechaBitacora()` `finanzas/bitacora_cambios.py` |
| Bitácora de cambios | Quién tocó qué, cuándo y por qué; solo se agrega | `enPintarBitacora()` `finanzas/bitacora_cambios.py` |

## Para todo el tablero

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Botón Montos | Ver montos, solo estructura (análisis vertical) u ocultar montos, en pantalla, impresión y descarga | `fijarModoMontos()` `enmascararFilas()` `#btnDiscreto` `dashboard/verificar_modo_discreto.py` |
| Descargar la hoja abierta | Excel o PDF de la pestaña que se ve, con sus gráficas y el contexto de sus filtros | `exportarHojaXLSX()` `exportarHojaPDF()` `svgAPng()` `#btnDescargarGlobal` |
| Descargar una tarjeta | Copiar, CSV, Excel o PDF de una sola tarjeta | `exportarXLSX()` `exportarPDF()` `copyText()` |
| Imprimir | La hoja abierta en tema claro, sin barra de herramientas ni avisos | `#btnImprimir` |
| Dos idiomas | Español e inglés completos, sin mezclar | `setLang()` `t()` `#langEs` `#langEn` `dashboard/verificar_idiomas.py` |
| Glosario | Todo término, sigla y criterio, buscable, en los dos idiomas | `renderGlosario()` `#gmodal` `#btnGlosario` |
| Ayuda en cada tarjeta | El botón "?" junto a cada título | `helpTipShow()` |
| Ayuda en cada columna | Al pasar el cursor por un encabezado (subrayado punteado), qué contiene la columna y la duda más probable | `ayudaDeColumna()` `t:th.base.help` `t:th.total.help` |
| Textos largos sin encimarse | Toda celda de texto se corta con "…" en vez de pisar la columna de al lado; los números nunca se cortan | `css:main td` `css:main td.num` |
| Valor completo y copiar | Al dejar el cursor sobre cualquier celda de cualquier tabla, el valor entero con un botón de copiar. No estorba seleccionar varias celdas arrastrando | `peekMostrar()` `peekOcultar()` `#peek` `t:peek.copiar` |
| Ajustes | Configuración del cliente, bitácora de actualizaciones del ERP y fuentes de los datos | `ajRenderConfig()` `ajRenderBitacora()` `ajRenderFuentes()` `#btnAjustes` |
| Tema claro y oscuro | Sigue al del sistema | `cssv()` |
| Sin terceros | Librerías y tipografías servidas desde el mismo almacén; el navegador no le pide nada a nadie más | `dashboard/estaticos/lib/exceljs.min.js` |

## El pipeline

| Capacidad | Para quien la usa | Piezas |
|---|---|---|
| Un solo comando | Extraer, verificar, calcular, construir y publicar | `actualizar.py` |
| Punto de paro contable | La identidad contable de cada empresa y periodo | `finanzas/verificar_cuadre.py` |
| Comprobación de los datos | Miles de relaciones sobre los datos de cada corrida, incluida la de moneda | `finanzas/verificar_datos.py` |
| Nada de secretos publicados | Punto de paro antes de publicar | `dashboard/verificar_publicacion.py` |
| Bucket limpio | Sube lo que hay y retira lo que ya no corresponde | `dashboard/publicar.py` |
| Nada del negocio en git | Antes de subir al repositorio | `verificar_repositorio.py` |
| Configuración del cliente | Empresas, ERP, interco, retención, metas: sin tocar código | `finanzas/configuracion/configurar.py` |
