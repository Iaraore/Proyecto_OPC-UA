# Contexto Técnico para Asistentes IA — Proyecto OPC UA (Paletización de Cajas)

Este documento resume con precisión la arquitectura, el modelo de información, las decisiones técnicas y las reglas críticas del repositorio `Proyecto_OPC-UA` para que cualquier agente o asistente de IA pueda continuar el trabajo sin regresiones.

---

## 1. Objetivo y Arquitectura de 3 Capas

Sistema distribuido de supervisión y control de una celda industrial de **paletización de cajas** con **OPC UA (`asyncua` en Python 3.10+)** y **ABB RobotStudio**:

| Capa | Componente | Archivo principal | Endpoint / Puerto |
| :--- | :--- | :--- | :--- |
| **Planta (fuente)** | Robot ABB (RWS real o `--mock`) | `servers/robotstudio_opcua_4840.py` | `opc.tcp://0.0.0.0:4840/robotstudio` |
| **Planta (fuente)** | PLC de línea | `servers/plc_linea.py` | `opc.tcp://localhost:4841/plc/linea` |
| **Planta (fuente)** | Cinta y sensores | `servers/cinta_sensores.py` | `opc.tcp://localhost:4842/cinta/sensores` |
| **Middleware** | Orquestador + Servidor consolidado | `middleware/middleware_supervision.py` | `opc.tcp://localhost:4850/middleware/supervision` |
| **Supervisión** | Panel web Streamlit (solo lectura) | `ui/app.py` | `http://localhost:8501` |

---

## 2. Seguridad, Certificados PKI y RBAC

- **Política obligatoria** en `4840`, `4841`, `4842` y `4850`: `Basic256Sha256_SignAndEncrypt` (`None` / anónimo rechazados).
- **Application URI del servidor:** `urn:upv:opcua:server`.
- **Autenticación y RBAC** (`servers/server_seguro.py`):
  - `CustomUserManager`:
    - `operador` / `op1234` → `UserRole.User` (solo lectura; `OperadorSoloLecturaRuleset` bloquea `WriteRequest` y `CallRequest`).
    - `supervisor` / `sup1234` → `UserRole.Admin` (lectura, escritura y métodos).
- **Certificados locales (`pki/`, excluidos en `.gitignore`):**
  - `pki/own/certs/server_cert.der` y `pki/own/certs/client_cert.der` (copias públicas en `certs/`).
  - `pki/own/private/server_key.pem` y `pki/own/private/client_key.pem` (NO subir nunca claves `.pem` al repositorio).

---

## 3. Modelo de Información XML y Companion Specifications

- **Archivo principal:** `models/ProyectoOPCUA/proyectoopcua.xml` (96 nodos, 0 referencias rotas).
- **Orden obligatorio de importación** en `asyncua` (con `strict_mode=False`):
  1. `models/companion_specs/Opc.Ua.Di.NodeSet2.xml` (`ns=2` en XML: `http://opcfoundation.org/UA/DI/`)
  2. `models/companion_specs/Opc.Ua.IA.NodeSet2.xml` (`ns=3`: `http://opcfoundation.org/UA/IA/`)
  3. `models/companion_specs/Opc.Ua.Machinery.NodeSet2.xml` (`ns=4`: `http://opcfoundation.org/UA/Machinery/`)
  4. `models/companion_specs/Opc.Ua.Robotics.NodeSet2.xml` (`ns=5`: `http://opcfoundation.org/UA/Robotics/`)
  5. `models/companion_specs/Opc.Ua.PackML.NodeSet2.xml` (`ns=6`: `http://opcfoundation.org/UA/PackML/`)
  6. `models/ProyectoOPCUA/proyectoopcua.xml` (`ns=1`: `http://upv.es/paletizacion`)

> **Regla crítica:** Resolver siempre los índices de namespace dinámicamente con `await server.get_namespace_index(URI)` (o `client.get_namespace_index(URI)`). Nunca hardcodear `ns=1`, `ns=2`, etc.

### Objetos, variables y tipos exactos

1. **`Linea1` (`LineaProduccionType` — hereda de `PackML:PackMLBaseObjectType` + `Machinery:MachineIdentificationType`):**
   - **Definidos en XML (obtener con `get_child`, NO crear con `add_variable`):**
     - `2:Identification` (`Machinery:MachineIdentificationType`): `2:Manufacturer` (`LocalizedText`), `2:Model` (`LocalizedText`), `2:SerialNumber` (`String`), `4:Location` (`String`).
     - `2:DeviceHealth`: `DataType = DeviceHealthEnumeration` (`ns=2;i=6244`, **Int32**: `0=NORMAL`, `1=FAILURE`, `2=CHECK_FUNCTION`, `3=OFF_SPEC`, `4=MAINTENANCE_REQUIRED`).
     - `6:PackMLVersion` (`String`: `"1.01"`).
     - `6:UnitModeCurrent`: `DataType = ProductionMaintenanceModeEnum` (`ns=6;i=11`, **Int32**: `1=Produce`).
     - `6:CurrentState`: `TypeDef = FiniteStateVariableType (i=2760)`, `DataType = LocalizedText` (`"Execute"`, `"Held"`, `"Stopped"`, `"Aborted"`).
     - `6:ProdProcessedCount` (`UInt32`) y `6:StopReason` (`String`).
     - Propios (`http://upv.es/paletizacion`): `PaleDisponible` (`Boolean`), `TipoCajaLote` (`String`, **R/W**).
   - **Métodos:**
     - `PararLinea(Motivo: String, ParadaEmergencia: Boolean) -> (Exito: Boolean, Mensaje: String)` (enlazado del XML con `server.link_method`).
     - `CompletarPale() -> (Exito: Boolean, PalesCompletados: UInt32, Mensaje: String)` (añadido en `plc_linea.py` con `add_method`).

2. **`Cinta1` (`CintaType` — hereda de `DI:ComponentType`):**
   - **Definidos en XML (obtener con `get_child`, NO crear con `add_variable`):**
     - `2:Manufacturer` (`LocalizedText`), `2:Model` (`LocalizedText`), `2:SerialNumber` (`String`).
     - `2:DeviceHealth`: `DataType = DeviceHealthEnumeration` (**Int32** `0`–`4`).
     - Propios: `VelocidadActual` (`Double`, m/s), `EstadoMarcha` (`Boolean`), `NivelAcumulacion` (`Double`, `0.0`–`100.0 %`). *(Nota: `SensorPresenciaToma` fue eliminado deliberadamente del XML y de la simulación).*
   - **Método:** `AjustarVelocidad(NuevaVelocidad: Double) -> (Exito: Boolean, VelocidadAplicada: Double, Mensaje: String)` (rango válido `0.1`–`2.0 m/s`, enlazado con `server.link_method`).

3. **`Robot1` (`RobotType` — hereda de `Robotics:MotionDeviceType`):**
   - Propios del XML: `EstadoRobot` (`String`: `PICKING`/`PLACING`/`WAITING_BOX`/`PALLET_FULL`/`ERROR`), `CajasPaletizadas` (`UInt32`), `CajasEnPaleActual` (`UInt16`), `CapaActual` (`UInt16`), `ProgresoPale` (`Double`), `TiempoCicloCaja` (`Double`), `PatronActivo` (`String`, **R/W**).
   - Companion Specs añadidos en `robotstudio_opcua_4840.py` / `supervision_server.py`: `Robotics:ActualPosition` (`Double[6]`), `Robotics:MotionDeviceCategory`, `Robotics:InControl` (`Boolean`), `DI:DeviceHealth`, `DI:Manufacturer`, `DI:Model`, `DI:SerialNumber`.
   - **Método:** `CambiarProgramaRobot(NombrePatron: String) -> (Exito: Boolean, PatronAnterior: String, Mensaje: String)` (mapea `Patron_A`/`Caja_Tipo_A`/`PALET_1` → `PALET_1` y `Patron_B`/`Caja_Tipo_B`/`PALET_2` → `PALET_2`).

4. **`Supervision1` (`SupervisionType` — hereda de `DI:FunctionalGroupType`, servido en `4850`):**
   - Propios del XML: `EstadoGlobalProduccion` (`OPTIMAL`/`DEGRADED`/`BOTTLENECK`/`STOPPED`), `RendimientoCajasHora` (`Double`), `RendimientoPalesHora` (`Double`), `EficienciaLinea` (`Double`).
   - Nodos de supervisión añadidos por `supervision_server.py`: `AlertaActiva`, `NivelAlerta`, `CausaAlerta`, `HoraSimulada`, `UltimaAccionControl`, `ConexionPLC`, `ConexionCinta`, `ConexionRobot`, `DI:DeviceHealth`.

---

## 4. Alarms & Conditions (Part 9) e Histórico Nativo OPC UA

Centralizados en `servers/alarms_history.py` y reutilizados por `plc_linea.py`, `cinta_sensores.py`, `robotstudio_opcua_4840.py` y `middleware/supervision_server.py`:

- **Alarmas estándar:** `ua.ObjectIds.OffNormalAlarmType` con `SourceName`, `ConditionName`, `Severity` (`100` normal / `500` aviso / `900` crítica), `Retain`, `EnabledState`, `ActiveState` (`Active`/`Inactive`), `AckedState` (`Unacknowledged`/`Acknowledged`), `Time` y `ReceiveTime`.
- **Histórico nativo (`HistoryDict`):**
  - Se usa `HistoryDict()` en lugar de `HistorySQLite` porque `HistorySQLite` en `asyncua` falla al generar tablas SQL para eventos `OffNormalAlarmType` (`no such table`).
  - `activar_historico(...)` debe llamarse **siempre dentro de `async with server:`** y registra `historize_node_event` tanto sobre el nodo fuente (`Linea1`/`Cinta1`/`Robot1`/`Supervision1`) como sobre `server.nodes.server` (evita `KeyError: NodeId(2253)`).
  - Permite `read_raw_history()` y `read_event_history()` desde Prosys OPC UA Browser, middleware y `ui/app.py`.

---

## 5. Lógica del Middleware (`middleware/`)

- **Configuración:** `middleware/config.json` (endpoints, seguridad `true` en `4840`/`4841`/`4842`, umbrales de alertas, cooldown `6.0 s`, ruta CSV `middleware/historico_produccion.csv`).
- **Suscripciones (`opcua_clients.py`):** 3 clientes en paralelo con `DataChange` (500 ms), suscripción a eventos `OffNormalAlarmType`, conversión automática de `DeviceHealthEnumeration` (`Int32` ↔ `str`) y reconexión cada 3 s.
- **Analítica y control bidireccional (`analytics_control.py`):**
  - *Blocking:* `NivelAcumulacion >= 75%` → `DEGRADED` + `AjustarVelocidad(0.5)`; `>= 90%` durante `> 5 s` → `BOTTLENECK` + `AjustarVelocidad(0.2)` + `PararLinea()`.
  - *Starvation:* `EstadoRobot == "WAITING_BOX"` `> 10 s` → `DEGRADED` + `AjustarVelocidad(1.5)`; `> 20 s` → `BOTTLENECK` + `AjustarVelocidad(1.8)`.
  - *Parada del PLC (`Stopped`/`Aborted`/`Held`):* frena automáticamente la cinta a `0.1 m/s` y el servidor `4850` refleja `Robot1:EstadoRobot = "STOPPED"` y `Robot1:InControl = False` mientras la línea esté detenida.
  - *Cambio de lote:* al cambiar `TipoCajaLote` (`Caja_Tipo_A` ↔ `Caja_Tipo_B`), invoca `CambiarProgramaRobot("Patron_A" / "Patron_B")`.
  - *Recuperación:* al volver a `OPTIMAL` con `NivelAcumulacion < 50%`, restaura la cinta a `1.0 m/s`.

---

## 6. Comandos de Verificación Rápida

Ejecutar siempre desde la raíz `Proyecto_OPC-UA/`:

```bash
python3 middleware/test_middleware.py      # Integración extremo a extremo (PLC + Cinta + Middleware + A&C + Histórico + CSV)
python3 servers/test_seguridad_rbac.py     # Validación de Basic256Sha256 + RBAC (operador vs supervisor)
python3 servers/robotstudio_opcua_4840.py --mock  # Servidor de robot simulado (plan B sin RobotStudio)
```

---

## 7. Trampas Comunes a Evitar

1. **No sobrescribir `proyectoopcua.xml` desde `proyectoopcua.ua`** en UaModeler sin sincronizar antes las variables de Companion Specs añadidas manualmente al XML.
2. **Tipado estricto en `asyncua`:** envolver siempre `UInt16`, `UInt32`, `Int32` (enums como `DeviceHealthEnumeration`), `Double` y `LocalizedText` con `ua.Variant(...)` / `ua.LocalizedText(...)` para evitar `BadTypeMismatch`.
3. **No usar `add_method` para métodos ya presentes en el XML** (`PararLinea`, `AjustarVelocidad`, `CambiarProgramaRobot`): usar siempre `server.link_method(...)`.
4. **No subir nunca `pki/`, `*.pem` ni `*.sqlite` a Git.**
