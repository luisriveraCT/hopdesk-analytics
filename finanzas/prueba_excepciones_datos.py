"""
Pruebas del registro de excepciones conocidas — SOLO DATOS SINTÉTICOS.

    python finanzas/prueba_excepciones_datos.py

Lo que tiene que cumplirse:
  · el mismo caso con los mismos números → conocida;
  · el mismo caso con otros números → cambió (vuelve a ser falla);
  · un caso que no está en el registro → nueva;
  · una excepción que ya no falla se reporta para quitarla;
  · un registro mal formado se rechaza al cargar, no se ignora.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import excepciones_datos as xd     # noqa: E402

TC = {'id': 'tc-AA-compra-10', 'comprobacion': 'tipo_de_cambio',
      'empresa': 'AA', 'tipo': 'compra', 'folio': 10, 'fecha': '2030-01-15',
      'observado': {'total': 1500.0, 'total_moneda': 100.0, 'tipo_cambio': 14.5},
      'alta': '2030-02-01', 'motivo': 'encabezado con descuento en una sola moneda',
      'reportada_a_contabilidad': True}
DIAS = {'id': 'dias-AA-2030-02-dio', 'comprobacion': 'dias_no_negativos',
        'entidad': 'AA', 'periodo': '2030-02', 'campo': 'dio',
        'observado': {'valor': -12.0}, 'alta': '2030-02-01',
        'motivo': 'inventario negativo'}


def doc(**k):
    base = {'folio': 10, 'fecha': '2030-01-15', 'total': 1500.0,
            'total_moneda': 100.0, 'tipo_cambio': 14.5}
    base.update(k)
    return base


def prueba_conocida_cambio_nueva():
    r = xd.Registro(xd.validar([TC, DIAS]))
    assert r.tipo_de_cambio('AA', 'compra', doc())[0] == 'conocida'
    assert r.tipo_de_cambio('AA', 'compra', doc(total=1500.004))[0] == 'conocida'
    assert r.tipo_de_cambio('AA', 'compra', doc(total=1510.0))[0] == 'cambio'
    assert r.tipo_de_cambio('AA', 'compra', doc(tipo_cambio=14.6))[0] == 'cambio'
    assert r.tipo_de_cambio('AA', 'compra', doc(folio=11))[0] == 'nueva'
    assert r.tipo_de_cambio('AA', 'venta', doc())[0] == 'nueva', 'otro tipo, otro caso'
    assert r.tipo_de_cambio('BB', 'compra', doc())[0] == 'nueva', 'otra empresa'
    assert r.tipo_de_cambio('AA', 'compra', doc(fecha='2030-01-16'))[0] == 'nueva'
    assert r.dias_negativos('AA', '2030-02', 'dio') is not None
    assert r.dias_negativos('AA', '2030-03', 'dio') is None, 'otro periodo = caso nuevo'
    assert r.dias_negativos('AA', '2030-02', 'dpo') is None
    assert r.sin_usar() == []


def prueba_sin_usar():
    r = xd.Registro(xd.validar([TC, DIAS]))
    r.tipo_de_cambio('AA', 'compra', doc())
    assert [e['id'] for e in r.sin_usar()] == ['dias-AA-2030-02-dio']


def prueba_validacion():
    malos = [
        [dict(TC, id='')],
        [TC, dict(TC)],                                     # id repetido
        [dict(TC, comprobacion='otra')],
        [dict(TC, motivo='')],
        [dict(TC, alta='')],
        [dict(TC, folio=None)],
        [dict(TC, observado={'total': 1.0, 'total_moneda': 1.0})],
        [dict(DIAS, campo='')],
        {'no': 'es lista'},
    ]
    for m in malos:
        try:
            xd.validar(m)
        except xd.ErrorExcepcion:
            continue
        raise AssertionError(f'aceptó un registro mal formado: {m}')
    assert xd.validar(None) == []


class AlmacenFalso:
    def __init__(self, datos):
        self.datos = datos

    def leer(self, ruta):
        return self.datos.get(ruta), 'v1'


class Cliente:
    id = 'c1'


def prueba_cargar():
    alm = AlmacenFalso({'clientes/c1/excepciones_datos.json': [TC]})
    assert xd.cargar(alm, Cliente())[0]['id'] == TC['id']
    assert xd.cargar(AlmacenFalso({}), Cliente()) == []
    try:
        xd.cargar(AlmacenFalso({'clientes/c1/excepciones_datos.json': [{'id': 'x'}]}),
                  Cliente())
    except xd.ErrorExcepcion:
        pass
    else:
        raise AssertionError('un registro roto no se puede ignorar')


IC = {'id': 'ic-AA-BB-2030-01', 'comprobacion': 'cuadre_intercompania',
      'pareja': 'AA→BB', 'periodo': '2030-01', 'observado': {'diferencia': 7500.0},
      'alta': '2030-02-01', 'motivo': 'factura fechada en otro mes'}
SALDOS = {'id': 'saldos-AA-BB', 'comprobacion': 'saldos_intercompania',
          'pareja': 'AA↔BB', 'observado': {'diferencia': -931.5},
          'alta': '2030-02-01', 'motivo': 'préstamo sin conciliar'}


def prueba_intercompania():
    r = xd.Registro(xd.validar([IC, SALDOS]))
    caso = {'pareja': 'AA→BB', 'periodo': '2030-01'}
    assert r.diferencia('cuadre_intercompania', caso, 7500.4)[0] == 'conocida'
    assert r.diferencia('cuadre_intercompania', caso, 7501.0)[0] == 'cambio'
    assert r.diferencia('cuadre_intercompania', caso, 7499.0)[0] == 'cambio'
    # otro mes u otra pareja: nueva
    assert r.diferencia('cuadre_intercompania', {**caso, 'periodo': '2030-02'},
                        7500.0) == ('nueva', None)
    assert r.diferencia('cuadre_intercompania', {**caso, 'pareja': 'BB→AA'},
                        7500.0)[0] == 'nueva'
    # los saldos no llevan mes: el mismo caso en cualquier mes cerrado
    assert r.diferencia('saldos_intercompania', {'pareja': 'AA↔BB', 'periodo': 'x'},
                        -931.5)[0] == 'conocida'
    # una comprobación no casa con la otra aunque la pareja coincida
    assert r.diferencia('saldos_intercompania', {'pareja': 'AA→BB'}, 7500.0)[0] == 'nueva'
    assert r.sin_usar() == []
    for falta in ('pareja', 'observado'):
        try:
            xd.validar([{k: v for k, v in IC.items() if k != falta}])
            raise AssertionError(f'aceptó una excepción IC sin {falta}')
        except xd.ErrorExcepcion:
            pass
    try:
        xd.validar([{k: v for k, v in IC.items() if k != 'periodo'}])
        raise AssertionError('aceptó un cuadre IC sin periodo')
    except xd.ErrorExcepcion:
        pass
    xd.validar([{k: v for k, v in SALDOS.items()}])     # saldos sin periodo: válida


def correr():
    casos = [prueba_conocida_cambio_nueva, prueba_sin_usar, prueba_validacion,
             prueba_intercompania,
             prueba_cargar]
    fallos = 0
    for p in casos:
        try:
            p()
            print(f'  ok     {p.__name__}')
        except Exception as e:  # noqa: BLE001
            fallos += 1
            print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
