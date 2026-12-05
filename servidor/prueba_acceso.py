"""
Pruebas de la puerta de escritura del servidor (RENT3a) — sin red, sin S3.

Lo que se prueba:
  1. acceso.autorizar(): sin acceso privado nadie escribe (aunque mande un
     encabezado inventado); sin identidad, sin rol o con un rol corto, tampoco;
     en local, todo como antes.
  2. Los manejadores REALES de app.py (atender_guardar_entradas y
     atender_guardar_reglas), con el almacén sustituido: al rechazar no se
     aplica nada, la página recibe el código del motivo y la bitácora lo anota
     una vez por sesión; al autorizar se aplica y firma con el correo.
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

LUIS = 'luis@ejemplo.test'
ANA = 'ana@ejemplo.test'
PRIVADO = {'ANALITICA_ACCESO_PRIVADO': '1',
           'ANALITICA_ACCESOS': f'{LUIS}=administrador; {ANA}=operador; x@y=jefe'}
PUBLICO = {'ANALITICA_ACCESOS': f'{LUIS}=administrador'}
LOCAL = {'ANALITICA_TABLERO_LOCAL': '1'}


def cab(correo, nombre='Shiny-Server-Credentials'):
    return {nombre: '{"user": "%s", "groups": []}' % correo}


# ---------------------------------------------------------------------------
def prueba_autorizar():
    A = acceso.autorizar
    E, M, R = acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS, acceso.PERMISO_REGLAS
    # Pública: nadie, aunque el navegador mande un encabezado con el correo bueno.
    d = A(cab(LUIS), R, PUBLICO)
    assert not d.ok and d.codigo == 'publica' and d.usuario == '(sesión sin autenticar)'
    assert not A({}, E, {}).ok, 'sin variables de entorno no se escribe'
    # Privada sin identidad.
    d = A({}, E, PRIVADO)
    assert not d.ok and d.codigo == 'sin_identidad'
    # Encabezados genéricos de proxy NO cuentan: los manda cualquiera.
    for nombre in ('X-Forwarded-User', 'x-rsc-user', 'x-auth-request-user'):
        assert not A(cab(LUIS, nombre), R, PRIVADO).ok, f'{nombre} no debe contar'
        assert not A({nombre: LUIS}, R, PRIVADO).ok
    # Correo sin rol, y un rol inventado en la variable no da nada.
    d = A(cab('otro@ejemplo.test'), E, PRIVADO)
    assert not d.ok and d.codigo == 'sin_rol' and d.usuario == 'otro@ejemplo.test'
    d = A(cab('x@y'), E, PRIVADO)
    assert not d.ok and d.codigo == 'sin_rol', 'un rol que no existe no es un rol'
    assert acceso.accesos(PRIVADO) == {LUIS: 'administrador', ANA: 'operador'}
    # Operador: captura, pero no metas ni reglas.
    assert A(cab(ANA), E, PRIVADO).ok
    d = A(cab(ANA), M, PRIVADO)
    assert not d.ok and d.codigo == 'rol_insuficiente' and d.rol == 'operador'
    assert not A(cab(ANA), R, PRIVADO).ok
    # Administrador: todo; el correo se compara sin mayúsculas, y el
    # encabezado vale con cualquier capitalización y con el de otros tipos.
    for p in (E, M, R):
        d = A(cab(LUIS.upper()), p, PRIVADO)
        assert d.ok and d.usuario == LUIS.upper() and d.rol == 'administrador'
    assert A(cab(LUIS, 'rstudio-connect-credentials'), R, PRIVADO).ok
    assert A({'SHINY-SERVER-CREDENTIALS': '{"user": "%s"}' % LUIS}, R, PRIVADO).ok
    assert not A({'shiny-server-credentials': 'no es json'}, R, PRIVADO).ok
    assert not A({'shiny-server-credentials': '{"user": "  "}'}, R, PRIVADO).ok
    # Local: como antes.
    d = A({}, R, LOCAL)
    assert d.ok and d.usuario.endswith('(local)')
    # Un permiso mal escrito truena, no abre.
    try:
        A(cab(LUIS), 'aprobar_regla', PRIVADO)
        raise AssertionError('un permiso desconocido debió tronar')
    except ValueError:
        pass


def prueba_identidad_para_bitacora():
    assert acceso.identidad(cab(LUIS), PUBLICO) == '(sesión sin autenticar)'
    assert acceso.identidad(cab(LUIS), PRIVADO) == LUIS
    assert acceso.identidad({}, PRIVADO) == '(sesión sin autenticar)'
    assert acceso.identidad({}, LOCAL).endswith('(local)')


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
        asyncio.run(app.atender_guardar_entradas(LOTE, cab(LUIS), enviar, marcas, PUBLICO))
        asyncio.run(app.atender_guardar_reglas(REGLAS, cab(LUIS), enviar, marcas, PUBLICO))
    assert not f.lotes and not f.metas and not f.reglas, 'se aplicó algo sin permiso'
    assert all(d.get('ok') is False and d.get('sin_permiso') and d.get('codigo') == 'publica'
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
        app.registrar_rechazo('reglas', acceso.autorizar(cab(LUIS), acceso.PERMISO_REGLAS,
                                                         PUBLICO), 1, set(), ahora=1000.0 + i)
    assert len(f.bitacora) == app.RECHAZOS_POR_HORA, len(f.bitacora)
    app.registrar_rechazo('reglas', acceso.autorizar({}, acceso.PERMISO_REGLAS, PUBLICO),
                          1, set(), ahora=1000.0 + 3700)
    assert len(f.bitacora) == app.RECHAZOS_POR_HORA + 1, 'pasada la hora debe volver a anotar'
    app._rechazos_anotados.clear()
    # Operador con metas en el lote: no se guarda NADA del lote (ni las capturas).
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas(LOTE, cab(ANA), enviar, set(), PRIVADO))
    assert not f.lotes and not f.metas, 'se guardó medio lote'
    assert f.enviados[-1][1]['codigo'] == 'rol_insuficiente'


def prueba_lote_mixto_cualquier_negativa_detiene():
    """Si cualquiera de los permisos del lote se niega, se niega el lote,
    sea el primero o el último en revisarse."""
    app = _cargar_app()
    original = acceso.autorizar
    try:
        for niega in (acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS):
            acceso.autorizar = lambda c, p, e=None, niega=niega: acceso.Decision(
                p != niega, LUIS, 'x', '' if p != niega else 'no', '' if p != niega else 'sin_rol')
            d = app.decidir_entradas(LOTE, cab(LUIS), PRIVADO)
            assert not d.ok, f'negar {niega} no detuvo el lote'
    finally:
        acceso.autorizar = original


def prueba_autorizado_aplica_y_firma():
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas(LOTE, cab(LUIS), enviar, set(), PRIVADO))
    asyncio.run(app.atender_guardar_reglas(REGLAS, cab(LUIS), enviar, set(), PRIVADO))
    assert f.lotes and f.lotes[0][1] == LUIS and f.metas[0][1] == LUIS
    assert f.reglas == [REGLAS['cambios']]
    assert all(d.get('ok') for _, d in f.enviados), f.enviados
    assert ('regla_costo', LUIS) in [(a, b) for a, b, _ in f.bitacora]
    assert not [b for b in f.bitacora if b[0] == 'escritura_rechazada']
    # Operador solo con capturas: sí.
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, cab(ANA),
                                             enviar, set(), PRIVADO))
    assert f.lotes and f.lotes[0][1] == ANA
    # Local, sin encabezados: como antes.
    app, f, enviar = _app_con_falsos()
    asyncio.run(app.atender_guardar_reglas(REGLAS, {}, enviar, set(), LOCAL))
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


PROXY = {'ANALITICA_ACCESO_PRIVADO': '1', 'ANALITICA_ENCABEZADO_IDENTIDAD': 'X-HD-Usuario',
         'ANALITICA_ACCESOS': 'luis=administrador; contabilidad=lector'}


def prueba_proxy_propio():
    """Detrás de Caddy (servidor propio): el usuario viene en X-HD-Usuario."""
    A = acceso.autorizar
    E, M, R = acceso.PERMISO_ENTRADAS, acceso.PERMISO_METAS, acceso.PERMISO_REGLAS
    for p in (E, M, R):
        d = A({'X-HD-Usuario': 'luis'}, p, PROXY)
        assert d.ok and d.usuario == 'luis' and d.rol == 'administrador', d
    assert A({'x-hd-usuario': 'luis'}, R, PROXY).ok, 'el nombre del encabezado no distingue mayúsculas'
    # El compartido de Contabilidad es lector: no captura, no cambia metas, no aprueba reglas.
    for p in (E, M, R):
        d = A({'X-HD-Usuario': 'contabilidad'}, p, PROXY)
        assert not d.ok and d.codigo == 'rol_insuficiente' and d.rol == 'lector', (p, d)
    assert acceso.identidad({'X-HD-Usuario': 'contabilidad'}, PROXY) == 'contabilidad'
    # Con encabezado propio, los de Connect NO cuentan (un navegador podría inventarlos).
    env = dict(PROXY, ANALITICA_ACCESOS=PROXY['ANALITICA_ACCESOS'] + f'; {LUIS}=administrador')
    d = A(cab(LUIS), R, env)
    assert not d.ok and d.codigo == 'sin_identidad', d
    # Sin la declaración de que el proxy garantiza el encabezado, nadie escribe.
    sin_privado = {k: v for k, v in PROXY.items() if k != 'ANALITICA_ACCESO_PRIVADO'}
    assert A({'X-HD-Usuario': 'luis'}, R, sin_privado).codigo == 'publica'
    # Valores raros no son un usuario (los espacios de las orillas se recortan,
    # como en cualquier encabezado HTTP; uno en medio, no).
    for raro in ('', 'luis admin', 'luis\nadmin', 'a' * 200, '{"user": "luis"}', '../luis'):
        assert not A({'X-HD-Usuario': raro}, R, PROXY).ok, repr(raro)
        assert acceso.correo_de({'X-HD-Usuario': raro}, PROXY) is None, repr(raro)
    assert acceso.correo_de({'X-HD-Usuario': '  luis  '}, PROXY) == 'luis'


def prueba_compartido_no_escribe_en_la_app():
    """Por los manejadores REALES: el usuario compartido no escribe nada."""
    app, f, enviar = _app_con_falsos()
    marcas = set()
    cab_c = {'X-HD-Usuario': 'contabilidad'}
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, cab_c, enviar, marcas, PROXY))
    asyncio.run(app.atender_guardar_entradas({'metas': LOTE['metas']}, cab_c, enviar, marcas, PROXY))
    asyncio.run(app.atender_guardar_reglas(REGLAS, cab_c, enviar, marcas, PROXY))
    assert not f.lotes and not f.metas and not f.reglas, 'el compartido escribió'
    assert all(d.get('sin_permiso') and d.get('codigo') == 'rol_insuficiente' for _, d in f.enviados)
    # Luis sí, por el mismo proxy.
    asyncio.run(app.atender_guardar_reglas(REGLAS, {'X-HD-Usuario': 'luis'}, enviar, set(), PROXY))
    assert f.reglas == [REGLAS['cambios']] and f.enviados[-1][1]['autor'] == 'luis'


def prueba_contabilidad_operador():
    """La configuración de producción que decidió Luis: Contabilidad captura,
    pero metas y reglas siguen siendo solo suyas."""
    env = dict(PROXY, ANALITICA_ACCESOS='luis=administrador;contabilidad=operador')
    app, f, enviar = _app_con_falsos()
    cab_c = {'X-HD-Usuario': 'contabilidad'}
    asyncio.run(app.atender_guardar_entradas({'cambios': LOTE['cambios']}, cab_c, enviar, set(), env))
    assert f.lotes and f.lotes[0][1] == 'contabilidad', 'operador debe poder capturar'
    asyncio.run(app.atender_guardar_entradas({'metas': LOTE['metas']}, cab_c, enviar, set(), env))
    asyncio.run(app.atender_guardar_entradas(LOTE, cab_c, enviar, set(), env))   # mixto: nada
    asyncio.run(app.atender_guardar_reglas(REGLAS, cab_c, enviar, set(), env))
    assert len(f.lotes) == 1 and not f.metas and not f.reglas, 'operador cambió metas o reglas'
    assert [d.get('codigo') for _, d in f.enviados[1:]] == ['rol_insuficiente'] * 3


def correr() -> bool:
    casos = [prueba_autorizar, prueba_identidad_para_bitacora,
             prueba_rechazo_no_aplica_nada, prueba_lote_mixto_cualquier_negativa_detiene,
             prueba_autorizado_aplica_y_firma,
             prueba_guardian_codigo, prueba_proxy_propio,
             prueba_compartido_no_escribe_en_la_app, prueba_contabilidad_operador]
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
