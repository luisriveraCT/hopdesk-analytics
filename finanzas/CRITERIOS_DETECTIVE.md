# Criterios del Detective de costos

Documento interno. Explica **cómo** clasifica el Detective (`finanzas/detective_costos.py`) y **por qué**, para que cualquier cifra que produzca se pueda defender. No contiene cifras del cliente.

Los criterios se describen en palabras propias. Este documento no cita fuentes externas: el objetivo es que cada criterio se entienda y se sostenga por sí mismo.

---

## 1. Principios de presentación

| Principio | Qué significa aquí |
|---|---|
| **El costo se presenta por función** | Se separa lo que cuesta prestar el servicio (costo directo) de lo que cuesta administrar y vender (gasto de operación). La naturaleza de la cuenta (nómina, renta, seguro) no decide sola: decide para qué función se usa. |
| **La depreciación y amortización se identifica aparte** | Siempre tiene su categoría (`dya`). La de los activos con que se presta el servicio (subcategoría `operativa`) forma parte del costo del servicio. El EBITDA excluye toda la D&A. |
| **Las prestaciones al personal son operación** | La PTU es una prestación al personal: va en gasto de operación, arriba del EBITDA, nunca junto al impuesto a la utilidad. Aplica al tablero desde dic-2026, con todo el histórico recalculado con el mismo criterio. |
| **Lo no recurrente se revela, no se saca** | La venta y el costo de activo fijo y los gastos no deducibles se quedan DENTRO del EBITDA. Se presentan en su propio renglón (`no_recurrente`) para que se vean; sacarlos para mejorar la cifra no se hace. |
| **El financiamiento queda fuera de la operación** | Intereses, comisiones bancarias, diferencia cambiaria y todo lo que lleve el nombre de quien financia a la empresa van en `financiero`, debajo de la utilidad de operación. Lo que factura un financiador no es costo. |
| **No se compensan partidas** | Ingresos y gastos financieros se muestran por separado además de su neto. La intercompañía que no empareja se muestra en bruto, separada por causa, y nunca se ajusta para que cuadre. |
| **Lo inferido se separa de lo declarado** | Cada fila dice su `origen`: `detective` (deducido) o `erp_declarado` (lo dijo el ERP). Una regla revisada y aceptada por el cliente es `confirmada`. |
| **Trazabilidad** | Cada fila lleva regla, confianza, evidencia y `version_reglas` (huella del juego de reglas). Toda cifra se puede seguir hasta sus cuentas y de ahí hasta la regla que la decidió. |
| **Consistencia entre periodos** | Las mismas reglas se aplican a todos los meses. Si una regla cambia, cambia la versión y se nota. |
| **Reclasificar no cambia la utilidad** | El Detective solo mueve pesos entre renglones. Antes de escribir cualquier salida se verifica, mes por mes, que la suma sea la utilidad neta del Estado de Resultados al peso. Si no cuadra, no se escribe. |
| **Nada en silencio** | Una cuenta que ninguna regla reconoce sale como `sin_clasificar`, visible. No existe una categoría por defecto. |

## 2. Estructura del estado que produce

```
Ingresos
− Costo directo
= Margen antes de D&A                (se reporta con este nombre, aparte)
− D&A operativa
= MARGEN BRUTO                       (por función)
− Gasto de operación                 (incluye la PTU)
− Partidas no recurrentes            (dentro de la operación, en su renglón)
− Sin clasificar                     (solo gasto sin regla; se queda en la operación)
  (+ D&A operativa, que ya se restó arriba)
= EBITDA                             = Ingresos − Costo directo − Gasto de operación
                                       − No recurrentes − Sin clasificar
− D&A total
= Utilidad de operación
− Financiero (neto; con ingresos y gastos brutos al lado)
− Otros                              (raíz «otros ingresos y egresos», como el estado)
− Impuestos a la utilidad            (ISR; la PTU ya no)
= Utilidad neta                      (= la del Estado de Resultados, al peso)
```

Para el **Grupo** se elimina la intercompañía que empareja, de ingresos y costos, igual que la consolidación del tablero (§4). La utilidad del Grupo es exactamente la suma de las utilidades de las empresas.

**Conciliación con el tablero.** Desde dic-2026 el tablero y el Detective presentan igual la PTU (gasto de operación) y las no recurrentes (dentro del EBITDA), así que su EBITDA coincide. La hoja de revisión lo comprueba renglón por renglón. La única diferencia posible es una cuenta de gasto con el nombre de un financiador: el Detective la presenta como financiera y el estado del tablero, que no conoce a los financiadores, como gasto. Sale en su propio renglón (`financiero_desde_gasto`); en los datos de Networks vale cero.

## 3. Decisiones del equipo (editables por el cliente)

Luis confirmó la D1 y delegó las demás en el equipo el 2026-12-03. Cada decisión vive como regla en la configuración del cliente o como estructura del estado (D4 y D5), y se puede cambiar.

| # | Decisión | Por qué | ¿Lo cambia el centro de costo? |
|---|---|---|---|
| D1 | **Nómina de NTS y NCS = costo directo** (confirmada por el cliente) | En NTS la nómina es mayormente de operadores; en NCS, la cuadrilla del crossdock. Por función, es costo del servicio. | Sí: con centro de costo se separaría el personal administrativo que hoy queda dentro. Etapa posterior. |
| D2 | **Renta de la nave que NCS paga a NRS = costo directo** | Es el lugar donde se presta el crossdock: ocupación de la operación. Para el Grupo se elimina de todos modos. | Solo si parte de la renta es de oficinas; el centro de costo lo diría. |
| D3 | **Seguro de flota de NTS = costo directo** | Asegura los equipos con que se presta el servicio. Por función, es costo del servicio. | No en lo sustancial. |
| D4 | **Margen bruto por función, con la depreciación operativa dentro** | El costo de prestar el servicio incluye el desgaste de los equipos con que se presta. Sin ella, una empresa intensiva en flota se ve más rentable de lo que es. Para no perder la lectura «en efectivo», el margen antes de D&A se reporta aparte con su propio nombre. | Puede afinar qué depreciación es operativa. |
| D5 | **Cada empresa con su intercompañía; el Grupo sin ella** | El estado de cada empresa es su realidad legal. Quitarle la intercompañía exige precios de transferencia y prorrateos, que pertenecen a una etapa posterior. Las empresas que venden casi todo al grupo se marcan: su margen refleja el precio interno. | No. |

Depreciación operativa, por regla: equipo de transporte, maquinaria, montacargas y vehículos en todas las empresas, y edificios en NRS, porque su servicio es rentar inmuebles. El resto (mobiliario, cómputo, programas, mejoras) es depreciación administrativa.

## 4. Intercompañía

- **Ingreso IC:** de facturas de venta (subtotal, documentos normales, contraparte del registro del cliente).
- **Costo IC:** de las cuentas que una regla marca como intercompañía en el mayor, con su categoría.
- **Eliminación:** lo que EMPAREJA (mínimo entre ventas IC y compras IC facturadas), de ingresos y de costos, igual que la consolidación del tablero. Del costo se elimina primero lo que las cuentas IC tienen como costo directo y el resto del gasto de operación.
- **No emparejado:** no se ajusta ni entra al estado; se informa aparte, en dos causas que suman exactamente la diferencia:
  - `ic_fuera_de_cuentas`: el comprador tiene la factura IC pero la registró fuera de sus cuentas IC. Es estructural y no se cierra sola. Se reporta por empresa compradora.
  - `ic_desfase_facturas`: lo que una empresa facturó y la otra aún no registra. Es el candidato natural a desfase de cierre.
- **Antigüedad y evolución:** cada diferencia se presenta por mes de origen, con su estado de cierre. Cada corte se guarda en un historial (fuera del repositorio) para ver, corte tras corte, si una diferencia se cierra (desfase) o se queda (algo que conciliar).
- **Limitación:** los intereses entre empresas del grupo no se eliminan en v1. El neto del Grupo es correcto, pero los brutos financieros incluyen ambos lados.

## 5. Estado de cierre de cada mes

Se mide contra el **corte de datos** (el último mes con movimientos, o el que se indique):

| Estado | Cuándo | Confianza de cierre |
|---|---|---|
| abierto | el mes del corte (incompleto) | baja |
| en cierre | los `MESES_EN_CIERRE` (2) meses anteriores | media |
| cerrado | más antiguo | alta |

## 6. Niveles de confianza

| Nivel | Significa |
|---|---|
| confirmada | El cliente revisó y aceptó la regla. |
| alta | El criterio es claro y la cuenta lo dice sin ambigüedad. |
| media | Supuesto razonable que podría ser de otra forma. Dice SUPUESTO en su explicación. |
| baja | Sin regla (`sin_clasificar`), o un mes abierto. |

El tablero mostrará la parte del costo con confianza alta o confirmada como indicador de calidad del margen.

## 7. El enchufe para un ERP completo

La forma canónica `costos_clasificados` (`detective_costos.CAMPOS_CONTRATO`) es la misma para lo deducido y para lo declarado. Un conector que declare la capacidad `costos_clasificados` (`registro_conectores.Capacidades`) entrega filas con `origen = 'erp_declarado'`, y el Detective no infiere nada para esa empresa. `validar_filas()` es el contrato para ambos lados. En v1 el enchufe solo está definido.

## 8. Siguientes etapas (anotadas, no construidas)

**Regla para cualquier costo que salga de facturas: la fuente confiable es el RENGLÓN, no el encabezado.** La sonda del 2026-12-03 sobre las facturas con diferencias de tipo de cambio encontró que los renglones siempre cuadran (total = divisa × tasa del renglón), y que la diferencia está en el encabezado: descuentos, gastos adicionales o redondeos que se convirtieron distinto en pesos y en divisa. La etapa proveedor → cuenta debe sumar renglones.

1. **Centro de costo.** La sonda del 2026-12-03 encontró la dimensión 1 llena en la mayoría de las líneas de gasto de NCS y NTS. Permite separar operativo y administrativo (nómina, gastos mixtos) sin suponer, y subir la confianza de D1, D2 y D4.
2. **Aprender proveedor → categoría de la contabilidad.** Las facturas de compra traen la cuenta contable en todos sus renglones. Se puede derivar, sin escribirla a mano, la regla proveedor → categoría para clientes que solo entreguen facturas.
3. **Movimientos bancarios (HopDesk, solo lectura).** Sirven para confirmar pagos a proveedores de costo, ver el desfase intercompañía por el lado del efectivo y detectar financiamientos.
4. Costo por cliente, servicio o embarque; prorrateos; precios de transferencia; eliminación de intereses intercompañía.
