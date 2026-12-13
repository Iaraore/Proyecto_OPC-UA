# Pendiente Sprint 4 — Integración Completa, Seguridad, Pruebas y Entrega Final (Fase 3)

Checklist operativo del **Sprint 4** (hito de Integración Completa: lunes **14 de diciembre de 2026**; Demo Final y Entrega: miércoles **16 de diciembre de 2026**).

---

## Bloque A: Adaptación técnica, seguridad e integración (hito 14 de diciembre)

### T3.0a – Cambios en XML y servidores fuente (Óscar Molina)
Estado actual: **COMPLETADA Y VALIDADA EN PROSYS** para `proyectoopcua.xml`, `servers/alarms_history.py`, `servers/plc_linea.py` (`4841`) y `servers/cinta_sensores.py` (`4842`); queda únicamente el servidor de respaldo opcional `servers/mock_robot_server.py`.

- [x] **Priorización de variables de Companion Specifications en `models/ProyectoOPCUA/proyectoopcua.xml`:**
  - [x] `LineaProduccionType` / `Linea1`: eliminadas `EstadoLinea`, `PalesCompletados`, `AlarmaActiva`, `CodigoAlarma`, `MensajeAlarma` (sustituidas por PackML + Alarms & Conditions); conservadas `Identification`, `PaleDisponible`, `TipoCajaLote` (`R/W`) y `PararLinea`.
  - [x] `CintaType` / `Cinta1`: eliminada `SensorPresenciaToma`; conservadas `VelocidadActual`, `EstadoMarcha`, `NivelAcumulacion` y `AjustarVelocidad`.
  - [x] `RobotType` / `Robot1`: eliminada `PosicionEjes` (sustituida por Robotics `ActualPosition`); conservadas variables específicas de paletización y `CambiarProgramaRobot`.
  - [x] `SupervisionType` / `Supervision1`: conservadas las 4 variables de KPIs y estado global.
  - [x] Validada integridad XML (67 nodos, 0 referencias rotas).
- [x] **Módulo común de Alarms & Conditions (Part 9) e Histórico nativo OPC UA (`servers/alarms_history.py`):**
  - [x] Emisión de eventos estándar `OffNormalAlarmType` (`ActiveState`, `AckedState`, `EnabledState`, `Retain`, `Severity`, `Message`, `SourceName`, `ConditionName`, `Time`, `ReceiveTime`).
  - [x] `EventNotifier` con `SubscribeToEvents` + `HistoryRead`.
  - [x] Almacenamiento `HistoryDict` (histórico nativo de `asyncua` con soporte completo para datos y eventos `OffNormalAlarmType`, sin fallos de esquema SQLite) + `historize_node_data_change` y `historize_node_event` (sobre nodo fuente y `Server`).
- [x] **Refactorización de `servers/plc_linea.py` (`opc.tcp://localhost:4841/plc/linea`):**
  - [x] Companion Specs `DI` + `Machinery` (`Identification`, `DeviceHealth`) y `PackML` (`CurrentState`, `ProdProcessedCount`, `StopReason`, `UnitModeCurrent`, `PackMLVersion`).
  - [x] Alarmas estándar A&C en `PararLinea` y comandos `e`/`s`/`r` + histórico nativo OPC UA.
- [x] **Refactorización de `servers/cinta_sensores.py` (`opc.tcp://localhost:4842/cinta/sensores`):**
  - [x] Companion Spec `DI` (`Manufacturer`, `Model`, `SerialNumber`, `DeviceHealth`).
  - [x] Alarmas estándar A&C (`AtascoCinta`, `SaturacionCinta`, `FaltaCajas` y limpieza en `NORMAL`) + histórico nativo OPC UA.
- [x] **Probar `servers/plc_linea.py` y `servers/cinta_sensores.py` en Prosys OPC UA Browser** (nodos estándar, pestaña **Events** A&C y pestaña **History** de datos y eventos validados).
- [ ] *(Respaldo para Demo)* Crear `servers/mock_robot_server.py` (puerto `4840`) con `Robotics:ActualPosition`, `MotionDeviceCategory`, `InControl`, `DI:DeviceHealth`, `CambiarProgramaRobot`, A&C e Histórico SQLite.

#### Mapa de nodos actualizados para T3.0b (Adrián) y T3.0c (Bruno)

| Servidor / Objeto | Nodo anterior (eliminado) | Nodo estándar nuevo | Namespace URI | Tipo |
| :--- | :--- | :--- | :--- | :--- |
| `Linea1` (`4841`) | `EstadoLinea` | `CurrentState` (`Execute`/`Held`/`Stopped`/`Aborted`) | `http://opcfoundation.org/UA/PackML/` | `LocalizedText` |
| `Linea1` (`4841`) | `PalesCompletados` | `ProdProcessedCount` | `http://opcfoundation.org/UA/PackML/` | `UInt32` |
| `Linea1` (`4841`) | `MensajeAlarma` | `StopReason` + evento A&C (`Message`) | `http://opcfoundation.org/UA/PackML/` | `String` |
| `Linea1` (`4841`) | `AlarmaActiva`, `CodigoAlarma` | Evento `OffNormalAlarmType` (`ActiveState`, `AckedState`, `Retain`, `Severity`) + `DeviceHealth` | Part 9 / `http://opcfoundation.org/UA/DI/` | Evento A&C / `String` |
| `Cinta1` (`4842`) | `SensorPresenciaToma` | *(eliminado de la simulación)* | — | — |
| `Cinta1` (`4842`) | *(nuevo estándar)* | `DeviceHealth` + evento `OffNormalAlarmType` (`AtascoCinta`, `SaturacionCinta`, `FaltaCajas`) | `http://opcfoundation.org/UA/DI/` / Part 9 | `String` / Evento A&C |
| `Robot1` (`4840`) | `PosicionEjes` | `ActualPosition` (`Double[6]`), `MotionDeviceCategory`, `InControl` | `http://opcfoundation.org/UA/Robotics/` | `Double[6]` / `String` / `Boolean` |

---

### T3.0b – Adaptación del Middleware y clientes OPC UA (Adrián Alarcón)
Estado actual: **COMPLETADA Y VALIDADA** (`middleware/test_middleware.py` en verde contra `4841`, `4842` y `4850`).

- [x] Actualizar `middleware/opcua_clients.py` y `middleware/analytics_control.py` para consumir los nuevos nodos estándar (`PackML:CurrentState`, `PackML:ProdProcessedCount`, `PackML:StopReason`, `DI:DeviceHealth`, `Robotics:ActualPosition`, `MotionDeviceCategory`, `InControl`) y suscribirse a eventos **Alarms & Conditions** (`OffNormalAlarmType`).
- [x] Adaptar `middleware/supervision_server.py` (`4850`) para emitir eventos conformes a **Alarms & Conditions** (Part 9, `OffNormalAlarmType`) y espejar los nuevos nodos estándar de Companion Specs (`Supervision1`, `Linea1`, `Cinta1`, `Robot1`).
- [x] Habilitar **Histórico nativo OPC UA** (`MultiNodeHistoryDict` en `servers/alarms_history.py`, `Historizing = True`, `EventNotifier` con `HistoryRead`) en el servidor `4850` para datos y eventos/alarmas pasados (accesibles tanto desde `Supervision1` como desde `Server`).
- [x] Actualizar `middleware/test_middleware.py` para validar los nuevos nodos, eventos A&C y consultas `read_raw_history()` / `read_event_history()`.

---

### T3.0c – Adaptación de la Interfaz Gráfica / UI (Bruno Gracia)
Estado actual: **COMPLETADA Y VALIDADA EN LOCAL** con el middleware T3.0b en el puerto `4850`.

- [x] Actualizar `ui/app.py` para leer los nodos estándar de Companion Specs desde el puerto `4850`.
- [x] Mostrar en tiempo real eventos/alarmas **Alarms & Conditions** (`ActiveState`, `AckedState`, `Retain`, `Severity`, `Message`, `SourceName`).
- [x] Leer el **Histórico nativo OPC UA** con `read_raw_history()` y `read_event_history()` para la gráfica y la tabla de eventos pasados.

---

### T3.1 – Validación final de políticas de seguridad y roles (Adrián Alarcón)
Estado actual: **COMPLETADA Y VALIDADA** mediante `servers/test_seguridad_rbac.py` en `4840`, `4841`, `4842` y `4850` (pendiente solo comprobar `pki/` si se despliega en otro portátil distinto).

- [x] Verificar extremo a extremo `Basic256Sha256` (`SignAndEncrypt`) y certificados X.509 en `4840`, `4841`, `4842`, `4850` y `ui/`.
- [x] Verificar rechazo automático de conexiones anónimas, contraseñas inválidas o sin cifrado (`None`).
- [x] Validar matriz RBAC completa (`operador` solo lectura vs. `supervisor` lectura/escritura/métodos).
- [x] Comprobar carpeta `pki/` en el equipo actual (`server_cert.der`, `server_key.pem`, `client_cert.der`, `client_key.pem`).

---

### T3.2 – Pruebas de integración extremo a extremo de los 4 escenarios (Óscar Molina / Izan Arán)
- [ ] Validar comunicación simultánea (RobotStudio Windows + servidores Python, Middleware y UI en Ubuntu) + árbol de nodos, 5 Companion Specs, eventos A&C y consultas al histórico en Prosys y UI.
- [ ] Ejecutar y documentar con capturas + CSV:
  - [ ] **Escenario 1:** Operación nominal (`OPTIMAL`, sin alertas, histórico actualizándose).
  - [ ] **Escenario 2:** Atasco o lentitud en cinta (*Starvation*).
  - [ ] **Escenario 3:** Retraso o parada en RobotStudio (*Blocking* + `AjustarVelocidad()` / `PararLinea()` + recuperación).
  - [ ] **Escenario 4:** Validación de seguridad (`operador` vs. `supervisor`) y cambio de `TipoCajaLote` → `CambiarProgramaRobot()`.

---

## Bloque B: Documentación final, vídeo y Demo Final (entrega 16 de diciembre)

### T3.3 – Memoria técnica completa y guía de despliegue (Todo el equipo)
- [ ] Consolidar la memoria técnica definitiva en `/docs` (arquitectura 3 capas, modelo XML + 5 Companion Specs, seguridad X.509/RBAC, Alarms & Conditions, Histórico OPC UA, lógica de cuellos de botella, UI, guía de despliegue y capturas de los 4 escenarios).

### T3.4 – Vídeo de demostración (Bruno Gracia / Izan Arán)
- [ ] Grabar y editar vídeo mostrando arranque seguro, operación nominal y condiciones críticas con alarmas A&C, consulta de histórico en Prosys/UI y actuación bidireccional del middleware.

### T3.5 – Presentación, Demo en directo y Actas finales (Todo el equipo)
- [ ] Preparar presentación de 5 minutos (+ 5 minutos de preguntas).
- [ ] Realizar ensayo completo de la Demo en directo en el equipo definitivo (con plan B `mock_robot_server.py`).
- [ ] Recopilar todas las Actas de Seguimiento (Sprints 1 a 4), congelar código limpio en `main` y realizar entrega final el **16 de diciembre**.
