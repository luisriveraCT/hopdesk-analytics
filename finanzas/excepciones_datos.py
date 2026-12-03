"""
===============================================================================
 EXCEPCIONES CONOCIDAS DE LA VERIFICACIÓN DE DATOS
===============================================================================
EL PROBLEMA
-----------
`verificar_datos.py` atrapa datos malos del ERP: una factura cuyo importe en
pesos no es documento × tipo de cambio, un inventario que queda negativo. Son
errores de captura REALES, que se corrigen en la contabilidad y no aquí. Hasta
que se corrigen, fallan en cada corrida, y una verificación que siempre tiene
fallas deja de leerse: la falla NUEVA se pierde entre las de siempre.

QUÉ HACE
--------
Un registro de excepciones conocidas, en la configuración del cliente (el
almacén, no el repositorio: los folios son datos del cliente). Cada excepción
describe UN caso concreto con los números que tenía cuando se dio de alta:

  · Si el caso sigue igual → sale como CONOCIDA, en su propia sección, y no
    cuenta como falla. Sigue en la lista para Contabilidad.
  · Si el caso CAMBIÓ (otros importes, otra tasa) → vuelve a ser FALLA: ya no
    es lo que se revisó.
  · Si aparece un caso que no está en el registro → FALLA, como siempre.
  · Si una excepción ya no falla (Contabilidad lo corrigió) → se avisa para
    quitarla del registro.

Nada se afloja: la comprobación es la misma; solo se separa lo conocido de lo
nuevo.

FORMA (JSON, lista)
-------------------
    {"id": "tc-AA-compra-12345",
     "comprobacion": "tipo_de_cambio",
     "empresa": "AA", "tipo": "compra", "folio": 12345, "fecha": "2030-01-15",
     "observado": {"total": ..., "total_moneda": ..., "tipo_cambio": ...},
     "alta": "2030-02-01", "motivo": "...", "reportada_a_contabilidad": true}

    {"id": "dias-AA-2030-01-dio",
     "comprobacion": "dias_no_negativos",
     "entidad": "AA", "periodo": "2030-01", "campo": "dio",
     "observado": {"valor": -1.0},
     "alta": "2030-02-01", "motivo": "...", "reportada_a_contabilidad": true}

Para los días, el caso es (entidad, periodo, campo) MIENTRAS SIGA NEGATIVO: en
un mes abierto el valor cambia con cada registro y casarlo exacto haría que la
excepción se rompiera a diario sin que nada nuevo hubiera pasado. El valor de
alta se conserva como referencia y se muestra junto al actual.
===============================================================================
"""
from typing import Dict, List, Optional, Tuple

COMPROBACIONES = ('tipo_de_cambio', 'dias_no_negativos')
_TOL_IMPORTE = 0.005        # medio centavo: los importes vienen con dos decimales
_TOL_TASA = 0.00005


class ErrorExcepcion(ValueError):
    """Una excepción mal formada: se rechaza al cargar, no a media verificación."""


def ruta(cliente) -> str:
    return f'clientes/{cliente.id}/excepciones_datos.json'


def validar(lista) -> List[Dict]:
    if lista is None:
        return []
    if not isinstance(lista, list):
        raise ErrorExcepcion('El registro de excepciones debe ser una lista.')
    vistos = set()
    for e in lista:
        eid = e.get('id') if isinstance(e, dict) else None
        if not eid:
            raise ErrorExcepcion('Cada excepción necesita un "id".')
        if eid in vistos:
            raise ErrorExcepcion(f'Excepción {eid}: id repetido.')
        vistos.add(eid)
        if e.get('comprobacion') not in COMPROBACIONES:
            raise ErrorExcepcion(f'Excepción {eid}: comprobación desconocida '
                                 f'{e.get("comprobacion")!r}.')
        if not str(e.get('motivo') or '').strip():
            raise ErrorExcepcion(f'Excepción {eid}: falta el motivo.')
        if not str(e.get('alta') or '').strip():
            raise ErrorExcepcion(f'Excepción {eid}: falta la fecha de alta.')
        obs = e.get('observado') or {}
        if e['comprobacion'] == 'tipo_de_cambio':
            for k in ('empresa', 'tipo', 'folio', 'fecha'):
                if e.get(k) in (None, ''):
                    raise ErrorExcepcion(f'Excepción {eid}: falta {k}.')
            for k in ('total', 'total_moneda', 'tipo_cambio'):
                if not isinstance(obs.get(k), (int, float)):
                    raise ErrorExcepcion(f'Excepción {eid}: falta observado.{k}.')
        else:
            for k in ('entidad', 'periodo', 'campo'):
                if not e.get(k):
                    raise ErrorExcepcion(f'Excepción {eid}: falta {k}.')
    return list(lista)


def cargar(almacen, cliente) -> List[Dict]:
    """El registro del cliente, o lista vacía si no hay. Un registro mal
    formado NO se ignora: levanta, porque ignorarlo convertiría todas las
    conocidas en fallas sin decir por qué."""
    datos, _ = almacen.leer(ruta(cliente))
    return validar(datos)


class Registro:
    """Consulta del registro durante una verificación. Recuerda qué
    excepciones se usaron para avisar al final de las que ya no fallan."""

    def __init__(self, excepciones: List[Dict]):
        self.excepciones = list(excepciones or [])
        self.usadas = set()

    def tipo_de_cambio(self, empresa: str, tipo: str, doc: Dict) -> Tuple[str, Optional[Dict]]:
        """('nueva' | 'conocida' | 'cambio', excepción o None) para una factura
        que NO cumple local = documento × tipo de cambio."""
        for e in self.excepciones:
            if (e['comprobacion'] == 'tipo_de_cambio' and e['empresa'] == empresa
                    and e['tipo'] == tipo and str(e['folio']) == str(doc.get('folio'))
                    and e['fecha'] == doc.get('fecha')):
                self.usadas.add(e['id'])
                o = e['observado']
                igual = (abs(o['total'] - doc['total']) <= _TOL_IMPORTE
                         and abs(o['total_moneda'] - doc['total_moneda']) <= _TOL_IMPORTE
                         and abs(o['tipo_cambio'] - doc['tipo_cambio']) <= _TOL_TASA)
                return ('conocida' if igual else 'cambio'), e
        return 'nueva', None

    def dias_negativos(self, entidad: str, periodo: str, campo: str) -> Optional[Dict]:
        for e in self.excepciones:
            if (e['comprobacion'] == 'dias_no_negativos' and e['entidad'] == entidad
                    and e['periodo'] == periodo and e['campo'] == campo):
                self.usadas.add(e['id'])
                return e
        return None

    def sin_usar(self) -> List[Dict]:
        """Las excepciones cuyo caso ya no falla: Contabilidad lo corrigió (o el
        dato cambió de periodo). Se avisa para quitarlas del registro."""
        return [e for e in self.excepciones if e['id'] not in self.usadas]
