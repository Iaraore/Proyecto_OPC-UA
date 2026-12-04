# Pendiente Sprint 3 (a partir de T2.4)

Lista detallada de todo lo que queda por hacer según el documento **Sprint 3** (hito: Sprint Review del lunes 7 de diciembre de 2026), excluyendo la parte de ABB RobotStudio (`T2.1`–`T2.3`).

---

## Bloque A: Servidores fuente (Python / `asyncua`)

### T2.4 – Servidor OPC UA de PLCs de línea (`servers/plc_linea.py`)
Estado actual: **implementación completada**, pendiente únicamente preparar `pki/` local y validar en ejecución con cliente/Prosys.

- [x] **Corregir configuración inicial en `servers/plc_linea.py`:**
  - [x] Importar `CustomUserManager` desde `server_seguro` y pasarlo al instanciar el servidor: `Server(user_manager=CustomUserManager())`.
  - [x] Corregir la errata de la línea 16: `server.set_identity_tokens([ua.UserNameIdentityToken])`.
- [x] **Alinear valores iniciales con la especificación del Sprint 3:**
  - [x] Usar los estados acordados para `EstadoLinea`: `"RUNNING"`, `"PAUSED"`, `"STOPPED"`, `"ALARM"` (inicializado en `"RUNNING"`).
  - [x] Usar los códigos de alarma definidos para `CodigoAlarma` (`UInt16`): `0`, `101`, `102`, `103`.
  - [x] Asegurar que `TipoCajaLote` (`String`) sea escribible (`await tipo_caja_lote.set_writable()`).
  - [x] Mantener tipado estricto con `ua.Variant` en `UInt16` y `UInt32` para evitar errores `BadTypeMismatch`.
- [x] **Completar el método `parar_linea(parent, motivo, parada_emergencia)`:**
  - [x] Actualizar `EstadoLinea` (`"ALARM"` o `"STOPPED"` según `parada_emergencia`), `AlarmaActiva`, `CodigoAlarma` (`UInt16`) y `MensajeAlarma`.
  - [x] Devolver los dos argumentos de salida definidos en el XML: `(Exito: Boolean, Mensaje: String)`.
  - [x] Enlazar el método al nodo importado del XML con `server.link_method(metodo_parar, parar_linea)` (sin usar `add_method`).
- [x] **Añadir método `CompletarPale` en `Linea1` (para integración con RobotStudio / Middleware):**
  - [x] Registrado mediante `linea.add_method(idx, "CompletarPale", ...)`, sin argumentos de entrada y salida `(Exito: Boolean, PalesCompletados: UInt32, Mensaje: String)`.
  - [x] Cuando `EstadoLinea == "RUNNING"`, incrementa `PalesCompletados` (`UInt32`), pone `PaleDisponible = False` y lo repone a `True` tras 3 s en segundo plano (`reponer_pale()`).
- [x] **Arrancar el servidor y consola interactiva de control:**
  - [x] Abrir `async with server:` con consola no bloqueante (`asyncio.to_thread(input, ...)`) para cambiar estado y simular anomalías en vivo: `r` (`RUNNING`, limpia alarma), `p` (`PAUSED`), `s` (`STOPPED`, código `101`), `e` (emergencia `ALARM`, `AlarmaActiva=True`, código `103`), `l` (alternar `TipoCajaLote`), `v` (ver variables) y `q` (salir).
  - [x] Punto de entrada `if __name__ == "__main__": asyncio.run(main())`.
- [ ] **Probar `servers/plc_linea.py` (siguiente paso inmediato):**
  - [ ] Preparar la estructura local `pki/own/certs/` y `pki/own/private/` (certificados `.der` y claves `.pem`).
  - [ ] Ejecutar desde la raíz del proyecto (`python3 servers/plc_linea.py`) y validar en Prosys OPC UA Browser / cliente Python en `opc.tcp://localhost:4841/plc/linea`:
    - Con `operador`: lectura permitida; escritura de `TipoCajaLote` y llamadas a `CompletarPale` / `PararLinea` bloqueadas.
    - Con `supervisor`: lectura, escritura de `TipoCajaLote` y ejecución de `CompletarPale` y `PararLinea` permitidas.

---

### T2.5 – Servidor OPC UA de sensores y cintas transportadoras (Python / `asyncua`)
- [ ] Crear el servidor de sensores y cinta en `servers/` cargando el modelo XML (`http://upv.es/paletizacion`) e instanciando `Cinta1` (`CintaType`) en los endpoints acordados (`4842` / `4843`).
- [ ] Inicializar y simular la dinámica física simplificada de:
  - [ ] `VelocidadActual` (`Double`, m/s)
  - [ ] `EstadoMarcha` (`Boolean`)
  - [ ] `SensorPresenciaToma` (`Boolean`)
  - [ ] `NivelAcumulacion` (`Double`, `0.0`–`100.0 %`) acoplado al ritmo de avance de la cinta y extracción del robot.
- [ ] Validar el servidor en Prosys OPC UA Browser.

---

### T2.6 – Métodos OPC UA e inyección de anomalías
- [ ] Implementar y verificar los métodos OPC UA con sus firmas exactas (`InputArguments` y `OutputArguments`):
  - [ ] `PararLinea(Motivo, ParadaEmergencia) -> (Exito, Mensaje)` en `LineaProduccionType` (`servers/plc_linea.py` — ya implementado, falta validar en ejecución).
  - [ ] `AjustarVelocidad(NuevaVelocidad) -> (Exito, VelocidadAplicada, Mensaje)` en `CintaType` (rango válido `0.1` a `2.0 m/s`).
  - [ ] `CambiarProgramaRobot(NombrePatron) -> (Exito, PatronAnterior, Mensaje)` en `RobotType` (o puente hacia el servidor del robot).
- [ ] Añadir comandos sencillos por consola o teclas en los servidores Python para inyectar anomalías durante las pruebas:
  - [ ] Atasco en cinta
  - [ ] Bajada de velocidad
  - [ ] Falta de cajas
  - [ ] Fallo de robot
  - [ ] Cambio de `TipoCajaLote`

---

## Bloque B: Middleware, Interfaz Gráfica y Documentación Preliminar

### T2.7 – Módulo cliente y suscripciones en tiempo real (`middleware/`)
- [ ] Implementar el cliente OPC UA del middleware en Python (`asyncua`) con conexión simultánea a los servidores fuente (Robot/mock, PLC en `4841` y Cintas/Sensores en `4842`/`4843`).
- [ ] Configurar suscripciones `DataChange` sobre las variables críticas de planta.
- [ ] Implementar lógica de reconexión automática ante reinicios temporales de los servidores fuente.
- [ ] Mantener una hora simulada sincronizada.
- [ ] Mantener un registro histórico de series temporales (buffer en memoria y volcado a CSV) para alimentar los gráficos del panel de control.

---

### T2.8 – Cálculo de rendimiento, detección de cuellos de botella y control bidireccional (`middleware/`)
- [ ] Calcular de forma continua los KPIs de `SupervisionType`:
  - [ ] `RendimientoCajasHora`
  - [ ] `RendimientoPalesHora`
  - [ ] `EficienciaLinea` (`0.0` a `100.0 %`)
- [ ] Implementar las reglas de correlación temporal y detección de alertas según T1.1:
  - [ ] **Inanición del robot (Starvation):** `EstadoRobot == "WAITING_BOX"` ininterrumpido `> 10 s` (aviso / `DEGRADED`) y `> 20 s` (alerta crítica / `BOTTLENECK`).
  - [ ] **Saturación de la cinta (Blocking):** `NivelAcumulacion >= 75.0 %` (aviso / `DEGRADED`) y `>= 90.0 %` durante `> 5 s` (alerta crítica / `BOTTLENECK`).
  - [ ] **Fallo o parada de línea:** `AlarmaActiva == True` o `EstadoLinea` en `"STOPPED"` / `"ALARM"`.
- [ ] Actualizar `EstadoGlobalProduccion` (`OPTIMAL`, `DEGRADED`, `BOTTLENECK`, `STOPPED`).
- [ ] Ejecutar acciones automáticas bidireccionales invocando `AjustarVelocidad()`, `PararLinea()` y `CambiarProgramaRobot()`.

---

### T2.9 – Servidor OPC UA de supervisión y alarmas nativas (`middleware/`)
- [ ] Levantar el servidor OPC UA del middleware en `opc.tcp://localhost:4850/middleware/supervision` importando el archivo XML NodeSet común (`http://upv.es/paletizacion`).
- [ ] Exponer los nodos consolidados de `Supervision1` (`SupervisionType`), el estado de alerta/no alerta, la hora simulada y los valores procesados de planta.
- [ ] Emitir **Eventos y Alarmas nativas OPC UA** con severidad y marca de tiempo ante cada anomalía.
- [ ] Validar el árbol completo del servidor `4850` desde **Prosys OPC UA Browser**.

---

### T2.10 – Interfaz gráfica de monitorización / Panel de Control (`ui/`)
- [ ] Desarrollar una interfaz gráfica ligera en **proceso independiente** (por ejemplo, Streamlit o Flask + Chart.js) conectada como cliente OPC UA al puerto `4850` (evitando mezclarla en el mismo bucle `asyncio` del middleware).
- [ ] Implementar los 3 requisitos clave de visualización:
  - [ ] **Datos en tiempo real:** parámetros de robot, cinta, PLC, KPIs (`RendimientoCajasHora`, `RendimientoPalesHora`, `EficienciaLinea`) y reloj/hora simulada.
  - [ ] **Indicador visual de alerta / no alerta:** banner o semáforo por color (`OPTIMAL` verde, `DEGRADED` ámbar, `BOTTLENECK` / `STOPPED` rojo) indicando la causa exacta de la alerta.
  - [ ] **Gráficos históricos:** evolución temporal en vivo de `NivelAcumulacion`, `VelocidadActual`, `RendimientoCajasHora` y `CajasPaletizadas`.

---

### T2.11 – Documentación preliminar y Acta de Seguimiento (Sprint Review)
- [ ] Redactar el borrador de la documentación preliminar en `/docs` (arquitectura distribuida, modelo XML NodeSet, endpoints y guía rápida de arranque).
- [ ] Preparar la presentación de 5 minutos para el Sprint Review del 7 de diciembre mostrando servidores, middleware e interfaz.
- [ ] Redactar y subir el **Acta de Seguimiento del Sprint 3** con la plantilla oficial (Sprint Review, Retrospective, Risk Register y Sprint Planning de Fase 3 / Sprint 4).

---

## Criterios de Aceptación (Definition of Done – Fase 2)
- [ ] Los servidores fuente publican sus variables de paletización y ejecutan correctamente `PararLinea()`, `AjustarVelocidad()` y `CambiarProgramaRobot()`.
- [ ] El middleware se conecta como cliente mediante suscripciones `DataChange`, calcula KPIs en tiempo real, detecta inanición/saturación y actúa automáticamente sobre los servidores fuente.
- [ ] El servidor `opc.tcp://localhost:4850/middleware/supervision` expone los nodos de `SupervisionType`, emite alarmas nativas y es verificable en Prosys OPC UA Browser.
- [ ] La interfaz gráfica muestra parámetros en tiempo real, hora simulada, estado visual de alerta/no alerta y gráficos históricos actualizados.
- [ ] La documentación preliminar está subida en `/docs` y el Acta de Seguimiento del Sprint 3 preparada para subir tras la sesión del 7 de diciembre.
