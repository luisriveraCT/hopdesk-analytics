"""
Pruebas de la puerta de escritura del servidor (RENT3a) — sin red, sin S3.

Lo que se prueba:
  1. acceso.autorizar(): la identidad sale SOLO de la sesión de HDA (los
     encabezados de Connect o de un proxy ya no cuentan) y el rol del padrón,
     leído en cada escritura; sin sesión, sin cuenta vigente, sin rol, con un
     rol corto o con el padrón ilegible, nadie escribe; en local, como antes.
  2. Los manejadores REALES de app.py (atender_guardar_entradas y
     atender_guardar_reglas), con el almacén sustituido: al rechazar no se
     aplica nada, la página recibe el código del motivo y la bitácora lo anota
     una vez por sesión; al autorizar se aplica y firma con el usuario.
  3. Un guardián sobre el código: los manejadores de Shiny solo delegan, y
     cada función que escribe pasa por la puerta ANTES de tocar el almacén.

    python servidor/prueba_acceso.py
"""
import ast
import asyncio
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.modules['boto3'] = None          # nada de S3 en una prueba
for _p in (AQUI, os.path.join(RAIZ, 'finanzas'),
           os.path.join(RAIZ, 'finanzas', 'configuracion'),
           os.path.join(RAIZ, 'finanzas', 'erp')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
sys.stdout.reconfigure(encoding='utf-8')

import acceso                                                   # noqa: E402
import puerta                                                   # noqa: E402

LUIS = 'luis'
ANA = 'ana'
CONTA = 'contabilidad'
NUBE = {}                                    # publicada: sin variables de acceso
LOCAL = {'ANALITICA_TABLERO_LOCAL': '1'}
PADRON = {LUIS: {'rol': 'administrador'}, ANA: {'rol': 'operador'},
          CONTA: {'rol': 'lector'}, 'x': {'rol': 'jefe'}}


def cuenta_de(usuario):
    return PADRON.get(usuario)


def ses(usuario):
    return puerta.Sesion(usuario, (PADRON.get(usuario) or {}).get('rol', ''), 'c1',
                         '0' * 32, 0, 0)


def cab(correo, nombre='Shiny-Server-Credentials'):
    return {nombre: '{"user": "%s", "groups": []}' % correo}


# ---------------------------------------------------------------------------
def prueba_autorizar():
    A = acceso.autorizar
    E, M, R = acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS, acceso.PERMISO_REGLAS
    # Sin sesión nadie, aunque se pase un encabezado de Connect o de proxy, y
    # aunque estén puestas las variables viejas.
    viejas = {'ANALITICA_ACCESO_PRIVADO': '1', 'ANALITICA_ACCESOS': f'{LUIS}=administrador',
              'ANALITICA_ENCABEZADO_IDENTIDAD': 'X-HD-Usuario'}
    for falso in (None, cab(LUIS), {'X-HD-Usuario': LUIS}, LUIS, {'usuario': LUIS}):
        d = A(falso, R, viejas, cuenta_de)
        assert not d.ok and d.codigo == 'sin_identidad' and d.usuario == acceso.SIN_SESION, falso
    # Sin función de cuentas, nadie (aunque la sesión sea buena).
    assert not A(ses(LUIS), R, NUBE).ok
    # Cuenta que ya no está vigente (desactivada o con candado: cuenta_de da None).
    d = A(ses(LUIS), R, NUBE, lambda u: None)
    assert not d.ok and d.codigo == 'sin_identidad' and d.usuario == LUIS
    # Padrón ilegible: nadie.
    def truena(u):
        raise OSError('s3 caído')
    d = A(ses(LUIS), R, NUBE, truena)
    assert not d.ok and d.codigo == 'sin_identidad'
    # El rol sale del padrón en cada escritura, no de la sesión.
    d = A(puerta.Sesion(ANA, 'administrador', 'c1', '0' * 32, 0, 0), M, NUBE, cuenta_de)
    assert not d.ok and d.codigo == 'rol_insuficiente' and d.rol == 'operador'
    # Rol inventado en el padrón no es un rol.
    d = A(ses('x'), E, NUBE, cuenta_de)
    assert not d.ok and d.codigo == 'sin_rol'
    # Operador: captura, pero no metas ni reglas. Lector: nada.
    assert A(ses(ANA), E, NUBE, cuenta_de).ok
    assert not A(ses(ANA), R, NUBE, cuenta_de).ok
    for p in (E, M, R):
        assert not A(ses(CONTA), p, NUBE, cuenta_de).ok
    # Administrador: todo.
    for p in (E, M, R):
        d = A(ses(LUIS), p, NUBE, cuenta_de)
        assert d.ok and d.usuario == LUIS and d.rol == 'administrador'
    # Local: como antes.
    d = A(None, R, LOCAL)
    assert d.ok and d.usuario.endswith('(local)')
    # Un permiso mal escrito truena, no abre.
    try:
        A(ses(LUIS), 'aprobar_regla', NUBE, cuenta_de)
        raise AssertionError('un permiso desconocido debió tronar')
    except ValueError:
        pass
    # Lo retirado ya no existe.
    for nombre in ('correo_de', 'accesos', 'es_privada', 'ENCABEZADOS_IDENTIDAD'):
        assert not hasattr(acceso, nombre), f'{nombre} debió retirarse'


def prueba_identidad_para_bitacora():
    assert acceso.identidad(None, NUBE) == acceso.SIN_SESION
    assert acceso.identidad(cab(LUIS), NUBE) == acceso.SIN_SESION
    assert acceso.identidad(ses(LUIS), NUBE) == LUIS
    assert acceso.identidad(None, LOCAL).endswith('(local)')


# ---------------------------------------------------------------------------
# Los manejadores reales, con el almacén sustituido
# ---------------------------------------------------------------------------
class _Falso:
    def __init__(self):
        self.lotes, self.metas, self.reglas, self.bitacora, self.enviados = [], [], [], [], []


_APP = None


def _cargar_app():
    """El app.py real, sin su comprobación al importar de que hay un tablero
    publicado (en una prueba no lo hay, y sin S3 no se puede traer). Todo lo
    demás es el código tal cual."""
    global _APP
    if _APP is None:
        import types
        ruta = os.path.join(AQUI, 'app.py')
        fuente = open(ruta, encoding='utf-8').read()
        linea = '_html_actual()      # falla pronto si lo que hay publicado no sirve'
        assert fuente.count(linea) == 1, 'cambió la comprobación al importar app.py'
        mod = types.ModuleType('app')
        mod.__file__ = ruta
        sys.modules['app'] = mod
        exec(compile(fuente.replace(linea, 'pass'), ruta, 'exec'), mod.__dict__)
        _APP = mod
    return _APP


def _app_con_falsos():
    app = _cargar_app()
    import configurar as cfg
    f = _Falso()
    app.aplicar_lote = lambda cambios, autor: (f.lotes.append((cambios, autor))
                                               or ([('captura',) * 7], [], {}))
    app.aplicar_metas = lambda metas, autor: (f.metas.append((metas, autor))
                                              or ([('meta',) * 5], []))
    app.estado_actual = lambda *a, **k: {}
    cfg.cambiar_reglas_costos = lambda almacen, cid, cambios: (
        f.reglas.append(cambios) or ([('editar', 'r1', 'a', 'b')], [], []))
    app.repo.almacen_por_defecto = lambda: object()
    app._cuenta_vigente = cuenta_de
    app.repo.cliente_actual = lambda almacen: type('C', (), {'id': 'c1'})()
    app.bc.registrar = lambda almacen, cliente, acto, autor, detalle, origen='': \
        f.bitacora.append((acto, autor, detalle))

    async def enviar(tipo, datos):
        f.enviados.append((tipo, datos))
    return app, f, enviar


LOTE = {'cambios': [{'campo': 'ingresos', 'valor': 1}], 'metas': {'G': {'roe': 0.1}}}
REGLAS = {'cambios': [{'op': 'editar', 'id': 'r1', 'confianza': 'alta'}]}


def prueba_rechazo_no_aplica_nada():
    app, f, enviar = _app_con_falsos()
    marcas = set()
    for _ in range(3):                       # tres clics de la misma sesión
        asyncio.run(app.atender_guardar_entradas(LOTE, None, enviar, marcas, NUBE))
        asyncio.run(app.atender_guardar_reglas(REGLAS, cab(LUIS), enviar, marcas, NUBE))
    assert not f.lotes and not f.metas and not f.reglas, 'se aplicó algo sin permiso'
    assert all(d.get('ok') is False and d.get('sin_permiso') and d.get('codigo') == 'sin_identidad'
               for _, d in f.enviados), f.enviados
    assert {t for t, _ in f.enviados} == {'entradas_guardadas', 'reglas_guardadas'}
    rech = [b for b in f.bitacora if b[0] == 'escritura_rechazada']
    assert len(rech) == 2, f'una anotación por tipo y sesión, salieron {len(rech)}'
    assert {r[2]['campo'] for r in rech} == {'entradas', 'reglas'}
    assert all('valor' not in str(r[2]) for r in rech), 'la bitácora no guarda valores'
    # Quien recarga la página abre sesiones nuevas: el tope por hora frena la
    # bitácora, aunque el registro del servidor lo siga anotando todo.
    app, f, enviar = _app_con_falsos()
    app._rechazos_anotados.clear()
    for i in range(app.RECHAZOS_POR_HORA + 15):
        app.registrar_rechazo('reglas', acceso.autorizar(None, acceso.PERMISO_REGLAS,
                                                         NUBE), 1, set(), ahora=1000.0 + i)
    assert len(f.bitacora) == app.RECHAZOS_POR_HORA, len(f.bitacora)
    app.registrar_rechazo('reglas', acceso.autorizar(None, acceso.PERMISO_REGLAS, NUBE),
                          1, set(), ahora=1000.0 + 3700)
    assert len(f.bitacora) == app.RECHAZOS_POR_HORA + 1, 'pasada la hora debe volver a anotar'
    app._rechazos_anotados.clear()
    # Operador con metas en el lote: no se guarda NADA del lote (ni las capturas).
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas(LOTE, ses(ANA), enviar, set(), NUBE))
    assert not f.lotes and not f.metas, 'se guardó medio lote'
    assert f.enviados[-1][1]['codigo'] == 'rol_insuficiente'


def prueba_lote_mixto_cualquier_negativa_detiene():
    """Si cualquiera de los permisos del lote se niega, se niega el lote,
    sea el primero o el último en revisarse."""
    app = _cargar_app()
    original = acceso.autorizar
    try:
        for niega in (acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS):
            acceso.autorizar = lambda c, p, e=None, f=None, niega=niega: acceso.Decision(
                p != niega, LUIS, 'x', '' if p != niega else 'no', '' if p != niega else 'sin_rol')
            d = app.decidir_entradas(LOTE, ses(LUIS), NUBE, cuenta_de)
            assert not d.ok, f'negar {niega} no detuvo el lote'
    finally:
        acceso.autorizar = original


def prueba_autorizado_aplica_y_firma():
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas(LOTE, ses(LUIS), enviar, set(), NUBE))
    asyncio.run(app.atender_guardar_reglas(REGLAS, ses(LUIS), enviar, set(), NUBE))
    assert f.lotes and f.lotes[0][1] == LUIS and f.metas[0][1] == LUIS
    assert f.reglas == [REGLAS['cambios']]
    assert all(d.get('ok') for _, d in f.enviados), f.enviados
    assert ('regla_costo', LUIS) in [(a, b) for a, b, _ in f.bitacora]
    assert not [b for b in f.bitacora if b[0] == 'escritura_rechazada']
    # Operador solo con capturas: sí.
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, ses(ANA),
                                             enviar, set(), NUBE))
    assert f.lotes and f.lotes[0][1] == ANA
    # Local, sin sesión: como antes.
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_reglas(REGLAS, None, enviar, set(), LOCAL))
    assert f.reglas and f.enviados[-1][1]['autor'].endswith('(local)')


# ---------------------------------------------------------------------------
# Guardián sobre el código
# ---------------------------------------------------------------------------
ESCRITURAS = {'aplicar_lote', 'aplicar_metas', 'cambiar_reglas_costos', 'guardar',
              'cambiar_metas', 'guardar_cliente'}
PUERTAS = {'autorizar', 'decidir_entradas'}


def _llamadas(nodo):
    for n in ast.walk(nodo):
        if isinstance(n, ast.Call):
            f = n.func
            yield (f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')), n.lineno


def prueba_guardian_codigo():
    arbol = ast.parse(open(os.path.join(AQUI, 'app.py'), encoding='utf-8').read())
    funcs = {n.name: n for n in ast.walk(arbol)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    # 1. Dentro de server() nadie escribe directo: solo se delega.
    directas = [(nom, ln) for nom, ln in _llamadas(funcs['server']) if nom in ESCRITURAS]
    assert not directas, f'server() escribe sin pasar por la puerta: {directas}'
    # 2. Toda función del módulo que escribe pasa por la puerta antes.
    revisadas = 0
    for nombre, f in funcs.items():
        if nombre in ('aplicar_lote', 'aplicar_metas', 'server', 'registrar_rechazo'):
            continue
        llamadas = list(_llamadas(f))
        esc = [ln for nom, ln in llamadas if nom in ESCRITURAS]
        if not esc:
            continue
        revisadas += 1
        puerta = [ln for nom, ln in llamadas if nom in PUERTAS]
        assert puerta and min(puerta) < min(esc), \
            f'{nombre} escribe (línea {min(esc)}) sin pasar antes por la puerta'
    assert revisadas >= 2, f'el guardián revisó {revisadas} funciones: algo cambió de nombre'
    # 3. Los permisos nuevos existen y se verifican en el servidor.
    import repositorio as repo
    for p in (acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS, acceso.PERMISO_REGLAS):
        assert p in repo.PERMISOS and 'servidor/app.py' in repo.PERMISOS[p]


def prueba_cuenta_vigente_de_la_puerta():
    """Lo que app.py pasa como cuenta_de: la cuenta ACTIVA y sin candado."""
    p = puerta.Puerta(lambda: None)
    padron = {'usuarios': {
        'a': {'rol': 'operador', 'activo': True, 'candado': False},
        'b': {'rol': 'operador', 'activo': False},
        'c': {'rol': 'operador', 'activo': True, 'candado': True},
        'd': {'rol': 'operador', 'activo': 'true'}}}
    p._leer = lambda ruta, forzar=False: padron
    assert p.cuenta_vigente('a')['rol'] == 'operador'
    for u in ('b', 'c', 'd', 'zz'):
        assert p.cuenta_vigente(u) is None, u


def prueba_contabilidad_operador():
    """Por los manejadores REALES: un operador captura, pero metas y reglas
    siguen siendo del administrador; un lector no escribe nada."""
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, ses(ANA), enviar, set(), NUBE))
    assert f.lotes and f.lotes[0][1] == ANA, 'operador debe poder capturar'
    asyncio.run(app.atender_guardar_entradas({'metas': LOTE['metas']}, ses(ANA), enviar, set(), NUBE))
    asyncio.run(app.atender_guardar_entradas(LOTE, ses(ANA), enviar, set(), NUBE))   # mixto: nada
    asyncio.run(app.atender_guardar_reglas(REGLAS, ses(ANA), enviar, set(), NUBE))
    assert len(f.lotes) == 1 and not f.metas and not f.reglas, 'operador cambió metas o reglas'
    assert [d.get('codigo') for _, d in f.enviados[1:]] == ['rol_insuficiente'] * 3
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, ses(CONTA), enviar, set(), NUBE))
    asyncio.run(app.atender_guardar_reglas(REGLAS, ses(CONTA), enviar, set(), NUBE))
    assert not f.lotes and not f.reglas, 'el lector escribió'


def prueba_app_lee_la_sesion_del_scope():
    """server() toma la sesión del scope que dejó la puerta, no de encabezados."""
    app = _cargar_app()

    class Conn:
        def __init__(self, scope):
            self.scope = scope
            self.headers = cab(LUIS)

    class S:
        def __init__(self, scope):
            self.http_conn = Conn(scope)
    assert app._sesion(S({'hda.sesion': ses(LUIS)})) == ses(LUIS)
    assert app._sesion(S({})) is None, 'sin sesión de la puerta no hay identidad'
    assert app._sesion(S({'hda.sesion': {'usuario': LUIS}})) is None, 'solo una Sesion vale'
    assert app._autor_de(S({})) == acceso.SIN_SESION
    assert app._autor_de(S({'hda.sesion': ses(ANA)})) == ANA


def correr() -> bool:
    casos = [prueba_autorizar, prueba_identidad_para_bitacora,
             prueba_rechazo_no_aplica_nada, prueba_lote_mixto_cualquier_negativa_detiene,
             prueba_autorizado_aplica_y_firma,
             prueba_guardian_codigo, prueba_cuenta_vigente_de_la_puerta,
             prueba_contabilidad_operador, prueba_app_lee_la_sesion_del_scope]
    fallos = 0
    for p in casos:
        try:
            p()
            print(f'  ok     {p.__name__}')
        except Exception as e:   # noqa: BLE001 — se reporta y se sigue
            fallos += 1
            print(f'  FALLA  {p.__name__}: {type(e).__name__}: {e}')
    print(f'\n{len(casos) - fallos} de {len(casos)}')
    return fallos == 0


if __name__ == '__main__':
    raise SystemExit(0 if correr() else 1)
